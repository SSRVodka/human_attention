"""Short collection transactions. Network work never holds a database lock."""

from .. import config as runtime
from uuid import uuid4

from psycopg.types.json import Jsonb

from . import database as db, identity
from ..domain.contracts import CollectionRun, Source


def enabled_sources():
    with db.connect() as c:
        return c.execute(
            "SELECT id,kind FROM sources WHERE (config->>'enabled')::boolean"
        ).fetchall()


def authorize(request, kind, day, budgets):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        if not c.execute(
            "INSERT INTO collection_requests(request,kind,day) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING request",
            (request, kind, day),
        ).fetchone():
            return
        for source, budget in budgets.items():
            c.execute(
                "INSERT INTO collection_runs(request,source,day,kind,budget) VALUES(%s,%s,%s,%s,%s)",
                (request, source, day, kind, budget),
            )


def allowance(c, run):
    left = run["budget"] - run["collected"]
    if run["kind"] == "scheduled":
        used = c.execute(
            "SELECT coalesce(sum(collected),0) n FROM collection_runs WHERE source=%s AND day=%s AND kind='scheduled'",
            (run["source"], run["day"]),
        ).fetchone()["n"]
        left = min(left, run["budget"] - used)
    return max(0, left)


def request_limit(kind):
    return (
        max(1, int(runtime.get("IMAGE_RUN_REQUEST_LIMIT", "10")))
        if kind == "wallpaper"
        else 5
    )


def claim(day):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        c.execute(
            "UPDATE collection_runs SET state='expired',lease=NULL WHERE state='pending' AND day<>%s",
            (day,),
        )
        c.execute("""UPDATE collection_runs r SET state='skipped',lease=NULL FROM sources s
          WHERE r.source=s.id AND r.state='pending' AND NOT (s.config->>'enabled')::boolean""")
        row = c.execute("""SELECT r.*,s.config,s.version,s.device,s.kind source_kind FROM collection_runs r
          JOIN sources s ON s.id=r.source WHERE r.state='pending' AND r.due<=now()
          AND (r.lease IS NULL OR r.lease_until<=now())
          AND NOT EXISTS(SELECT 1 FROM collection_runs other WHERE other.source=r.source
            AND other.state='pending' AND other.lease IS NOT NULL AND other.lease_until>now())
          ORDER BY r.id LIMIT 1 FOR UPDATE OF r""").fetchone()
        if not row:
            return None
        source = Source(
            id=row["source"],
            kind=row["source_kind"],
            config=row["config"],
            version=row["version"],
            device=row["device"],
        )
        c.execute(
            "INSERT INTO source_buffers(source) VALUES(%s) ON CONFLICT DO NOTHING",
            (source.id,),
        )
        buffer = c.execute(
            "SELECT * FROM source_buffers WHERE source=%s", (source.id,)
        ).fetchone()
        if buffer["exhausted"] and not buffer["staged"] and row["calls"] == 0:
            buffer["exhausted"] = False
            if source.kind != "rss":
                buffer["cursor"] = None
        fetch = bool(
            allowance(c, row)
            and not buffer["staged"]
            and not buffer["exhausted"]
            and row["calls"] < request_limit(source.kind)
        )
        token = str(uuid4())
        c.execute(
            "UPDATE collection_runs SET lease=%s,lease_until=now()+interval '90 seconds',calls=calls+%s WHERE id=%s",
            (token, int(fetch), row["id"]),
        )
        return CollectionRun(
            row["id"],
            source,
            day,
            token,
            buffer["cursor"],
            buffer["staged"],
            buffer["exhausted"],
            fetch,
            row["attempts"],
        )


def finish(claim, result, failure, day):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        run = c.execute(
            "SELECT r.*,s.version,s.config FROM collection_runs r JOIN sources s ON s.id=r.source WHERE r.id=%s AND r.lease=%s AND r.lease_until>now() AND r.state='pending' FOR UPDATE OF r",
            (claim.id, claim.token),
        ).fetchone()
        if not run:
            return
        c.execute(
            "UPDATE collection_runs SET lease=NULL,lease_until=NULL WHERE id=%s",
            (claim.id,),
        )
        if day != claim.day or not run["config"]["enabled"]:
            c.execute(
                "UPDATE collection_runs SET state=%s WHERE id=%s",
                ("expired" if day != claim.day else "skipped", claim.id),
            )
            return
        if run["version"] != claim.source.version:
            return  # Settings reset the old buffer; retry using current configuration.
        if failure:
            error, delay = failure
            c.execute(
                "UPDATE collection_runs SET attempts=attempts+1,state=%s,error=%s,due=now()+%s*interval '1 second' WHERE id=%s",
                (
                    "failed"
                    if claim.source.kind == "x"
                    or run["calls"] >= request_limit(claim.source.kind)
                    else "pending",
                    error,
                    delay,
                    claim.id,
                ),
            )
            c.execute(
                "UPDATE sources SET error=%s WHERE id=%s", (error, claim.source.id)
            )
            return
        staged = (
            [item.model_dump() for item in result.items] if result else claim.staged
        )
        cursor = result.cursor if result else claim.cursor
        exhausted = result.exhausted if result else claim.exhausted
        if result:
            c.execute(
                "UPDATE sources SET success=now(),error=%s WHERE id=%s",
                ("; ".join(result.diagnostics) or None, claim.source.id),
            )
        left, added = allowance(c, run), 0
        while staged and added < left:
            row = staged.pop(0)
            added += identity.admit(c, row, run, day)
        identity.reassign(c)
        c.execute(
            "UPDATE source_buffers SET staged=%s,cursor=%s,exhausted=%s WHERE source=%s",
            (Jsonb(staged), Jsonb(cursor), exhausted, claim.source.id),
        )
        state = (
            "complete"
            if added == left
            else (
                "exhausted"
                if not staged
                and (exhausted or run["calls"] >= request_limit(claim.source.kind))
                else "pending"
            )
        )
        c.execute(
            "UPDATE collection_runs SET collected=collected+%s,state=%s,error=NULL WHERE id=%s",
            (added, state, claim.id),
        )


def publish():
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        c.execute("""UPDATE collection_requests q SET released=clock_timestamp() WHERE released IS NULL
          AND NOT EXISTS(SELECT 1 FROM collection_runs r WHERE r.request=q.request AND r.state='pending')""")


def results(request, model, threshold):
    with db.connect() as c:
        rows = c.execute(
            "SELECT * FROM collection_runs WHERE request=%s ORDER BY source", (request,)
        ).fetchall()
        for row in rows:
            counts = c.execute(
                """SELECT
              count(*) FILTER(WHERE %s<>'off' AND i.data->>'kind'<>'image' AND e.result IS NULL) pending,
              count(*) FILTER(WHERE %s<>'off' AND i.data->>'kind'<>'image' AND (e.result->>'relevance')::float<%s) filtered
              FROM items i JOIN sources s ON s.id=i.source LEFT JOIN evaluations e
              ON e.item=i.id AND e.hash=i.hash AND e.source=i.source AND e.profile=s.version AND e.model=%s
              WHERE i.batch=%s""",
                (model, model, threshold, model, row["id"]),
            ).fetchone()
            row.update(counts)
        return {
            "request_id": request,
            "sources": rows,
            "done": all(r["state"] != "pending" for r in rows),
        }
