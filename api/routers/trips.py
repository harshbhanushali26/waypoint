"""
api/routers/trips.py
"""

import time
import logging
from datetime import date
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Header, Depends
from langgraph.types import Command
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select, update

from core.logging import get_trip_logger
from db.models import Trip, Itinerary
from db.session import async_session_factory
from collections import defaultdict
from core.byok import set_byok_keys
from core.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_TRIP_DAYS = 7
REVIEW_NODE = "human_review"   # must match the node name in graph/build_graph.py

# In-process bookkeeping. Fine for one uvicorn worker; with several workers
# these would need to live in the database instead.
_running: set[str] = set()   # trips with a graph run in flight

_RATE_WINDOW_S = 60.0
_RATE_MAX_CREATES = 10
_ip_hits: dict[str, list[float]] = defaultdict(list)


def _rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    recent = [t for t in _ip_hits[ip] if now - t < _RATE_WINDOW_S]
    if len(recent) >= _RATE_MAX_CREATES:
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute.")
    recent.append(now)
    _ip_hits[ip] = recent


def _bind_byok(
    x_groq_key: str | None = Header(default=None),
    x_serpapi_flights_key: str | None = Header(default=None),
    x_serpapi_hotels_key: str | None = Header(default=None),
    x_tavily_key: str | None = Header(default=None),
) -> None:
    keys = {
        "groq": x_groq_key or "",
        "serpapi_flights": x_serpapi_flights_key or "",
        "serpapi_hotels": x_serpapi_hotels_key or "",
        "tavily": x_tavily_key or "",
    }
    if settings.require_byok and not all(keys.values()):
        raise HTTPException(
            status_code=400,
            detail="API keys required: provide Groq, SerpApi Flights, SerpApi Hotels, and Tavily keys.",
        )
    set_byok_keys(keys)



# ── Models ───────────────────────────────────────────────────────────────────

class TripCreateRequest(BaseModel):
    destination: str = Field(min_length=1, max_length=100)
    origin_city: str = Field(min_length=1, max_length=100)
    start_date: str
    end_date: str
    budget: float = Field(gt=0)
    currency: str = "INR"
    num_travelers: int = Field(default=1, ge=1, le=20)
    interests: list[str] = Field(default_factory=list, max_length=12)
    transport_pref: Literal["any", "flights"] = "flights"
    pace: Literal["relaxed", "moderate", "packed"] = "moderate"

    @field_validator("destination", "origin_city")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("This field can't be blank.")
        return v

    @field_validator("interests")
    @classmethod
    def _clean_interests(cls, v: list[str]) -> list[str]:
        return [i.strip()[:40] for i in v if i and i.strip()]

    @model_validator(mode="after")
    def _check_dates(self):
        try:
            start = date.fromisoformat(self.start_date)
            end = date.fromisoformat(self.end_date)
        except ValueError:
            raise ValueError("Dates must be in YYYY-MM-DD format.")
        if start < date.today():
            raise ValueError("Start date can't be in the past.")
        if end <= start:
            raise ValueError("End date must be after the start date.")
        if (end - start).days + 1 > MAX_TRIP_DAYS:
            raise ValueError(f"Trips can be at most {MAX_TRIP_DAYS} days.")
        return self


class TripCreateResponse(BaseModel):
    trip_id: str


class TripStatusResponse(BaseModel):
    trip_id: str
    status: str


class ReviewRequest(BaseModel):
    action: Literal["approve", "edit"]
    message: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _edit_needs_message(self):
        if self.action == "edit":
            self.message = (self.message or "").strip()
            if not self.message:
                raise ValueError("An edit request needs a message.")
        return self


# ── Helpers ──────────────────────────────────────────────────────────────────

def _config(trip_id: str) -> dict:
    return {"configurable": {"thread_id": trip_id, "checkpoint_ns": ""}}


async def _update_trip_status(trip_id: str, status: str) -> None:
    """Persist trip lifecycle status to Postgres so it survives restarts."""
    async with async_session_factory() as session:
        await session.execute(
            update(Trip).where(Trip.trip_id == trip_id).values(status=status)
        )
        await session.commit()


def _claim(trip_id: str) -> None:
    """Mark a trip as running. Rejects a second run on the same thread."""
    if trip_id in _running:
        raise HTTPException(status_code=409, detail="This trip is already being processed.")
    _running.add(trip_id)


async def _run_graph(graph, trip_id: str, graph_input) -> None:
    """
    Single entry point for every background run (start, review, resume).
    The error is logged server-side only: provider exceptions can contain
    request URLs with API keys, so nothing from them goes to the client.
    """
    log = get_trip_logger(logger, trip_id)
    try:
        await graph.ainvoke(graph_input, config=_config(trip_id))
        snapshot = await graph.aget_state(_config(trip_id))
        if snapshot.values and snapshot.values.get("status"):
            await _update_trip_status(trip_id, snapshot.values["status"])
    except Exception:
        log.exception("Graph run failed")
        try:
            await _update_trip_status(trip_id, "failed")
        except Exception:
            log.exception("Failed to persist failed status to Postgres")
    finally:
        _running.discard(trip_id)


def _paused_for_review(snapshot) -> bool:
    return (
        snapshot.values.get("status") == "awaiting_review"
        and REVIEW_NODE in (snapshot.next or ())
    )


# ── Routes ───────────────────────────────────────────────────────────────────

