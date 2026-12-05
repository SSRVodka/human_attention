"""Stable identities, URL aliases, and subscription provenance under the collection lock."""
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from psycopg.types.json import Jsonb


def canonical(url):
    parts = urlsplit(url)
    host = (parts.hostname or '').lower()
    if ':' in host:
        host = '[' + host + ']'
    port = parts.port
    if port and (parts.scheme, port) not in [('http', 80), ('https', 443)]:
        host += ':' + str(port)
    # Preserve meaningful query values, ordering, and fragments (including gallery IDs).
    query = parts.query
    pairs = parse_qsl(query, keep_blank_values=True)
    clean = [(k, v) for k, v in pairs if not k.lower().startswith('utm_') and k.lower() not in ('fbclid', 'gclid')]
    if clean != pairs:
        query = urlencode(clean)
    return urlunsplit((parts.scheme.lower(), host, parts.path or '/', query, parts.fragment))


def merge(c, keep, other):
    if keep == other:
        return
    c.execute('''UPDATE items a SET saved=a.saved OR b.saved,disliked=a.disliked OR b.disliked,
      seen=COALESCE(a.seen,b.seen) FROM items b WHERE a.id=%s AND b.id=%s''', (keep, other))
    c.execute('UPDATE item_origins SET item=%s WHERE item=%s', (keep, other))
    c.execute('UPDATE item_urls SET item=%s WHERE item=%s', (keep, other))
    # Cached page payloads contain the old identity; restart sessions after a merge.
    c.execute('DELETE FROM sessions')
    c.execute('DELETE FROM items WHERE id=%s', (other,))


def initialize(c):
    c.execute('''CREATE TABLE IF NOT EXISTS item_origins (
      source text REFERENCES sources(id), external text, item text REFERENCES items(id) ON DELETE CASCADE,
      PRIMARY KEY(source,external));
      CREATE TABLE IF NOT EXISTS item_urls (
      url text PRIMARY KEY, item text REFERENCES items(id) ON DELETE CASCADE);
      CREATE INDEX IF NOT EXISTS origins_item ON item_origins(item);''')
    # Only unregistered legacy rows need migration; IDs and feedback survive.
    rows = c.execute('''SELECT * FROM items i WHERE NOT EXISTS
      (SELECT 1 FROM item_origins o WHERE o.item=i.id) ORDER BY admitted NULLS LAST,id''').fetchall()
    for row in rows:
        if not c.execute('SELECT 1 FROM items WHERE id=%s', (row['id'],)).fetchone():
            continue
        url = canonical(row['url'])
        match = c.execute('SELECT item FROM item_urls WHERE url=%s', (url,)).fetchone()
        c.execute('INSERT INTO item_origins VALUES(%s,%s,%s) ON CONFLICT DO NOTHING', (row['source'], row['id'], row['id']))
        if match:
            merge(c, match['item'], row['id'])
        else:
            # An unmigrated row can already own the normalized URL.
            other = c.execute('SELECT id FROM items WHERE url=%s AND id<>%s', (url, row['id'])).fetchone()
            if other:
                c.execute('INSERT INTO item_origins VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
                          (next(r['source'] for r in rows if r['id'] == other['id']), other['id'], other['id']))
                merge(c, row['id'], other['id'])
            c.execute("UPDATE items SET url=%s,data=jsonb_set(data,'{url}',%s) WHERE id=%s", (url, Jsonb(url), row['id']))
            c.execute('INSERT INTO item_urls VALUES(%s,%s) ON CONFLICT DO NOTHING', (url, row['id']))


def admit(c, row, run, day):
    from .sources import content_hash
    external, source = row['id'], run['source']
    url = canonical(row['url'])
    matches = c.execute('''SELECT id FROM items WHERE id=%s
      UNION SELECT item FROM item_origins WHERE source=%s AND external=%s
      UNION SELECT item FROM item_urls WHERE url=%s
      UNION SELECT id FROM items WHERE url=%s''', (external, source, external, url, url)).fetchall()
    inserted = not matches
    if matches:
        key = matches[0]['id']
        for match in matches[1:]:
            merge(c, key, match['id'])
        stored = c.execute('SELECT source,profile FROM items WHERE id=%s', (key,)).fetchone()
        # The first owner supplies AI interests; overlapping subscriptions record provenance.
        if stored['source'] == source:
            row = {**row, 'id': key, 'url': url}
            c.execute('''UPDATE items SET url=%s,data=%s,hash=%s,profile=%s,fetched=now(),published=%s
              WHERE id=%s''', (url, Jsonb(row), content_hash(row), run['version'], row.get('published'), key))
    else:
        key = external
        row = {**row, 'url': url}
        c.execute('''INSERT INTO items(id,source,url,data,hash,profile,published,discovery,collection_day,admitted,batch)
          VALUES(%s,%s,%s,%s,%s,%s,%s,true,%s,now(),%s)''',
                  (key, source, url, Jsonb(row), content_hash(row), run['version'], row.get('published'), day, run['id']))
    c.execute('INSERT INTO item_origins VALUES(%s,%s,%s) ON CONFLICT DO NOTHING', (source, external, key))
    c.execute('INSERT INTO item_urls VALUES(%s,%s) ON CONFLICT DO NOTHING', (url, key))
    return inserted


def reassign(c):
    """Keep shared articles available when their original subscription is disabled."""
    changed = c.execute('''WITH replacement AS (
      SELECT DISTINCT ON (i.id) i.id,s.id source,s.version,s.config FROM items i
      JOIN sources old ON old.id=i.source JOIN item_origins o ON o.item=i.id JOIN sources s ON s.id=o.source
      WHERE NOT (old.config->>'enabled')::boolean AND (s.config->>'enabled')::boolean ORDER BY i.id,s.id)
      UPDATE items i SET source=r.source,profile=r.version,
      data=i.data || jsonb_build_object('source',r.source,'source_name',COALESCE(r.config->>'name',r.source))
      FROM replacement r WHERE i.id=r.id RETURNING i.id''').fetchall()
    for row in changed:
        c.execute('DELETE FROM evaluations WHERE item=%s', (row['id'],))
