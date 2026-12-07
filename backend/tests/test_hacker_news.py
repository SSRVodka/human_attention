from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from human_attention.api import app
from human_attention.adapters import sources
from human_attention.domain.contracts import Source
from human_attention.application import collection, feed
from human_attention.persistence import database as db


def story(key):
    return {
        "id": key,
        "type": "story",
        "title": "A &amp; B",
        "by": "author",
        "text": "<p>Full <b>story</b></p>",
        "time": int(datetime.now(timezone.utc).timestamp()),
    }


def test_hacker_news_snapshot_filtering_and_retry():
    requests = []
    failing = True

    def respond(request):
        path = request.url.path
        requests.append(path)
        if path.endswith("stories.json"):
            return httpx.Response(200, json=list(range(25)))
        key = int(path.split("/")[-1].split(".")[0])
        if failing and key == 4:
            return httpx.Response(503)
        post = story(key)
        if key == 0:
            post["deleted"] = True
        if key == 1:
            post["dead"] = True
        if key == 2:
            post["type"] = "comment"
        if key == 3:
            return httpx.Response(200, text="null")
        if key == 5:
            post["url"] = "https://example.org/story"
        return httpx.Response(200, json=post)

    source = Source(
        id="hn", kind="hacker_news", config={"target": "top", "name": "Top"}
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        with pytest.raises(httpx.HTTPStatusError):
            sources.fetch(source, None, h)
        failing = False
        first = sources.fetch(source, None, h)
        assert len(first.items) == 16 and not first.exhausted
        assert first.items[0].id == "hacker_news:4"
        assert first.items[0].url == "https://news.ycombinator.com/item?id=4"
        assert first.items[1].url == "https://example.org/story"
        assert first.items[0].text == "Full story" and first.items[0].title == "A & B"
        assert first.items[0].author == "author" and first.items[0].published
        requests.clear()
        last = sources.fetch(source, first.cursor, h)
        assert len(last.items) == 5 and last.exhausted
        assert not any(p.endswith("stories.json") for p in requests)


def test_hacker_news_opt_in_weights_deduplication_and_manual_quota():
    client = TestClient(app)
    status = client.get("/status").json()
    provider = next(p for p in status["providers"] if p["kind"] == "hacker_news")
    assert not provider["enabled"] and provider["ready"]
    assert set(status["subscription_options"]["hacker_news_feeds"]) == {
        "top",
        "new",
        "best",
        "ask",
        "show",
    }
    assert (
        client.post(
            "/subscriptions",
            json={"kind": "hacker_news", "name": "Bad", "target": "invalid"},
        ).status_code
        == 400
    )
    ids = [
        client.post(
            "/subscriptions",
            json={"kind": "hacker_news", "name": name, "target": target},
        ).json()["id"]
        for name, target in [("Top", ""), ("Best", "best")]
    ]
    with db.connect() as c:
        assert (
            c.execute("SELECT config FROM sources WHERE id=%s", (ids[0],)).fetchone()[
                "config"
            ]["target"]
            == "top"
        )
        c.execute("UPDATE sources SET config=jsonb_set(config,'{enabled}','false')")
    assert (
        client.put("/providers/hacker_news", json={"enabled": True}).status_code == 200
    )
    assert (
        client.put(
            "/collection-settings/hacker_news",
            json={
                "revision": 1,
                "daily_limit": 4,
                "manual_batch": 2,
                "weights": dict(zip(ids, [3, 1])),
            },
        ).status_code
        == 200
    )

    def respond(request):
        if request.url.path.endswith("stories.json"):
            return httpx.Response(200, json=list(range(10)))
        key = int(request.url.path.split("/")[-1].split(".")[0])
        return httpx.Response(200, json=story(key))

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        for request, trigger in [
            ("daily", "scheduled"),
            ("manual", "manual"),
            ("daily-again", "scheduled"),
        ]:
            collection.authorize(request, trigger, collection.today())
            for _ in range(20):
                if not collection.collect_once(h):
                    break
            else:
                pytest.fail("Collection did not finish")
    daily = collection.results("daily")["sources"]
    assert {r["source"]: r["collected"] for r in daily} == dict(zip(ids, [3, 1]))
    assert sum(r["collected"] for r in collection.results("manual")["sources"]) == 2
    assert (
        sum(r["collected"] for r in collection.results("daily-again")["sources"]) == 0
    )
    cards = feed.page()["items"]
    assert len(cards) == len({r["id"] for r in cards}) == 6
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM item_origins").fetchone()["n"] > 6
