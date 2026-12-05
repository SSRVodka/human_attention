import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from human_attention import db, feed, models, sources, worker
from human_attention.api import app


@pytest.fixture(autouse=True)
def database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://attention:attention-local@localhost:55432/attention_test")
    monkeypatch.setenv("AI_PROVIDER", "off")
    db.initialize()
    with db.connect() as c:
        c.execute("TRUNCATE sources CASCADE")
        c.execute("TRUNCATE sessions CASCADE")
    db.initialize()


def seed(count=60):
    with db.connect() as c:
        for n in range(count):
            source = ["github", "arxiv", "wallpaper"][n % 3]
            kind = {"github": "repository", "arxiv": "paper", "wallpaper": "image"}[source]
            row = sources.item(source, n, kind, f"Item {n}", f"https://example.org/{n}", stars=n)
            c.execute("INSERT INTO items(id,source,url,data,hash,profile,discovery) VALUES(%s,%s,%s,%s,'h',1,true)", (row["id"], source, row["url"], Jsonb(row)))


def test_stable_pages_concurrent_retry_and_exhaustion():
    seed()
    first = feed.page()
    with ThreadPoolExecutor(2) as executor:
        retries = list(executor.map(feed.page, [first["cursor"], first["cursor"]]))
    assert retries[0] == retries[1]
    third = feed.page(retries[0]["cursor"])
    cards = first["items"] + retries[0]["items"] + third["items"]
    assert len(cards) == len({r["id"] for r in cards}) == 60
    assert sum(r["kind"] == "image" for r in first["items"]) <= 4
    assert feed.page(third["cursor"])["exhausted"]
    assert feed.page(first["cursor"]) == retries[0]


def test_feedback_and_settings_persist():
    seed(9)
    client = TestClient(app)
    first = client.get("/feed").json()
    ids = [r["id"] for r in first["items"]]
    # Delivery alone does not mark a view.
    assert len(client.get("/feed").json()["items"]) == 9
    client.patch("/items/" + ids[0], json={"viewed": True, "saved": True})
    client.patch("/items/" + ids[1], json={"disliked": True})
    second = TestClient(app)
    assert len(second.get("/feed").json()["items"]) == 7
    assert second.get("/saved").json()["items"][0]["id"] == ids[0]
    assert second.put("/sources/github", json={"enabled": False, "topics": "rust", "interval": 600}).status_code == 200
    db.initialize()
    status = second.get("/status").json()
    assert next(s for s in status["sources"] if s["id"] == "github")["config"]["topics"] == "rust"
    assert second.get("/feed?cursor=bad").status_code == 400


def test_source_failure_backoff_and_collection_transaction(monkeypatch):
    with db.connect() as c:
        c.execute("UPDATE jobs SET due=now()+interval '1 hour'")
        c.execute("UPDATE jobs SET due=now() WHERE source='github' AND operation='history'")
    request = httpx.Request("GET", "https://example.org")
    def failed(*args):
        raise httpx.HTTPStatusError("rate limit", request=request, response=httpx.Response(429, headers={"Retry-After": "120"}, request=request))
    monkeypatch.setattr(sources, "fetch", failed)
    assert worker.collect_once(None)
    with db.connect() as c:
        row = c.execute("SELECT * FROM jobs WHERE source='github' AND operation='history'").fetchone()
        assert row["attempts"] == 1 and row["cursor"] is None
    feed.page()  # Refill must preserve a failed job's delay.
    with db.connect() as c:
        assert c.execute("SELECT due FROM jobs WHERE source='github' AND operation='history'").fetchone()["due"] == row["due"]
        c.execute("UPDATE jobs SET due=now()+interval '1 hour'")
        c.execute("UPDATE jobs SET due=now() WHERE source='github' AND operation='history'")
    data = sources.item("github", 1, "repository", "Example", "https://example.org/one")
    monkeypatch.setattr(sources, "fetch", lambda *args: ([data], {"page": 2}, False))
    assert worker.collect_once(None)
    db.initialize()
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM items").fetchone()["n"] == 1
        assert c.execute("SELECT cursor FROM jobs WHERE source='github' AND operation='history'").fetchone()["cursor"] == {"page": 2}


@pytest.mark.parametrize("provider", ["openjev", "general"])
def test_model_contracts_and_errors(monkeypatch, provider):
    monkeypatch.setenv("AI_PROVIDER", provider)
    monkeypatch.setenv("AI_BASE_URL", "https://model.example/v1")
    monkeypatch.setenv("AI_MODEL", "test-model")
    data = {"title": "Relevant paper", "text": "x" * 2000}
    def respond(request):
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        if provider == "openjev":
            assert "relevant" in body["questions"]
            return httpx.Response(200, json={"answers": {"relevant": {"noul": .9}}})
        assert body["messages"][1]["role"] == "user"
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"relevance":0.9,"labels":["AI"]}'}}]})
    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        result = models.evaluate(h, data, "AI")
        assert result["relevance"] == .9 and result["truncated"]
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))) as h:
        with pytest.raises(KeyError):
            models.evaluate(h, data, "AI")
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as h:
        with pytest.raises(httpx.HTTPStatusError):
            models.evaluate(h, data, "AI")
