"""
tools/search_flights.py

Free-API flight stage using SerpApi Google Flights.
Mechanical tool node: no LLM calls. Fails loud with structured notes on errors.
"""

import logging
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from core.config import settings
from tools._constants import resolve_airport, is_valid_iata
from core.logging import get_trip_logger
from core.byok import get_api_key

logger = logging.getLogger(__name__)
SERPAPI_BASE = "https://serpapi.com/search"


class FlightsAPIError(Exception):
    """Raised when SerpApi returns an explicit error or no usable flight data."""


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type(httpx.HTTPError),
    reraise=True,
)
async def _fetch_flights(params: dict) -> list[dict]:
    """Calls SerpApi Google Flights, returns combined best + other flights."""
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(SERPAPI_BASE, params=params)
    response.raise_for_status()
    data = response.json()

    if "error" in data:
        raise FlightsAPIError(f"SerpApi error: {data['error']}")

    all_flights = data.get("best_flights", []) + data.get("other_flights", [])
    if not all_flights:
        raise FlightsAPIError("SerpApi returned no flight data")

    return all_flights


def _normalize_flight(raw: dict, direction: str, currency: str) -> dict:
    """Converts a SerpApi flight dictionary into Waypoint's flat schema."""
    flight_segments = raw.get("flights", [])
    first_segment = flight_segments[0] if flight_segments else {}
    last_segment = flight_segments[-1] if flight_segments else {}

    dep = first_segment.get("departure_airport", {})
    arr = last_segment.get("arrival_airport", {})

    flight_number = ", ".join(
        seg.get("flight_number", "") for seg in flight_segments if seg.get("flight_number")
    ) or "N/A"

    airline = first_segment.get("airline", "Unknown")
    flight_id = f"{direction}-{flight_number}" if flight_number != "N/A" else "N/A"

    return {
        "flight_id": flight_id,
        "direction": direction,
        "airline": airline,
        "flight_number": flight_number,
        "departure_airport": dep.get("id", ""),
        "departure_airport_name": dep.get("name", ""),
        "departure_time": dep.get("time", ""),
        "arrival_airport": arr.get("id", ""),
        "arrival_airport_name": arr.get("name", ""),
        "arrival_time": arr.get("time", ""),
        "duration_minutes": raw.get("total_duration") or raw.get("duration", 0),
        "stops": len(flight_segments) - 1 if flight_segments else 0,
        "price": float(raw.get("price", 0)),  # Google Flights aggregate price for all travelers
        "currency": currency,
        "airplane": first_segment.get("airplane", ""),
        "carbon_emissions_grams": raw.get("carbon_emissions", {}).get("this_flight", 0),
        "booking_token": raw.get("booking_token", ""),
    }


async def search_flights(state: dict) -> dict:
    """Tool node entry point for StateGraph."""
    log = get_trip_logger(logger, state.get("trip_id", "-"))

    flights_key = get_api_key("serpapi_flights", settings.serpapi_flights_key)
    if not flights_key:
        return {"flights": [], "flights_note": "SERPAPI_FLIGHTS_KEY not configured."}

    if "flights" not in state.get("search_plan", {}).get("transport_modes", []):
        log.debug("search_flights: skipped — not in transport_modes")
        return {"flights": []}

    if not settings.serpapi_flights_key:
        log.warning("search_flights: SERPAPI_FLIGHTS_KEY not configured")
        return {"flights": [], "flights_note": "SERPAPI_FLIGHTS_KEY not configured."}

    # Automatically stripped & resolved via _constants.py
    normalized = state.get("normalized_input") or {}
    raw_origin = normalized.get("origin_city") or state.get("origin_city", "")
    raw_dest = normalized.get("destination") or state.get("destination", "")
    origin = resolve_airport(raw_origin)
    destination = resolve_airport(raw_dest)
    start_date = state.get("start_date", "")
    end_date = state.get("end_date", "")
    num_travelers = state.get("num_travelers", 1)
    currency = state.get("currency", "INR")
    if not all([origin, destination, start_date]):
        log.warning("search_flights: missing origin, destination, or start date")
        return {"flights": [], "flights_note": "Missing origin, destination, or start date."}

    # CRITICAL GUARD: Ensure both origin and destination resolved to real 3-letter IATA codes.
    # Prevents SerpApi 400 Bad Request errors on destinations without commercial airports (e.g. Manali, Vapi).
    if not is_valid_iata(origin) or not is_valid_iata(destination):
        missing = []
        if not is_valid_iata(origin):
            missing.append(f"origin '{raw_origin}' (no IATA code)")
        if not is_valid_iata(destination):
            missing.append(f"destination '{raw_dest}' (no IATA code)")
        reason = ", ".join(missing)
        log.info("search_flights: skipped — %s has no commercial airport.", reason)
        return {
            "flights": [],
            "flights_note": f"Flight search skipped: {reason}. Ground transport recommended.",
        }

    try:
        outbound_params = {
            "engine": "google_flights",
            "departure_id": origin,
            "arrival_id": destination,
            "outbound_date": start_date,
            "currency": currency,
            "hl": "en",
            "gl": "in",
            "adults": str(max(num_travelers, 1)),
            "type": "2",
            "api_key": flights_key,
        }

        log.debug("search_flights: outbound %s -> %s on %s", origin, destination, start_date)
        raw_outbound = await _fetch_flights(outbound_params)
        flights = [_normalize_flight(f, "outbound", currency) for f in raw_outbound]

        if end_date and end_date != start_date:
            return_params = {
                **outbound_params,
                "departure_id": destination,
                "arrival_id": origin,
                "outbound_date": end_date,
            }
            log.debug("search_flights: return %s -> %s on %s", destination, origin, end_date)
            raw_return = await _fetch_flights(return_params)
            flights.extend([_normalize_flight(f, "return", currency) for f in raw_return])

        log.info("search_flights: found %d flights total", len(flights))
        return {"flights": flights}

    except Exception as e:
        log.warning("search_flights: search failed — %s", e, exc_info=True)
        return {"flights": [], "flights_note": f"Flight search failed: {e}"}