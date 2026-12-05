import pytest
from human_attention.persistence import database as db


@pytest.fixture(autouse=True)
def database(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://attention:attention-local@localhost:55432/attention_test",
    )
    monkeypatch.setenv("AI_PROVIDER", "off")
    db.initialize()
    with db.connect() as c:
        c.execute("TRUNCATE sources CASCADE")
        c.execute("TRUNCATE providers")
        c.execute("TRUNCATE sessions CASCADE")
        c.execute("TRUNCATE collection_requests CASCADE")
        c.execute("TRUNCATE thumbnail_cache")
    db.initialize()
