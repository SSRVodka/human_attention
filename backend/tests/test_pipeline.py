from human_attention.domain.ordering import mix
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from human_attention.application import collection, evaluation, feed
from human_attention.persistence import database as db
from human_attention.adapters import ai as models, sources
from human_attention.adapters.sources import timeline
from human_attention.domain.contracts import ContentItem, FetchResult, Source
from human_attention.api import app


def test_item_routes_preserve_encoded_slashes(monkeypatch):
    from human_attention.application import media
    from urllib.parse import quote

    item_id = "telegram_subscription:zaihuapd/45599"
    seen = []

    def thumbnail(value, retry):
        seen.append(value)
        return b"preview", "image/webp", "key"

    def original(value):
        seen.append(value)
        return iter([b"original"]), "image/jpeg", {}

    def feedback(value, body):
        seen.append(value)
        return {"saved": body.saved}

    def analysis(value):
        seen.append(value)
        return {"status": "queued"}

    monkeypatch.setattr(media, "thumbnail", thumbnail)
    monkeypatch.setattr(media, "original", original)
    monkeypatch.setattr(feed, "feedback", feedback)
    monkeypatch.setattr(evaluation, "request", analysis)
    client = TestClient(app)
    path = "/items/" + quote(item_id, safe="")
    assert client.get(path + "/thumbnail").content == b"preview"
    assert client.get(path + "/original").content == b"original"
    assert client.patch(path, json={"saved": True}).json() == {"saved": True}
    assert client.post(path + "/analysis").json() == {"status": "queued"}
    assert seen == [item_id] * 4


def seed(count=60):
    with db.connect() as c:
        for n in range(count):
            source = ["github", "arxiv", "wallpaper"][n % 3]
            kind = {"github": "repository", "arxiv": "paper", "wallpaper": "image"}[
                source
            ]
            row = sources.item(
                source, n, kind, f"Item {n}", f"https://example.org/{n}", stars=n
            )
            c.execute(
                "INSERT INTO items(id,source,url,data,hash,profile,discovery) VALUES(%s,%s,%s,%s,'h',1,true)",
                (row["id"], source, row["url"], Jsonb(row)),
            )


def test_stable_pages_concurrent_retry_and_exhaustion():
    seed()
    first = feed.page()
    with ThreadPoolExecutor(2) as executor:
        retries = list(executor.map(feed.page, [first["cursor"], first["cursor"]]))
    assert retries[0] == retries[1]
    third = feed.page(retries[0]["cursor"])
    cards = first["items"] + retries[0]["items"] + third["items"]
    assert len(cards) == len({r["id"] for r in cards}) == 60
    assert len({r["source"] for r in first["items"]}) == 3
    for n, row in enumerate(cards[1:], 1):
        if row["source"] == cards[n - 1]["source"]:
            assert all(r["source"] == row["source"] for r in cards[n:])
    assert [r["id"] for r in feed.page()["items"]] != [r["id"] for r in first["items"]]
    assert feed.page(third["cursor"])["exhausted"]
    assert feed.page(first["cursor"]) == retries[0]


