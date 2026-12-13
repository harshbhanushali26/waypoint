"""
tests/test_grounding_and_reviser_step4.py — Verifies Step 4:
1. validator_node prices activities by activity_id even if the title is rephrased.
2. itinerary_builder_node clears critic_analysis after REVISE mode.
"""

from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from agents.itinerary_builder import itinerary_builder_node
from graph.validator import validator_node
from models.schemas import Itinerary


def test_validator_prices_by_activity_id_when_title_differs():
    state = {
        "trip_id": "test-aid-1",
        "normalized_input": {
            "num_travelers": 2,
            "start_date": "2026-11-10",
            "end_date": "2026-11-10",
        },
        "activities": [
            {"activity_id": "ACT-01", "name": "Fort Aguada", "est_price_inr": 300.0},
        ],
        "itinerary": {
            "chosen_transport": [],
            "chosen_hotel": {},
            "days": [
                {
                    "date": "2026-11-10",
                    "events": [
                        {
                            "time": "10:00",
                            "type": "activity",
                            "activity_id": "ACT-01",
                            "title": "Morning Walk by the Old Portuguese Citadel",  # rephrased
                        }
                    ],
                }
            ],
        },
    }

    out = validator_node(state)
    assert out["itinerary"]["cost_breakdown"]["activities"] == 600.0
    assert out["itinerary"]["total_cost"] == 600.0


@pytest.mark.asyncio
async def test_itinerary_builder_revise_clears_critic_analysis():
    fake_itinerary = Itinerary(
        trip_summary={"destination": "Goa, India", "start_date": "2026-11-10", "end_date": "2026-11-10", "num_travelers": 1},
        chosen_transport=[],
        chosen_hotel={},
        days=[{"date": "2026-11-10", "events": []}],
        total_cost=0.0,
    )
    mock_runnable = MagicMock()
    mock_runnable.ainvoke = AsyncMock(
        return_value={"parsed": fake_itinerary, "raw": MagicMock(usage_metadata={})}
    )

    state = {
        "trip_id": "test-rev-1",
        "normalized_input": {"start_date": "2026-11-10", "end_date": "2026-11-10", "num_travelers": 1},
        "critic_analysis": {"interpretation": "lighter day 1", "target": ["itinerary_builder"]},
        "itinerary": {"days": [{"date": "2026-11-10", "events": []}]},
        "hotels": [],
        "flights": [],
        "trains": [],
        "activities": [],
        "weather": [],
    }

    with patch("agents.itinerary_builder.get_structured_llm", return_value=mock_runnable):
        res = await itinerary_builder_node(state)

    assert res["critic_analysis"] is None
    assert res["status"] == "building_itinerary"