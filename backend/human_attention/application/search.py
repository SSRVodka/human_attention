import re
import time
import logging
import httpx

from ..adapters import search as engine, sources
from ..persistence import search as store
from ..domain.contracts import ApplicationError
from ..observability import event, failure, recovered

log = logging.getLogger(__name__)


def sync_once(h, rebuild=False):
    with store.lock() as acquired:
        if not acquired:
            return None
        start = time.monotonic()
        if rebuild:
            store.reset()
            r = h.get(f"/indexes/{engine.INDEX}")
            if r.status_code != 404:
                r.raise_for_status()
                engine.wait(h, engine.request(h, "DELETE", f"/indexes/{engine.INDEX}"))
            event(log, "search_rebuild_started")
        if engine.ensure(h, store.initialized()):
            store.seed()
            event(log, "search_index_initialized", pending=store.pending())
        jobs, rows = store.batch()
        if not jobs:
            return False
        present = {r["id"] for r in rows}
        docs = [store.document(r) for r in rows]
        deleted = [store.key(j["item"]) for j in jobs if j["item"] not in present]
        engine.write(h, docs, deleted)
        store.acknowledge(jobs)
        for row in rows:
            event(
                log,
                "search_item_indexed",
                level=logging.DEBUG,
                item=row["id"],
                run=row["batch"],
            )
        event(
            log,
            "search_batch_completed",
            upserted=len(docs),
            deleted=len(deleted),
            pending=store.pending(),
            elapsed_ms=round((time.monotonic() - start) * 1000),
        )
        return True


def excerpt(value):
    if isinstance(value, dict):
        parts = [excerpt(v) for v in value.values()]
        return next((v for v in parts if "\ue000" in v), parts[0] if parts else "")
    return str(value or "")[:2000]


def query(body):
    if body.cursor:
        return store.page(body.cursor, sources.image_exclusions())
    text = body.query.strip()
    if not text:
        return {
            "items": [],
            "cursor": None,
            "capped": False,
            "indexing": store.pending() > 0,
        }
    # Conservatively count individual CJK/other Unicode characters as terms.
    if len(re.findall(r"[A-Za-z0-9]+|[^\W_]", text)) > 10:
        raise ApplicationError(400, "Use up to 10 words or Chinese characters")
    try:
        with engine.client() as h:
            result = engine.search(
                h, text, body.filters, body.saved, sources.image_exclusions()[0]
            )
    except (httpx.HTTPError, RuntimeError) as exc:
        failure(log, "search_unavailable", exc)
        raise ApplicationError(503, "Search unavailable; retry shortly") from None
    recovered(log, "search_unavailable")
    hits = [
        {"id": r["item"], "excerpt": excerpt(r.get("_formatted", {}))}
        for r in result["hits"]
    ]
    sid = store.session(hits, body.filters, body.saved, len(hits) >= 1000)
    return store.page(sid + ":0", sources.image_exclusions())
