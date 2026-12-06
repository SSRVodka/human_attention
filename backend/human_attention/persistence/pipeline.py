"""Durable stages and atomic activity gates; all network work stays outside."""

from uuid import uuid4
from psycopg.types.json import Jsonb
from . import database as db
from ..domain.pipeline import needs_analysis
from ..domain.contracts import ApplicationError


def advance(c):
    from .. import config
    from ..domain.pipeline import local_day
    from . import budgets

    budgets.redistribute(c, local_day(config.get("COLLECTION_TIMEZONE", "Asia/Shanghai")))
    c.execute("""UPDATE collection_runs r SET state='expired',lease=NULL FROM pipeline_runs p
      WHERE r.request=p.request AND p.deadline<=now() AND r.state='pending'""")
    c.execute("""UPDATE analysis_jobs SET state='failed',error='Analysis deadline exceeded',lease=NULL,
      changed=clock_timestamp() WHERE state='pending' AND (deadline<=now() OR
      (attempts>=(context->>'attempts')::int AND lease_until<=now()))""")
    c.execute("""UPDATE discovery_jobs d SET state='failed',error='Discovery deadline exceeded',lease=NULL
      FROM pipeline_runs p WHERE d.request=p.request AND p.deadline<=now() AND d.state='pending'""")
    c.execute("""UPDATE publications p SET ready=true,changed=clock_timestamp() FROM items i
      WHERE p.item=i.id AND NOT p.ready AND NOT EXISTS(
        SELECT 1 FROM analysis_jobs a JOIN items other ON other.id=a.item
        WHERE other.batch=i.batch AND a.state='pending')""")
    c.execute("""UPDATE collection_requests q SET released=clock_timestamp() WHERE released IS NULL
      AND NOT EXISTS(SELECT 1 FROM collection_runs r WHERE r.request=q.request AND r.state='pending')
      AND NOT EXISTS(SELECT 1 FROM analysis_jobs a WHERE a.request=q.request AND a.state='pending')""")
    c.execute("""INSERT INTO discovery_jobs(request)
      SELECT p.request FROM pipeline_runs p JOIN collection_requests q ON q.request=p.request
      WHERE NOT p.done AND q.kind='scheduled' AND q.released IS NOT NULL AND p.deadline>now()
      AND p.context->>'mode'='general' AND (p.context->>'search_calls')::int>0
      AND EXISTS(SELECT 1 FROM analysis_jobs a WHERE a.request=p.request AND a.state='complete')
      ON CONFLICT DO NOTHING""")
    c.execute("""UPDATE pipeline_runs p SET done=true FROM collection_requests q
      WHERE q.request=p.request AND q.released IS NOT NULL
      AND NOT EXISTS(SELECT 1 FROM discovery_jobs d WHERE d.request=p.request AND d.state='pending')""")


def busy(c):
    advance(c)
    if c.execute(
        "SELECT 1 FROM collection_runs WHERE state='pending' LIMIT 1"
    ).fetchone():
        return "collecting"
    if c.execute(
        "SELECT 1 FROM analysis_jobs WHERE state='pending' LIMIT 1"
    ).fetchone():
        return "analyzing"
    if c.execute(
        "SELECT 1 FROM discovery_jobs WHERE state='pending' LIMIT 1"
    ).fetchone():
        return "discovering"
    return "idle"


def activity():
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        phase = busy(c)
        return {"busy": phase != "idle", "phase": phase}


def prepare(c, run):
    pipeline = c.execute(
        "SELECT context,deadline FROM pipeline_runs WHERE request=%s", (run["request"],)
    ).fetchone()
    if not pipeline:
        return
    ctx = pipeline["context"]
    rows = c.execute(
        """SELECT i.*,s.kind,s.config FROM items i JOIN sources s ON s.id=i.source
      WHERE i.batch=%s AND NOT EXISTS(SELECT 1 FROM publications p WHERE p.item=i.id)""",
        (run["id"],),
    ).fetchall()
    for row in rows:
        analyze = needs_analysis(ctx["mode"], row["kind"]) and (
            run["kind"] == "scheduled" or ctx["mode"] == "openjev"
        )
        c.execute(
            "INSERT INTO publications(item,ready) VALUES(%s,%s)",
            (row["id"], run["kind"] == "manual" or not analyze),
        )
        if analyze:
            enqueue(c, row, ctx, run["request"], pipeline["deadline"])


