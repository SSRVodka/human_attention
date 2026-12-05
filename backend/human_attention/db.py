import os
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DEFAULTS = {
    "github": {"enabled": True, "topics": "machine-learning, developer-tools", "interval": 1800},
    "arxiv": {"enabled": True, "topics": "cs.AI, cs.LG", "interval": 1800},
    "wallpaper": {"enabled": True, "topics": "landscape", "interval": 1800},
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
            for operation in (["random"] if source == "wallpaper" else ["latest", "history"]):
                c.execute("INSERT INTO jobs(source,operation) VALUES(%s,%s) ON CONFLICT DO NOTHING", (source, operation))
