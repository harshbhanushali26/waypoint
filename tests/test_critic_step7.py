"""
test_critic_step7.py — Standalone verification for Step 7 (Flights-Only V1, Async)
"""

import os
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from langchain_core.messages import HumanMessage
from langgraph.types import Command

os.environ.setdefault("POSTGRES_DB", "test_db")
os.environ.setdefault("POSTGRES_USER", "test_user")
os.environ.setdefault("POSTGRES_PASSWORD", "test_pass")
os.environ.setdefault("GROQ_API_KEY", "gsk_dummy_test_key_for_offline_evaluation")
os.environ.setdefault("TAVILY_API_KEY", "tvly_dummy_test_key_for_offline_evaluation")
os.environ.setdefault("SERPAPI_FLIGHTS_KEY", "serp_dummy_flights_key")
os.environ.setdefault("SERPAPI_HOTELS_KEY", "serp_dummy_hotels_key")

from models.schemas import CriticAnalysis
from agents.critic import critic_node, _extract_budget, _extract_transport_pref, _extract_num_travelers


def test_regex_parameter_extraction():
    assert _extract_budget("Can you change budget to 50000?") == 50000.0
    assert _extract_budget("Increase budget to 60k") == 60000.0
    assert _extract_transport_pref("Only flights please") == "flights"
    assert _extract_num_travelers("We are 3 travelers now") == 3


@pytest.mark.asyncio
async def test_budget_revision_state_update():
    state = {
        "trip_id": "test-critic-1",
        "normalized_input": {
            "destination": "Goa, India",
            "budget": 25000.0,
            "transport_pref": "flights",
            "num_travelers": 2,
        },
        "messages": [HumanMessage(content="Can you increase budget to 50000?")],
    }

    mock_llm_response = {
        "parsed": CriticAnalysis(
            user_request="Can you increase budget to 50000?",
            interpretation="User wants to increase budget to 50000 INR",
            target=["planner"],
            updated_budget=50000.0,
            reasoning="Budget changed significantly, requires replan.",
        ),
        "raw": MagicMock(usage_metadata={}),
    }

    with patch("agents.critic.get_structured_llm") as mock_get_llm:
        mock_instance = MagicMock()
        mock_instance.ainvoke = AsyncMock(return_value=mock_llm_response)
        mock_get_llm.return_value = mock_instance

        cmd: Command = await critic_node(state)

        assert "planner" in cmd.goto
        updated_input = cmd.update["normalized_input"]
        assert updated_input["budget"] == 50000.0


@pytest.mark.asyncio
async def test_transport_mode_revision_state_update():
    state = {
        "trip_id": "test-critic-2",
        "normalized_input": {
            "destination": "Jaipur, India",
            "budget": 20000.0,
            "transport_pref": "any",
            "num_travelers": 1,
        },
        "messages": [HumanMessage(content="Switch to flights only")],
    }

    mock_llm_response = {
        "parsed": CriticAnalysis(
            user_request="Switch to flights only",
            interpretation="User wants flights only",
            target=["planner"],
            updated_transport_pref="flights",
            reasoning="Core transport preference changed.",
        ),
        "raw": MagicMock(usage_metadata={}),
    }

    with patch("agents.critic.get_structured_llm") as mock_get_llm:
        mock_instance = MagicMock()
        mock_instance.ainvoke = AsyncMock(return_value=mock_llm_response)
        mock_get_llm.return_value = mock_instance

        cmd: Command = await critic_node(state)

        assert "planner" in cmd.goto
        updated_input = cmd.update["normalized_input"]
        assert updated_input["transport_pref"] == "flights"


@pytest.mark.asyncio
async def test_pure_itinerary_edit_no_param_mutation():
    state = {
        "trip_id": "test-critic-3",
        "normalized_input": {
            "destination": "Goa, India",
            "budget": 25000.0,
            "transport_pref": "flights",
            "num_travelers": 2,
        },
        "messages": [HumanMessage(content="Swap day 1 and day 2 activities")],
    }

    mock_llm_response = {
        "parsed": CriticAnalysis(
            user_request="Swap day 1 and day 2 activities",
            interpretation="User wants to swap the activities between day 1 and day 2",
            target=["itinerary_builder"],
            reasoning="Pure scheduling rearrangement, no new data or parameter change.",
        ),
        "raw": MagicMock(usage_metadata={}),
    }

    with patch("agents.critic.get_structured_llm") as mock_get_llm:
        mock_instance = MagicMock()
        mock_instance.ainvoke = AsyncMock(return_value=mock_llm_response)
        mock_get_llm.return_value = mock_instance

        cmd: Command = await critic_node(state)

        assert cmd.goto == ["itinerary_builder"]
        assert cmd.update["critic_analysis"] is not None
        assert cmd.update["normalized_input"]["budget"] == 25000.0