import base64
import json
from datetime import date

from psycopg.types.json import Jsonb

from . import database as db
from .pipeline import busy
from ..domain.pipeline import local_day
from .. import config
from ..domain.ordering import mix
from ..domain.contracts import ApplicationError, FeedFilter


def encode(session, position, scope):
    return (
        base64.urlsafe_b64encode(json.dumps([str(session), position, scope]).encode())
        .decode()
        .rstrip("=")
    )


def decode(cursor):
    try:
        from uuid import UUID

        parts = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        session, position = parts[:2]
        scope = parts[2] if len(parts) == 3 else [None, 0, True]
        validate_scope(*scope[:3])
        if len(scope) == 4:
            FeedFilter.model_validate(scope[3])
        if type(position) is not int or position < 0:
            raise ValueError()
        return UUID(session), position, scope
    except (ValueError, TypeError, json.JSONDecodeError):
        raise ApplicationError(400, "Invalid feed cursor")


def validate_scope(day, minimum, unscored):
    if day is not None and day != "earlier":
        date.fromisoformat(day)
    if (
        type(minimum) is not int
        or not 0 <= minimum <= 100
        or type(unscored) is not bool
    ):
        raise ValueError("Invalid quality filter")


def criteria(filters):
    return (
        """(cardinality(%s::text[])=0 OR s.kind=ANY(%s))
        AND (CASE WHEN a.result->>'quality' IS NULL THEN %s
          ELSE (a.result->>'quality')::numeric >= %s END)
        AND (rt.score IS NULL OR rt.score >= %s)""",
        (
            filters.sources,
            filters.sources,
            filters.unscored,
            filters.minimum,
            filters.rating,
        ),
    )


def eligibility(exclusions, minimum=0, unscored=True, filters=None):
    extra, values = criteria(filters or FeedFilter(minimum=minimum, unscored=unscored))
    return (
        """(s.config->>'enabled')::boolean AND NOT i.disliked AND COALESCE(p.ready,true)
        AND (s.kind<>'wallpaper' OR (COALESCE(i.data->>'image_provider','')<>ALL(%s)
          AND COALESCE(i.data->>'image','') !~* %s)) AND """
        + extra,
        (*exclusions, *values),
    )


def timeline(exclusions, minimum=0, unscored=True, filters=None):
    where, params = eligibility(exclusions, minimum, unscored, filters)
    with db.connect() as c:
        rows = c.execute(
            f"""SELECT DISTINCT i.collection_day FROM items i JOIN sources s ON s.id=i.source
            LEFT JOIN publications p ON p.item=i.id LEFT JOIN item_analysis a ON a.item=i.id
            LEFT JOIN ratings rt ON rt.item=i.id
            WHERE {where} ORDER BY i.collection_day DESC NULLS LAST""",
            params,
        ).fetchall()
    return {
        "days": [
            str(r["collection_day"]) if r["collection_day"] else "earlier" for r in rows
        ]
    }


