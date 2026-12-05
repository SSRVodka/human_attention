import base64
import json

from psycopg.types.json import Jsonb

from . import database as db
from ..domain.ordering import mix
from ..domain.contracts import ApplicationError


def encode(session, position):
    return (
        base64.urlsafe_b64encode(json.dumps([str(session), position]).encode())
        .decode()
        .rstrip("=")
    )


def decode(cursor):
    try:
        from uuid import UUID

        session, position = json.loads(
            base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        )
        if type(position) is not int or position < 0:
            raise ValueError()
        return UUID(session), position
    except (ValueError, TypeError, json.JSONDecodeError):
        raise ApplicationError(400, "Invalid feed cursor")


def page(cursor, model, threshold, exclusions):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        c.execute("DELETE FROM sessions WHERE created<now()-interval '24 hours'")
        if cursor:
            session, position = decode(cursor)
        else:
            session = c.execute(
                "INSERT INTO sessions DEFAULT VALUES RETURNING id"
            ).fetchone()["id"]
            position = 0
        if not c.execute(
            "SELECT id FROM sessions WHERE id=%s FOR UPDATE", (session,)
        ).fetchone():
            raise ApplicationError(410, "Session expired. Refresh the feed.")
        existing = c.execute(
            "SELECT payload FROM pages WHERE session=%s AND position=%s",
            (session, position),
        ).fetchone()
        if existing:
            return existing["payload"]
        if (
            position
            and not c.execute(
                "SELECT 1 FROM pages WHERE session=%s AND position=%s",
                (session, position - 1),
            ).fetchone()
        ):
            raise ApplicationError(400, "Cursor is ahead of this session")
        rows = c.execute(
            """WITH candidates AS (SELECT i.*,e.result,
          row_number() OVER(PARTITION BY i.collection_day,i.source ORDER BY md5(i.id || %s)) rank
          FROM items i JOIN sources s ON s.id=i.source
          LEFT JOIN collection_runs cr ON cr.id=i.batch
          LEFT JOIN collection_requests cq ON cq.request=cr.request
          LEFT JOIN LATERAL (SELECT ev.result,max(ev.completed) OVER () completed FROM evaluations ev
            JOIN sources es ON es.id=ev.source WHERE ev.item=i.id AND ev.hash=i.hash AND ev.profile=es.version
            AND ev.model=%s AND (es.config->>'enabled')::boolean
            ORDER BY (ev.result->>'relevance')::float DESC NULLS LAST LIMIT 1) e ON true
          WHERE (s.config->>'enabled')::boolean AND NOT i.disliked
          AND (cq.request IS NULL OR cq.released IS NOT NULL)
          AND (i.source<>'wallpaper' OR (COALESCE(i.data->>'image_provider','')<>ALL(%s)
               AND COALESCE(i.data->>'image','') !~* %s))
          AND NOT EXISTS(SELECT 1 FROM deliveries d WHERE d.session=%s AND d.item=i.id)
          AND (%s='off' OR i.data->>'kind'='image' OR (e.result->>'relevance')::float >= %s)
          ) SELECT * FROM candidates WHERE rank<=21
          ORDER BY collection_day DESC NULLS LAST,source,rank
          LIMIT (SELECT 21*count(*) FROM sources)""",
            (str(session), model, *exclusions, session, model, threshold),
        ).fetchall()
        previous = None
        if position:
            payload = c.execute(
                "SELECT payload FROM pages WHERE session=%s AND position=%s",
                (session, position - 1),
            ).fetchone()["payload"]
            if payload["items"]:
                previous = payload["items"][-1]
        picked = mix(rows, f"{session}:{position}", previous)[:20]
        for row in picked:
            c.execute(
                "INSERT INTO deliveries(session,item) VALUES(%s,%s)",
                (session, row["id"]),
            )
        cards = [card(r) for r in picked]
        payload = {
            "items": cards,
            "cursor": encode(session, position + 1),
            "ai": model,
            "exhausted": len(rows) <= 20,
            "watermark": c.execute("SELECT clock_timestamp() t")
            .fetchone()["t"]
            .isoformat(),
        }
        # Empty responses stay retryable as the worker may replenish this same page.
        if cards:
            c.execute(
                "INSERT INTO pages VALUES(%s,%s,%s)",
                (session, position, Jsonb(payload)),
            )
        else:
            payload["cursor"] = encode(session, position)
        return payload


def card(row):
    return {
        **row["data"],
        "saved": row["saved"],
        "evaluation": row["result"],
        "collection_day": str(row["collection_day"]) if row["collection_day"] else None,
        "batch": row["batch"],
        "viewed": row["seen"] is not None,
    }


def updates(since, model, threshold, exclusions):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        stamp = c.execute("SELECT clock_timestamp() t").fetchone()["t"]
        rows = c.execute(
            """SELECT i.*,e.result FROM items i JOIN sources s ON s.id=i.source
          LEFT JOIN collection_runs cr ON cr.id=i.batch
          LEFT JOIN collection_requests cq ON cq.request=cr.request
          LEFT JOIN LATERAL (SELECT ev.result,max(ev.completed) OVER () completed FROM evaluations ev
            JOIN sources es ON es.id=ev.source WHERE ev.item=i.id AND ev.hash=i.hash AND ev.profile=es.version
            AND ev.model=%s AND (es.config->>'enabled')::boolean
            ORDER BY (ev.result->>'relevance')::float DESC NULLS LAST LIMIT 1) e ON true
          WHERE (s.config->>'enabled')::boolean AND NOT i.disliked
          AND (cq.request IS NULL OR cq.released IS NOT NULL)
          AND (i.source<>'wallpaper' OR (COALESCE(i.data->>'image_provider','')<>ALL(%s)
               AND COALESCE(i.data->>'image','') !~* %s))
          AND (i.admitted>=%s OR e.completed>=%s OR cq.released>=%s)
          AND (%s='off' OR i.data->>'kind'='image' OR (e.result->>'relevance')::float >= %s)
          ORDER BY i.collection_day DESC NULLS LAST,i.batch DESC NULLS LAST,i.id""",
            (model, *exclusions, since, since, since, model, threshold),
        ).fetchall()
        return {"items": [card(r) for r in rows], "watermark": stamp.isoformat()}


def feedback(item, saved, disliked, viewed):
    with db.connect() as c:
        if not c.execute(
            """UPDATE items SET saved=COALESCE(%s,saved),disliked=COALESCE(%s,disliked),
          seen=CASE WHEN %s THEN now() ELSE seen END WHERE id=%s RETURNING id""",
            (saved, disliked, viewed, item),
        ).fetchone():
            raise ApplicationError(404, "Item not found")
    return {"ok": True}


def saved():
    with db.connect() as c:
        return {
            "items": [
                {
                    **r["data"],
                    "saved": True,
                    "collection_day": str(r["collection_day"])
                    if r["collection_day"]
                    else None,
                }
                for r in c.execute(
                    "SELECT data,collection_day FROM items WHERE saved ORDER BY fetched DESC LIMIT 500"
                )
            ]
        }
