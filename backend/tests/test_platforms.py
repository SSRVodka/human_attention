import json

import httpx
import pytest
from fastapi.testclient import TestClient

from human_attention import config
from human_attention.api import app
from human_attention.adapters import sources
from human_attention.application import collection
from human_attention.domain.contracts import Source
from human_attention.persistence import collection as runs, database as db


def test_local_config_precedence_and_safe_errors(tmp_path, monkeypatch):
    path = tmp_path / "server.toml"
    path.write_text('INITIAL_MANUAL_PROVIDER_BATCH = 7\nAPIFY_TOKEN = "local-secret"\n')
    monkeypatch.setenv("HUMAN_ATTENTION_CONFIG", str(path))
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    assert config.get("APIFY_TOKEN") == "local-secret"
    monkeypatch.delenv("INITIAL_MANUAL_PROVIDER_BATCH")
    assert config.get("INITIAL_MANUAL_PROVIDER_BATCH") == "7"
    monkeypatch.setenv("INITIAL_MANUAL_PROVIDER_BATCH", "3")
    assert config.get("INITIAL_MANUAL_PROVIDER_BATCH") == "3"
    path.write_text('APIFY_TOKEN = "unterminated-secret')
    config._file.cache_clear()
    with pytest.raises(ValueError, match="syntax") as error:
        config.get("APIFY_TOKEN")
    assert "secret" not in str(error.value)
    config._file.cache_clear()


def test_provider_master_switch_preserves_choices_and_blocks_stale_admission(
    monkeypatch,
):
    client = TestClient(app)
    assert all(not p["enabled"] for p in client.get("/status").json()["providers"])
    a = client.post(
        "/subscriptions", json={"name": "A", "url": "https://a.example/rss"}
    ).json()["id"]
    b = client.post(
        "/subscriptions",
        json={"name": "B", "url": "https://b.example/rss", "enabled": False},
    ).json()["id"]
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE kind<>'rss'"
        )
    collection.authorize("off", "manual", collection.today())
    assert collection.results("off")["sources"] == []
    assert client.put("/providers/rss", json={"enabled": True}).status_code == 200
    collection.authorize("on", "manual", collection.today())
    claim = runs.claim(collection.today())
    assert claim.source.id == a
    assert client.put("/providers/rss", json={"enabled": False}).status_code == 200
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                text='<rss version="2.0"><channel><item><guid>1</guid><title>One</title><link>https://example.org/one</link></item></channel></rss>',
            )
        )
    ) as h:
        result = sources.fetch(claim.source, None, h)
    runs.finish(claim, result, None, collection.today())
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM items").fetchone()["n"] == 0
    client.put("/providers/rss", json={"enabled": True})
    rows = {r["id"]: r for r in client.get("/status").json()["sources"]}
    assert rows[a]["config"]["enabled"] and not rows[b]["config"]["enabled"]
    before = {r["id"]: r["version"] for r in _sources()}
    db.initialize()
    assert before == {r["id"]: r["version"] for r in _sources()}


def _sources():
    with db.connect() as c:
        return c.execute("SELECT id,version FROM sources").fetchall()


def test_x_missing_credentials_disables_provider_and_does_not_leak(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "")
    client = TestClient(app)
    assert client.put("/providers/x", json={"enabled": True}).status_code == 400
    response = client.post(
        "/subscriptions", json={"kind": "x", "name": "X account", "target": "example"}
    )
    assert response.status_code == 200
    row = next(r for r in client.get("/status").json()["sources"] if r["kind"] == "x")
    assert not row["config"]["enabled"]
    monkeypatch.setenv("APIFY_TOKEN", "private-token")
    assert client.put("/providers/x", json={"enabled": True}).status_code == 200
    assert "private-token" not in client.get("/status").text
    monkeypatch.setenv("APIFY_TOKEN", "")
    db.initialize()
    row = next(r for r in client.get("/status").json()["sources"] if r["kind"] == "x")
    assert not row["config"]["enabled"] and row["config"]["subscription_enabled"]


@pytest.mark.parametrize(
    "kind,target,mode",
    [
        ("google_news", "AI chips", "search"),
        ("telegram", "https://t.me/example", "account"),
        ("reddit", "https://reddit.com/r/python", "subreddit"),
    ],
)
def test_subscription_validation_and_shared_provider_budgets(kind, target, mode):
    client = TestClient(app)
    client.put(f"/providers/{kind}", json={"enabled": True})
    for name in ("A", "B"):
        result = client.post(
            "/subscriptions",
            json={
                "kind": kind,
                "name": name,
                "target": target + ("2" if name == "B" else ""),
                "mode": mode,
            },
        )
        assert result.status_code == 200, result.text
    collection.authorize("new", "manual", collection.today())
    own = [
        r
        for r in collection.results("new")["sources"]
        if r["source"].startswith(kind + "_")
    ]
    assert len(own) == 2 and all(r["budget"] == 5 for r in own)
    assert (
        client.post(
            "/subscriptions",
            json={"kind": kind, "name": "Bad", "target": "", "mode": mode},
        ).status_code
        == 400
    )


