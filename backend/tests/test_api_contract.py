from datetime import datetime, timezone

from fastapi.testclient import TestClient

from human_attention.api import app
from human_attention.application import feed
from human_attention.persistence import database as db, search
from human_attention.domain.contracts import FeedFilter
from test_pipeline import seed


def test_documented_reads_preserve_payloads_and_do_not_authorize_collection():
    seed(45)
    api = TestClient(app)
    first = api.get("/feed").json()
    cursor = first["cursor"]
    expected = feed.page(cursor)
    actual = api.get("/feed", params={"cursor": cursor}).json()
    assert actual == expected
    assert len(first["items"]) == len(actual["items"]) == 20
    assert not ({r["id"] for r in first["items"]} & {r["id"] for r in actual["items"]})
    assert "text" in actual["items"][0]
    assert api.get("/timeline").json() == feed.timeline()
    assert api.get("/saved").json() == feed.saved()
    since = "2000-01-01T00:00:00Z"
    update = api.get("/updates", params={"since": since}).json()
    assert (
        update["items"]
        == feed.updates(datetime(2000, 1, 1, tzinfo=timezone.utc))["items"]
    )
    assert update["watermark"]
    with db.connect() as c:
        assert (
            c.execute("SELECT count(*) n FROM collection_requests").fetchone()["n"] == 0
        )
        assert c.execute("SELECT count(*) n FROM analysis_jobs").fetchone()["n"] == 0


def test_search_response_preserves_excerpts_and_optional_fields():
    seed(3)
    api = TestClient(app)
    sid = search.session(
        [{"id": "github:0", "excerpt": "a \ue000match\ue001"}],
        FeedFilter(),
        False,
        False,
    )
    expected = search.page(sid + ":0", ([], "(?!)"))
    assert api.post("/search", json={"cursor": sid + ":0"}).json() == expected
    assert "window_count" not in api.post("/search", json={}).json()
    with db.connect() as c:
        c.execute("UPDATE search_sessions SET created=now()-interval '2 hours'")
    assert api.post("/search", json={"cursor": sid + ":0"}).status_code == 410


def test_openapi_contract_and_read_errors():
    api = TestClient(app)
    schema = api.get("/openapi.json").json()
    for path, method, name in [
        ("/feed", "get", "FeedPage"),
        ("/updates", "get", "Updates"),
        ("/timeline", "get", "Timeline"),
        ("/saved", "get", "SavedItems"),
        ("/search", "post", "SearchPage"),
    ]:
        response = schema["paths"][path][method]["responses"]["200"]
        assert response["content"]["application/json"]["schema"]["$ref"].endswith(
            "/" + name
        )
    assert schema["components"]["schemas"]["Card"]["additionalProperties"]
    for path, code in [
        ("/feed?cursor=bad", 400),
        ("/feed?start_day=bad", 400),
        ("/feed?rating=6", 422),
        ("/timeline?sources=unknown", 422),
        ("/updates?since=bad", 422),
    ]:
        result = api.get(path)
        assert result.status_code == code
        assert result.json()["detail"]
        assert result.headers["X-Request-ID"]
    page = api.get("/feed").json()
    with db.connect() as c:
        c.execute("DELETE FROM sessions")
    assert api.get("/feed", params={"cursor": page["cursor"]}).status_code == 410
