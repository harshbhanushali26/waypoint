"""
tests/test_db_persistence_step3.py — Verifies Step 3:
1. finalize_node uses session.merge (idempotent on retry).
2. GET /trips/{trip_id}/itinerary falls back to Postgres Itinerary table.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers.trips import router
from graph.finalize import finalize_node


@pytest.mark.asyncio
async def test_finalize_node_uses_merge():
    mock_session = MagicMock()
    mock_session.merge = AsyncMock()
    mock_session.execute = AsyncMock()
    mock_session.commit = AsyncMock()

    mock_ctx = MagicMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=mock_session)
    mock_ctx.__aexit__ = AsyncMock(return_value=False)

    with patch("graph.finalize.async_session_factory", return_value=mock_ctx):
        res = await finalize_node({"trip_id": "t-1", "itinerary": {"days": []}})

    mock_session.merge.assert_awaited_once()
    mock_session.commit.assert_awaited_once()
    assert res == {"status": "finalized"}


def test_get_itinerary_falls_back_to_postgres():
    app = FastAPI()
    app.include_router(router, prefix="/trips")

    mock_graph = MagicMock()
    mock_snapshot = MagicMock()
    mock_snapshot.values = {}
    mock_graph.aget_state = AsyncMock(return_value=mock_snapshot)
    app.state.graph = mock_graph

    itinerary_row = SimpleNamespace(itinerary={"days": [{"date": "2026-12-10", "events": []}]})
    trip_row = SimpleNamespace(status="finalized")

    r1 = MagicMock()
    r1.scalar_one_or_none.return_value = itinerary_row
    r2 = MagicMock()
    r2.scalar_one_or_none.return_value = trip_row

    mock_session = MagicMock()
    mock_session.execute = AsyncMock(side_effect=[r1, r2])

    mock_ctx = MagicMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=mock_session)
    mock_ctx.__aexit__ = AsyncMock(return_value=False)

    client = TestClient(app)
    with patch("api.routers.trips.async_session_factory", return_value=mock_ctx):
        resp = client.get("/trips/t-1/itinerary")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "finalized"
    assert body["itinerary"] == {"days": [{"date": "2026-12-10", "events": []}]}