def test_google_news_query_and_publisher_metadata():
    def respond(request):
        assert request.url.params["q"] == "AI chips when:1d"
        assert request.url.params["ceid"] == "US:en"
        return httpx.Response(
            200,
            text='<rss version="2.0"><channel><item><guid>article-id</guid><title>AI chips</title><link>https://news.google.com/rss/articles/123</link><source url="https://publisher.example">Publisher</source><pubDate>Fri, 04 Dec 2026 09:00:00 GMT</pubDate></item></channel></rss>',
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        result = sources.fetch(
            Source(
                id="news",
                kind="google_news",
                config={"name": "News", "target": "AI chips"},
            ),
            None,
            h,
        )
    assert result.items[0].author == "Publisher"
    assert result.items[0].published == "2026-12-04T09:00:00+00:00"


def test_telegram_captions_identity_and_private_preview_failure():
    html = '<div class="tgme_channel_info"></div><div class="tgme_widget_message" data-post="example/1"><div class="tgme_widget_message_text">Caption<br/>More text</div><time datetime="2026-12-04T09:00:00+00:00"></time></div><div class="tgme_widget_message" data-post="example/2"></div>'
    html = html.replace(
        "<time ",
        '<a class="tgme_widget_message_photo_wrap" style="background-image:url(\'https://example.org/photo.jpg\')"></a><time ',
    )
    source = Source(
        id="tg", kind="telegram", config={"target": "example", "name": "Channel"}
    )
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=html))
    ) as h:
        result = sources.fetch(source, None, h)
    assert result.items[0].id == "tg:example/1"
    assert result.items[0].url == "https://t.me/example/1"
    assert result.items[0].image == "https://example.org/photo.jpg"
    assert result.diagnostics == ["Skipped 1 media-only or service messages"]
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text="login"))
    ) as h:
        with pytest.raises(ValueError, match="unavailable"):
            sources.fetch(source, None, h)


