"""
core/llm.py — Dual-Model Architecture for Groq
----------------------------------------------
- Fast tier: openai/gpt-oss-20b for Planner, Budget, Activity Extraction
- Reasoning tier: openai/gpt-oss-120b for Itinerary Builder & Critic

max_tokens / reasoning_effort / temperature are set on the ChatGroq object itself.
Binding them and then calling with_structured_output() silently drops them.
"""

import logging
import time
import groq
import httpx
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from langchain_groq import ChatGroq
from core.config import settings
from core.byok import get_api_key

logger = logging.getLogger(__name__)

MODEL_FAST = "openai/gpt-oss-20b"
MODEL_REASONING = "openai/gpt-oss-120b"

# Groq counts max_tokens toward the TPM pre-flight check, so these are a
# budget as well as a ceiling. input + max_tokens must stay under 8,000.
AGENT_MAX_TOKENS: dict = {
    "concierge": 650,
    "planner": 700,
    "budget": 550,
    "itinerary_builder": 2800,
    "critic": 800,
    "activity_extraction": 2500,
}

DEFAULT_TEMPERATURE = {"fast": 0.2, "reasoning": 0.4}

_TRANSIENT_LLM_ERRORS = (
    groq.RateLimitError,
    groq.APIConnectionError,
    groq.InternalServerError,
    httpx.TimeoutException,
    httpx.ConnectError,
)


def _build_llm(tier: str, max_tokens, reasoning_effort, temperature) -> ChatGroq:
    is_reasoning = tier in ("reasoning", "120b")
    return ChatGroq(
        model=MODEL_REASONING if is_reasoning else MODEL_FAST,
        api_key=get_api_key("groq", settings.groq_api_key),
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort or "low",
        temperature=(
            temperature if temperature is not None
            else DEFAULT_TEMPERATURE["reasoning" if is_reasoning else "fast"]
        ),
    )


# Kept for any module that imports them directly.
llm_fast = _build_llm("fast", None, "low", None)
llm_reasoning = _build_llm("reasoning", None, "low", None)


def get_structured_llm(
    schema,
    include_raw=False,
    model_tier="fast",
    model_type=None,
    reasoning_effort=None,
    max_tokens=None,
    temperature=None,
    **kwargs,
):
    """
    Selects the fast (20b) or reasoning (120b) tier and returns a structured-output runnable.
    Accepts both `model_tier` and `model_type` for backward compatibility.
    """
    tier = model_type or model_tier
    llm = _build_llm(tier, max_tokens, reasoning_effort, temperature)
    return llm.with_structured_output(
        schema,
        method="json_schema",
        include_raw=include_raw,
    )


def _log_usage(response, agent_name: str, elapsed_s: float, log) -> None:
    target_log = log or logger
    raw = response.get("raw") if isinstance(response, dict) else None
    usage = getattr(raw, "usage_metadata", None) or {}
    in_tok = usage.get("input_tokens", "?")
    out_tok = usage.get("output_tokens", "?")
    tot_tok = usage.get("total_tokens", "?")
    target_log.info(
        "%s LLM call: %.2fs (tokens in=%s out=%s total=%s)",
        agent_name, elapsed_s, in_tok, out_tok, tot_tok,
    )


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=2, min=2, max=16),
    retry=retry_if_exception_type(_TRANSIENT_LLM_ERRORS),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
def invoke_structured(runnable, messages: list[dict], *, agent_name: str = "llm", log=None):
    """Sync structured LLM invocation with backoff retry and token/latency logging."""
    t0 = time.monotonic()
    response = runnable.invoke(messages)
    _log_usage(response, agent_name, time.monotonic() - t0, log)
    return response


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=2, min=2, max=16),
    retry=retry_if_exception_type(_TRANSIENT_LLM_ERRORS),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
async def ainvoke_structured(runnable, messages: list[dict], *, agent_name: str = "llm", log=None):
    """Async structured LLM invocation with backoff retry and token/latency logging."""
    t0 = time.monotonic()
    response = await runnable.ainvoke(messages)
    _log_usage(response, agent_name, time.monotonic() - t0, log)
    return response