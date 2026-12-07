"""Short collection transactions. Network work never holds a database lock."""

from .. import config as runtime
from uuid import uuid4

from psycopg.types.json import Jsonb

from . import database as db, identity, pipeline, budgets
from ..domain.contracts import CollectionRun, Source


def authorize(request, kind, day, fraction, context, source=None):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        if c.execute(
            "SELECT 1 FROM collection_requests WHERE request=%s", (request,)
        ).fetchone():
            return {"accepted": True, "request_id": request}
        phase = pipeline.busy(c)
        if phase != "idle":
            return {
                "accepted": False,
                "busy": True,
                "phase": phase,
                "request_id": request,
            }
        if not c.execute(
            "INSERT INTO collection_requests(request,kind,day) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING request",
            (request, kind, day),
        ).fetchone():
            return
        c.execute(
            "INSERT INTO pipeline_runs(request,context,deadline) VALUES(%s,%s,now()+%s*interval '1 second')",
            (
                request,
                Jsonb(context),
                max(60, int(runtime.get("PIPELINE_TIMEOUT_SECONDS", "1800"))),
            ),
        )
        allocations = budgets.allocate(c, request, kind, day, fraction, source)
        for source, budget in allocations.items():
            c.execute(
                "INSERT INTO collection_runs(request,source,day,kind,budget,state) VALUES(%s,%s,%s,%s,%s,%s)",
                (
                    request,
                    source,
                    day,
                    kind,
                    budget,
                    "pending" if budget else "complete",
                ),
            )

    return {"accepted": True, "request_id": request}


def allowance(c, run):
    return max(0, run["budget"] - run["collected"])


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
        pipeline.advance(c)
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
        trending = source.kind == "github" and source.config.trending
        if trending and row["calls"] == 0:
            cursor = dict(buffer["cursor"] or {})
            cursor.pop("trending_done", None)
            if cursor.pop("topics_exhausted", False):
                cursor.pop("topic", None)
                cursor.pop("page", None)
            buffer.update(cursor=cursor, exhausted=False)
        if row["calls"] == 0:
            c.execute(
                "UPDATE source_buffers SET cursor=%s,exhausted=%s WHERE source=%s",
                (Jsonb(buffer["cursor"]), buffer["exhausted"], source.id),
            )
        priority = trending and not (buffer["cursor"] or {}).get("trending_done")
        fetch = bool(
            allowance(c, row)
            and (priority or not buffer["staged"])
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
            terminal = claim.source.kind == "x" or run["calls"] >= request_limit(
                claim.source.kind
            )
            if terminal:
                error = error.replace("retry scheduled", "retry limit reached")
            c.execute(
                "UPDATE collection_runs SET attempts=attempts+1,state=%s,error=%s,due=now()+%s*interval '1 second' WHERE id=%s",
                (
                    "failed" if terminal else "pending",
                    error,
                    delay,
                    claim.id,
                ),
            )
            c.execute(
                "UPDATE sources SET error=%s WHERE id=%s", (error, claim.source.id)
            )
            return {
                "state": "failed" if terminal else "pending",
                "request_id": run["request"],
                "retry_seconds": 0 if terminal else delay,
            }
        staged = (
            [item.model_dump() for item in result.items] if result else claim.staged
        )
        if (
            result
            and claim.source.kind == "github"
            and claim.source.config.trending
            and not (claim.cursor or {}).get("trending_done")
        ):
            staged += claim.staged
        cursor = result.cursor if result else claim.cursor
        exhausted = result.exhausted if result else claim.exhausted
        if result:
            c.execute(
                "UPDATE sources SET success=now(),error=%s WHERE id=%s",
                ("; ".join(result.diagnostics) or None, claim.source.id),
            )
        left, added = allowance(c, run), 0
        candidates = len(staged)
        while staged and added < left:
            row = staged.pop(0)
            from ..domain.pipeline import fresh

            if fresh(
                row,
                claim.source.kind,
                int(runtime.get("NEWS_MAX_AGE_DAYS", "7")),
                runtime.get("NEWS_ALLOW_UNDATED", "true").lower() == "true",
            ):
                added += identity.admit(c, row, run, day)
        pipeline.prepare(c, run)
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
        return {
            "admitted": added,
            "request_id": run["request"],
            "state": state,
            "buffered": len(staged),
            "skipped": candidates - len(staged) - added,
        }


def publish():
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        pipeline.advance(c)


def results(request):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        phase = pipeline.busy(c)
        rows = c.execute(
            "SELECT * FROM collection_runs WHERE request=%s ORDER BY source", (request,)
        ).fetchall()
        for row in rows:
            row.update(
                pending=c.execute(
                    "SELECT count(*) n FROM analysis_jobs a JOIN items i ON i.id=a.item WHERE i.batch=%s AND a.state='pending'",
                    (row["id"],),
                ).fetchone()["n"],
                filtered=0,
            )
        state = c.execute(
            "SELECT done FROM pipeline_runs WHERE request=%s", (request,)
        ).fetchone()
        return {
            "request_id": request,
            "sources": rows,
            "done": state["done"] if state else True,
            "phase": phase,
        }
