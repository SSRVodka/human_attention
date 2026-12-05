"""Stable identities, URL aliases, and subscription provenance under the collection lock."""

from ..domain.identity import canonical

from psycopg.types.json import Jsonb


def merge(c, keep, other):
    if keep == other:
        return
    c.execute(
        """UPDATE items a SET saved=a.saved OR b.saved,disliked=a.disliked OR b.disliked,
      seen=COALESCE(a.seen,b.seen) FROM items b WHERE a.id=%s AND b.id=%s""",
        (keep, other),
    )
    c.execute("UPDATE item_origins SET item=%s WHERE item=%s", (keep, other))
    c.execute("UPDATE item_urls SET item=%s WHERE item=%s", (keep, other))
    # Cached page payloads contain the old identity; restart sessions after a merge.
    c.execute("DELETE FROM sessions")
    c.execute("DELETE FROM items WHERE id=%s", (other,))


def admit(c, row, run, day):
    from ..domain.content import content_hash

    external, source = row["id"], run["source"]
    url = canonical(row["url"])
    matches = c.execute(
        """SELECT id FROM items WHERE id=%s
      UNION SELECT item FROM item_origins WHERE source=%s AND external=%s
      UNION SELECT item FROM item_urls WHERE url=%s
      UNION SELECT id FROM items WHERE url=%s""",
        (external, source, external, url, url),
    ).fetchall()
    inserted = not matches
    if matches:
        key = matches[0]["id"]
        for match in matches[1:]:
            merge(c, key, match["id"])
        stored = c.execute(
            "SELECT source,profile FROM items WHERE id=%s", (key,)
        ).fetchone()
        # The first owner supplies AI interests; overlapping subscriptions record provenance.
        if stored["source"] == source:
            row = {**row, "id": key, "url": url}
            c.execute(
                """UPDATE items SET url=%s,data=%s,hash=%s,profile=%s,fetched=now(),published=%s
              WHERE id=%s""",
                (
                    url,
                    Jsonb(row),
                    content_hash(row),
                    run["version"],
                    row.get("published"),
                    key,
                ),
            )
    else:
        key = external
        row = {**row, "url": url}
        c.execute(
            """INSERT INTO items(id,source,url,data,hash,profile,published,discovery,collection_day,admitted,batch)
          VALUES(%s,%s,%s,%s,%s,%s,%s,true,%s,now(),%s)""",
            (
                key,
                source,
                url,
                Jsonb(row),
                content_hash(row),
                run["version"],
                row.get("published"),
                day,
                run["id"],
            ),
        )
    c.execute(
        "INSERT INTO item_origins VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
        (source, external, key),
    )
    c.execute("INSERT INTO item_urls VALUES(%s,%s) ON CONFLICT DO NOTHING", (url, key))
    return inserted


def reassign(c):
    """Keep shared articles available when their original subscription is disabled."""
    c.execute("""WITH replacement AS (
      SELECT DISTINCT ON (i.id) i.id,s.id source,s.version,s.config FROM items i
      JOIN sources old ON old.id=i.source JOIN item_origins o ON o.item=i.id JOIN sources s ON s.id=o.source
      WHERE NOT (old.config->>'enabled')::boolean AND (s.config->>'enabled')::boolean ORDER BY i.id,s.id)
      UPDATE items i SET source=r.source,profile=r.version,
      data=i.data || jsonb_build_object('source',r.source,'source_name',COALESCE(r.config->>'name',r.source))
      FROM replacement r WHERE i.id=r.id""")
