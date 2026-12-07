from uuid import uuid4
from psycopg.types.json import Jsonb
from . import database as db, pipeline, identity


def claim():
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        pipeline.advance(c)
        row = c.execute("""SELECT d.*,p.context,p.deadline,q.day FROM discovery_jobs d
          JOIN pipeline_runs p ON p.request=d.request JOIN collection_requests q ON q.request=d.request
          WHERE d.state='pending' AND (d.lease IS NULL OR d.lease_until<=now())
          ORDER BY q.day,d.request LIMIT 1 FOR UPDATE OF d""").fetchone()
        if not row:
            return None
        row["context"] = {**row["context"], **row["context"]["modules"]["summary"]}
        row["lease"] = str(uuid4())
        c.execute(
            "UPDATE discovery_jobs SET lease=%s,lease_until=now()+interval '300 seconds' WHERE request=%s",
            (row["lease"], row["request"]),
        )
        row["seeds"] = c.execute(
            """SELECT i.data,COALESCE(a.result,'{}'::jsonb) result,s.config FROM items i
          JOIN collection_runs r ON r.id=i.batch JOIN sources s ON s.id=i.source
          LEFT JOIN item_analysis a ON a.item=i.id
          WHERE r.request=%s ORDER BY i.id LIMIT 20""",
            (row["request"],),
        ).fetchall()
        row["kinds"] = [
            r["kind"]
            for r in c.execute(
                "SELECT DISTINCT kind FROM sources WHERE (config->>'enabled')::boolean"
            )
        ]
        return row


def checkpoint(row, state, evidence):
    with db.connect() as c:
        saved = c.execute(
            """UPDATE discovery_jobs SET calls=%s,transcript=%s,evidence=%s,
              lease_until=now()+interval '300 seconds'
              WHERE request=%s AND lease=%s AND lease_until>now() AND state='pending'
              RETURNING request""",
            (
                state["calls"],
                Jsonb(state),
                Jsonb(evidence),
                row["request"],
                row["lease"],
            ),
        ).fetchone()
        if not saved:
            raise ValueError("Discovery lease expired")


def finish(row, items=None, error=None):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        if not c.execute(
            "SELECT 1 FROM discovery_jobs WHERE request=%s AND lease=%s AND lease_until>now() AND state='pending' FOR UPDATE",
            (row["request"], row["lease"]),
        ).fetchone():
            return
        if items is not None:
            runs = c.execute(
                """SELECT r.*,s.kind source_kind,s.config,s.version FROM collection_runs r
              JOIN sources s ON s.id=r.source WHERE r.request=%s AND (s.config->>'enabled')::boolean""",
                (row["request"],),
            ).fetchall()
            for item in items[: row["context"]["search_items"]]:
                if not runs:
                    break
                from ..domain.pipeline import category

                run = next(
                    (r for r in runs if category(r["source_kind"]) == item["category"]),
                    runs[0],
                )
                item["source"] = run["source"]
                item["id"] = run["source"] + ":discovery:" + item.pop("external")
                if identity.admit(c, item, run, row["day"]):
                    c.execute(
                        "INSERT INTO publications(item,ready) VALUES(%s,true)",
                        (item["id"],),
                    )
                    c.execute(
                        """INSERT INTO analysis_jobs(item,task,request,context,input,state,result,deadline)
                      VALUES(%s,'discovery',%s,%s,%s,'complete',%s,%s)""",
                        (
                            item["id"],
                            row["request"],
                            Jsonb(row["context"]),
                            Jsonb(item),
                            Jsonb(
                                {
                                    "recommended": True,
                                    "summary": [],
                                    "task": "discovery",
                                }
                            ),
                            row["deadline"],
                        ),
                    )
        state = "failed" if error else "complete"
        c.execute(
            "UPDATE discovery_jobs SET transcript=%s,evidence=%s,state=%s,error=%s,lease=NULL WHERE request=%s",
            (Jsonb([]), Jsonb([]), state, error, row["request"]),
        )
        pipeline.advance(c)