def test_timeline_independent_of_pages_and_scoped_navigation():
    seed(66)
    with db.connect() as c:
        c.execute("UPDATE items SET collection_day='2026-12-06'")
        c.execute("UPDATE items SET collection_day='2026-12-05' WHERE source='arxiv'")
        c.execute(
            "UPDATE items SET collection_day='2026-12-04' WHERE source='wallpaper'"
        )
        c.execute("UPDATE items SET collection_day=NULL WHERE id='wallpaper:2'")
    client = TestClient(app)
    assert client.get("/timeline").json()["days"] == [
        "2026-12-06",
        "2026-12-05",
        "2026-12-04",
        "earlier",
    ]
    page = client.get("/feed?start_day=2026-12-05").json()
    rows = list(page["items"])
    while not page["exhausted"]:
        page = client.get("/feed", params={"cursor": page["cursor"]}).json()
        rows.extend(page["items"])
    assert len(rows) == len({r["id"] for r in rows}) == 44
    assert {r["collection_day"] for r in rows} == {"2026-12-05", "2026-12-04", None}
    assert (
        client.get("/feed?start_day=earlier").json()["items"][0]["id"] == "wallpaper:2"
    )
    assert client.get("/feed?start_day=invalid").status_code == 400
    assert client.get("/feed").json()["items"][0]["collection_day"] == "2026-12-06"
    with db.connect() as c:
        c.execute(
            "INSERT INTO analysis_jobs(item,context,input,result,deadline) VALUES('arxiv:1','{}','{}','{\"quality\":80}',now())"
        )
        c.execute("INSERT INTO publications(item,ready) VALUES('arxiv:4',false)")
        c.execute("UPDATE items SET disliked=true WHERE id='wallpaper:2'")
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id='github'"
        )
    assert client.get("/timeline?minimum=70&unscored=false").json()["days"] == [
        "2026-12-05"
    ]
    assert [
        r["id"] for r in client.get("/feed?minimum=70&unscored=false").json()["items"]
    ] == ["arxiv:1"]
    assert client.get("/timeline?minimum=90&unscored=false").json()["days"] == []
    assert client.get("/timeline").json()["days"] == ["2026-12-05", "2026-12-04"]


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
    assert len(second.get("/feed").json()["items"]) == 8
    assert second.get("/saved").json()["items"][0]["id"] == ids[0]
    assert (
        second.put(
            "/sources/github",
            json={"enabled": False, "topics": "rust", "interval": 600},
        ).status_code
        == 200
    )
    db.initialize()
    status = second.get("/status").json()
    assert (
        next(s for s in status["sources"] if s["id"] == "github")["config"]["topics"]
        == "rust"
    )
    assert second.get("/feed?cursor=bad").status_code == 400


def test_source_failure_backoff_and_collection_transaction(monkeypatch):
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id<>'github'"
        )
    collection.authorize("test", "manual", collection.today())
    request = httpx.Request("GET", "https://example.org")

    def failed(*args):
        raise httpx.HTTPStatusError(
            "rate limit",
            request=request,
            response=httpx.Response(
                429, headers={"Retry-After": "120"}, request=request
            ),
        )

    monkeypatch.setattr(sources, "fetch", failed)
    assert collection.collect_once(None)
    with db.connect() as c:
        row = c.execute(
            "SELECT * FROM collection_runs WHERE source='github'"
        ).fetchone()
        assert row["attempts"] == 1 and row["collected"] == 0
    feed.page()  # Refill must preserve a failed job's delay.
    with db.connect() as c:
        assert (
            c.execute(
                "SELECT due FROM collection_runs WHERE source='github'"
            ).fetchone()["due"]
            == row["due"]
        )
        c.execute("UPDATE collection_runs SET due=now()")
    data = sources.item("github", 1, "repository", "Example", "https://example.org/one")
    monkeypatch.setattr(
        sources,
        "fetch",
        lambda *args: FetchResult(
            [ContentItem.model_validate(data)], {"page": 2}, False
        ),
    )
    assert collection.collect_once(None)
    db.initialize()
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM items").fetchone()["n"] == 1
        assert c.execute(
            "SELECT cursor FROM source_buffers WHERE source='github'"
        ).fetchone()["cursor"] == {"page": 2}


