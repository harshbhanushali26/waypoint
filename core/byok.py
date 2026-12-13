"""
core/byok.py

Request-scoped Bring-Your-Own-Key (BYOK) storage using contextvars.
FastAPI BackgroundTasks and LangGraph async nodes inherit the caller's
context automatically, so user keys never touch Postgres or disk logs.
"""

from contextvars import ContextVar
from core.config import settings

_byok_keys: ContextVar[dict[str, str]] = ContextVar("byok_keys", default={})


def set_byok_keys(keys: dict[str, str]) -> None:
    cleaned = {k: v.strip() for k, v in keys.items() if v and v.strip()}
    _byok_keys.set(cleaned)


def get_api_key(name: str, server_fallback: str = "") -> str:
    user_key = _byok_keys.get().get(name, "")
    if user_key:
        return user_key
    if settings.require_byok:
        return ""
    return server_fallback