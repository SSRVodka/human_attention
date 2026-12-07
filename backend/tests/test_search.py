import json
import logging
import os

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from human_attention.api import app
from human_attention.adapters import search as engine
from human_attention.application import search
from human_attention.domain.contracts import FeedFilter, SearchRequest
from human_attention.persistence import database as db, search as store
from human_attention import observability as logs
from test_pipeline import seed


@pytest.fixture
def indexed(monkeypatch):
    url = os.getenv("TEST_MEILISEARCH_URL")
    if not url:
        pytest.skip(
            "Set TEST_MEILISEARCH_URL for disposable Meilisearch integration tests"
        )
    monkeypatch.setenv("MEILISEARCH_URL", url)
    monkeypatch.setenv("MEILISEARCH_KEY", "attention-search-test-key")
    with engine.client() as h:
        search.sync_once(h, rebuild=True)
        yield h


def drain(h):
    while search.sync_once(h):
        pass


def test_combined_filters_across_feed_timeline_saved():
    seed(9)
    with db.connect() as c:
        c.execute("UPDATE items SET collection_day='2026-12-07',saved=true")
        c.execute("INSERT INTO ratings(item,score) VALUES('github:0',2),('github:3',5)")
        c.execute(
            "INSERT INTO analysis_jobs(item,context,input,result,deadline) VALUES('github:3','{}','{}','{\"quality\":80}',now())"
        )
    api = TestClient(app)
    params = {"sources": ["github"], "rating": 4}
    assert {r["id"] for r in api.get("/feed", params=params).json()["items"]} == {
        "github:3",
        "github:6",
    }
    assert len(api.get("/saved", params=params).json()["items"]) == 2
    params.update(minimum=70, unscored=False)
    assert [r["id"] for r in api.get("/feed", params=params).json()["items"]] == [
        "github:3"
    ]
    assert api.get("/timeline", params=params).json()["days"] == ["2026-12-07"]
    params["minimum"] = 90
    assert api.get("/timeline", params=params).json()["days"] == []
    assert api.get("/feed?sources=invalid").status_code == 422


def test_coalescing_notifications_and_revision_ack():
    seed(3)
    jobs, _ = store.batch()
    with db.connect() as c:
        c.execute("UPDATE items SET saved=true WHERE id='github:0'")
        c.execute("INSERT INTO ratings(item,score) VALUES('github:0',4)")
        c.execute(
            "UPDATE items SET data=data || '{\"text\":\"updated\"}'::jsonb WHERE id='github:0'"
        )
    store.acknowledge(jobs)
    assert [j["item"] for j in store.batch()[0]] == ["github:0"]
    jobs, _ = store.batch()
    store.acknowledge(jobs)
    with db.connect() as c:
        c.execute("UPDATE items SET seen=now()")
    assert store.pending() == 0
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id='arxiv'"
        )
        c.execute("UPDATE items SET source='github' WHERE id='wallpaper:2'")
        c.execute("DELETE FROM items WHERE id='github:0'")
    assert {j["item"] for j in store.batch()[0]} == {
        "arxiv:1",
        "wallpaper:2",
        "github:0",
    }


def test_engine_tokens_long_tail_sort_and_current_eligibility(indexed):
    seed(66)
    with db.connect() as c:
        c.execute(
            "UPDATE items SET data=data || %s, published=now()",
            (
                Jsonb(
                    {
                        "text": "neuroscience 人工智能 "
                        + "article " * 70000
                        + " rareendingtoken"
                    }
                ),
            ),
        )
        c.execute("UPDATE items SET published=NULL WHERE id='github:0'")
    drain(indexed)
    for query in ("人工智能", "neuroscien", "neuroscince", "rareendingtoken"):
        page = search.query(SearchRequest(query=query))
        assert len(page["items"]) == 20 and page["cursor"]
    assert (
        search.query(SearchRequest(query="neuroscience impossibleterm"))["items"] == []
    )
    page = search.query(
        SearchRequest(query="rareendingtoken", filters=FeedFilter(sources=["github"]))
    )
    assert all(r["source_kind"] == "github" for r in page["items"])
    final = search.query(SearchRequest(cursor=page["cursor"]))
    assert final["items"][-1]["id"] == "github:0"
    assert final == search.query(SearchRequest(cursor=page["cursor"]))
    with db.connect() as c:
        c.execute("UPDATE items SET disliked=true WHERE id='github:0'")
    assert "github:0" not in {
        r["id"] for r in search.query(SearchRequest(cursor=page["cursor"]))["items"]
    }
    assert store.pending() == 1
    drain(indexed)
    with db.connect() as c:
        c.execute("UPDATE items SET saved=true WHERE id='github:0'")
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id='github'"
        )
    drain(indexed)
    assert (
        len(search.query(SearchRequest(query="rareendingtoken", saved=True))["items"])
        == 1
    )
    assert (
        search.query(
            SearchRequest(
                query="rareendingtoken", filters=FeedFilter(sources=["github"])
            )
        )["items"]
        == []
    )


def test_failed_tasks_retain_work_and_rebuild_recovers(indexed, monkeypatch):
    seed(3)
    with monkeypatch.context() as patch:
        patch.setattr(
            engine, "write", lambda *args: (_ for _ in ()).throw(TimeoutError())
        )
        with pytest.raises(TimeoutError):
            search.sync_once(indexed)
    assert store.pending() == 3
    drain(indexed)
    assert store.pending() == 0
    search.sync_once(indexed, rebuild=True)
    assert len(search.query(SearchRequest(query="Item"))["items"]) == 3
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE id='github:0'")
    drain(indexed)
    assert len(search.query(SearchRequest(query="Item"))["items"]) == 2


