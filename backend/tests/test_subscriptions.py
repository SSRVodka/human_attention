import ast
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from human_attention.api import app
from human_attention.application import collection, evaluation, feed
from human_attention.adapters import sources, ai
from human_attention.domain.contracts import ContentItem, FetchResult, Source
from human_attention.persistence import database as db, collection as runs


def subscribe(client, name, url, **settings):
    assert client.put("/providers/rss", json={"enabled": True}).status_code == 200
    response = client.post(
        "/subscriptions", json={"name": name, "url": url, **settings}
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def rss_only():
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE kind<>'rss'"
        )


def drain(h):
    for _ in range(30):
        if not collection.collect_once(h):
            return
    raise AssertionError("Collection did not finish")


@pytest.mark.parametrize("kind", ["rss", "telegram"])
@pytest.mark.parametrize("status", [401, 403])
def test_denied_previews_publish_text(kind, status):
    from email.utils import format_datetime

    client = TestClient(app)
    client.put(f"/providers/{kind}", json={"enabled": True})
    source = client.post(
        "/subscriptions",
        json={
            "kind": kind,
            "name": "News",
            "url": "https://example.org/feed",
            "target": "zaihuapd",
        },
    ).json()["id"]
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}',to_jsonb(id=%s))",
            (source,),
        )
    stamp = datetime.now(timezone.utc).replace(microsecond=0)
    checks = []

    def respond(request):
        if request.url.host == "images.example.org":
            checks.append(str(request.url))
            return httpx.Response(status)
        if kind == "rss":
            entries = "".join(
                f"<item><guid>{n}</guid><title>News {n}</title>"
                f"<link>https://example.org/{n}</link><pubDate>{format_datetime(stamp)}</pubDate>"
                '<description>Article text</description><enclosure type="image/jpeg" '
                'url="https://images.example.org/preview.jpg"/></item>'
                for n in range(2)
            )
            return httpx.Response(
                200, text=f'<rss version="2.0"><channel>{entries}</channel></rss>'
            )
        return httpx.Response(
            200,
            text='<div class="tgme_channel_info"></div>'
            + "".join(
                f'<div class="tgme_widget_message" data-post="zaihuapd/{n}">'
                '<div class="tgme_widget_message_text">Article text</div>'
                f'<time datetime="{stamp.isoformat()}"></time>'
                '<a class="tgme_widget_message_photo_wrap" '
                "style=\"background-image:url('https://images.example.org/preview.jpg')\"></a></div>"
                for n in range(2)
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        collection.authorize("denied", "manual", collection.today())
        drain(h)
    cards = feed.page()["items"]
    assert len(cards) == 2 and len(checks) == 1
    assert all(row["text"] == "Article text" and not row.get("image") for row in cards)
    assert all(datetime.fromisoformat(row["published"]) == stamp for row in cards)
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM thumbnail_cache").fetchone()["n"] == 0


def test_preview_checks_stream_headers_and_preserve_temporary_failures():
    class UnreadBody(httpx.SyncByteStream):
        closed = False

        def __iter__(self):
            raise AssertionError("Access checks must not read image bodies")

        def close(self):
            self.closed = True

    statuses = [200, 401, 403, 404, 429, 503, "timeout"]
    rows = [
        ContentItem.model_validate(
            sources.item(
                "rss",
                status,
                "article",
                "News",
                "https://example.org/news",
                image=f"https://images.example.org/{status}",
                original="https://images.example.org/original",
            )
        )
        for status in statuses
    ]
    wallpaper = rows[1].model_copy(update={"kind": "image"})
    requests, bodies = [], []

    def respond(request):
        requests.append(request)
        status = request.url.path[1:]
        if status == "timeout":
            raise httpx.ReadTimeout("Slow image host", request=request)
        body = UnreadBody()
        bodies.append(body)
        return httpx.Response(int(status), stream=body)

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        sources.omit_denied_previews(
            [*rows, *[r.model_copy() for r in rows], wallpaper], h
        )
    assert len(requests) == len(statuses)
    assert all(request.method == "GET" for request in requests)
    assert all(body.closed for body in bodies)
    assert [bool(row.image) for row in rows] == [
        True,
        False,
        False,
        True,
        True,
        True,
        True,
    ]
    assert wallpaper.image and all(row.original.endswith("/original") for row in rows)


def test_rss_atom_optional_configuration_staging_and_conditional_fetch(monkeypatch):
    client = TestClient(app)
    assert not any(s["kind"] == "rss" for s in client.get("/status").json()["sources"])
    source = subscribe(client, "Example", "https://example.org/feed", enabled=False)
    rss_only()
    collection.authorize("disabled", "manual", collection.today())
    assert not collection.collect_once(None)
    config = {"name": "Example", "url": "https://example.org/feed", "enabled": True}
    assert client.put("/subscriptions/" + source, json=config).status_code == 200
    assert client.post("/subscriptions", json=config).status_code == 409
    assert not collection.collect_once(None)  # Settings never fetch.
    with db.connect() as c:
        c.execute("UPDATE provider_budgets SET manual_batch=2 WHERE kind='rss'")
    calls = []
    image_checks = []

    def respond(request):
        if request.url.path == "/preview.jpg":
            image_checks.append(request)
            return httpx.Response(200)
        calls.append(request)
        if request.headers.get("if-none-match") == "version-one":
            return httpx.Response(304)
        entries = "".join(
            f'<item><guid>{n}</guid><title>Entry {n}</title><link>https://example.org/{n}?utm_source=rss</link><description>&lt;b&gt;Useful&lt;/b&gt;</description><enclosure url="https://example.org/preview.jpg" type="image/jpeg"/></item>'
            for n in range(3)
        )
        return httpx.Response(
            200,
            text=f'<rss version="2.0"><channel><title>Example</title>{entries}</channel></rss>',
            headers={"ETag": "version-one"},
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        for name, expected in [("first", 2), ("overflow", 1), ("unchanged", 0)]:
            collection.authorize(name, "manual", collection.today())
            drain(h)
            assert collection.results(name)["sources"][0]["collected"] == expected
    assert len(calls) == 2
    assert len(image_checks) == 2  # One URL per fetched or buffered batch.
    cards = feed.page()["items"]
    assert all(
        r["image"] == "https://example.org/preview.jpg" and r["source_kind"] == "rss"
        for r in cards
    )
    from io import BytesIO
    from PIL import Image

    body = BytesIO()
    Image.new("RGB", (32, 24), "blue").save(body, format="PNG")
    previews = []

    def photo(request):
        previews.append(str(request.url))
        return httpx.Response(200, content=body.getvalue())

    monkeypatch.setattr(
        sources, "client", lambda: httpx.Client(transport=httpx.MockTransport(photo))
    )
    assert previews == []
    assert client.get("/items/" + cards[0]["id"] + "/thumbnail").status_code == 200
    assert client.get("/items/" + cards[1]["id"] + "/thumbnail").status_code == 200
    assert previews == ["https://example.org/preview.jpg"]
    assert len(cards) == 3 and all(
        r["text"] == "Useful" and "?" not in r["url"] for r in cards
    )
    # Atom namespace, missing publication time, and relative links.
    atom = '<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title><entry><id>tag:example,1</id><title>One</title><link href="/one"/><content type="html">&lt;p&gt;Body&lt;/p&gt;</content></entry></feed>'
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=atom))
    ) as h:
        result = sources.fetch(Source(id=source, kind="rss", config=config), None, h)
    assert (
        result.items[0].url == "https://example.org/one"
        and result.items[0].published is None
    )
    saved = cards[0]["id"]
    client.patch("/items/" + saved, json={"saved": True})
    assert client.delete("/subscriptions/" + source).status_code == 200
    assert (
        feed.page()["items"] == []
        and client.get("/saved").json()["items"][0]["id"] == saved
    )


