from uuid import uuid4
from psycopg.types.json import Jsonb
from . import database as db


def claim(model):
    with db.connect() as c:
        c.execute(
            """INSERT INTO evaluations(item,hash,source,profile,model)
          SELECT DISTINCT i.id,i.hash,s.id,s.version,%s FROM items i
          JOIN item_origins o ON o.item=i.id JOIN sources s ON s.id=o.source
          WHERE i.data->>'kind'<>'image' AND (s.config->>'enabled')::boolean ON CONFLICT DO NOTHING""",
            (model,),
        )
        row = c.execute(
            """SELECT e.*,i.data,s.config FROM evaluations e JOIN items i ON i.id=e.item
          JOIN sources s ON s.id=e.source WHERE e.result IS NULL AND e.due<=now() AND e.model=%s
          AND e.hash=i.hash AND e.profile=s.version AND (s.config->>'enabled')::boolean
          AND (e.lease IS NULL OR e.lease_until<=now()) ORDER BY e.due LIMIT 1 FOR UPDATE OF e SKIP LOCKED""",
            (model,),
        ).fetchone()
        if not row:
            return None
        row["lease"] = str(uuid4())
        c.execute(
            "UPDATE evaluations SET lease=%s,lease_until=now()+interval '90 seconds' WHERE item=%s AND hash=%s AND source=%s AND profile=%s AND model=%s",
            (row["lease"], *key(row)),
        )
        return row


def key(row):
    return row["item"], row["hash"], row["source"], row["profile"], row["model"]


def finish(row, result, failure):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        error, delay = failure or (None, 0)
        c.execute(
            """UPDATE evaluations SET result=%s,error=%s,attempts=attempts+%s,
          due=now()+%s*interval '1 second',completed=CASE WHEN %s THEN clock_timestamp() END,lease=NULL,lease_until=NULL
          WHERE item=%s AND hash=%s AND source=%s AND profile=%s AND model=%s AND lease=%s AND lease_until>now()""",
            (
                Jsonb(result) if result is not None else None,
                error,
                int(failure is not None),
                delay,
                result is not None,
                *key(row),
                row["lease"],
            ),
        )
