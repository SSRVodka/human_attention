import base64
import json
import os
import random
from collections import defaultdict

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import db, models, sources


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


def mix(rows, seed, previous=None):
    """Randomize within days, avoiding the preceding source whenever possible."""
    rng = random.Random(str(seed))
    days = defaultdict(lambda: defaultdict(list))
    for row in rows:
        days[row['collection_day']][row['source']].append(row)
    result = []
    for day in sorted(days, key=lambda d: str(d or ''), reverse=True):
        groups = days[day]
        for group in groups.values():
            rng.shuffle(group)
        last = previous['source'] if previous and str(previous['collection_day'] or '') == str(day or '') else None
        while groups:
            choices = [source for source in groups if source != last] or list(groups)
            source = rng.choice(choices)
            result.append(groups[source].pop())
            last = source
            if not groups[source]:
                del groups[source]
    return result


def page(cursor=None):
    model = models.identity()
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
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
        rows = c.execute("""WITH candidates AS (SELECT i.*,e.result,
          row_number() OVER(PARTITION BY i.collection_day,i.source ORDER BY md5(i.id || %s)) rank
          FROM items i JOIN sources s ON s.id=i.source
          LEFT JOIN collection_runs cr ON cr.id=i.batch
          LEFT JOIN collection_requests cq ON cq.request=cr.request
          LEFT JOIN evaluations e ON e.item=i.id AND e.hash=i.hash AND e.profile=i.profile AND e.model=%s
          WHERE (s.config->>'enabled')::boolean AND i.profile=s.version AND NOT i.disliked
          AND (cq.request IS NULL OR cq.released IS NOT NULL)
          AND (i.source<>'wallpaper' OR (COALESCE(i.data->>'image_provider','')<>ALL(%s)
               AND COALESCE(i.data->>'image','') !~* %s))
          AND NOT EXISTS(SELECT 1 FROM deliveries d WHERE d.session=%s AND d.item=i.id)
          AND (%s='off' OR i.data->>'kind'='image' OR (e.result->>'relevance')::float >= %s)
          ) SELECT * FROM candidates WHERE rank<=21
          ORDER BY collection_day DESC NULLS LAST,source,rank
          LIMIT (SELECT 21*count(*) FROM sources)""", (str(session), model, *sources.image_exclusions(), session, model, float(os.getenv("AI_THRESHOLD", ".5")))).fetchall()
        previous = None
        if position:
            payload = c.execute('SELECT payload FROM pages WHERE session=%s AND position=%s', (session, position - 1)).fetchone()['payload']
            if payload['items']:
                previous = payload['items'][-1]
        picked = mix(rows, f'{session}:{position}', previous)[:20]
        for row in picked:
            c.execute("INSERT INTO deliveries(session,item) VALUES(%s,%s)", (session, row["id"]))
        cards = [card(r) for r in picked]
        payload = {"items": cards, "cursor": encode(session, position + 1), "ai": model, "exhausted": len(rows) <= 20, "watermark": c.execute("SELECT clock_timestamp() t").fetchone()["t"].isoformat()}
        # Empty responses stay retryable as the worker may replenish this same page.
        if cards:
            c.execute("INSERT INTO pages VALUES(%s,%s,%s)", (session, position, Jsonb(payload)))
        else:
            payload["cursor"] = encode(session, position)
        return payload


def card(row):
    return {**row['data'], 'saved': row['saved'], 'evaluation': row['result'],
            'collection_day': str(row['collection_day']) if row['collection_day'] else None,
            'batch': row['batch'], 'viewed': row['seen'] is not None}


def updates(since):
    model = models.identity()
    with db.connect() as c:
        c.execute('SELECT pg_advisory_xact_lock(730510)')
        stamp = c.execute('SELECT clock_timestamp() t').fetchone()['t']
        rows = c.execute("""SELECT i.*,e.result FROM items i JOIN sources s ON s.id=i.source
          LEFT JOIN collection_runs cr ON cr.id=i.batch
          LEFT JOIN collection_requests cq ON cq.request=cr.request
          LEFT JOIN evaluations e ON e.item=i.id AND e.hash=i.hash AND e.profile=i.profile AND e.model=%s
          WHERE (s.config->>'enabled')::boolean AND i.profile=s.version AND NOT i.disliked
          AND (cq.request IS NULL OR cq.released IS NOT NULL)
          AND (i.source<>'wallpaper' OR (COALESCE(i.data->>'image_provider','')<>ALL(%s)
               AND COALESCE(i.data->>'image','') !~* %s))
          AND (i.admitted>=%s OR e.completed>=%s OR cq.released>=%s)
          AND (%s='off' OR i.data->>'kind'='image' OR (e.result->>'relevance')::float >= %s)
          ORDER BY i.collection_day DESC NULLS LAST,i.batch DESC NULLS LAST,i.id""",
          (model, *sources.image_exclusions(), since, since, since, model, float(os.getenv('AI_THRESHOLD', '.5')))).fetchall()
        return {'items': [card(r) for r in rows], 'watermark': stamp.isoformat()}