def page(
    cursor, model, exclusions, start_day=None, minimum=0, unscored=True, filters=None
):
    filters = filters or FeedFilter(minimum=minimum, unscored=unscored)
    scope = [start_day, filters.minimum, filters.unscored, filters.model_dump()]
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        phase = busy(c)
        activity = {"busy": phase != "idle", "phase": phase}
        day = str(local_day(config.get("COLLECTION_TIMEZONE", "Asia/Shanghai")))
        c.execute("DELETE FROM sessions WHERE created<now()-interval '24 hours'")
        if cursor:
            session, position, scope = decode(cursor)
        else:
            session = c.execute(
                "INSERT INTO sessions DEFAULT VALUES RETURNING id"
            ).fetchone()["id"]
            position = 0
        start_day, minimum, unscored = scope[:3]
        filters = (
            FeedFilter.model_validate(scope[3])
            if len(scope) == 4
            else FeedFilter(minimum=minimum, unscored=unscored)
        )
        where, params = eligibility(exclusions, minimum, unscored, filters)
        if not c.execute(
            "SELECT id FROM sessions WHERE id=%s FOR UPDATE", (session,)
        ).fetchone():
            raise ApplicationError(410, "Session expired. Refresh the feed.")
        existing = c.execute(
            "SELECT payload FROM pages WHERE session=%s AND position=%s",
            (session, position),
        ).fetchone()
        if existing:
            payload = existing["payload"]
            # Membership stays stable; mutable annotations are overlaid from current records.
            ids = [r["id"] for r in payload["items"]]
            current = {
                r["id"]: r
                for r in annotations(c, ids=ids, exclusions=exclusions, filters=filters)
            }
            payload["items"] = [
                current[r["id"]] for r in payload["items"] if r["id"] in current
            ]
            return {**payload, "activity": activity, "day": day}
        if (
            position
            and not c.execute(
                "SELECT 1 FROM pages WHERE session=%s AND position=%s",
                (session, position - 1),
            ).fetchone()
        ):
            raise ApplicationError(400, "Cursor is ahead of this session")
        rows = c.execute(
            f"""WITH candidates AS (SELECT i.*,a.result,a.state analysis_state,rt.score rating,
              q.request refresh_id,q.kind trigger,s.kind source_kind,
              row_number() OVER(PARTITION BY i.collection_day,i.source ORDER BY
                CASE WHEN s.kind IN ('arxiv','github') THEN i.published END DESC NULLS LAST, md5(i.id || %s)) rank
              FROM items i JOIN sources s ON s.id=i.source
              LEFT JOIN publications p ON p.item=i.id LEFT JOIN item_analysis a ON a.item=i.id
              LEFT JOIN ratings rt ON rt.item=i.id LEFT JOIN collection_runs r ON r.id=i.batch
              LEFT JOIN collection_requests q ON q.request=r.request
              WHERE {where}
              AND (%s::text IS NULL OR i.collection_day IS NULL OR i.collection_day<=%s::date)
              AND NOT EXISTS(SELECT 1 FROM deliveries d WHERE d.session=%s AND d.item=i.id))
              SELECT * FROM candidates WHERE rank<=21 ORDER BY collection_day DESC NULLS LAST,source,rank
              LIMIT (SELECT 21*count(*) FROM sources)""",
            (
                str(session),
                *params,
                start_day,
                None if start_day == "earlier" else start_day,
                session,
            ),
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
            "activity": activity,
            "day": day,
            "cursor": encode(session, position + 1, scope),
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
            payload["cursor"] = encode(session, position, scope)
        return payload


def card(row):
    from ..domain.pipeline import local_day
    from .. import config
    from ..domain.pipeline import category

    legacy = row["collection_day"] != local_day(
        config.get("COLLECTION_TIMEZONE", "Asia/Shanghai")
    )
    return {
        **row["data"],
        "source_kind": row.get("source_kind", row["source"]),
        "saved": row["saved"],
        "disliked": row["disliked"],
        "evaluation": row.get("result"),
        "analysis_state": row.get("analysis_state"),
        "rating": row.get("rating"),
        "category": row["data"].get("category")
        or category(row.get("source_kind", row["source"])),
        "legacy": legacy,
        "can_analyze": config.ai_module("general")["mode"] == "general",
        "collection_day": str(row["collection_day"]) if row["collection_day"] else None,
        "batch": row["batch"],
        "refresh_id": row.get("refresh_id"),
        "viewed": row["seen"] is not None,
    }


def annotations(
    c, ids=None, since=None, saved=False, exclusions=([], "(?!)"), filters=None
):
    rows = c.execute(
        """SELECT i.*,a.result,a.state analysis_state,rt.score rating,q.request refresh_id,q.kind trigger,
          s.kind source_kind FROM items i JOIN sources s ON s.id=i.source
          LEFT JOIN publications p ON p.item=i.id LEFT JOIN item_analysis a ON a.item=i.id
          LEFT JOIN ratings rt ON rt.item=i.id LEFT JOIN collection_runs r ON r.id=i.batch
          LEFT JOIN collection_requests q ON q.request=r.request
          WHERE (%s::text[] IS NULL OR i.id=ANY(%s)) AND (NOT %s OR i.saved)
          AND (%s OR ((s.config->>'enabled')::boolean AND NOT i.disliked AND COALESCE(p.ready,true)))
          AND (%s OR s.kind<>'wallpaper' OR (COALESCE(i.data->>'image_provider','')<>ALL(%s)
            AND COALESCE(i.data->>'image','') !~* %s))
          AND (%s::timestamptz IS NULL OR GREATEST(i.admitted,p.changed,a.changed,rt.changed)>=%s)
          ORDER BY i.collection_day DESC NULLS LAST,i.batch DESC NULLS LAST,i.id""",
        (ids, ids, saved, saved, saved, *exclusions, since, since),
    ).fetchall()
    cards = [card(r) for r in rows]
    return [r for r in cards if filters is None or filters.matches(r)]


def updates(since, model, exclusions):
    from .pipeline import busy
    from ..domain.pipeline import local_day
    from .. import config

    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        phase = busy(c)
        stamp = c.execute("SELECT clock_timestamp() t").fetchone()["t"]
        return {
            "items": annotations(c, since=since, exclusions=exclusions),
            "watermark": stamp.isoformat(),
            "activity": {"busy": phase != "idle", "phase": phase},
            "day": str(local_day(config.get("COLLECTION_TIMEZONE", "Asia/Shanghai"))),
        }


def feedback(item, saved, disliked, viewed):
    with db.connect() as c:
        if not c.execute(
            """UPDATE items SET saved=COALESCE(%s,saved),disliked=COALESCE(%s,disliked),
          seen=CASE WHEN %s THEN now() ELSE seen END WHERE id=%s RETURNING id""",
            (saved, disliked, viewed, item),
        ).fetchone():
            raise ApplicationError(404, "Item not found")
    return {"ok": True}


def saved(filters=None):
    with db.connect() as c:
        return {"items": annotations(c, saved=True, filters=filters)}


def single(id):
    with db.connect() as c:
        row = c.execute(
            """SELECT i.*,s.kind source_kind,a.result,a.state analysis_state,rt.score rating
            FROM items i JOIN sources s ON s.id=i.source LEFT JOIN item_analysis a ON a.item=i.id
            LEFT JOIN ratings rt ON rt.item=i.id WHERE i.id=%s""",
            (id,),
        ).fetchone()
    if row is None:
        raise ApplicationError(404, "Card is no longer available")
    return card(row)