def enqueue(c, row, context, request, deadline):
    data = {
        **row["data"],
        "interests": row["config"].get("topics")
        or row["config"].get("name", "Subscribed content"),
        "hash": row["hash"],
    }
    c.execute(
        """INSERT INTO analysis_jobs(item,request,context,input,deadline)
      VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (row["id"], request, Jsonb(context), Jsonb(data), deadline),
    )
    c.execute(
        "UPDATE publications SET changed=clock_timestamp() WHERE item=%s", (row["id"],)
    )


def request_analysis(item, day, context):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        row = c.execute(
            """SELECT i.*,s.config,s.kind,q.kind trigger,p.ready FROM items i
          JOIN sources s ON s.id=i.source JOIN publications p ON p.item=i.id
          JOIN collection_runs r ON r.id=i.batch JOIN collection_requests q ON q.request=r.request
          WHERE i.id=%s""",
            (item,),
        ).fetchone()
        if not row:
            raise ApplicationError(404, "Analyzable item not found")
        existing = c.execute(
            "SELECT state FROM analysis_jobs WHERE item=%s", (item,)
        ).fetchone()
        if existing:
            return {"state": existing["state"]}
        if (
            context["mode"] != "general"
            or not needs_analysis("general", row["kind"])
            or row["collection_day"] != day
            or row["trigger"] != "manual"
            or not row["ready"]
        ):
            raise ApplicationError(
                409,
                "Analysis is available for today's manually collected news and literature",
            )
        deadline = c.execute("SELECT now()+interval '15 minutes' t").fetchone()["t"]
        enqueue(c, row, context, None, deadline)
        return {"state": "pending"}


def claim_analysis():
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        advance(c)
        first = c.execute("""SELECT * FROM analysis_jobs WHERE state='pending' AND due<=now()
          AND (lease IS NULL OR lease_until<=now()) ORDER BY due,item LIMIT 1 FOR UPDATE""").fetchone()
        if not first:
            return []
        size = (
            first["context"]["batch_size"]
            if first["context"]["mode"] == "general"
            else 1
        )
        rows = c.execute(
            """SELECT * FROM analysis_jobs WHERE state='pending' AND due<=now()
          AND (lease IS NULL OR lease_until<=now()) AND context=%s AND request IS NOT DISTINCT FROM %s
          ORDER BY due,item LIMIT %s FOR UPDATE""",
            (Jsonb(first["context"]), first["request"], size),
        ).fetchall()
        token = str(uuid4())
        for row in rows:
            row["lease"] = token
            row["attempts"] += 1
            c.execute(
                "UPDATE analysis_jobs SET lease=%s,lease_until=now()+interval '120 seconds',attempts=attempts+1 WHERE item=%s",
                (token, row["item"]),
            )
        return rows


def finish_analysis(rows, results, error):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        for row in rows:
            result = results.get(row["item"])
            state = (
                "complete"
                if result is not None
                else "failed"
                if row["attempts"] >= row["context"]["attempts"]
                else "pending"
            )
            c.execute(
                """UPDATE analysis_jobs SET state=%s,result=%s,error=%s,lease=NULL,
              due=now()+%s*interval '1 second',changed=clock_timestamp()
              WHERE item=%s AND lease=%s AND lease_until>now() AND state='pending'""",
                (
                    state,
                    Jsonb(result) if result is not None else None,
                    None
                    if result is not None
                    else error or "Invalid or missing result",
                    min(60, 2 ** row["attempts"]),
                    row["item"],
                    row["lease"],
                ),
            )
        advance(c)


def rating(item, score):
    with db.connect() as c:
        if not c.execute("SELECT 1 FROM items WHERE id=%s", (item,)).fetchone():
            raise ApplicationError(404, "Item not found")
        c.execute(
            """INSERT INTO ratings(item,score) VALUES(%s,%s)
          ON CONFLICT(item) DO UPDATE SET score=excluded.score,changed=clock_timestamp()""",
            (item, score),
        )
        return {"ok": True}


def export_ratings():
    with db.connect() as c:
        return c.execute("""SELECT r.item,r.score,r.changed,i.data content,a.context analysis_context,a.result
          FROM ratings r JOIN items i ON i.id=r.item LEFT JOIN analysis_jobs a ON a.item=i.id
          ORDER BY r.changed,r.item""").fetchall()
