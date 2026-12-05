import hashlib
import html
from functools import lru_cache
import json
import os
import re
import random
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

CAPABILITIES = {"github": ["latest", "history", "search"], "arxiv": ["latest", "history", "search"], "wallpaper": ["random"]}


def capabilities(source):
    return ["latest", "history"] if source.startswith("rss_") else CAPABILITIES.get(source, [])


def image_exclusions():
    providers = [s.strip() for s in os.getenv("IMAGE_EXCLUDED_PROVIDERS", "").split(',') if s.strip()]
    hosts = [s.strip().lower() for s in os.getenv("IMAGE_EXCLUDED_HOSTS", "p.ananas.chaoxing.com").split(',') if s.strip()]
    pattern = r'^https?://(' + '|'.join(re.escape(h) for h in hosts) + r')(:[0-9]+)?/' if hosts else 'a^'
    return providers, pattern


def image_allowed(provider, url):
    providers, pattern = image_exclusions()
    return provider not in providers and re.search(pattern, url, re.I) is None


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
    if operation not in capabilities(source):
        raise ValueError("Unsupported source operation")
    cursor = cursor or {}
    if source.startswith("rss_"):
        from . import rss
        return rss.fetch(source, config, cursor, h)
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
        mode = config.get("query_mode", "auto")
        query = " OR ".join(("cat:" if mode == "categories" or (mode == "auto" and re.fullmatch(r"[a-z-]+\.[A-Z]+", t)) else "all:") + t for t in topics)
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
    provider = cursor.get("provider") or random.choice(("snake", "snakemobile"))
    category = config.get("topics", "").strip()
    how = config.get("category_how", "")
    params = {"order": "random", "seed": cursor.get("seed", int(time.time() * 1000)),
              "no": cursor.get("no", 99999999), "id": "", "catehow": how, "catewhat": category}
    response = get(h, f"https://api.nguaduot.cn/{provider}/v4", params=params,
                   headers={"Timeline-Client": os.getenv("TIMELINE_CLIENT_KEY", "timelineweb"),
                            "Timeline-Device": device, "Timeline-User": "", "Timeline-Pwd": ""}).json()
    require_gallery_success(response)
    rows = response["data"]
    number = min((r["no"] for r in rows if "no" in r), default=1) - 1
    next_cursor, exhausted = {"seed": params["seed"], "no": number, "provider": provider}, not rows or number < 1
    for row in rows:
        for field in ("thumburl", "imgurl"):
            row[field] = decode_url(row.get(field), row.get("rawprovider") or provider)
    data = [item(source, r["id"], "image", r.get("title") or (r.get("topic") or "").strip(",").replace(",,", " · ") or "A moment outside",
                 r.get("srcurl") or "https://gallery.timeline.ink/rand", r.get("story") or "", r.get("copyright") or "", None,
                 image=r["thumburl"], original=r.get("imgurl"), image_version=3, width=r["width"], height=r["height"],
                 external_id=r["id"], image_provider=r.get("rawprovider") or provider) for r in rows if not r.get("extend") and r.get("thumburl") and image_allowed(r.get("rawprovider") or provider, r["thumburl"])]
    for row in data:
        if row["url"] == "https://gallery.timeline.ink/rand":
            row["url"] += "#" + str(row["external_id"])
    return data, next_cursor, exhausted


def decode_url(url, provider):
    """Match the gallery's decryptUrl; ordinary filenames pass through unchanged."""
    if not url or not provider:
        return url
    path, sep, query = url.partition('?')
    prefix, slash, filename = path.rpartition('/')
    stem, dot, extension = filename.partition('.')
    if len(stem) < 32:
        return url
    try:
        key = (provider * 16)[-16:].encode()
        iv = hashlib.md5(key).hexdigest()[8:24].encode()
        decoder = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        decoded = (decoder.update(bytes.fromhex(stem[:32])) + decoder.finalize()).rstrip(b'\0').decode()
        if not decoded:
            return url
        return prefix + slash + decoded + stem[32:] + dot + extension + sep + query
    except (ValueError, UnicodeDecodeError):
        return url


class GalleryError(ValueError):
    pass


def require_gallery_success(response):
    if response.get("status") != 1:
        raise GalleryError("Timeline API rejected the request; check service authorization and configuration")


@lru_cache(maxsize=2)
def choices(source):
    # Catalogs are read-only metadata, cached until process restart.
    with client() as h:
        if source == "wallpaper":
            response = get(h, "https://api.nguaduot.cn/snake/cate/v2").json()
            require_gallery_success(response)
            return {kind: [{"id": r["id"], "name": r["name"]} for r in response["data"] if r["version"] == kind]
                    for kind in ("how", "what")}
        page = get(h, "https://arxiv.org/category_taxonomy").text
        rows = re.findall(r'<h4[^>]*>\s*([\w.-]+)\s*<span>\((.*?)\)</span>\s*</h4>', page, re.S)
        if not rows:
            raise ValueError("arXiv category catalog unavailable")
        return {"categories": [{"id": key, "name": html.unescape(name)} for key, name in rows]}


def content_hash(data):
    return hashlib.sha256(json.dumps({k: data.get(k) for k in ("title", "text", "author")}, sort_keys=True).encode()).hexdigest()
