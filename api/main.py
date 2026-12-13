# api/main.py

from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from core.config import settings
from core.logging import setup_logging
setup_logging()

from db.checkpointer import get_checkpointer
from db.session import async_session_factory
from graph.build_graph import build_graph
from api.routers import trips  


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- startup ---
    # This 'async with' now wraps the ENTIRE app lifetime, not just one
    # function call - so the connection stays open the whole time the
    # server runs, instead of closing the instant it's opened.
    async with get_checkpointer() as checkpointer:
        await checkpointer.setup()
        compiled_graph = build_graph(checkpointer)

        # stash it somewhere every request can reach
        app.state.graph = compiled_graph

        yield  # <-- app runs here, serving requests, for as long as it's up

    # --- shutdown ---
    # execution resumes here only when the server is stopping;
    # the 'async with' block above closes the connection automatically
    # as control leaves it.


app = FastAPI(title="Waypoint API", lifespan=lifespan)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
async def health():
    try:
        async with async_session_factory() as session:
            await session.execute(text("SELECT 1"))
        return {"status": "ok", "db": "ok"}
    except Exception:
        raise HTTPException(status_code=503, detail="Database unavailable")

app.include_router(trips.router, prefix="/trips")

frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
if frontend_dir.is_dir():
    app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")