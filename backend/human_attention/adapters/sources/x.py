"""Apify runs persist across collection claims; polling never holds a worker lease."""

from datetime import datetime
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from ... import config as runtime
from .common import get, item, preview_url

BASE = "https://api.apify.com/v2"


def preview(raw):
    tweet = raw.get("tweet") or raw
    media = tweet.get("media") or (
        tweet.get("extended_entities") or tweet.get("entities") or {}
    ).get("media", [])
    candidates = (
        media.get("image_links", [])
        if isinstance(media, dict)
        else [
            m.get("media_url_https") or m.get("media_url")
            for m in media
            if isinstance(m, dict) and m.get("type") == "photo"
        ]
    )
    for value in candidates:
        if url := preview_url(value):
            parts = urlsplit(url)
            if parts.hostname == "pbs.twimg.com":
                query = dict(parse_qsl(parts.query))
                query["name"] = "small"
                url = urlunsplit(parts._replace(query=urlencode(query)))
            return url
    return None


def fetch(source, operation, config, cursor, device, h):
    token = runtime.required("APIFY_TOKEN")
    headers = {"Authorization": "Bearer " + token}
    cursor = cursor or {}
    if not cursor.get("run"):
        payload = {
            "source_mode": "search" if config["mode"] == "search" else "profiles",
            "search_sort": "Latest",
            "max_items": max(1, min(100, int(runtime.get("APIFY_MAX_ITEMS", "100")))),
        }
        if config["mode"] == "search":
            payload["search_query"] = config["target"]
        else:
            payload["profile_urls"] = ["https://x.com/" + config["target"]]
        actor = runtime.get("APIFY_ACTOR_ID", "altimis~scweet")
        response = h.post(
            f"{BASE}/acts/{actor}/runs",
            headers=headers,
            json=payload,
            params={"timeout": 60},
            timeout=20,
        )
        response.raise_for_status()
        run = response.json()["data"]
        cursor = {"run": run["id"], "dataset": run["defaultDatasetId"]}
        return [], cursor, False
    run = get(
        h,
        f"{BASE}/actor-runs/{cursor['run']}",
        headers=headers,
        params={"waitForFinish": 20},
        timeout=25,
    ).json()["data"]
    state = run["status"]
    if state in ("FAILED", "ABORTED", "TIMED-OUT"):
        return [], None, True, [f"Apify run {state.lower()}; check the actor in Apify"]
    if state != "SUCCEEDED":
        return [], cursor, False
    data = get(
        h,
        f"{BASE}/datasets/{cursor['dataset']}/items",
        headers=headers,
        params={"clean": "true", "limit": 100},
        timeout=20,
    ).json()
    rows = []
    for raw in data:
        if raw.get("noResults"):
            continue
        identity = str(
            raw.get("id_str") or raw.get("id") or raw.get("tweet_id") or ""
        ).removeprefix("tweet-")
        body = unescape(raw.get("full_text") or raw.get("text") or "")
        if not identity or not body:
            continue
        author = raw.get("user") or raw.get("author") or {}
        name = (
            (
                author.get("screen_name")
                or author.get("userName")
                or author.get("username")
                or author.get("handle")
                or ""
            )
            if isinstance(author, dict)
            else str(author)
        )
        name = name or raw.get("username") or raw.get("user_name") or ""
        stamp = (
            raw.get("created_at")
            or raw.get("createdAt")
            or raw.get("date")
            or raw.get("datetime")
        )
        published = None
        if isinstance(stamp, str):
            try:
                try:
                    published = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                except ValueError:
                    published = parsedate_to_datetime(stamp)
                if published.tzinfo is None:
                    published = None
            except (ValueError, TypeError):
                pass
        rows.append(
            item(
                source,
                identity,
                "article",
                body.splitlines()[0][:200],
                f"https://x.com/i/status/{identity}",
                body,
                name,
                published.isoformat() if published else None,
                source_name=config["name"],
                image=preview(raw),
            )
        )
    if data and not rows and not all(raw.get("noResults") for raw in data):
        raise ValueError("Apify actor returned an unsupported tweet format")
    return rows, None, True