@pytest.mark.parametrize("provider", ["openjev", "general"])
def test_model_contracts_and_errors(monkeypatch, provider):
    prefix = "SYSTEM1" if provider == "openjev" else "LLM"
    monkeypatch.setenv(prefix + "_ENABLED", "true")
    monkeypatch.setenv(prefix + "_BASE_URL", "https://model.example/v1")
    monkeypatch.setenv(prefix + "_MODEL", "test-model")
    monkeypatch.setenv(prefix + "_API_KEY", "fixture-" + provider)
    from human_attention.adapters.ai.tasks import context

    from human_attention.domain.pipeline import analysis_contexts

    rows = [
        {
            "item": "one",
            "context": analysis_contexts(context())[0],
            "input": {"title": "News", "text": "Body", "interests": "AI"},
        }
    ]

    def respond(request):
        body = json.loads(request.content)
        assert body["model"] == "test-model" and "tools" not in body
        assert request.headers["authorization"] == "Bearer fixture-" + provider
        if provider == "openjev":
            assert body["questions"]["quality"]["type"] == "score"
            return httpx.Response(200, json={"answers": {"quality": {"score": 3.6}}})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": '{"results":[{"id":"one","quality":90,"summary":["Useful news."]}]}'
                        },
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        result = models.analyze(h, rows)["one"]
        assert (
            result["quality"] == 90
            if provider == "openjev"
            else result == {"summary": ["Useful news."]}
        )
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    ) as h:
        with pytest.raises(KeyError):
            models.analyze(h, rows)
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(503))
    ) as h:
        with pytest.raises(httpx.HTTPStatusError):
            models.analyze(h, rows)


def only_github():
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id<>'github'"
        )


def fake_pages(source, cursor, h):
    start = (cursor or {}).get("offset", 0)
    return FetchResult(
        [
            ContentItem.model_validate(
                sources.item(
                    source.id, n, "repository", f"Repo {n}", f"https://example.org/{n}"
                )
            )
            for n in range(start, start + 80)
        ],
        {"offset": start + 80},
        False,
    )


def drain():
    for _ in range(30):
        if not collection.collect_once(None):
            return
    pytest.fail("Collection failed to reach bounded completion")


def test_daily_budget_manual_overflow_restart_and_concurrency(monkeypatch):
    only_github()
    monkeypatch.setattr(sources, "fetch", fake_pages)
    day = collection.today()
    collection.authorize("morning", "scheduled", day)
    assert not collection.authorize("evening", "scheduled", day)["accepted"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: drain(), range(3)))
    db.initialize()
    collection.authorize("morning", "scheduled", day)
    drain()
    with db.connect() as c:
        assert (
            c.execute("SELECT sum(collected) n FROM collection_runs").fetchone()["n"]
            == 20
        )
        buffer = c.execute("SELECT * FROM source_buffers").fetchone()
        assert len(buffer["staged"]) == 60 and buffer["cursor"] == {"offset": 80}
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(
            pool.map(lambda _: collection.authorize("manual", "manual", day), range(3))
        )
    drain()
    assert collection.results("manual")["sources"][0]["collected"] == 10
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM items").fetchone()["n"] == 30
        assert (
            len(c.execute("SELECT staged FROM source_buffers").fetchone()["staged"])
            == 50
        )
    # No trigger on database initialization, browsing, source edit or day rollover.
    monkeypatch.setattr(
        sources, "fetch", lambda *args: pytest.fail("Unrequested source fetch")
    )
    feed.page()
    TestClient(app).put(
        "/sources/github", json={"enabled": True, "topics": "rust", "interval": 600}
    )
    db.initialize()
    assert not collection.collect_once(None)
    from datetime import timedelta

    monkeypatch.setattr(collection, "today", lambda: day + timedelta(days=1))
    assert not collection.collect_once(None)


def test_duplicates_bounded_and_expired_work(monkeypatch):
    with db.connect() as c:
        c.execute("UPDATE provider_budgets SET daily_limit=100")
    only_github()
    monkeypatch.setattr(
        sources,
        "fetch",
        lambda *args: fake_pages(
            Source(id="github", kind="github", config=db.DEFAULTS["github"]), None, None
        ),
    )
    collection.authorize("first", "scheduled", collection.today())
    drain()
    result = collection.results("first")["sources"][0]
    assert (
        result["collected"] == 80
        and result["calls"] == 5
        and result["state"] == "exhausted"
    )
    from datetime import timedelta

    collection.authorize("expired", "manual", collection.today() - timedelta(days=1))
    assert not collection.collect_once(None)
    assert collection.results("expired")["sources"][0]["state"] == "expired"


