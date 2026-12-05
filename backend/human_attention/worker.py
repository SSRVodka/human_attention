import logging
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from psycopg.types.json import Jsonb

from . import db, models, sources

log = logging.getLogger("human_attention.worker")


def retry(exc, attempts):
    delay = min(3600, 30 * 2 ** min(attempts, 7))
    if isinstance(exc, httpx.HTTPStatusError):
        value = exc.response.headers.get("Retry-After", "")
        if value.isdigit():
            delay = max(delay, int(value))
        elif value:
            try:
                delay = max(delay, int((parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()))
            except (ValueError, TypeError):
                pass
        return f"Upstream HTTP {exc.response.status_code}; retry scheduled", delay
    # Do not put request URLs, credentials, or upstream response bodies in status/logs.
    return f"{type(exc).__name__}; retry scheduled", delay


def collect_once(h):
    with db.connect() as c:
        # Source configuration and collection share lock ordering.
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        job = c.execute("""SELECT j.*, s.config, s.version, s.device FROM jobs j JOIN sources s ON s.id=j.source
          WHERE j.due<=now() AND NOT j.exhausted AND (s.config->>'enabled')::boolean
          ORDER BY j.due FOR UPDATE OF j SKIP LOCKED LIMIT 1""").fetchone()
        if not job:
            return False
        try:
            data, cursor, exhausted = sources.fetch(job["source"], job["operation"], job["config"], job["cursor"], job["device"], h)
        except Exception as exc:
            error, delay = retry(exc, job["attempts"])
            c.execute("UPDATE jobs SET attempts=attempts+1,due=now()+%s*interval '1 second' WHERE source=%s AND operation=%s", (delay, job["source"], job["operation"]))
            c.execute("UPDATE sources SET error=%s WHERE id=%s", (error, job["source"]))
            log.warning("%s: %s", job["source"], error)
            return True
        for row in data:
            c.execute("""INSERT INTO items(id,source,url,data,hash,profile,published,discovery)
              VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(url) DO UPDATE SET
              data=EXCLUDED.data,hash=EXCLUDED.hash,profile=EXCLUDED.profile,fetched=now(),published=EXCLUDED.published,
              discovery=items.discovery AND EXCLUDED.discovery""",
              (row["id"], job["source"], row["url"], Jsonb(row), sources.content_hash(row), job["version"], row["published"], job["operation"] != "latest"))
        latest = job["operation"] == "latest"
        if latest:
            cursor = {"topic": (cursor.get("topic", 0) + 1) % len([t for t in job["config"]["topics"].split(",") if t.strip()])} if job["source"] == "github" else None
        c.execute("UPDATE jobs SET cursor=%s,exhausted=%s,attempts=0,due=now()+%s*interval '1 second' WHERE source=%s AND operation=%s",
                  (Jsonb(cursor), False if latest else exhausted, job["config"]["interval"], job["source"], job["operation"]))
        c.execute("UPDATE sources SET success=now(),error=NULL WHERE id=%s", (job["source"],))
        log.info("%s/%s: %d items", job["source"], job["operation"], len(data))
    return True


def evaluate_once(h):
    model = models.identity()
    if model == "off":
        return False
    with db.connect() as c:
        c.execute("""INSERT INTO evaluations(item,hash,profile,model)
          SELECT i.id,i.hash,i.profile,%s FROM items i JOIN sources s ON s.id=i.source
          WHERE i.data->>'kind'<>'image' AND i.profile=s.version AND (s.config->>'enabled')::boolean
          ON CONFLICT DO NOTHING""", (model,))
        row = c.execute("""SELECT e.*, i.data, s.config FROM evaluations e JOIN items i ON i.id=e.item
          JOIN sources s ON s.id=i.source WHERE e.result IS NULL AND e.due<=now() AND e.model=%s
          AND e.hash=i.hash AND e.profile=i.profile AND i.profile=s.version AND (s.config->>'enabled')::boolean
          ORDER BY e.due FOR UPDATE OF e SKIP LOCKED LIMIT 1""", (model,)).fetchone()
        if not row:
            return False
        keys = (row["item"], row["hash"], row["profile"], model)
        try:
            result = models.evaluate(h, row["data"], row["config"]["topics"])
        except Exception as exc:
            error, delay = retry(exc, row["attempts"])
            c.execute("UPDATE evaluations SET error=%s,attempts=attempts+1,due=now()+%s*interval '1 second' WHERE item=%s AND hash=%s AND profile=%s AND model=%s", (error, delay, *keys))
        else:
            c.execute("UPDATE evaluations SET result=%s,error=NULL WHERE item=%s AND hash=%s AND profile=%s AND model=%s", (Jsonb(result), *keys))
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    db.initialize()
    with sources.client() as h:
        while True:
            worked = collect_once(h)
            worked = evaluate_once(h) or worked
            time.sleep(3 if worked else 5)


if __name__ == "__main__":
    main()
