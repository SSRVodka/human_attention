"""Official Hacker News story feeds, fetched in bounded detail batches."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from bs4 import BeautifulSoup
from .common import get, item

BASE = "https://hacker-news.firebaseio.com/v0"


def fetch(source, operation, config, cursor, device, h):
    # Keep one listing snapshot while paging so changes in rank do not skip IDs.
    ids = cursor.get("ids") if cursor else None
    if ids is None:
        ids = get(h, f"{BASE}/{config['target']}stories.json", timeout=8).json()
    batch, remaining = ids[:20], ids[20:]

    def detail(key):
        return get(h, f"{BASE}/item/{key}.json", timeout=8).json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        posts = list(pool.map(detail, batch))
    rows = []
    for post in posts:
        if (
            not post
            or post.get("deleted")
            or post.get("dead")
            or post.get("type") != "story"
        ):
            continue
        row = item(
            source,
            post["id"],
            "article",
            BeautifulSoup(post["title"], "html.parser").get_text(" ", strip=True),
            post.get("url") or f"https://news.ycombinator.com/item?id={post['id']}",
            BeautifulSoup(post.get("text", ""), "html.parser").get_text(
                " ", strip=True
            ),
            post.get("by", ""),
            datetime.fromtimestamp(post["time"], timezone.utc).isoformat(),
            source_name=config["name"],
        )
        # Native IDs deduplicate the same story across feed subscriptions.
        row["id"] = f"hacker_news:{post['id']}"
        rows.append(row)
    return rows, {"ids": remaining}, not remaining
