from .. import config as runtime
from contextlib import contextmanager
from . import database as db
from ..domain.contracts import ApplicationError


def image_url(item, field):
    with db.connect() as c:
        row = c.execute("SELECT data FROM items WHERE id=%s", (item,)).fetchone()
    url = row["data"].get(field) if row else None
    if not url or not url.startswith(("https://", "http://")):
        raise ApplicationError(404, "Image URL unavailable")
    return url


def omit_news_preview(item):
    with db.connect() as c:
        row = c.execute(
            """UPDATE items SET data=data-'image'
            WHERE id=%s AND data->>'kind'='article' RETURNING id""",
            (item,),
        ).fetchone()
        if row:
            c.execute(
                """INSERT INTO publications(item,ready) VALUES(%s,true)
                ON CONFLICT(item) DO UPDATE SET changed=clock_timestamp()""",
                (item,),
            )
        return bool(row)


@contextmanager
def lock(key):
    # Session lock coalesces misses while allowing network I/O outside a transaction.
    with db.connect() as c:
        c.autocommit = True
        number = int(key[:15], 16)
        c.execute("SELECT pg_advisory_lock(%s)", (number,))
        try:
            yield
        finally:
            c.execute("SELECT pg_advisory_unlock(%s)", (number,))


def get(key):
    with db.connect() as c:
        return c.execute(
            "UPDATE thumbnail_cache SET accessed=clock_timestamp() WHERE key=%s RETURNING *",
            (key,),
        ).fetchone()


def save(key, body=None, mime=None, error=None):
    budget = max(1, int(runtime.get("THUMBNAIL_CACHE_BYTES", str(1024**3))))
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730511)")
        if body is None or len(body) <= budget:
            c.execute(
                """INSERT INTO thumbnail_cache(key,body,mime,error) VALUES(%s,%s,%s,%s)
              ON CONFLICT(key) DO UPDATE SET body=EXCLUDED.body,mime=EXCLUDED.mime,error=EXCLUDED.error,accessed=clock_timestamp()""",
                (key, body, mime, error),
            )
        c.execute(
            """DELETE FROM thumbnail_cache WHERE key IN (
          SELECT key FROM (SELECT key,sum(octet_length(body)) OVER (ORDER BY accessed DESC,key) total
          FROM thumbnail_cache WHERE body IS NOT NULL) ranked WHERE total>%s)""",
            (budget,),
        )