def test_shared_identity_urls_feedback_and_ai_contexts(monkeypatch):
    client = TestClient(app)
    a = subscribe(client, "A", "https://a.example/feed", topics="AI")
    subscribe(client, "B", "https://b.example/feed", topics="Gardening")
    rss_only()
    monkeypatch.setenv("LLM_ENABLED", "true")
    url = ["https://article.example/story?utm_source=feed"]

    def fetch(source, cursor, h):
        item = sources.item(
            source.id, "stable-guid", "article", "Article", url[0], "Content"
        )
        return FetchResult([ContentItem.model_validate(item)], None, True)

    monkeypatch.setattr(sources, "fetch", fetch)
    collection.authorize("shared", "manual", collection.today())
    drain(None)
    assert sum(r["collected"] for r in collection.results("shared")["sources"]) == 1
    card = feed.page()["items"][0]
    assert card["can_analyze"]
    client.post("/items/" + card["id"] + "/analysis")
    monkeypatch.setattr(
        ai,
        "analyze",
        lambda h, rows: {r["item"]: {"quality": 10, "summary": []} for r in rows},
    )
    assert evaluation.evaluate_once(None)
    key = card["id"]
    client.patch("/items/" + key, json={"saved": True, "viewed": True})
    url[0] = "https://article.example/moved"
    collection.authorize("changed-link", "manual", collection.today())
    drain(None)
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM items").fetchone()["n"] == 1
        assert c.execute("SELECT count(*) n FROM item_origins").fetchone()["n"] == 2
        assert c.execute("SELECT saved AND seen IS NOT NULL ok FROM items").fetchone()[
            "ok"
        ]
    client.delete("/subscriptions/" + a)
    assert len(feed.page()["items"]) == 1  # Low quality remains visible by default.
    monkeypatch.setenv("LLM_ENABLED", "false")
    assert feed.page()["items"][0]["id"] == key
    db.initialize()
    assert client.get("/saved").json()["items"][0]["id"] == key