def test_schedule_timezone_restart_and_dst(monkeypatch):
    from datetime import datetime

    only_github()
    monkeypatch.setenv("COLLECTION_TIMEZONE", "America/New_York")
    monkeypatch.setenv("COLLECTION_TIMES", "01:30,02:30")

    def tick(a, b):
        collection.schedule(datetime.fromisoformat(a), datetime.fromisoformat(b))

    # Fall back: two 01:30 instants authorize just one run.
    tick("2026-11-01T05:29:59+00:00", "2026-11-01T06:30:01+00:00")
    tick("2026-11-01T06:29:59+00:00", "2026-11-01T06:30:01+00:00")
    # Spring forward: nonexistent 02:30 never occurs.
    tick("2026-03-08T06:59:59+00:00", "2026-03-08T07:31:00+00:00")
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM collection_runs").fetchone()["n"] == 1
    monkeypatch.setenv("COLLECTION_TIMEZONE", "Asia/Shanghai")
    assert (
        str(collection.today(datetime.fromisoformat("2026-12-05T16:01:00+00:00")))
        == "2026-12-06"
    )
    monkeypatch.setenv("COLLECTION_TIMES", "09:00,18:00")
    tick(
        "2026-12-05T01:00:10+00:00", "2026-12-05T01:00:20+00:00"
    )  # Restart after slot.
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM collection_runs").fetchone()["n"] == 1


def test_projects_bypass_ai_and_publish_immediately(monkeypatch):
    only_github()
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setattr(sources, "fetch", fake_pages)
    collection.authorize("ai", "manual", collection.today())
    drain()
    cards = feed.page()["items"]
    assert len(cards) == 10 and all(r["can_analyze"] for r in cards)
    assert collection.results("ai")["sources"][0]["pending"] == 0
    assert not evaluation.evaluate_once(None)


def test_mixing_respects_days_single_source_and_updates():
    from datetime import date, datetime, timezone

    seed(12)
    since = datetime.now(timezone.utc)
    with db.connect() as c:
        c.execute(
            "UPDATE items SET collection_day='2026-12-05',admitted=clock_timestamp() WHERE source<>'arxiv'"
        )
        c.execute(
            "UPDATE items SET collection_day='2026-12-04',admitted=clock_timestamp() WHERE source='arxiv'"
        )
    cards = feed.page()["items"]
    assert [r["collection_day"] for r in cards] == sorted(
        [r["collection_day"] for r in cards], reverse=True
    )
    assert len({r["source"] for r in cards[:8]}) == 2
    assert all(r["source"] == "arxiv" for r in cards[8:])
    assert len(feed.updates(since)["items"]) == 12
    rows = [
        {"id": str(i), "source": s, "collection_day": date(2026, 12, 5)}
        for i, s in enumerate(["a", "a", "b", "b", "c", "c"])
    ]
    mixed = mix(rows, "stable", {"source": "a", "collection_day": "2026-12-05"})
    assert mixed[0]["source"] != "a"
    assert mixed == mix(rows, "stable", {"source": "a", "collection_day": "2026-12-05"})


