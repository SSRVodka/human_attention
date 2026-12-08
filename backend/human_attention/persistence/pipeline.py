"""Durable stages and atomic activity gates; all network work stays outside."""

from uuid import uuid4
from psycopg.types.json import Jsonb
from . import database as db, agent_sessions
from ..domain.pipeline import needs_analysis, analysis_contexts
from ..domain.contracts import ApplicationError


def advance(c):
    from .. import config
    from ..domain.pipeline import local_day
    from . import budgets

    budgets.redistribute(
        c, local_day(config.get("COLLECTION_TIMEZONE", "Asia/Shanghai"))
    )
    c.execute("""UPDATE collection_runs r SET state='expired',lease=NULL FROM pipeline_runs p
      WHERE r.request=p.request AND p.deadline<=now() AND r.state='pending'""")
    c.execute("""UPDATE analysis_jobs SET state='failed',error='Analysis deadline exceeded',lease=NULL,
      changed=clock_timestamp() WHERE state='pending' AND (deadline<=now() OR
      (agent_session IS NULL AND attempts>=(context->>'attempts')::int AND lease_until<=now()))""")
    c.execute("""UPDATE discovery_jobs d SET state='failed',error='Discovery deadline exceeded',evidence='[]'
      FROM pipeline_runs p WHERE d.request=p.request AND p.deadline<=now() AND d.state='pending'""")
    c.execute("""UPDATE analysis_jobs a SET agent_session=NULL,lease=NULL,lease_until=NULL,
      state=CASE WHEN a.deadline<=now() OR a.attempts>=(a.context->>'attempts')::int THEN 'failed' ELSE 'pending' END,
      due=now(),error='Session deadline exceeded',changed=clock_timestamp()
      FROM agent_sessions s WHERE a.agent_session=s.id AND s.deadline<=now() AND a.state='pending'""")
    c.execute("""UPDATE publications p SET ready=true,changed=clock_timestamp() FROM items i
      WHERE p.item=i.id AND NOT p.ready AND NOT EXISTS(
        SELECT 1 FROM analysis_jobs a JOIN items other ON other.id=a.item
        WHERE other.batch=i.batch AND a.state='pending')""")
    c.execute("""UPDATE collection_requests q SET released=clock_timestamp() WHERE released IS NULL
      AND NOT EXISTS(SELECT 1 FROM collection_runs r WHERE r.request=q.request AND r.state='pending')
      AND NOT EXISTS(SELECT 1 FROM analysis_jobs a WHERE a.request=q.request AND a.state='pending')""")
    c.execute("""INSERT INTO discovery_jobs(request)
      SELECT p.request FROM pipeline_runs p JOIN collection_requests q ON q.request=p.request
      WHERE NOT p.done AND q.kind='scheduled' AND q.released IS NOT NULL AND (p.deadline IS NULL OR p.deadline>now())
      AND p.context->'modules'->'summary'->>'mode'='general' AND (p.context->>'search_calls' IS NULL OR (p.context->>'search_calls')::int>0)
      AND EXISTS(SELECT 1 FROM collection_runs r WHERE r.request=p.request AND r.collected>0)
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
        tasks = [
            task
            for task in analysis_contexts(ctx)
            if needs_analysis(task["mode"], row["kind"])
            and (run["kind"] == "scheduled" or task["task"] == "quality")
        ]
        c.execute(
            "INSERT INTO publications(item,ready) VALUES(%s,%s)",
            (row["id"], run["kind"] == "manual" or not tasks),
        )
        for task in tasks:
            enqueue(c, row, task, run["request"], pipeline["deadline"])


def enqueue(c, row, context, request, deadline):
    data = {
        **row["data"],
        "interests": row["config"].get("topics")
        or row["config"].get("name", "Subscribed content"),
        "hash": row["hash"],
    }
    c.execute(
        """INSERT INTO analysis_jobs(item,task,request,context,input,deadline)
      VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(item,task) DO UPDATE SET
        request=excluded.request,context=excluded.context,input=excluded.input,
        deadline=excluded.deadline,state='pending',error=NULL,attempts=0,due=now(),
        lease=NULL,lease_until=NULL,agent_session=NULL,changed=clock_timestamp()""",
        (row["id"], context["task"], request, Jsonb(context), Jsonb(data), deadline),
    )
    c.execute(
        "UPDATE publications SET changed=clock_timestamp() WHERE item=%s", (row["id"],)
    )


def request_analysis(item, context):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        row = c.execute(
            "SELECT i.*,s.config,s.kind FROM items i JOIN sources s ON s.id=i.source WHERE i.id=%s",
            (item,),
        ).fetchone()
        if not row:
            raise ApplicationError(404, "Item not found")
        task = next(
            (task for task in analysis_contexts(context) if task["task"] == "summary"),
            None,
        )
        if task is None:
            raise ApplicationError(409, "Enable LLM summaries on the server")
        advance(c)
        existing = c.execute(
            "SELECT state FROM analysis_jobs WHERE item=%s AND task='summary'", (item,)
        ).fetchone()
        if existing and existing["state"] == "pending":
            return {"state": "pending"}
        from .. import config

        deadline = c.execute(
            "SELECT now()+%s*interval '1 second' t",
            (config.budget(config.get("PIPELINE_TIMEOUT_SECONDS")),),
        ).fetchone()["t"]
        enqueue(c, row, task, None, deadline)
        return {"state": "pending"}


def claim_analysis(task=None):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        advance(c)
        first = c.execute(
            """SELECT a.* FROM analysis_jobs a LEFT JOIN agent_sessions s ON s.id=a.agent_session
            WHERE a.state='pending' AND a.due<=now() AND (%s::text IS NULL OR a.task=%s)
              AND ((a.agent_session IS NULL AND (a.lease IS NULL OR a.lease_until<=now()))
                OR (s.delivered IS NULL AND (s.deadline IS NULL OR s.deadline>now()) AND (s.lease IS NULL OR s.lease_until<=now())))
            ORDER BY a.due,a.item LIMIT 1 FOR UPDATE OF a""",
            (task, task),
        ).fetchone()
        if not first:
            return []
        general = first["context"]["mode"] == "general"
        resuming = first["agent_session"] is not None
        if resuming:
            rows = c.execute(
                "SELECT * FROM analysis_jobs WHERE agent_session=%s AND state='pending' ORDER BY item FOR UPDATE",
                (first["agent_session"],),
            ).fetchall()
        else:
            rows = c.execute(
                """SELECT * FROM analysis_jobs WHERE state='pending' AND due<=now()
                AND agent_session IS NULL AND (lease IS NULL OR lease_until<=now())
                AND context=%s AND request IS NOT DISTINCT FROM %s
                ORDER BY due,item LIMIT %s FOR UPDATE""",
                (
                    Jsonb(first["context"]),
                    first["request"],
                    first["context"]["batch_size"] if general else 1,
                ),
            ).fetchall()
        session = None
        token = str(uuid4())
        kinds = []
        if general:
            session_id = (
                first["agent_session"]
                if resuming
                else agent_sessions.create(
                    c, min((r["deadline"] for r in rows if r["deadline"]), default=None)
                )["id"]
            )
            session = agent_sessions.claim(c, session_id)
            token = session["lease"]
            kinds = [
                r["kind"]
                for r in c.execute(
                    "SELECT DISTINCT kind FROM sources WHERE (config->>'enabled')::boolean"
                )
            ]
        for row in rows:
            row.update(kinds=kinds, lease=token, session=session)
            if not resuming:
                row["attempts"] += 1
            if general:
                row["agent_session"] = session["id"]
                row["activation"] = str(session["activation"])
                c.execute(
                    "UPDATE analysis_jobs SET agent_session=%s,attempts=%s,lease=NULL,lease_until=NULL WHERE item=%s AND task=%s",
                    (session["id"], row["attempts"], row["item"], row["task"]),
                )
            else:
                c.execute(
                    "UPDATE analysis_jobs SET lease=%s,lease_until=LEAST(deadline,now()+interval '120 seconds'),attempts=attempts+1 WHERE item=%s AND task=%s",
                    (token, row["item"], row["task"]),
                )
        return rows


def finish_analysis(rows, results, error):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        session = rows[0].get("session")
        if session:
            try:
                agent_sessions.owned(c, session)
            except agent_sessions.SessionBusy:
                return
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
                """UPDATE analysis_jobs SET state=%s,result=CASE WHEN %s::jsonb IS NULL OR (%s::jsonb='{"summary": []}'::jsonb AND result IS NOT NULL)
                THEN result ELSE %s::jsonb END,error=%s,lease=NULL,agent_session=NULL,
              due=now()+%s*interval '1 second',changed=clock_timestamp()
              WHERE item=%s AND task=%s AND state='pending' AND
                ((agent_session=%s) OR (agent_session IS NULL AND lease=%s AND lease_until>now()))""",
                (
                    state,
                    Jsonb(result) if result is not None else None,
                    Jsonb(result) if result is not None else None,
                    Jsonb(result) if result is not None else None,
                    None
                    if result is not None
                    else error or "Invalid or missing result",
                    min(60, 2 ** row["attempts"]),
                    row["item"],
                    row["task"],
                    session["id"] if session else None,
                    row["lease"],
                ),
            )
        if session:
            agent_sessions.acknowledge(c, session)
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
        return c.execute("""SELECT r.item,r.score,r.changed,i.data content,
          (SELECT jsonb_object_agg(a.task,jsonb_build_object('context',a.context,'result',a.result))
           FROM analysis_jobs a WHERE a.item=i.id) analysis
          FROM ratings r JOIN items i ON i.id=r.item ORDER BY r.changed,r.item""").fetchall()
