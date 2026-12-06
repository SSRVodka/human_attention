from ... import config as runtime
import re
import httpx
from time import monotonic
from html import unescape
from urllib.parse import urljoin, urlsplit


def preview_url(value, base=""):
    if not isinstance(value, str) or not value.strip():
        return None
    url = urljoin(base, unescape(value.strip()))
    parsed = urlsplit(url)
    return url if parsed.scheme in ("https", "http") and parsed.hostname else None


def omit_denied_previews(items, client):
    # Leave time for collection to finish within its lease, even on slow hosts.
    deadline = monotonic() + 20
    denied = {}
    for row in items:
        url = getattr(row, "image", None)
        if row.kind != "article" or not url:
            continue
        if url not in denied:
            remaining = deadline - monotonic()
            if remaining <= 0:
                continue
            try:
                with client.stream("GET", url, timeout=min(3, remaining)) as response:
                    denied[url] = response.status_code in (401, 403)
            except httpx.RequestError:
                denied[url] = False
        if denied.get(url):
            row.image = None


def image_exclusions():
    providers = [
        s.strip()
        for s in runtime.get("IMAGE_EXCLUDED_PROVIDERS", "").split(",")
        if s.strip()
    ]
    hosts = [
        s.strip().lower()
        for s in runtime.get("IMAGE_EXCLUDED_HOSTS", "p.ananas.chaoxing.com").split(",")
        if s.strip()
    ]
    pattern = (
        r"^https?://(" + "|".join(re.escape(h) for h in hosts) + r")(:[0-9]+)?/"
        if hosts
        else "a^"
    )
    return providers, pattern


def image_allowed(provider, url):
    providers, pattern = image_exclusions()
    return provider not in providers and re.search(pattern, url, re.I) is None


def client():
    return httpx.Client(
        timeout=30,
        follow_redirects=True,
        headers={"User-Agent": "AttentionApp/0.1 personal reader"},
    )


def get(h, url, **kwargs):
    response = h.get(url, **kwargs)
    response.raise_for_status()
    return response


def item(
    source, external, kind, title, url, text="", author="", published=None, **attributes
):
    data = dict(
        id=f"{source}:{external}",
        source=source,
        kind=kind,
        title=title,
        url=url,
        text=text,
        author=author,
        published=published,
        **attributes,
    )
    return data
