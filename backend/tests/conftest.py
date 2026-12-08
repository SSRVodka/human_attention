import pytest
from human_attention.persistence import database as db


@pytest.fixture(autouse=True)
def database(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://attention:attention-local@localhost:55432/attention_test",
    )
    monkeypatch.setenv("SYSTEM1_ENABLED", "false")
    monkeypatch.setenv("LLM_ENABLED", "false")
    monkeypatch.setenv("INITIAL_DAILY_PROVIDER_LIMIT", "20")
    monkeypatch.setenv("INITIAL_MANUAL_PROVIDER_BATCH", "10")
    monkeypatch.setenv("COLLECTION_TIMES", "")
    db.initialize()
    with db.connect() as c:
        c.execute("TRUNCATE search_pending,search_sessions")
        c.execute("UPDATE search_state SET initialized=false")
        c.execute("TRUNCATE agent_sessions CASCADE")
        c.execute("TRUNCATE sources CASCADE")
        c.execute("TRUNCATE providers")
        c.execute("TRUNCATE provider_budgets")
        c.execute("TRUNCATE sessions CASCADE")
        c.execute("TRUNCATE collection_requests CASCADE")
        c.execute("TRUNCATE thumbnail_cache")
    db.initialize()
