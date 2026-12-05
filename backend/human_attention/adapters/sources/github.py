import json

from ... import config as runtime
from datetime import datetime, timezone
from .common import get, item
from bs4 import BeautifulSoup


def fetch(source, operation, config, cursor, device, h):
    cursor = cursor or {}
    topics = [s.strip() for s in config["topics"].split(",") if s.strip()]
    if (
        config.get("trending")
        and operation != "search"
        and not cursor.get("trending_done")
    ):
        period = config.get("trending_period", "daily")
        response = get(h, "https://github.com/trending", params={"since": period})
        soup = BeautifulSoup(response.text, "html.parser")
        rows = []
        for rank, article in enumerate(soup.select("article.Box-row"), 1):
            link = article.select_one("h2 a[href]")
            if link is None:
                continue
            name = link["href"].strip("/")
            metadata = json.loads(link.get("data-hydro-click", "{}"))
            external = (
                metadata.get("payload", {}).get("record_id") or "repo:" + name.lower()
            )
            description = article.select_one("p")
            language = article.select_one('[itemprop="programmingLanguage"]')
            stars = article.select_one('a[href$="/stargazers"]')
            rows.append(
                item(
                    source,
                    external,
                    "repository",
                    name,
                    "https://github.com/" + name,
                    description.get_text(" ", strip=True) if description else "",
                    name.split("/")[0],
                    stars=int(stars.get_text(strip=True).replace(",", ""))
                    if stars
                    else 0,
                    language=language.get_text(strip=True) if language else "",
                    observed=datetime.now(timezone.utc).isoformat(),
                    discovery_mode="trending",
                    trending_period=period,
                    trending_rank=rank,
                )
            )
        if not rows:
            raise ValueError("GitHub Trending returned no repository cards")
        return rows, {**cursor, "trending_done": True}, not topics
    if not topics:
        return [], cursor, True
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
        nxt = {**cursor, "topic": index + 1, "page": 1}
        if index + 1 >= len(topics):
            exhausted = True
            nxt["topics_exhausted"] = True
    return data, nxt, exhausted
