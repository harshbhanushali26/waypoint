# Waypoint

[![CI](https://github.com/harshbhanushali26/waypoint/actions/workflows/ci.yml/badge.svg)](https://github.com/harshbhanushali26/waypoint/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white)

Stateful multi-agent trip planner for domestic air travel in India—built with LangGraph parallel tool execution, deterministic cost validation, and PostgreSQL human-in-the-loop checkpointing.

You describe a trip (destination, dates, party size, budget, interests, pace) and the pipeline searches live flights, hotels, activities, and weather, checks the plan against your budget, and builds a day-by-day itinerary. You then refine it through a chat-based review loop before approving it.

Built with LangGraph, FastAPI, PostgreSQL, Docker, and Groq-hosted open-weight models (`gpt-oss-20b`, `gpt-oss-120b`).

<!-- Replace with a 15–30s demo GIF or 2 screenshots (review chat + itinerary/Leaflet map)
![Waypoint Demo](docs/demo.gif)
-->

---

## Features

- **Real data, not guesses.** Live flights, hotels, activities, and a 16-day weather forecast feed the itinerary. The builder only schedules options returned by the tools.
- **Group-aware budgeting.** Flight, hotel, and activity costs scale by party size, and a deterministic Python validator recomputes all totals.
- **Targeted review loop.** Ask for changes in plain language ("make it cheaper", "switch to a different hotel", "less walking on day 2"). The Critic routes to only the node(s) that need to re-run.
- **Crash recovery & durable history.** State is checkpointed in PostgreSQL at every node boundary (`POST /trips/{trip_id}/resume`), and finalized itineraries persist in Postgres (`trips` and `itineraries` tables).
- **Bring Your Own Key (BYOK).** Supports per-session user-supplied API keys via browser `sessionStorage` and request headers (never logged or persisted on the server) when `REQUIRE_BYOK=true`.
- **Calendar & PDF export.** Download finalized itineraries as `.ics` (iCalendar) or `.txt`, print/save as PDF, or view hotel locations on a Leaflet map.

---

## Architecture

```mermaid
flowchart TD
    U([Trip form]) --> C[Concierge<br/>deterministic]
    C --> P[Planner<br/>gpt-oss-20b]

    P --> F[search_flights]
    P --> H[search_hotels]
    P --> A[search_activities]
    P --> W[get_weather]

    F & H & A & W --> B[Budget<br/>Python + gpt-oss-20b]
    B --> I[Itinerary Builder<br/>gpt-oss-120b]
    I --> V[Validator<br/>deterministic]
    V --> R{human_review<br/>interrupt}

    R -- approved --> Z[Finalize]
    R -- edit requested --> K[Critic<br/>gpt-oss-120b]
    K -. "re-plan" .-> P
    K -. "revise schedule" .-> I
    K -. "re-fetch" .-> F & H & A & W
```

### Pipeline Stages

| Stage | Type | What it does |
|---|---|---|
| **Concierge** | Python (0 tokens) | Canonicalizes Indian city names and enforces a 7-day maximum trip length. |
| **Planner** | LLM (20B) | Selects budget tier (`tight`, `balanced`, `luxury`) and search strategy. |
| **Tool nodes** | Async Python (`httpx`) | Fetch flights, hotels, activities, and weather in parallel with Tenacity backoff. |
| **Budget** | Python + LLM (20B) | Computes the deterministic cost floor; skips the LLM call when within budget, or generates category-level suggestions when over budget. |
| **Itinerary Builder** | LLM (120B) | Builds a day-by-day schedule (BUILD mode) or applies targeted edits (REVISE mode). |
| **Validator** | Python (0 tokens) | Resolves flight/hotel/activity IDs against tool results, drops impossible events, sorts chronologically, and recomputes all costs. |
| **human_review** | LangGraph `interrupt()` | Pauses the graph in Postgres for approval or chat-based edit feedback. |
| **Critic** | LLM (120B) | Interprets edit feedback and routes via `Command(goto=...)` to `itinerary_builder`, a tool node, or `planner`. |

---

## Tech Stack

| Layer | Choice |
|---|---|
| Language | Python 3.12, managed with `uv` |
| API | FastAPI (async), static frontend mounted at `/` |
| Orchestration | LangGraph + LangChain |
| Validation | Pydantic v2 |
| LLMs | Groq: `openai/gpt-oss-20b`, `openai/gpt-oss-120b` |
| Database | PostgreSQL 16, SQLAlchemy 2.0 (async), Alembic |
| Checkpointing | `langgraph-checkpoint-postgres` (`AsyncPostgresSaver`) |
| Retries | Tenacity exponential backoff on external HTTP and Groq LLM calls |
| Frontend | Vanilla HTML/CSS/JS, Leaflet |
| CI & Containers | GitHub Actions, Docker + Docker Compose |

### Data Sources

| Data | Provider | Notes |
|---|---|---|
| Flights | SerpApi (Google Flights) | IATA validation before each request to prevent 400 errors; aggregate group pricing. |
| Hotels | SerpApi (Google Hotels) | Location and price-sorted candidate filtering. |
| Activities | Tavily + LLM (20B) | Merged search snippets extracted into discrete activities with deterministic `activity_id`s. |
| Weather | Open-Meteo | 16-day live forecast with two-tier Indian geocoding; seasonal estimate beyond 16 days. |

---

## Getting Started

### Option A: Docker Compose (Recommended)

1. Clone the repo and create `.env` from `.env.example`:
   ```bash
   git clone https://github.com/harshbhanushali26/waypoint.git
   cd waypoint
   cp .env.example .env
   ```
2. Fill in `.env`:
   ```env
   POSTGRES_DB=waypoint
   POSTGRES_USER=postgres
   POSTGRES_PASSWORD=postgres

   GROQ_API_KEY=
   TAVILY_API_KEY=
   SERPAPI_FLIGHTS_KEY=
   SERPAPI_HOTELS_KEY=

   # Set to true for public hosting so visitors supply their own keys in-browser
   REQUIRE_BYOK=false
   ```
3. Start Postgres, run migrations, and launch the app + frontend:
   ```bash
   docker compose up --build
   ```
4. Open `http://localhost:8000/` (API docs at `http://localhost:8000/docs`, health check at `http://localhost:8000/health`).

### Option B: Local Development with `uv`

```bash
uv sync
docker compose up -d postgres
uv run alembic upgrade head
uv run uvicorn api.main:app --reload --port 8000
```

Open `http://localhost:8000/`.

---

## API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Check API and PostgreSQL readiness |
| `POST` | `/trips` | Start a trip from the form payload (IP rate-limited) |
| `GET` | `/trips/{trip_id}/status` | Poll lifecycle status (`planning`, `awaiting_review`, `revising`, `finalized`, `failed`) |
| `GET` | `/trips/{trip_id}/itinerary` | Fetch itinerary (checkpoint or finalized Postgres fallback) |
| `POST` | `/trips/{trip_id}/review` | Submit approval or edit feedback |
| `POST` | `/trips/{trip_id}/resume` | Resume a failed run from its last checkpoint |

---

## Testing & Evaluation

The unit and chaos suites run **100% offline** with no `.env` or API keys required (automated in GitHub Actions):

```bash
# Full offline test suite (45 tests)
uv run pytest -v

# Fixture evaluation suite (TC-01 to TC-06)
uv run python -m tests.test_evaluation_fixtures

# Live-LLM + offline-fixture evaluation (requires GROQ_API_KEY)
uv run python -m scripts.eval_live_llm
```

### Live-LLM Evaluation (`scripts/eval_live_llm.py`)

Evaluated against Groq (`openai/gpt-oss-20b` + `openai/gpt-oss-120b`) using local fixture tool outputs:

| Metric | Result |
|---|---|
| Trip pipeline (grounding + chronology + exact budget math) | **3 / 3 passed** |
| Critic edit-routing accuracy | **5 / 5 passed** |
| Average Groq pipeline latency | **14.71s** |

---

## License

MIT