import base64
import json
import os

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import db, models


def encode(session, position):
    return base64.urlsafe_b64encode(json.dumps([str(session), position]).encode()).decode().rstrip("=")


def decode(cursor):
    try:
        from uuid import UUID
        session, position = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if type(position) is not int or position < 0:
            raise ValueError()
        return UUID(session), position
    except (ValueError, TypeError, json.JSONDecodeError):
        raise HTTPException(400, "Invalid feed cursor")


def select(rows, limit=20):
    chosen = []
    remaining = list(rows)
    images = 0
    while remaining and len(chosen) < limit:
        text_available = any(r["data"]["kind"] != "image" for r in remaining)
        allowed = [r for r in remaining if not (images >= 4 and text_available and r["data"]["kind"] == "image")]
        if len(chosen) >= 3 and len({r["source"] for r in chosen[-3:]}) == 1:
            alternatives = [r for r in allowed if r["source"] != chosen[-1]["source"]]
            allowed = alternatives or allowed
        row = allowed[0]
        remaining.remove(row)
        chosen.append(row)
        images += row["data"]["kind"] == "image"
    return chosen


def page(cursor=None):
    model = models.identity()
    with db.connect() as c:
        c.execute("DELETE FROM sessions WHERE created<now()-interval '24 hours'")
        if cursor:
            session, position = decode(cursor)
        else:
            session = c.execute("INSERT INTO sessions DEFAULT VALUES RETURNING id").fetchone()["id"]
            position = 0
        if not c.execute("SELECT id FROM sessions WHERE id=%s FOR UPDATE", (session,)).fetchone():
            raise HTTPException(410, "Session expired. Refresh the feed.")
        existing = c.execute("SELECT payload FROM pages WHERE session=%s AND position=%s", (session, position)).fetchone()
        if existing:
            return existing["payload"]
        if position and not c.execute("SELECT 1 FROM pages WHERE session=%s AND position=%s", (session, position - 1)).fetchone():
            raise HTTPException(400, "Cursor is ahead of this session")
        rows = c.execute("""SELECT i.*,e.result FROM items i JOIN sources s ON s.id=i.source
          LEFT JOIN evaluations e ON e.item=i.id AND e.hash=i.hash AND e.profile=i.profile AND e.model=%s
          WHERE (s.config->>'enabled')::boolean AND i.profile=s.version AND NOT i.disliked
          AND (i.seen IS NULL OR i.seen<now()-interval '30 days')
          AND NOT EXISTS(SELECT 1 FROM deliveries d WHERE d.session=%s AND d.item=i.id)
          AND (%s='off' OR i.data->>'kind'='image' OR (e.result->>'relevance')::float >= %s)
          ORDER BY CASE WHEN NOT i.discovery AND i.published>=now()-interval '72 hours' THEN 0
             WHEN NOT i.discovery THEN 1 ELSE 2 END,
          COALESCE((e.result->>'relevance')::float,0) DESC,
          CASE WHEN NOT i.discovery THEN i.published END DESC NULLS LAST,
          CASE WHEN i.source='github' THEN (i.data->>'stars')::int END DESC NULLS LAST,
          i.fetched DESC,i.id LIMIT 600""", (model, session, model, float(os.getenv("AI_THRESHOLD", ".5")))).fetchall()
        picked = select(rows)
        for row in picked:
            c.execute("INSERT INTO deliveries(session,item) VALUES(%s,%s)", (session, row["id"]))
        if len(rows) - len(picked) < 60:
            # A failed job keeps its backoff. Refill request coalesces on the job primary key.
            c.execute("""UPDATE jobs j SET due=least(due,now()) FROM sources s WHERE j.source=s.id
              AND j.operation<>'latest' AND NOT j.exhausted AND j.attempts=0
              AND (s.config->>'enabled')::boolean""")
        cards = [{**r["data"], "saved": r["saved"], "evaluation": r["result"]} for r in picked]
        payload = {"items": cards, "cursor": encode(session, position + 1), "ai": model, "exhausted": not cards}
        # Empty responses stay retryable as the worker may replenish this same page.
        if cards:
            c.execute("INSERT INTO pages VALUES(%s,%s,%s)", (session, position, Jsonb(payload)))
        else:
            payload["cursor"] = encode(session, position)
        return payload
