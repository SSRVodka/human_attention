import os
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DEFAULTS = {
    "github": {"enabled": True, "topics": "machine-learning, developer-tools", "interval": 1800},
    "arxiv": {"enabled": True, "topics": "cs.AI, cs.LG", "interval": 1800},
    "wallpaper": {"enabled": True, "topics": "", "category_how": "", "image_api": 3, "interval": 1800},
}


def connect():
    return psycopg.connect(os.getenv("DATABASE_URL", "postgresql://attention:attention-local@localhost:55432/attention"), row_factory=dict_row)


def initialize():
    with connect() as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS sources (
          id text PRIMARY KEY, config jsonb NOT NULL, version int NOT NULL DEFAULT 1,
          success timestamptz, error text, device text NOT NULL DEFAULT gen_random_uuid()::text);
        CREATE TABLE IF NOT EXISTS jobs (
          source text REFERENCES sources(id), operation text, cursor jsonb,
          due timestamptz NOT NULL DEFAULT now(), attempts int NOT NULL DEFAULT 0,
          exhausted boolean NOT NULL DEFAULT false, PRIMARY KEY(source,operation));
        CREATE TABLE IF NOT EXISTS items (
          id text PRIMARY KEY, source text REFERENCES sources(id), url text UNIQUE NOT NULL,
          data jsonb NOT NULL, hash text NOT NULL, profile int NOT NULL,
          fetched timestamptz NOT NULL DEFAULT now(), published timestamptz,
          discovery boolean NOT NULL, seen timestamptz, saved boolean NOT NULL DEFAULT false,
          disliked boolean NOT NULL DEFAULT false);
        CREATE TABLE IF NOT EXISTS evaluations (
          item text REFERENCES items(id) ON DELETE CASCADE, hash text, profile int, model text,
          result jsonb, error text, due timestamptz DEFAULT now(), attempts int DEFAULT 0,
          PRIMARY KEY(item,hash,profile,model));
        CREATE TABLE IF NOT EXISTS sessions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), created timestamptz DEFAULT now());
        CREATE TABLE IF NOT EXISTS pages (
          session uuid REFERENCES sessions(id) ON DELETE CASCADE, position int, payload jsonb NOT NULL,
          PRIMARY KEY(session,position));
        CREATE TABLE IF NOT EXISTS deliveries (
          session uuid REFERENCES sessions(id) ON DELETE CASCADE, item text REFERENCES items(id),
          PRIMARY KEY(session,item));
        """)
        for source, config in DEFAULTS.items():
            c.execute("INSERT INTO sources(id,config) VALUES(%s,%s) ON CONFLICT DO NOTHING", (source, Jsonb(config)))
        c.execute("""
        ALTER TABLE items ADD COLUMN IF NOT EXISTS collection_day date;
        ALTER TABLE items ADD COLUMN IF NOT EXISTS admitted timestamptz;
        ALTER TABLE items ADD COLUMN IF NOT EXISTS batch bigint;
        ALTER TABLE evaluations ADD COLUMN IF NOT EXISTS completed timestamptz;
        CREATE TABLE IF NOT EXISTS collection_requests (
          request text PRIMARY KEY, kind text NOT NULL, day date NOT NULL);
        CREATE TABLE IF NOT EXISTS collection_runs (
          id bigserial PRIMARY KEY, request text NOT NULL, source text REFERENCES sources(id),
          day date NOT NULL, kind text NOT NULL, budget int NOT NULL, collected int NOT NULL DEFAULT 0,
          calls int NOT NULL DEFAULT 0, attempts int NOT NULL DEFAULT 0,
          state text NOT NULL DEFAULT 'pending', error text, due timestamptz NOT NULL DEFAULT now(),
          UNIQUE(request,source));
        CREATE TABLE IF NOT EXISTS source_buffers (
          source text PRIMARY KEY REFERENCES sources(id), cursor jsonb, staged jsonb NOT NULL DEFAULT '[]',
          exhausted boolean NOT NULL DEFAULT false);
        INSERT INTO collection_requests(request,kind,day) SELECT DISTINCT request,kind,day FROM collection_runs ON CONFLICT DO NOTHING;
        ALTER TABLE collection_requests ADD COLUMN IF NOT EXISTS released timestamptz;
        CREATE INDEX IF NOT EXISTS items_collection ON items(collection_day DESC,batch DESC);
        """)
        # One-time switch from the prototype batch adapter; keep collected rows.
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        changed = c.execute("""UPDATE sources SET config=config || jsonb_build_object(
          'image_api',2,'topics',CASE WHEN version=1 AND config->>'topics'='landscape' THEN '' ELSE config->>'topics' END,
          'category_how',CASE WHEN version=1 AND config->>'topics'='landscape' THEN '' ELSE 'photography' END),
          version=version+1 WHERE id='wallpaper' AND NOT config ? 'image_api' RETURNING version""").fetchone()
        if changed:
            c.execute("DELETE FROM source_buffers WHERE source='wallpaper'")
            c.execute("UPDATE items SET profile=%s WHERE source='wallpaper'", (changed['version'],))

        c.execute("""
        CREATE TABLE IF NOT EXISTS thumbnail_cache (
          key text PRIMARY KEY, body bytea, mime text, error text,
          accessed timestamptz NOT NULL DEFAULT now());
        """)
        from .sources import decode_url
        for row in c.execute("SELECT id,data FROM items WHERE source='wallpaper' AND NOT data ? 'image_version'").fetchall():
            data = row['data']
            provider = data.get('image_provider')
            if provider:
                data['image'] = decode_url(data.get('image'), provider)
                data['original'] = decode_url(data.get('original'), provider)
                data['image_version'] = 3
                c.execute('UPDATE items SET data=%s WHERE id=%s', (Jsonb(data), row['id']))
        changed = c.execute("UPDATE sources SET config=jsonb_set(config,'{image_api}','3') WHERE id='wallpaper' AND config->>'image_api'<>'3' RETURNING id").fetchone()
        if changed:
            c.execute("DELETE FROM source_buffers WHERE source='wallpaper'")
            c.execute("DELETE FROM sessions")

        from . import identity
        identity.initialize(c)
