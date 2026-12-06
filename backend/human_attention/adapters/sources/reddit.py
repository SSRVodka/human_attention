"""Public Reddit listings: HTML, JSON, then RSS when JSON is blocked."""

from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from . import rss
from .common import get, item, preview_url


def preview(post):
    images = (post.get("preview") or {}).get("images", [])
    sizes = images[0].get("resolutions", []) if images else []
    candidates = sorted(sizes, key=lambda s: s.get("width", 0), reverse=True)
    for size in candidates:
        if size.get("width", 0) <= 1000 and (url := preview_url(size.get("url"))):
            return url
    return preview_url(post.get("thumbnail"))


def fetch(source, operation, config, cursor, device, h):
    target, sort = config["target"], config["sort"]
    subreddit = config["mode"] == "subreddit"
    path = f"/r/{target}/{sort}" if subreddit else f"/user/{target}/submitted"
    params = {"limit": 100, "raw_json": 1, "sort": sort, "t": config["time_filter"]}
    if subreddit:
        try:
            response = get(h, "https://old.reddit.com" + path, params=params)
            rows = _html(source, config, response.text)
            if rows:
                return rows, None, True
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (403, 429):
                raise
    try:
        data = get(h, "https://www.reddit.com" + path + ".json", params=params).json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code not in (403, 429):
            raise
        url = "https://www.reddit.com" + path + "/.rss"
        rows, next_cursor, exhausted = rss.fetch(
            source, operation, {**config, "url": url}, cursor, device, h
        )
        for row in rows:
            # Feed IDs normally use t3_<id>; comment URLs also expose the native ID.
            parts = urlsplit(row["url"]).path.split("/")
            if "comments" in parts and len(parts) > parts.index("comments") + 1:
                row["id"] = f"{source}:t3_{parts[parts.index('comments') + 1]}"
        return rows, next_cursor, exhausted
    if "data" not in data or "children" not in data["data"]:
        raise ValueError("Invalid Reddit listing response")
    rows = []
    for child in data["data"]["children"]:
        if child.get("kind") != "t3":
            continue
        post = child["data"]
        rows.append(
            item(
                source,
                post["name"],
                "article",
                post["title"],
                urljoin("https://www.reddit.com", post["permalink"]),
                post.get("selftext", ""),
                post.get("author", ""),
                datetime.fromtimestamp(post["created_utc"], timezone.utc).isoformat(),
                score=post.get("score", 0),
                source_name=config["name"],
                image=preview(post),
            )
        )
    return rows, None, True


def _html(source, config, body):
    soup = BeautifulSoup(body, "html.parser")
    rows = []
    for post in soup.select(".thing[data-fullname]"):
        if not post["data-fullname"].startswith("t3_") or "promoted" in post.get(
            "class", []
        ):
            continue
        title, stamp = post.select_one("a.title"), post.select_one("time[datetime]")
        if not title or not post.get("data-permalink"):
            continue
        author = post.select_one("a.author")
        score = post.get("data-score", "0")
        photo = post.select_one("a.thumbnail img[src]")
        rows.append(
            item(
                source,
                post["data-fullname"],
                "article",
                title.get_text(" ", strip=True),
                urljoin("https://www.reddit.com", post["data-permalink"]),
                author=author.get_text(strip=True) if author else "",
                published=stamp["datetime"] if stamp else None,
                source_name=config["name"],
                score=int(score) if score.lstrip("-").isdigit() else 0,
                image=preview_url(photo["src"], "https://old.reddit.com")
                if photo
                else None,
            )
        )
    return rows