def test_random_images_use_aggregate_no_filters_or_original_requests(monkeypatch):
    monkeypatch.setattr(timeline.random, "choice", lambda _: "snakemobile")
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "status": 1,
                "data": [
                    {
                        "id": "image-one",
                        "no": 80,
                        "title": "Image",
                        "thumburl": "https://example.org/thumbnail.webp",
                        "imgurl": "https://example.org/original.jpg",
                        "width": 800,
                        "height": 1200,
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        rows, cursor, exhausted = timeline.fetch(
            "wallpaper", "random", db.DEFAULTS["wallpaper"], None, "device", h
        )
    assert len(requests) == 1 and requests[0].url.path == "/snakemobile/v4"
    assert requests[0].url.params["catehow"] == requests[0].url.params["catewhat"] == ""
    assert requests[0].headers["Timeline-Client"] == "timelineweb"
    assert rows[0]["image"].endswith("thumbnail.webp") and rows[0]["height"] == 1200
    assert cursor["no"] == 79 and not exhausted


def test_image_categories_validation_and_authorized_query(monkeypatch):
    catalog = {
        "how": [{"id": "photography", "name": "摄影"}],
        "what": [{"id": "landscape", "name": "风光"}],
    }
    monkeypatch.setattr(sources, "choices", lambda _: catalog)
    client = TestClient(app)
    config = {
        **db.DEFAULTS["wallpaper"],
        "topics": "landscape",
        "category_how": "photography",
    }
    monkeypatch.delenv("TIMELINE_CLIENT_KEY", raising=False)
    assert client.put("/sources/wallpaper", json=config).status_code == 200
    monkeypatch.setenv("TIMELINE_CLIENT_KEY", "fixture-key")
    assert client.put("/sources/wallpaper", json=config).status_code == 200
    assert (
        client.put(
            "/sources/wallpaper", json={**config, "topics": "invented"}
        ).status_code
        == 400
    )

    def respond(request):
        assert request.headers["Timeline-Client"] == "fixture-key"
        assert request.url.params["catewhat"] == "landscape"
        assert request.url.params["catehow"] == "photography"
        return httpx.Response(200, json={"status": 0, "msg": "无访问权限"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        with pytest.raises(timeline.GalleryError):
            timeline.fetch("wallpaper", "random", config, None, "device", h)
    assert not collection.collect_once(None)


def test_bounded_random_requests(monkeypatch):
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id<>'wallpaper'"
        )
    row = sources.item("wallpaper", "one", "image", "Image", "https://example.org/one")
    monkeypatch.setattr(
        sources,
        "fetch",
        lambda *args: FetchResult([ContentItem.model_validate(row)], None, False),
    )
    collection.authorize("images", "manual", collection.today())
    drain()
    result = collection.results("images")["sources"][0]
    assert (
        result["calls"] == 10
        and result["collected"] == 1
        and result["state"] == "exhausted"
    )


def test_excluded_images_do_not_enter_feed_or_consume_quota(monkeypatch):
    monkeypatch.setenv("IMAGE_EXCLUDED_PROVIDERS", "unsplash")
    assert not sources.image_allowed("unsplash", "https://healthy.example/image.webp")
    assert not sources.image_allowed(
        "pixabay", "https://p.ananas.chaoxing.com/image.webp"
    )
    assert sources.image_allowed("pixabay", "https://healthy.example/image.webp")
    seed(6)
    with db.connect() as c:
        c.execute(
            "UPDATE items SET data=data || %s WHERE source='wallpaper'",
            (Jsonb({"image": "https://p.ananas.chaoxing.com/failed.jpg"}),),
        )
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id<>'wallpaper'"
        )
    assert feed.page()["items"] == []
    rejected = sources.item(
        "wallpaper",
        "bad",
        "image",
        "Bad",
        "https://example.org/bad",
        image="https://p.ananas.chaoxing.com/bad.jpg",
    )
    accepted = sources.item(
        "wallpaper",
        "good",
        "image",
        "Good",
        "https://example.org/good",
        image="https://healthy.example/good.jpg",
        image_provider="pixabay",
    )
    monkeypatch.setattr(
        sources,
        "fetch",
        lambda *args: FetchResult(
            [
                ContentItem.model_validate(rejected),
                ContentItem.model_validate(accepted),
            ],
            None,
            True,
        ),
    )
    collection.authorize("filtered-images", "manual", collection.today())
    drain()
    assert collection.results("filtered-images")["sources"][0]["collected"] == 1
    assert [r["id"] for r in feed.page()["items"]] == ["wallpaper:good"]


def test_gallery_url_decoding():
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    import hashlib

    provider = "unsplash"
    key = (provider * 16)[-16:].encode()
    iv = hashlib.md5(key).hexdigest()[8:24].encode()
    encoder = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    encoded = (encoder.update(b"abcdef0123456789") + encoder.finalize()).hex()
    assert (
        timeline.decode_url(f"https://image.example/{encoded}tail.webp?q=1", provider)
        == "https://image.example/abcdef0123456789tail.webp?q=1"
    )
    assert (
        timeline.decode_url("https://example.org/plain.jpg", provider)
        == "https://example.org/plain.jpg"
    )


def test_lazy_cache_concurrency_persistence_retry_eviction_and_original(monkeypatch):
    import io
    from PIL import Image
    from human_attention.application import media

    seed(6)
    with db.connect() as c:
        c.execute(
            "UPDATE items SET data=data || %s WHERE source='wallpaper'",
            (
                Jsonb(
                    {
                        "image": "https://images.example/thumb.png",
                        "original": "https://images.example/full.png",
                    }
                ),
            ),
        )
    buffer = io.BytesIO()
    Image.new("RGB", (240, 160), "blue").save(buffer, format="PNG")
    payload = buffer.getvalue()
    requests = []
    failed = False

    def respond(request):
        requests.append(request.url.path)
        assert "referer" not in request.headers
        return httpx.Response(
            403 if failed else 200,
            content=payload,
            headers={"content-type": "image/png"},
        )

    monkeypatch.setattr(
        sources, "client", lambda: httpx.Client(transport=httpx.MockTransport(respond))
    )
    api = TestClient(app)
    api.get("/feed")
    assert not requests
    with ThreadPoolExecutor(3) as executor:
        results = list(executor.map(lambda _: media.thumbnail("wallpaper:2"), range(3)))
    assert requests == ["/thumb.png"] and all(r[0] == results[0][0] for r in results)
    db.initialize()
    assert media.thumbnail("wallpaper:5")[0] == results[0][0]
    assert len(requests) == 1
    original = api.get("/items/wallpaper:2/original")
    assert (
        original.content == payload
        and "attachment;" in original.headers["content-disposition"]
    )
    assert requests == ["/thumb.png", "/full.png"]
    with db.connect() as c:
        c.execute(
            "UPDATE items SET data=jsonb_set(data,'{image}','\"https://images.example/other.png\"') WHERE id='wallpaper:5'"
        )
    monkeypatch.setenv("THUMBNAIL_CACHE_BYTES", str(len(results[0][0])))
    media.thumbnail("wallpaper:5")
    with db.connect() as c:
        assert (
            c.execute(
                "SELECT count(*) n FROM thumbnail_cache WHERE body IS NOT NULL"
            ).fetchone()["n"]
            == 1
        )
        c.execute("TRUNCATE thumbnail_cache")
    failed = True
    assert api.get("/items/wallpaper:2/thumbnail").status_code == 502
    count = len(requests)
    assert api.get("/items/wallpaper:2/thumbnail").status_code == 502
    assert len(requests) == count
    failed = False
    assert api.get("/items/wallpaper:2/thumbnail?retry=true").status_code == 200
    assert len(requests) == count + 1


@pytest.mark.parametrize("status", [401, 403, 429, 503, "timeout"])
def test_lazy_news_preview_denial_updates_existing_cards(monkeypatch, status):
    from human_attention.application import media
    from human_attention.domain.contracts import ApplicationError

    seed(1)
    with db.connect() as c:
        c.execute(
            "UPDATE items SET data=data || %s WHERE id='github:0'",
            (Jsonb({"kind": "article", "image": "https://example.org/image"}),),
        )
    stamp = feed.updates(None)["watermark"]

    def respond(request):
        if status == "timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(status)

    monkeypatch.setattr(
        sources, "client", lambda: httpx.Client(transport=httpx.MockTransport(respond))
    )
    with pytest.raises(ApplicationError):
        media.thumbnail("github:0")
    denied = status in (401, 403)
    card = feed.page()["items"][0]
    assert bool(card.get("image")) == (not denied)
    changes = feed.updates(stamp)["items"]
    assert len(changes) == int(denied)
    if denied:
        assert not changes[0].get("image")
