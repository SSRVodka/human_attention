# Operations

All runtime options below accept uppercase TOML keys matching their environment variable names. Precedence is environment, then `backend/server.local.toml`, then built-in defaults. `HUMAN_ATTENTION_CONFIG` selects an alternate path; an explicitly selected missing file or malformed TOML fails startup without printing configuration values. The file is cached for each process; restart the API and collection/AI/search workers after edits.

Subscriptions and provider switches remain in PostgreSQL and are managed by the app.

For setup and proxy configuration, use the [backend instructions](../../README.md#start-the-backend). Restrict configuration access to the service account and its administrators. Neither status nor subscription responses contain credentials.

| Variable | Meaning |
| --- | --- |
| DATABASE_URL | Defaults to postgresql://attention:attention-local@localhost:55432/attention. |
| COLLECTION_TIMEZONE | IANA zone; default Asia/Shanghai. |
| COLLECTION_TIMES | Comma-separated HH:MM; empty disables automatic pulls. |
| INITIAL_DAILY_PROVIDER_LIMIT / INITIAL_MANUAL_PROVIDER_BATCH | Seed missing provider settings once (defaults 100 scheduled/day and 10 additional/manual refresh). Effective values live in PostgreSQL and are editable from every client. |
| INITIAL_SUBSCRIPTION_WEIGHT | Seed the default weight for new subscriptions (default 1). Explicit subscription weights live in provider settings. |
| IMAGE_RUN_REQUEST_LIMIT | Timeline batch-attempt bound; default 10. |
| TIMELINE_CLIENT_KEY | Defaults to timelineweb. |
| IMAGE_EXCLUDED_PROVIDERS | Comma-separated; default empty. |
| IMAGE_EXCLUDED_HOSTS | Comma-separated; default p.ananas.chaoxing.com. |
| THUMBNAIL_CACHE_BYTES | Default 1073741824. |
| GITHUB_TOKEN | Optional server-side API credential. |
| APIFY_TOKEN | Required for X; missing/empty disables the integration. |
| APIFY_ACTOR_ID / APIFY_MAX_ITEMS | Default altimis~scweet and 100; compatible actor response format required. Fetch size is bounded to 1–100; admission still uses each subscription's budget. |
| SYSTEM1_ENABLED / SYSTEM1_BASE_URL / SYSTEM1_MODEL / SYSTEM1_API_KEY | Independent Jev/Laya news scoring; disabled by default; endpoint includes /v1. |
| LLM_ENABLED / LLM_BASE_URL / LLM_MODEL / LLM_API_KEY | Independent summaries, scheduled discovery, and conversations; disabled by default; endpoint includes /v1. |
| SYSTEM1_INPUT_CHARS / LLM_INPUT_CHARS / AI_OUTPUT_TOKENS | Optional scoring/summary excerpt bounds (fall back to AI_INPUT_CHARS) and general-model output allowance. Omitted values impose no application cap. |
| NEWS_MAX_AGE_DAYS / NEWS_ALLOW_UNDATED | Seven-day news freshness; undated items allowed by default. Applied to staged content and discovery too. |
| AI_MAX_ATTEMPTS / AI_BATCH_SIZE | Defaults three attempts and five general-model items per batch. |
| PIPELINE_TIMEOUT_SECONDS | Optional scheduled/on-demand processing deadline; expiry releases pending work and the busy gate. |
| AI_SEARCH_CALLS / AI_SEARCH_ITEMS / AI_SEARCH_THRESHOLD | Optional call and admission budgets; minimum quality defaults to 70. |
| DEEPSEEK_API_KEY | Optional standalone web search credential. The deepseek_search discovery tool is available only when allowed and this key is nonempty; independent of the LLM provider and LLM_API_KEY. |
| AGENT_MAX_TOOL_CALLS / AGENT_MAX_REQUESTS / AGENT_HISTORY_CHARS / AGENT_TOOL_RESULT_CHARS / AGENT_TIMEOUT_SECONDS | Optional activation budgets; see [AI processing](ai.md#budgets-and-context). |
| AGENT_CLEANUP_SECONDS / AGENT_FAILED_RETENTION_SECONDS | Temporary-session cleanup interval (600 seconds) and failure retention (86400 seconds). |
| AI_TASKS | Task prompts, skills, tool allowlists, optional budgets, and provider options; chat also requires context capacity and tokenizer configuration. See [AI configuration](ai.md). |
| CHAT_WORKERS | Concurrent conversation lanes; default 2. Each session has one active activation. |
| MCP_SERVERS | Named TOML server tables: enabled, transport (http or sse), url, token_env, tools. Missing required credentials disables that server. |

## Running the backend without containers

Use a Python version satisfying [pyproject.toml](../../backend/pyproject.toml) and dependencies resolved by uv.lock. Configure DATABASE_URL and the MEILISEARCH_URL/MEILISEARCH_KEY pair for services reachable from the backend.

The following commands use uv as an example. Run each long-lived process separately from `backend/`:

```sh
uv sync --locked
uv run uvicorn human_attention.api:app --host 127.0.0.1 --port 8787
uv run python -m human_attention.worker --role collection
uv run python -m human_attention.worker --role ai
uv run python -m human_attention.worker --role search
```

Choose the bind address, process manager, and network access for the deployment. Restart all processes after configuration or code changes. To rebuild the search index, stop its worker, run `python -m human_attention.worker --role search --rebuild` in the backend environment, then restart that worker.

## Verification

Toolchain setup and release packaging are covered in [BUILDING](../../BUILDING.md). Avoid concurrent Flutter commands in the same checkout because they share generated files and build intermediates.

| Check | Repository contract |
| --- | --- |
| Backend tests | Run python -m pytest -q from backend/ with development dependencies installed |
| Database fixture | tests/conftest.py resets attention_test on localhost:55432 using attention / attention-local; provide an isolated database matching that fixture |
| Search integration | TEST_MEILISEARCH_URL selects a disposable engine using attention-search-test-key |
| Client checks | Run Flutter analysis and widget tests from app/ with the SDK version pinned in .fvmrc |
| Device tests | integration_test/feed_test.dart exercises the feed and restores appearance afterward |
| Scroll profiling | integration_test/scrolling_test.dart profiles a 500-card feed |

Use a compatible device or emulator and a backend address it can reach. Test native dialogs in an interactive UI session. Tests must remain separate from active application data.

## Container boundaries

[Compose](../../docker-compose.yml) builds one backend image from `uv.lock` without development dependencies. Its context excludes local configuration and credentials. PostgreSQL owns content, settings, jobs, and thumbnail data; Meilisearch owns a replaceable index. Neither database is published to a host port.

Compose overrides the TOML database URL with its internal `DATABASE_URL` and `PGPASSWORD`; passwords need no URL encoding. `BACKEND_CONFIG` selects the host configuration file. Changing `POSTGRES_PASSWORD` after initialization also requires changing the PostgreSQL role password. The image performs no automatic import from the development database.

All external HTTP uses the configured client and standard process proxy environment. Collection operations and AI analysis, discovery, and chat activations each own an HTTP client, reuse it within the operation, and close it on completion or failure. Idle polling creates no clients. This bounds the lifetime of failed proxy connections so later operations can recover. Local Meilisearch requests explicitly bypass outbound proxies.

## Search maintenance

Compose pins Meilisearch 1.16.0 and stores its index in search-data. The container has a 1 GiB memory limit; indexing uses up to 512 MiB and two threads. PostgreSQL remains the source for rebuilding.

During a search maintenance window:

```sh
docker compose stop search
docker compose run --rm search python -m human_attention.worker --role search --rebuild
docker compose start search
```

For engine upgrades, back up PostgreSQL and follow the engine's version-specific upgrade instructions. Keep the tested version pinned until the upgrade is verified; rebuild a clean index from PostgreSQL when needed.

SEARCH_DEBOUNCE_MS sets the client typing delay (default 300 ms, range 0–2000). Restart the API and refresh or reopen the client after changing it. Enter submits immediately. Matching and result limits are documented in [Search](search.md).

## Updating a deployment

1. Stop the API and workers. Sync source while preserving configuration, the environment, and the active database.
2. Install the locked runtime dependencies and restart the API and collection/AI/search workers.
3. Check status/feed responses and service logs.

Keep backups separate from the active database and use an isolated database for tests. Supply deployment-specific hostnames, paths, proxy addresses, and service names through local configuration.

## Model endpoints

Connect System-1 through SYSTEM1_BASE_URL, SYSTEM1_MODEL, and SYSTEM1_API_KEY; enable it with SYSTEM1_ENABLED. The base URL includes /v1. General-model endpoints use the corresponding LLM settings.

Model serving and hardware settings belong to the selected inference service. Configure its compatible endpoint and model identifier, then restart backend processes.

## Logging

`observability.py` configures Python logging for API and worker entry points. Processes write to standard output/error; the deployment controls log collection and retention. Logs are single-line JSON with UTC timestamps. LOG_LEVEL defaults to INFO; DEBUG adds request timings and indexing details. Environment values override TOML; restart the API and workers after changes.

```sh
docker compose logs --tail=100 -f api collection ai search
```

| Level | Intended content |
|---|---|
| INFO | Startup/shutdown, completed collection-run summaries, AI/discovery job outcomes, indexing batch summaries, rebuild milestones, and recovery transitions. Include duration and meaningful work counts; include retry/backlog information at state changes or bounded intervals. |
| WARNING | Expected upstream/time-out/rate-limit failures and retry decisions, with source/provider, operation, safe error classification/status, attempt, and next retry delay. Summarize persistent repeated failures rather than emitting the same message on every poll. |
| ERROR | Terminal job failures, startup/configuration failures, and unexpected exceptions. Emit one sanitized traceback at the owning boundary for unexpected failures, with enough context to locate the affected operation. |
| DEBUG | Request/operation timings, safe state transitions, and detailed counts needed to diagnose behavior. The same sensitive-data exclusions apply at every level. |

Use request/run, source, job/item, and Meilisearch task IDs to correlate work. If an item ID embeds a URL, log an opaque reference. API errors and slow calls record method, route template, status, duration, and X-Request-ID; ordinary request timing is DEBUG.

| Operation | Summary fields |
| --- | --- |
| Collection | Fetched/admitted/skipped counts and outcome |
| Inference/discovery | Task/provider/model, duration, outcome, and usage when reported |
| Indexing | Upsert/delete counts, task success/failure, pending work, and periodic rebuild progress |

The common formatter excludes secrets, headers, configuration dumps, queries, prompts, model output, and article bodies. Use safe error classifications instead of arbitrary exception text. Unexpected errors retain file/line/function traces without locals or payloads; field sizes are bounded and newlines escaped.

Group recurring failures for 60 seconds in a 256-entry cache and emit recovery events. Suppress duplicate Uvicorn access/exception output and unsafe dependency messages; dependency logging stays at WARNING. Logging preserves existing scheduling, quota, and retry behavior.
