import hashlib
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import httpx

CAPABILITIES = {"github": ["latest", "history", "search"], "arxiv": ["latest", "history", "search"], "wallpaper": ["random"]}


def client():
    return httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "AttentionApp/0.1 personal reader"})


def get(h, url, **kwargs):
    response = h.get(url, **kwargs)
    response.raise_for_status()
    return response


def item(source, external, kind, title, url, text="", author="", published=None, **attributes):
    data = dict(id=f"{source}:{external}", source=source, kind=kind, title=title, url=url,
                text=text, author=author, published=published, **attributes)
    return data


def fetch(source, operation, config, cursor, device, h):
    if operation not in CAPABILITIES[source]:
        raise ValueError("Unsupported source operation")
    cursor = cursor or {}
    if source == "github":
        topics = [s.strip() for s in config["topics"].split(",") if s.strip()]
        index, page = cursor.get("topic", 0), cursor.get("page", 1)
        topic = topics[index % len(topics)]
        query = f"topic:{topic} stars:>100 archived:false"
        if cursor.get("before"):
            query += " created:<" + cursor["before"]
        headers = {"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"]} if os.getenv("GITHUB_TOKEN") else {}
        raw = get(h, "https://api.github.com/search/repositories", params={"q": query, "sort": "updated" if operation == "latest" else "stars", "per_page": 40, "page": page}, headers=headers).json()
        rows = raw["items"]
        data = [item(source, r["id"], "repository", r["full_name"], r["html_url"], r.get("description") or "", r["owner"]["login"], r["created_at"], stars=r["stargazers_count"], language=r.get("language") or "", updated=r["updated_at"], observed=datetime.now(timezone.utc).isoformat()) for r in rows]
        nxt = {**cursor, "topic": index, "page": page + 1}
        exhausted = False
        if page >= 25 or len(rows) < 40:
            nxt = {"topic": index + 1, "page": 1}
            if index + 1 >= len(topics):
                exhausted = True
        return data, nxt, exhausted
    if source == "arxiv":
        topics = [t.strip() for t in config["topics"].split(",") if t.strip()]
        query = " OR ".join(("cat:" if re.fullmatch(r"[a-z-]+\.[A-Z]+", t) else "all:") + t for t in topics)
        start = cursor.get("start", 0)
        response = get(h, "https://export.arxiv.org/api/query", params={"search_query": query, "start": start, "max_results": 40, "sortBy": "submittedDate", "sortOrder": "descending"})
        root = ET.fromstring(response.text)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        data = []
        for entry in root.findall("a:entry", ns):
            read = lambda name: " ".join((entry.findtext("a:" + name, "", ns)).split())
            external = re.sub(r"v\d+$", "", read("id").split("/abs/")[-1])
            if external == "http://arxiv.org/api/errors":
                raise ValueError("arXiv rejected the search query")
            data.append(item(source, external, "paper", read("title"), "https://arxiv.org/abs/" + external, read("summary"), ", ".join(a.findtext("a:name", "", ns) for a in entry.findall("a:author", ns)), read("published"), updated=read("updated")))
        return data, {"start": start + len(data)}, len(data) < 40
    params = {"order": "random", "seed": cursor.get("seed", int(time.time() * 1000)), "no": cursor.get("no", 99999999), "id": "", "catehow": "photography", "catewhat": config["topics"].strip()}
    response = get(h, "https://api.nguaduot.cn/snake/v4", params=params, headers={"Timeline-Client": "timelineweb", "Timeline-Device": device, "Referer": "https://gallery.timeline.ink/"}).json()
    if response["status"] != 1:
        raise ValueError("Wallpaper source: " + response.get("msg", "request rejected")[:120])
    rows = response["data"]
    data = [item(source, r["id"], "image", r.get("title") or r.get("topic", "").strip(",").replace(",,", " · ") or "A moment outside", r.get("srcurl") or "https://gallery.timeline.ink/rand", r.get("story", ""), r.get("copyright", ""), None, image=r["thumburl"], original=r["imgurl"], width=r["width"], height=r["height"], external_id=r["id"]) for r in rows if not r.get("extend") and r.get("thumburl")]
    # Gallery fallback links are shared; retain a stable fragment to identify each image.
    for row in data:
        if row["url"] == "https://gallery.timeline.ink/rand":
            row["url"] += "#" + row["external_id"]
    number = min((r["no"] for r in rows if "no" in r), default=1) - 1
    return data, {"seed": params["seed"], "no": number}, not rows or number < 1


def content_hash(data):
    return hashlib.sha256(json.dumps({k: data.get(k) for k in ("title", "text", "author")}, sort_keys=True).encode()).hexdigest()
