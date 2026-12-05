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
    if isinstance(exc, sources.GalleryError):
        return str(exc), delay
    # Do not put request URLs, credentials, or upstream response bodies in status/logs.
    return f"{type(exc).__name__}; retry scheduled", delay


def collect_once(h):
    from .collection import collect_once as collect, publish
    worked = collect(h)
    publish()
    return worked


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
            result = models.evaluate(h, row["data"], row["config"]["topics"] or "Content from my subscribed feeds")
        except Exception as exc:
            error, delay = retry(exc, row["attempts"])
            c.execute("UPDATE evaluations SET error=%s,attempts=attempts+1,due=now()+%s*interval '1 second' WHERE item=%s AND hash=%s AND profile=%s AND model=%s", (error, delay, *keys))
        else:
            c.execute("SELECT pg_advisory_xact_lock(730510)")
            c.execute("UPDATE evaluations SET result=%s,error=NULL,completed=clock_timestamp() WHERE item=%s AND hash=%s AND profile=%s AND model=%s", (Jsonb(result), *keys))
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    db.initialize()
    import argparse
    from . import collection
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", choices=["collection", "ai"], default="collection")
    role = parser.parse_args().role
    previous = datetime.now(timezone.utc)
    with sources.client() as h:
        while True:
            now = datetime.now(timezone.utc)
            if role == "collection":
                collection.schedule(previous, now)
                previous = now
                worked = collect_once(h)
            else:
                worked = evaluate_once(h)
            time.sleep(3 if worked else 5)


if __name__ == "__main__":
    main()
