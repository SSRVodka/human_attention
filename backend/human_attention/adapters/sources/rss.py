"""RSS/Atom snapshots; overflow remains in the collection staging buffer."""

import calendar
import hashlib
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import feedparser
from .common import preview_url


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        if tag == "img" and not self.hidden:
            attrs = dict(attrs)
            if not any(attrs.get(d) in ("0", "1") for d in ("width", "height")):
                self.images.append(attrs.get("src"))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value):
    parser = PlainText()
    parser.feed(value or "")
    return " ".join(" ".join(parser.parts).split())


def preview(entry, base):
    candidates = [m.get("url") for m in entry.get("media_thumbnail", [])]
    candidates += [
        m.get("url")
        for m in entry.get("media_content", [])
        if m.get("medium") == "image" or m.get("type", "").startswith("image/")
    ]
    candidates += [
        m.get("href")
        for m in entry.get("enclosures", [])
        if m.get("type", "").startswith("image/")
    ]
    for text in [v.get("value", "") for v in entry.get("content", [])] + [
        entry.get("summary", "")
    ]:
        parser = PlainText()
        parser.feed(text)
        candidates.extend(parser.images)
    return next(
        (url for value in candidates if (url := preview_url(value, base))), None
    )


def fetch(source, operation, config, cursor, device, h):
    cursor = cursor or {}
    from .common import item

    headers = {
        key: cursor[field]
        for key, field in [("If-None-Match", "etag"), ("If-Modified-Since", "modified")]
        if cursor.get(field)
    }
    with h.stream("GET", config["url"], headers=headers) as response:
        if response.status_code == 304:
            return [], cursor, True
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > 5 * 1024 * 1024:
                raise ValueError("Feed exceeds 5 MiB")
        parsed = feedparser.parse(
            bytes(body), response_headers={"content-location": str(response.url)}
        )
        if not parsed.version or (parsed.bozo and not parsed.entries):
            raise ValueError("Invalid RSS/Atom feed")
        data = []
        for entry in parsed.entries:
            text = plain(
                next(
                    (v.value for v in entry.get("content", []) if v.get("value")),
                    entry.get("summary", ""),
                )
            )
            title = plain(entry.get("title", "")) or "Untitled"
            link = (
                urljoin(str(response.url), entry.get("link", ""))
                if entry.get("link")
                else ""
            )
            if urlsplit(link).scheme not in ("http", "https"):
                link = ""
            identity = (
                entry.get("id")
                or link
                or "\n".join((title, entry.get("published", ""), text))
            )
            key = hashlib.sha256(identity.encode()).hexdigest()
            stamp = entry.get("published_parsed") or entry.get("updated_parsed")
            published = (
                datetime.fromtimestamp(calendar.timegm(stamp), timezone.utc).isoformat()
                if stamp
                else None
            )
            data.append(
                item(
                    source,
                    key,
                    "article",
                    title,
                    link or config["url"].split("#")[0] + "#entry-" + key,
                    text,
                    plain(entry.get("author", ""))
                    or plain(entry.get("source", {}).get("title", ""))
                    or config["name"],
                    published,
                    source_name=config["name"],
                    image=preview(entry, link or str(response.url)),
                )
            )
        return (
            data,
            {
                "etag": response.headers.get("etag"),
                "modified": response.headers.get("last-modified"),
            },
            True,
        )