def test_slow_fetch_does_not_lock_reads_and_stale_claim_cannot_admit(monkeypatch):
    client = TestClient(app)
    source = subscribe(client, "Slow", "https://example.org/feed")
    rss_only()
    started, release = Event(), Event()

    def slow(src, cursor, h):
        started.set()
        assert release.wait(5)
        return FetchResult(
            [
                ContentItem.model_validate(
                    sources.item(
                        src.id, "one", "article", "One", "https://example.org/one"
                    )
                )
            ],
            None,
            True,
        )

    monkeypatch.setattr(sources, "fetch", slow)
    collection.authorize("slow", "manual", collection.today())
    with ThreadPoolExecutor(2) as pool:
        work = pool.submit(collection.collect_once, None)
        assert started.wait(2)
        assert pool.submit(feed.page).result(timeout=2)["items"] == []
        with db.connect() as c:
            c.execute(
                "UPDATE collection_runs SET lease_until=now()-interval '1 second'"
            )
        replacement = runs.claim(collection.today())
        assert replacement is not None
        release.set()
        assert work.result(timeout=2)
        assert feed.page()["items"] == []
    result = FetchResult(
        [
            ContentItem.model_validate(
                sources.item(source, "one", "article", "One", "https://example.org/one")
            )
        ],
        None,
        True,
    )
    runs.finish(replacement, result, None, collection.today())
    runs.publish()
    assert len(feed.page()["items"]) == 1


def test_publication_waits_for_staggered_sources_and_daily_limits(monkeypatch):
    client = TestClient(app)
    for name in ("A", "B"):
        subscribe(client, name, f"https://{name.lower()}.example/feed")
    rss_only()
    with db.connect() as c:
        c.execute("UPDATE provider_budgets SET daily_limit=12 WHERE kind='rss'")
    monkeypatch.setenv("COLLECTION_TIMES", "08:00,18:00")

    def fetch(source, cursor, h):
        return FetchResult(
            [
                ContentItem.model_validate(
                    sources.item(
                        source.id,
                        n,
                        "article",
                        str(n),
                        f"https://{source.id}.example/{n}",
                    )
                )
                for n in range(10)
            ],
            None,
            True,
        )

    monkeypatch.setattr(sources, "fetch", fetch)
    stamp = datetime.now(timezone.utc)
    collection.authorize("morning", "scheduled", collection.today(), slot="08:00")
    assert collection.collect_once(None)
    assert len(feed.updates(stamp)["items"]) == 3 and len(feed.page()["items"]) == 3
    drain(None)
    assert len(feed.updates(stamp)["items"]) == 6
    collection.authorize("evening", "scheduled", collection.today(), slot="18:00")
    drain(None)
    assert all(r["collected"] == 3 for r in collection.results("evening")["sources"])


