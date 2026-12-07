"""Durable, coalesced indexing work and bounded search sessions."""

from contextlib import contextmanager
import hashlib
from uuid import UUID

from psycopg.types.json import Jsonb
from . import database as db, feed
from ..domain.contracts import ApplicationError, FeedFilter


def key(item):
    return hashlib.sha256(item.encode()).hexdigest()


@contextmanager
def lock():
    with db.connect() as c:
        c.autocommit = True
        acquired = c.execute("SELECT pg_try_advisory_lock(730515) ok").fetchone()["ok"]
        try:
            yield acquired
        finally:
            if acquired:
                c.execute("SELECT pg_advisory_unlock(730515)")


def initialized():
    with db.connect() as c:
        return c.execute("SELECT initialized FROM search_state").fetchone()[
            "initialized"
        ]


def reset():
    with db.connect() as c:
        c.execute("UPDATE search_state SET initialized=false")


def seed():
    with db.connect() as c:
        c.execute("""INSERT INTO search_pending(item) SELECT id FROM items
          ON CONFLICT(item) DO UPDATE SET revision=nextval('search_revision'),changed=clock_timestamp()""")
        c.execute("UPDATE search_state SET initialized=true")


def pending():
    with db.connect() as c:
        return c.execute("SELECT count(*) n FROM search_pending").fetchone()["n"]


def batch(limit=100):
    with db.connect() as c:
        jobs = c.execute(
            "SELECT item,revision FROM search_pending ORDER BY changed,item LIMIT %s",
            (limit,),
        ).fetchall()
        rows = c.execute(
            """SELECT i.*,s.kind,s.config,a.result,rt.score rating,COALESCE(p.ready,true) ready
          FROM items i JOIN sources s ON s.id=i.source
          LEFT JOIN item_analysis a ON a.item=i.id LEFT JOIN ratings rt ON rt.item=i.id
          LEFT JOIN publications p ON p.item=i.id WHERE i.id=ANY(%s)""",
            ([j["item"] for j in jobs],),
        ).fetchall()
    return jobs, rows


def document(row):
    data, result = row["data"], row["result"] or {}
    text = data.get("text", "")
    # Each nested attribute stays below the engine's position limit; one item remains one document.
    body = {
        f"p{n // 6000:05}": text[max(0, n - 200) : n + 6000]
        for n in range(0, len(text), 6000)
    }
    return {
        "id": key(row["id"]),
        "item": row["id"],
        "title": data.get("title", ""),
        "body": body,
        "summary": " ".join(result.get("summary") or []),
        "source": row["kind"],
        "image_provider": data.get("image_provider", ""),
        "image": data.get("image", "") or "",
        "saved": row["saved"],
        "visible": bool(
            row["config"]["enabled"] and row["ready"] and not row["disliked"]
        ),
        "quality": result.get("quality"),
        "rating": row["rating"],
        "dated": row["published"] is not None,
        "published": row["published"].timestamp() if row["published"] else 0,
    }


def acknowledge(jobs):
    with db.connect() as c:
        for job in jobs:
            c.execute(
                "DELETE FROM search_pending WHERE item=%s AND revision=%s",
                (job["item"], job["revision"]),
            )


def session(hits, filters, saved, capped):
    with db.connect() as c:
        c.execute("DELETE FROM search_sessions WHERE created<now()-interval '1 hour'")
        return str(
            c.execute(
                "INSERT INTO search_sessions(filters,saved,hits,capped) VALUES(%s,%s,%s,%s) RETURNING id",
                (Jsonb(filters.model_dump()), saved, Jsonb(hits), capped),
            ).fetchone()["id"]
        )


def page(cursor, exclusions):
    try:
        sid, raw = cursor.split(":")
        sid, offset = UUID(sid), int(raw)
        if offset < 0 or offset % 20:
            raise ValueError()
    except (ValueError, TypeError):
        raise ApplicationError(400, "Invalid search cursor") from None
    with db.connect() as c:
        row = c.execute(
            "SELECT * FROM search_sessions WHERE id=%s AND created>now()-interval '1 hour'",
            (sid,),
        ).fetchone()
        if not row:
            raise ApplicationError(410, "Search expired; search again")
        if offset > len(row["hits"]):
            raise ApplicationError(400, "Invalid search offset")
        hits = row["hits"][offset : offset + 20]
        current = {
            r["id"]: r
            for r in feed.annotations(
                c,
                ids=[h["id"] for h in hits],
                saved=row["saved"],
                exclusions=exclusions,
                filters=FeedFilter.model_validate(row["filters"]),
            )
        }
    return {
        "items": [
            {**current[h["id"]], "excerpt": h["excerpt"]}
            for h in hits
            if h["id"] in current
        ],
        "cursor": f"{sid}:{offset + 20}" if offset + 20 < len(row["hits"]) else None,
        "capped": row["capped"],
        "window_count": len(row["hits"]),
        "indexing": pending() > 0,
    }