@pytest.mark.parametrize("transport", ["html", "json", "rss"])
def test_reddit_native_identity_across_fallbacks(transport):
    def respond(request):
        if request.url.host == "old.reddit.com":
            return (
                httpx.Response(
                    200,
                    text='<div class="thing" data-fullname="t3_abc" data-permalink="/r/python/comments/abc/title/" data-score="12"><a class="title">Title</a><a class="author">author</a><a class="thumbnail"><img src="//example.org/preview.jpg"/></a></div>',
                )
                if transport == "html"
                else httpx.Response(403)
            )
        if request.url.path.endswith(".json"):
            return (
                httpx.Response(
                    200,
                    json={
                        "data": {
                            "children": [
                                {
                                    "kind": "t3",
                                    "data": {
                                        "name": "t3_abc",
                                        "title": "Title",
                                        "permalink": "/r/python/comments/abc/title/",
                                        "created_utc": 1796374800,
                                        "preview": {
                                            "images": [
                                                {
                                                    "resolutions": [
                                                        {
                                                            "width": 640,
                                                            "url": "https://example.org/preview.jpg",
                                                        },
                                                        {
                                                            "width": 1080,
                                                            "url": "https://example.org/large.jpg",
                                                        },
                                                    ]
                                                }
                                            ]
                                        },
                                    },
                                }
                            ]
                        }
                    },
                )
                if transport == "json"
                else httpx.Response(403)
            )
        return httpx.Response(
            200,
            text='<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>t3_abc</id><title>Title</title><link href="https://www.reddit.com/r/python/comments/abc/title/"/><content type="html">&lt;img src="https://example.org/preview.jpg"/&gt;</content></entry></feed>',
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        result = sources.fetch(
            Source(
                id="rd",
                kind="reddit",
                config={"name": "Reddit", "target": "python", "mode": "subreddit"},
            ),
            None,
            h,
        )
    assert result.items[0].id == "rd:t3_abc"
    assert result.items[0].image == "https://example.org/preview.jpg"


def test_apify_one_start_across_pending_claims_and_actor_format(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "secret")
    starts, polls = [], []

    def respond(request):
        assert request.headers["authorization"] == "Bearer secret"
        assert "secret" not in str(request.url)
        if request.method == "POST":
            starts.append(json.loads(request.content))
            return httpx.Response(
                201, json={"data": {"id": "run", "defaultDatasetId": "dataset"}}
            )
        if "actor-runs" in request.url.path:
            polls.append(1)
            return httpx.Response(
                200,
                json={
                    "data": {"status": "RUNNING" if len(polls) == 1 else "SUCCEEDED"}
                },
            )
        return httpx.Response(
            200,
            json=[
                {
                    "id": "tweet-123",
                    "text": "A &amp; B",
                    "created_at": "Fri Dec 04 09:00:00 +0000 2026",
                    "user": {"handle": "example"},
                    "tweet": {
                        "media": {
                            "image_links": ["https://pbs.twimg.com/media/photo.jpg"]
                        }
                    },
                }
            ],
        )

    source = Source(
        id="x_test", kind="x", config={"name": "Example", "target": "example"}
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        first = sources.fetch(source, None, h)
        second = sources.fetch(source, first.cursor, h)
        final = sources.fetch(source, second.cursor, h)
    assert len(starts) == 1 and starts[0]["profile_urls"] == ["https://x.com/example"]
    assert not first.exhausted and not second.exhausted and final.exhausted
    assert final.items[0].id == "x_test:123" and final.items[0].text == "A & B"
    assert final.items[0].image == "https://pbs.twimg.com/media/photo.jpg?name=small"


def test_rss_image_metadata_precedence_and_text_only_entries():
    from human_attention.adapters.sources import rss, x

    entry = {
        "media_thumbnail": [
            {"url": "javascript:bad"},
            {"url": "/thumb.jpg?a=1&amp;b=2"},
        ],
        "enclosures": [{"href": "/photo.jpg", "type": "image/jpeg"}],
        "summary": '<img src="/pixel" width="1"/><img src="/inline.jpg"/>',
    }
    base = "https://example.org/feed"
    assert rss.preview(entry, base) == "https://example.org/thumb.jpg?a=1&b=2"
    del entry["media_thumbnail"]
    assert rss.preview(entry, base) == "https://example.org/photo.jpg"
    del entry["enclosures"]
    assert rss.preview(entry, base) == "https://example.org/inline.jpg"
    assert rss.preview({"summary": "Text only"}, base) is None
    assert (
        x.preview(
            {
                "extended_entities": {
                    "media": [
                        {
                            "type": "photo",
                            "media_url_https": "https://example.org/photo.jpg",
                        }
                    ]
                }
            }
        )
        == "https://example.org/photo.jpg"
    )


def test_github_trending_priority_shared_quota_and_buffer(monkeypatch):
    client = TestClient(app)
    settings = {
        "enabled": True,
        "topics": "rust",
        "interval": 600,
        "trending": True,
        "trending_period": "weekly",
    }
    assert client.put("/sources/github", json=settings).status_code == 200
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id<>'github'"
        )
    with db.connect() as c:
        c.execute("UPDATE provider_budgets SET manual_batch=3 WHERE kind='github'")
    requests = []
    trending_ids = [0, 1]

    def respond(request):
        requests.append(request.url.host)
        if request.url.host == "github.com":
            assert request.url.params["since"] == "weekly"
            return httpx.Response(
                200,
                text="".join(
                    f'<article class="Box-row"><h2><a href="/owner/repo{n}">Repo</a></h2><p>Trending</p><a href="/owner/repo{n}/stargazers">1,234</a><span itemprop="programmingLanguage">Rust</span></article>'
                    for n in trending_ids
                ),
            )
        assert request.url.params["q"] == "topic:rust stars:>100 archived:false"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": n,
                        "full_name": f"owner/repo{n}",
                        "html_url": f"https://github.com/owner/repo{n}",
                        "owner": {"login": "owner"},
                        "created_at": "2026-01-01T00:00:00Z",
                        "updated_at": "2026-12-06T00:00:00Z",
                        "stargazers_count": 1234,
                    }
                    for n in range(40)
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        for run in ("first", "second"):
            collection.authorize(run, "manual", collection.today())
            for _ in range(10):
                if not collection.collect_once(h):
                    break
            result = collection.results(run)
            assert result["done"] and result["sources"][0]["collected"] == 3
            trending_ids.append(100)
    assert requests == ["github.com", "api.github.com", "github.com"]
    with db.connect() as c:
        rows = c.execute("SELECT data FROM items ORDER BY admitted,id").fetchall()
    assert len(rows) == 6
    assert {r["data"]["title"] for r in rows} == {
        "owner/repo0",
        "owner/repo1",
        "owner/repo2",
        "owner/repo3",
        "owner/repo4",
        "owner/repo100",
    }
    assert rows[0]["data"]["stars"] == 1234 and rows[0]["data"]["published"] is None
    assert (
        client.put("/sources/github", json={**settings, "topics": ""}).status_code
        == 200
    )
    assert (
        client.put(
            "/sources/github", json={**settings, "topics": "", "trending": False}
        ).status_code
        == 400
    )
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, text="Unexpected page")
        )
    ) as h:
        with pytest.raises(ValueError, match="Trending"):
            sources.fetch(
                Source(id="github", kind="github", config={"trending": True}), None, h
            )