def test_database_dependencies_stay_in_persistence():
    root = Path(__file__).parents[1] / "human_attention"
    for path in root.rglob("*.py"):
        if "persistence" in path.parts:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            assert not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("execute", "executemany")
            ), path
            if isinstance(node, ast.Import):
                assert all(
                    not alias.name.startswith("psycopg") for alias in node.names
                ), path
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("psycopg"), path


def test_terminal_source_failure_releases_successful_batch(monkeypatch):
    client = TestClient(app)
    subscribe(client, "Working", "https://working.example/feed")
    subscribe(client, "Failed", "https://failed.example/feed")
    rss_only()

    def fetch(source, cursor, h):
        if source.config.name == "Failed":
            raise RuntimeError("upstream unavailable")
        return FetchResult(
            [
                ContentItem.model_validate(
                    sources.item(
                        source.id,
                        "one",
                        "article",
                        "One",
                        "https://working.example/one",
                    )
                )
            ],
            None,
            True,
        )

    monkeypatch.setattr(sources, "fetch", fetch)
    collection.authorize("partial", "manual", collection.today())
    for _ in range(10):
        collection.collect_once(None)
        with db.connect() as c:
            c.execute("UPDATE collection_runs SET due=now()")
    results = collection.results("partial")
    assert results["done"]
    assert sorted(r["state"] for r in results["sources"]) == ["exhausted", "failed"]
    assert len(feed.page()["items"]) == 1


def test_source_publication_dates_do_not_fall_back_to_updates():
    from human_attention.domain.contracts import ContentItem
    from human_attention.domain.pipeline import fresh
    from datetime import datetime, timezone

    atom = """<feed xmlns="http://www.w3.org/2005/Atom"><title>Dates</title>
    <entry><id>one</id><title>Both</title><published>2026-12-04T08:00:00+08:00</published><updated>2026-12-05T09:00:00Z</updated></entry>
    <entry><id>two</id><title>Updated only</title><updated>2026-12-05T09:00:00Z</updated></entry>
    <entry><id>three</id><title>Unknown</title><published>invalid</published></entry>
    </feed>"""
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=atom))
    ) as h:
        rows = sources.fetch(
            Source(
                id="rss_dates",
                kind="rss",
                config={"url": "https://example.org/feed", "name": "Dates"},
            ),
            None,
            h,
        ).items
    assert rows[0].published == "2026-12-04T00:00:00+00:00"
    assert rows[1].published is None
    assert rows[2].published is None
    now = datetime(2026, 12, 6, tzinfo=timezone.utc)
    assert not fresh(rows[1].model_dump(), "rss", allow_undated=False, now=now)
    assert not fresh(rows[2].model_dump(), "rss", allow_undated=False, now=now)
    invalid = ContentItem(
        id="unknown",
        source="rss",
        kind="article",
        title="Unknown",
        url="https://example.org",
        published="2026-12-01",
    )
    assert invalid.published is None


@pytest.mark.parametrize("recovers", [True, False])
def test_exhausted_buffer_retries_after_connection_failure(monkeypatch, recovers):
    client = TestClient(app)
    source = subscribe(client, "News", "https://example.org/feed")
    rss_only()
    with db.connect() as c:
        c.execute(
            "INSERT INTO source_buffers(source,cursor,exhausted) VALUES(%s,%s,true)",
            (source, '{"etag":"previous"}'),
        )
    calls = []

    def fetch(source, cursor, h):
        calls.append(cursor)
        if len(calls) == 1 or not recovers:
            raise httpx.ConnectError("unavailable")
        return FetchResult([], cursor, True)

    monkeypatch.setattr(sources, "fetch", fetch)
    collection.authorize("retry", "manual", collection.today())
    for _ in range(8):
        collection.collect_once(None)
        with db.connect() as c:
            c.execute("UPDATE collection_runs SET due=now()")
    run = collection.results("retry")["sources"][0]
    assert len(calls) == (2 if recovers else 5)
    assert all(cursor == {"etag": "previous"} for cursor in calls)
    assert run["state"] == ("exhausted" if recovers else "failed")
    assert run["error"] == (None if recovers else "ConnectError; retry limit reached")
