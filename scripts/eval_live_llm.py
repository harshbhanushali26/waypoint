"""
scripts/eval_live_llm.py

Live-LLM + Offline-Fixture evaluation harness for Waypoint.
- Uses real Groq API calls (requires GROQ_API_KEY in .env).
- Uses local JSON fixtures from data/ (0 SerpApi / 0 Tavily / 0 Postgres calls).

Run:
    uv run python -m scripts.eval_live_llm
"""

import asyncio
import json
import time
from pathlib import Path
from langchain_core.messages import HumanMessage

from agents.concierge import concierge_node
from agents.planner import planner_node
from agents.budget import budget_node
from agents.itinerary_builder import itinerary_builder_node
from agents.critic import critic_node
from graph.validator import validator_node
from tests.test_evaluation_fixtures import (
    assert_chronology,
    assert_exact_budget_match,
    assert_tool_grounding,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _load(name: str) -> list[dict]:
    p = DATA_DIR / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


TRIP_SCENARIOS = [
    {
        "name": "Goa 3d balanced (2p)",
        "origin_city": "Mumbai",
        "destination": "Goa",
        "start_date": "2026-11-10",
        "end_date": "2026-11-12",
        "num_travelers": 2,
        "budget": 45000.0,
        "interests": ["beaches", "food"],
        "pace": "moderate",
    },
    {
        "name": "Jaipur 2d tight (1p)",
        "origin_city": "Delhi",
        "destination": "Jaipur",
        "start_date": "2026-12-05",
        "end_date": "2026-12-06",
        "num_travelers": 1,
        "budget": 12000.0,
        "interests": ["history", "local culture"],
        "pace": "relaxed",
    },
    {
        "name": "Kochi 4d luxury (2p)",
        "origin_city": "Bengaluru",
        "destination": "Kochi",
        "start_date": "2026-12-15",
        "end_date": "2026-12-18",
        "num_travelers": 2,
        "budget": 120000.0,
        "interests": ["relaxation", "food"],
        "pace": "moderate",
    },
]

CRITIC_CASES = [
    ("Make day 2 lighter with fewer activities", {"itinerary_builder"}, None),
    ("Find a different hotel closer to the beach", {"search_hotels"}, None),
    ("Search for cheaper flights", {"search_flights"}, None),
    ("Increase my budget to 60000", {"planner"}, 60000.0),
    ("We are 4 travelers now", {"planner"}, None),
]


async def eval_trips(flights, hotels, activities, weather) -> tuple[int, int, list[float]]:
    passed = 0
    latencies = []

    for i, sc in enumerate(TRIP_SCENARIOS, start=1):
        t0 = time.monotonic()
        state = {
            "trip_id": f"eval-{i}",
            "currency": "INR",
            "transport_pref": "flights",
            **sc,
        }
        try:
            state.update(concierge_node(state))
            state.update(await planner_node(state))
            state.update({
                "flights": flights,
                "hotels": hotels,
                "activities": activities,
                "weather": weather,
            })
            state.update(await budget_node(state))
            state.update(await itinerary_builder_node(state))
            state.update(validator_node(state))

            it = state["itinerary"]
            assert_tool_grounding(it, {"flights": flights, "hotels": hotels})
            assert_chronology(it)
            assert_exact_budget_match(it, num_travelers=sc["num_travelers"])

            dt = time.monotonic() - t0
            latencies.append(dt)
            passed += 1
            print(f"  [PASS] {sc['name']} ({dt:.2f}s, total=₹{it['total_cost']:.0f})")
        except Exception as e:
            dt = time.monotonic() - t0
            latencies.append(dt)
            print(f"  [FAIL] {sc['name']} ({dt:.2f}s): {e}")

    return passed, len(TRIP_SCENARIOS), latencies


async def eval_critic() -> tuple[int, int]:
    passed = 0
    for msg, expected_targets, expected_budget in CRITIC_CASES:
        state = {
            "trip_id": "eval-critic",
            "normalized_input": {
                "destination": "Goa, India",
                "budget": 30000.0,
                "transport_pref": "flights",
                "num_travelers": 2,
            },
            "messages": [HumanMessage(content=msg)],
        }
        try:
            cmd = await critic_node(state)
            got = set(cmd.goto if isinstance(cmd.goto, list) else [cmd.goto])
            assert got == expected_targets, f"expected {expected_targets}, got {got}"
            if expected_budget is not None:
                assert cmd.update["normalized_input"]["budget"] == expected_budget
            passed += 1
            print(f"  [PASS] {msg!r} -> {sorted(got)}")
        except Exception as e:
            print(f"  [FAIL] {msg!r}: {e}")
    return passed, len(CRITIC_CASES)


async def main():
    flights = _load("flights.json")
    hotels = _load("hotels.json")
    activities = _load("activities.json")
    weather = _load("weather.json")

    print("\n=== Live-LLM Trip Pipeline Evaluation ===")
    t_pass, t_total, latencies = await eval_trips(flights, hotels, activities, weather)

    print("\n=== Live-LLM Critic Routing Evaluation ===")
    c_pass, c_total = await eval_critic()

    avg_lat = sum(latencies) / len(latencies) if latencies else 0.0
    print("\n=== Summary ===")
    print(f"Trips passed (grounding + chronology + math): {t_pass}/{t_total}")
    print(f"Critic routing accuracy: {c_pass}/{c_total}")
    print(f"Average pipeline latency (Groq only): {avg_lat:.2f}s")


if __name__ == "__main__":
    asyncio.run(main())