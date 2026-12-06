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

CREATE TABLE IF NOT EXISTS pipeline_runs (
 request text PRIMARY KEY REFERENCES collection_requests(request) ON DELETE CASCADE,
 context jsonb NOT NULL, deadline timestamptz NOT NULL, done boolean NOT NULL DEFAULT false);
CREATE TABLE IF NOT EXISTS publications (
 item text PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
 ready boolean NOT NULL DEFAULT false, changed timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE IF NOT EXISTS analysis_jobs (
 item text REFERENCES items(id) ON DELETE CASCADE, task text NOT NULL DEFAULT 'quality',
 request text REFERENCES collection_requests(request) ON DELETE CASCADE,
 context jsonb NOT NULL, input jsonb NOT NULL, state text NOT NULL DEFAULT 'pending',
 result jsonb, error text, attempts int NOT NULL DEFAULT 0, due timestamptz NOT NULL DEFAULT now(),
 deadline timestamptz NOT NULL, lease text, lease_until timestamptz,
 changed timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(item,task));
CREATE TABLE IF NOT EXISTS discovery_jobs (
 request text PRIMARY KEY REFERENCES collection_requests(request) ON DELETE CASCADE,
 state text NOT NULL DEFAULT 'pending', calls int NOT NULL DEFAULT 0, transcript jsonb NOT NULL DEFAULT '[]',
 evidence jsonb NOT NULL DEFAULT '[]', lease text, lease_until timestamptz, error text);
CREATE TABLE IF NOT EXISTS ratings (
 item text PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
 score int NOT NULL CHECK(score BETWEEN 0 AND 5),
 changed timestamptz NOT NULL DEFAULT clock_timestamp());

CREATE TABLE IF NOT EXISTS provider_budgets (
 kind text PRIMARY KEY, daily_limit int NOT NULL CHECK(daily_limit>=0),
 manual_batch int NOT NULL CHECK(manual_batch>=0), default_weight int NOT NULL CHECK(default_weight>0),
 weights jsonb NOT NULL DEFAULT '{}', revision int NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS collection_allocations (
 request text REFERENCES collection_requests(request) ON DELETE CASCADE,
 provider text NOT NULL, budget int NOT NULL, weights jsonb NOT NULL, prior jsonb NOT NULL,
 PRIMARY KEY(request,provider));

CREATE OR REPLACE VIEW item_analysis AS
 SELECT item,
   CASE WHEN count(result)=0 THEN NULL ELSE jsonb_strip_nulls(jsonb_build_object(
     'quality', max((result->>'quality')::numeric) FILTER (WHERE task='quality'),
     'summary', (array_agg(result->'summary') FILTER (WHERE task='summary'))[1],
     'recommended', bool_or(task='discovery'))) END result,
   max(state) FILTER (WHERE task='summary') state,
   max(changed) changed
 FROM analysis_jobs GROUP BY item;
