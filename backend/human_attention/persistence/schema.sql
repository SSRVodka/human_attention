CREATE TABLE IF NOT EXISTS providers (kind text PRIMARY KEY, enabled boolean NOT NULL DEFAULT false);
CREATE TABLE IF NOT EXISTS sources (
  id text PRIMARY KEY, kind text NOT NULL, config jsonb NOT NULL, version int NOT NULL DEFAULT 1,
  success timestamptz, error text, device text NOT NULL DEFAULT gen_random_uuid()::text);
CREATE TABLE IF NOT EXISTS items (
  id text PRIMARY KEY, source text REFERENCES sources(id), url text UNIQUE NOT NULL,
  data jsonb NOT NULL, hash text NOT NULL, profile int NOT NULL,
  fetched timestamptz NOT NULL DEFAULT now(), published timestamptz,
  discovery boolean NOT NULL DEFAULT true, seen timestamptz, saved boolean NOT NULL DEFAULT false,
  disliked boolean NOT NULL DEFAULT false, collection_day date, admitted timestamptz, batch bigint);
CREATE TABLE IF NOT EXISTS item_origins (
  source text REFERENCES sources(id), external text, item text REFERENCES items(id) ON DELETE CASCADE,
  PRIMARY KEY(source,external));
CREATE INDEX IF NOT EXISTS origins_item ON item_origins(item);
CREATE TABLE IF NOT EXISTS item_urls (url text PRIMARY KEY, item text REFERENCES items(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS evaluations (
  item text REFERENCES items(id) ON DELETE CASCADE, hash text, source text REFERENCES sources(id), profile int, model text,
  result jsonb, error text, due timestamptz DEFAULT now(), attempts int DEFAULT 0,
  completed timestamptz, lease text, lease_until timestamptz,
  PRIMARY KEY(item,hash,source,profile,model));
CREATE TABLE IF NOT EXISTS sessions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), created timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS pages (
  session uuid REFERENCES sessions(id) ON DELETE CASCADE, position int, payload jsonb NOT NULL,
  PRIMARY KEY(session,position));
CREATE TABLE IF NOT EXISTS deliveries (
  session uuid REFERENCES sessions(id) ON DELETE CASCADE, item text REFERENCES items(id), PRIMARY KEY(session,item));
CREATE TABLE IF NOT EXISTS collection_requests (request text PRIMARY KEY, kind text NOT NULL, day date NOT NULL, released timestamptz);
CREATE TABLE IF NOT EXISTS collection_runs (
  id bigserial PRIMARY KEY, request text NOT NULL REFERENCES collection_requests(request), source text REFERENCES sources(id),
  day date NOT NULL, kind text NOT NULL, budget int NOT NULL, collected int NOT NULL DEFAULT 0,
  calls int NOT NULL DEFAULT 0, attempts int NOT NULL DEFAULT 0, state text NOT NULL DEFAULT 'pending',
  error text, due timestamptz NOT NULL DEFAULT now(), lease text, lease_until timestamptz,
  UNIQUE(request,source));
CREATE TABLE IF NOT EXISTS source_buffers (
  source text PRIMARY KEY REFERENCES sources(id), cursor jsonb, staged jsonb NOT NULL DEFAULT '[]', exhausted boolean NOT NULL DEFAULT false);
CREATE INDEX IF NOT EXISTS items_collection ON items(collection_day DESC,batch DESC);
CREATE TABLE IF NOT EXISTS thumbnail_cache (
  key text PRIMARY KEY, body bytea, mime text, error text, accessed timestamptz NOT NULL DEFAULT now());
