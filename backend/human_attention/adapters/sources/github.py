from ... import config as runtime
from datetime import datetime, timezone
from .common import get, item


def fetch(source, operation, config, cursor, device, h):
    cursor = cursor or {}
    topics = [s.strip() for s in config["topics"].split(",") if s.strip()]
    index, page = cursor.get("topic", 0), cursor.get("page", 1)
    topic = topics[index % len(topics)]
    query = (
        topic if config.get("query_mode") == "keywords" else f"topic:{topic}"
    ) + " stars:>100 archived:false"
    if cursor.get("before"):
        query += " created:<" + cursor["before"]
    headers = (
        {"Authorization": "Bearer " + runtime.required("GITHUB_TOKEN")}
        if runtime.get("GITHUB_TOKEN")
        else {}
    )
    raw = get(
        h,
        "https://api.github.com/search/repositories",
        params={
            "q": query,
            "sort": "updated" if operation == "latest" else "stars",
            "per_page": 40,
            "page": page,
        },
        headers=headers,
    ).json()
    rows = raw["items"]
    data = [
        item(
            source,
            r["id"],
            "repository",
            r["full_name"],
            r["html_url"],
            r.get("description") or "",
            r["owner"]["login"],
            r["created_at"],
            stars=r["stargazers_count"],
            language=r.get("language") or "",
            updated=r["updated_at"],
            observed=datetime.now(timezone.utc).isoformat(),
        )
        for r in rows
    ]
    nxt = {**cursor, "topic": index, "page": page + 1}
    exhausted = False
    if page >= 25 or len(rows) < 40:
        nxt = {"topic": index + 1, "page": 1}
        if index + 1 >= len(topics):
            exhausted = True
    return data, nxt, exhausted
