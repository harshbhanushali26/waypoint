import os

os.environ.setdefault("POSTGRES_DB", "test_db")
os.environ.setdefault("POSTGRES_USER", "test_user")
os.environ.setdefault("POSTGRES_PASSWORD", "test_pass")
os.environ.setdefault("GROQ_API_KEY", "gsk_dummy_test_key")
os.environ.setdefault("TAVILY_API_KEY", "tvly_dummy_test_key")
os.environ.setdefault("SERPAPI_FLIGHTS_KEY", "serp_dummy_flights_key")
os.environ.setdefault("SERPAPI_HOTELS_KEY", "serp_dummy_hotels_key")