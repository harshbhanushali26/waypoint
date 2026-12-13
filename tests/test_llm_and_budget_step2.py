"""
tests/test_llm_and_budget_step2.py — Verifies Step 2 (Async budget_node):
1. budget_node skips LLM calls when estimated_total <= budget.
2. invoke_structured retries on transient Groq RateLimitError.
"""

from unittest.mock import MagicMock, patch
import groq
import httpx
import pytest

from agents.budget import budget_node
from core.llm import invoke_structured


@pytest.mark.asyncio
async def test_budget_skips_llm_when_within_budget():
    state = {
        "trip_id": "test-budget-ok",
        "normalized_input": {
            "start_date": "2026-11-10",
            "end_date": "2026-11-12",
            "budget": 50000.0,
            "currency": "INR",
            "num_travelers": 2,
        },
        "flights": [
            {"direction": "outbound", "price": 5000.0},
            {"direction": "return", "price": 5000.0},
        ],
        "hotels": [{"total_price": 8000.0}],
        "activities": [{"est_price_inr": 500.0}],
    }

    with patch("agents.budget.get_structured_llm") as mock_get_llm:
        result = await budget_node(state)

    mock_get_llm.assert_not_called()
    assert result["budget_analysis"]["over_budget"] is False
    assert result["budget_analysis"]["estimated_total"] == 19000.0
    assert result["budget_analysis"]["suggestions"] == []
    assert "_budget_llm_done_at" not in result


def test_invoke_structured_retries_on_rate_limit():
    fake_req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    fake_resp = httpx.Response(429, request=fake_req)
    rate_limit_err = groq.RateLimitError("rate limited", response=fake_resp, body=None)

    ok_response = {
        "parsed": MagicMock(),
        "raw": MagicMock(usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}),
    }

    runnable = MagicMock()
    runnable.invoke.side_effect = [rate_limit_err, ok_response]

    with patch("time.sleep", return_value=None):
        out = invoke_structured(runnable, [{"role": "user", "content": "hi"}], agent_name="test")

    assert out is ok_response
    assert runnable.invoke.call_count == 2