def test_bounded_snapshot_and_validation(indexed):
    seed(1020)
    drain(indexed)
    first = search.query(SearchRequest(query="Item"))
    assert first["capped"] and first["window_count"] == 1000
    assert len(first["items"]) == 20
    api = TestClient(app)
    assert api.post("/search", json={"query": "x" * 201}).status_code == 422
    assert (
        api.post("/search", json={"query": " ".join(["word"] * 11)}).status_code == 400
    )
    assert api.post("/search", json={"cursor": "bad"}).status_code == 400
    sid = first["cursor"].split(":")[0]
    with db.connect() as c:
        c.execute(
            "UPDATE search_sessions SET created=now()-interval '2 hours' WHERE id=%s",
            (sid,),
        )
    assert api.post("/search", json={"cursor": first["cursor"]}).status_code == 410


def test_safe_bounded_logging_and_recovery(caplog):
    log = logging.getLogger("human_attention.tests")
    logs._repeated.clear()
    with caplog.at_level(logging.DEBUG):
        for _ in range(10):
            logs.failure(
                log,
                "fetch_failed",
                httpx.ConnectError("Bearer secret http://user:pass@host?query=private"),
                source="rss",
            )
        logs.recovered(log, "fetch_failed", source="other")
        logs.recovered(log, "fetch_failed", source="rss")
        try:
            raise ValueError("password secret raw article")
        except ValueError as exc:
            logs.failure(
                log,
                "unexpected",
                exc,
                query="private",
                url="http://secret",
                request_id="r1",
            )
    output = [json.loads(logs.Formatter().format(r)) for r in caplog.records]
    assert [r["event"] for r in output] == [
        "fetch_failed",
        "fetch_failed_recovered",
        "unexpected",
    ]
    assert output[-1]["trace"] and output[-1]["request_id"] == "r1"
    assert "secret" not in json.dumps(output) and "private" not in json.dumps(output)
    assert all(r["time"].endswith("+00:00") for r in output)


def test_engine_task_acceptance_is_not_completion(monkeypatch):
    statuses = iter(["processing", "failed"])

    def respond(request):
        return httpx.Response(
            200,
            json={
                "status": next(statuses),
                "error": {"code": "invalid_document_id", "message": "secret body"},
            },
        )

    monkeypatch.setattr(engine.time, "sleep", lambda _: None)
    with httpx.Client(
        base_url="http://search", transport=httpx.MockTransport(respond)
    ) as h:
        with pytest.raises(RuntimeError):
            engine.wait(h, {"taskUid": 1})


def test_search_outage_keeps_reading_and_updates_available(monkeypatch, caplog):
    seed(3)

    def unavailable(*args):
        raise httpx.ConnectError("secret http://user:password@host")

    monkeypatch.setattr(engine, "search", unavailable)
    api = TestClient(app)
    with caplog.at_level(logging.DEBUG):
        for _ in range(3):
            assert (
                api.post("/search", json={"query": "private phrase"}).status_code == 503
            )
    assert api.get("/feed").status_code == 200
    assert api.patch("/items/github:0", json={"saved": True}).status_code == 200
    text = "\n".join(logs.Formatter().format(r) for r in caplog.records)
    assert "private phrase" not in text and "password" not in text
    assert any(
        getattr(r, "fields", {}).get("route") == "/search" for r in caplog.records
    )


def test_analysis_publication_and_source_removal_notifications(indexed):
    seed(3)
    drain(indexed)
    with db.connect() as c:
        c.execute("INSERT INTO publications(item,ready) VALUES('github:0',false)")
        c.execute(
            "INSERT INTO analysis_jobs(item,context,input,result,deadline) VALUES('github:0','{}','{}','{\"quality\":80}',now())"
        )
    assert store.pending() == 1
    drain(indexed)
    assert (
        search.query(
            SearchRequest(query="Item", filters=FeedFilter(sources=["github"]))
        )["items"]
        == []
    )
    with db.connect() as c:
        c.execute("UPDATE publications SET ready=true WHERE item='github:0'")
    drain(indexed)
    assert (
        len(
            search.query(
                SearchRequest(
                    query="Item",
                    filters=FeedFilter(sources=["github"], minimum=70, unscored=False),
                )
            )["items"]
        )
        == 1
    )
    with db.connect() as c:
        c.execute("UPDATE analysis_jobs SET attempts=attempts+1")
    assert store.pending() == 0
    with db.connect() as c:
        c.execute("UPDATE analysis_jobs SET result='{\"quality\":20}'")
    drain(indexed)
    assert (
        search.query(
            SearchRequest(query="Item", filters=FeedFilter(minimum=70, unscored=False))
        )["items"]
        == []
    )


@pytest.mark.parametrize(
    "configured,expected", [("600", 600), ("0", 0), ("3000", 2000)]
)
def test_server_search_debounce(monkeypatch, configured, expected):
    monkeypatch.setenv("SEARCH_DEBOUNCE_MS", configured)
    assert TestClient(app).get("/status").json()["search"]["debounce_ms"] == expected