@router.post("", response_model=TripCreateResponse, dependencies=[Depends(_rate_limit), Depends(_bind_byok)])
async def create_trip(payload: TripCreateRequest, background_tasks: BackgroundTasks, request: Request):
    trip_id = str(uuid4())

    async with async_session_factory() as session:
        trip = Trip(
            trip_id=trip_id,
            destination=payload.destination,
            origin_city=payload.origin_city,
            start_date=payload.start_date,
            end_date=payload.end_date,
            num_travelers=payload.num_travelers,
            budget=payload.budget,
            currency=payload.currency,
            status="created",
        )
        session.add(trip)
        await session.commit()

    initial_state = {
        "trip_id": trip_id,
        "destination": payload.destination,
        "origin_city": payload.origin_city,
        "start_date": payload.start_date,
        "end_date": payload.end_date,
        "budget": payload.budget,
        "currency": payload.currency,
        "num_travelers": payload.num_travelers,
        "interests": payload.interests,
        "transport_pref": payload.transport_pref,
        "pace": payload.pace,
        "status": "created",
        "messages": [],
        "approved": False,
        "clarification_attempts": 0,
    }

    _claim(trip_id)
    background_tasks.add_task(_run_graph, request.app.state.graph, trip_id, initial_state)
    return TripCreateResponse(trip_id=trip_id)


@router.get("/{trip_id}/status", response_model=TripStatusResponse)
async def get_trip_status(trip_id: str, request: Request):
    async with async_session_factory() as session:
        result = await session.execute(select(Trip).where(Trip.trip_id == trip_id))
        trip = result.scalar_one_or_none()

    if trip and trip.status in ("failed"):
        return TripStatusResponse(trip_id=trip_id, status="failed")

    graph = request.app.state.graph
    snapshot = await graph.aget_state(_config(trip_id))

    # Checkpoint not committed yet: fall back to the SQL row before giving up.
    if not snapshot.values:
        if trip:
            return TripStatusResponse(trip_id=trip_id, status=trip.status)
        raise HTTPException(status_code=404, detail="Trip not found")

    status = snapshot.values.get("status", "planning")
    if trip_id in _running and status == "awaiting_review":
        status = "revising"

    return TripStatusResponse(trip_id=trip_id, status=status)


@router.get("/{trip_id}/itinerary")
async def get_itinerary(trip_id: str, request: Request):
    graph = request.app.state.graph
    snapshot = await graph.aget_state(_config(trip_id))
    if snapshot.values and snapshot.values.get("itinerary"):
        return {
            "trip_id": trip_id,
            "status": snapshot.values.get("status"),
            "itinerary": snapshot.values.get("itinerary"),
            "budget_analysis": snapshot.values.get("budget_analysis"),
        }

    # Durable fallback: read finalized itinerary from Postgres if checkpoint is absent.
    async with async_session_factory() as session:
        row = (await session.execute(
            select(Itinerary).where(Itinerary.trip_id == trip_id)
        )).scalar_one_or_none()
        if row:
            trip = (await session.execute(
                select(Trip).where(Trip.trip_id == trip_id)
            )).scalar_one_or_none()
            return {
                "trip_id": trip_id,
                "status": trip.status if trip else "finalized",
                "itinerary": row.itinerary,
                "budget_analysis": None,
            }

    raise HTTPException(status_code=404, detail="Itinerary not ready")


@router.post("/{trip_id}/review", dependencies=[Depends(_bind_byok)])
async def submit_review(trip_id: str, payload: ReviewRequest, background_tasks: BackgroundTasks, request: Request):
    graph = request.app.state.graph
    snapshot = await graph.aget_state(_config(trip_id))

    if not snapshot.values:
        raise HTTPException(status_code=404, detail="Trip not found")
    if not _paused_for_review(snapshot):
        raise HTTPException(status_code=409, detail="This trip isn't waiting for review.")

    resume_payload = (
        {"action": "approve"} if payload.action == "approve"
        else {"action": "edit", "message": payload.message}
    )

    _claim(trip_id)
    await _update_trip_status(trip_id, "revising" if payload.action == "edit" else "finalizing")
    background_tasks.add_task(_run_graph, graph, trip_id, Command(resume=resume_payload))
    return {"trip_id": trip_id, "accepted": True}


@router.post("/{trip_id}/resume", dependencies=[Depends(_bind_byok)])
async def resume_trip(trip_id: str, background_tasks: BackgroundTasks, request: Request):
    """
    Continues a failed or interrupted run from its last checkpoint.
    Refuses when the trip is already running, finished, or paused for review.
    """
    graph = request.app.state.graph
    snapshot = await graph.aget_state(_config(trip_id))

    if not snapshot.values:
        raise HTTPException(status_code=404, detail="No checkpoint found for this trip.")

    status = snapshot.values.get("status")
    next_nodes = list(snapshot.next or ())

    if trip_id in _running:
        return {"trip_id": trip_id, "resumed": False, "current_status": status,
                "message": "This trip is already being processed."}

    if not next_nodes or _paused_for_review(snapshot):
        return {"trip_id": trip_id, "resumed": False, "current_status": status,
                "message": f"Nothing to resume. The trip is {status}."}

    _claim(trip_id)
    await _update_trip_status(trip_id, "planning")
    background_tasks.add_task(_run_graph, graph, trip_id, None)   # None = continue from checkpoint
    return {"trip_id": trip_id, "resumed": True, "resuming_from_node": next_nodes,
            "message": f"Resuming from {next_nodes}."}