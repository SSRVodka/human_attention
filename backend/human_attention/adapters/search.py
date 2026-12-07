"""Meilisearch HTTP boundary. The database owns indexing retries."""

import json
import logging
import time
import httpx
from .. import config
from ..observability import event

log = logging.getLogger(__name__)

INDEX = "attention"
SETTINGS = {
    "searchableAttributes": ["title", "summary", "body"],
    "filterableAttributes": [
        "source",
        "saved",
        "visible",
        "quality",
        "rating",
        "image_provider",
    ],
    "sortableAttributes": ["dated", "published", "item"],
    "rankingRules": ["sort", "words", "typo", "proximity", "attribute", "exactness"],
    "pagination": {"maxTotalHits": 1000},
}


def client():
    url = config.get("MEILISEARCH_URL", "http://127.0.0.1:7700")
    return httpx.Client(
        base_url=url,
        timeout=30,
        headers={"Authorization": "Bearer " + config.get("MEILISEARCH_KEY", "")},
    )


def request(h, method, path, **kwargs):
    r = h.request(method, path, **kwargs)
    r.raise_for_status()
    return r.json()


def wait(h, task):
    deadline = time.monotonic() + 120
    while True:
        result = request(h, "GET", f"/tasks/{task['taskUid']}")
        if result["status"] == "succeeded":
            event(
                log,
                "search_task_completed",
                level=logging.DEBUG,
                task_id=task["taskUid"],
            )
            return
        if result["status"] in ("failed", "canceled"):
            event(
                log,
                "search_task_failed",
                level=logging.WARNING,
                limited=True,
                task_id=task["taskUid"],
                code=(result.get("error") or {}).get("code", "unknown"),
            )
            raise RuntimeError("Search indexing task failed")
        if time.monotonic() > deadline:
            raise TimeoutError("Search indexing task pending")
        time.sleep(0.2)


def ensure(h, initialized):
    r = h.get(f"/indexes/{INDEX}")
    if r.status_code == 404:
        wait(h, request(h, "POST", "/indexes", json={"uid": INDEX, "primaryKey": "id"}))
        initialized = False
    else:
        r.raise_for_status()
    if not initialized:
        wait(h, request(h, "PATCH", f"/indexes/{INDEX}/settings", json=SETTINGS))
    return not initialized


def write(h, documents, deleted):
    if documents:
        wait(h, request(h, "PUT", f"/indexes/{INDEX}/documents", json=documents))
    if deleted:
        wait(
            h,
            request(
                h, "POST", f"/indexes/{INDEX}/documents/delete-batch", json=deleted
            ),
        )


def search(h, query, filters, saved, excluded):
    conditions = ["saved = true" if saved else "visible = true"]
    if filters.sources:
        conditions.append("source IN " + json.dumps(filters.sources))
    if not saved and excluded:
        conditions.append(
            "NOT (source = wallpaper AND image_provider IN "
            + json.dumps(excluded)
            + ")"
        )
    quality = f"quality >= {filters.minimum}"
    conditions.append(
        f"({quality} OR quality IS NULL)" if filters.unscored else quality
    )
    if filters.rating:
        conditions.append(f"(rating >= {filters.rating} OR rating IS NULL)")
    return request(
        h,
        "POST",
        f"/indexes/{INDEX}/search",
        json={
            "q": query,
            "matchingStrategy": "all",
            "limit": 1000,
            "filter": conditions,
            "sort": ["dated:desc", "published:desc", "item:asc"],
            "attributesToRetrieve": ["item"],
            "attributesToHighlight": ["title", "summary", "body"],
            "attributesToCrop": ["title:30", "summary:30", "body:30"],
            "highlightPreTag": "\ue000",
            "highlightPostTag": "\ue001",
        },
    )
