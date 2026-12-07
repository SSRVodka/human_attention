# Human Attention

<img src="./figures/demo.png" />

**A personal feed for things worth your attention.**

A tool that helps you break free from algorithmic influence and focus on specific sources of information.

Bring news, research and repositories into one place. Choose your sources,
set their budgets, and let optional AI help you decide what deserves a closer look.

Built with Flutter, FastAPI, and PostgreSQL. Clients support **Android, Linux, and Windows**.

## What it does

- Collects GitHub Trending and topic searches, arXiv papers.
- Adds your RSS/Atom, Google News, Hacker News, Telegram, Reddit, and X subscriptions on demand.
- Shares daily source limits and subscription weights across clients, with separate manual-refresh allowances.
- Deduplicates before AI processing. Jev (system-1) can score news; OpenAI-compatible models can summarize and discover related material within a search budget. Each module is optional.
- Presents a lazy-loaded waterfall feed with date navigation, bookmarks, list/card views, and configurable colors.

> [!IMPORTANT]
> 
> You may need to self-deploy the service backend; you will also need to select and configure info sources, AI and tool services yourself.
> 
> The party using the information sources shall bear liability for any misuse thereof.


## Start the backend

Requires Docker with Compose. On a fresh checkout:

```sh
cp backend/server.example.toml backend/server.local.toml
```

Edit the TOML for your sources, schedule, and optional AI endpoints. Create a root `.env` file:

```dotenv
POSTGRES_PASSWORD=replace-with-a-long-random-password
MEILISEARCH_KEY=replace-with-a-random-key-at-least-16-bytes
```

Then start PostgreSQL, Meilisearch, the API, and collection, AI, and search workers:

```sh
docker compose up -d --build
```

The API is at `http://127.0.0.1:8787`; interactive API docs are at `/docs`.
For another device, set `API_BIND` to the server's LAN address in `.env` and use that address
in the client's connection settings. `API_PORT` defaults to `8787`.

The backend is currently a personal service without application-level access control;
keep it on a trusted network. Compose creates a new database in a persistent volume.
Credentials stay outside the image, and the TOML is mounted read-only. If its owner is not
UID/GID 1000, set `BACKEND_UID` and `BACKEND_GID` accordingly.

```sh
docker compose logs -f api collection ai search
docker compose restart api collection ai search  # Reload edited TOML
docker compose down                       # Keep database data
```

For an optional outbound proxy, set `HTTP_PROXY`, `HTTPS_PROXY`, and/or `ALL_PROXY` in the shell or root `.env`; Compose passes them to the API and workers. Unset values use direct connections. Use an HTTP proxy URL for `HTTP_PROXY` and `HTTPS_PROXY`. Add local model/API addresses to `NO_PROXY`; Compose always includes `localhost`, `127.0.0.1`, `db`, and `meilisearch` for internal traffic. The proxy must be reachable from the containers: `127.0.0.1` refers to each container, so use the proxy host's reachable address instead. After changing these variables, run `docker compose up -d` to recreate affected services.

## Search and backend logs

Search covers stored titles, article text, and AI summaries, including items outside the
loaded feed. `SEARCH_DEBOUNCE_MS = 300` in the server TOML sets the client typing delay
(0–2000 ms); restart the API and reopen or refresh the client to load it. Enter searches
immediately. Filters support source types, AI score, and user stars; unrated items remain
included. Search uses all query terms, prefixes, and typo tolerance. Use up to 10 words
or Chinese characters and 200 characters overall. Results show the newest publications
first, in a fixed window of up to 1,000 matches; narrow the query to see a smaller set.

Meilisearch 1.16.0 stores its index in the `search-data` volume. Compose keeps it internal,
limits the container to 1 GiB, and allocates 512 MiB and two threads for indexing.
PostgreSQL remains authoritative. The search worker creates the initial index and then
processes committed changes; ordinary restarts keep the index and resume pending work.
Search reports when indexing is pending. Other app functions continue during an engine outage.

To rebuild from PostgreSQL during a search maintenance window:

```sh
docker compose stop search
docker compose run --rm search python -m human_attention.worker --role search --rebuild
docker compose start search
```

For a native backend, configure `MEILISEARCH_URL` and `MEILISEARCH_KEY` in the server TOML,
include the search host in `NO_PROXY`, and run `python -m human_attention.worker --role search`
as a separate service. Stop that worker before running the same command with `--rebuild`.
For engine upgrades, back up PostgreSQL and follow the engine's version-specific upgrade
instructions; a clean search index can be rebuilt from PostgreSQL. Keep the tested engine
version pinned until the upgrade has been checked.

`LOG_LEVEL = "INFO"` in the server TOML is the default. `DEBUG` adds request timings and
indexing details. An environment variable of the same name overrides TOML; restart the
API and workers after changing it. Logs are single-line JSON with UTC timestamps,
event names, durations, counts, and relevant request/run identifiers. Repeated failures
are summarized; queries, credentials, prompts, and article bodies are omitted.

```sh
# Native development deployment
journalctl -u human-attention-api -u human-attention-collection -u human-attention-ai -u human-attention-search -f
# Compose deployment
docker compose logs --tail=100 -f api collection ai search
```

## Run the client for development

Install Flutter SDK and the native toolchain for your target platform.

```sh
fvm install
cd app
fvm flutter pub get
fvm flutter run
```

Choose a device, set the backend URL in the app, and configure your subscriptions.
Source settings are shared; appearance and connection preferences stay on each device.


## Build the application

See [BUILDING](BUILDING.md).


## Project layout

- `app/` — Flutter client.
- `backend/human_attention/` — API, application services, domain rules, adapters, and persistence.
- `backend/server.example.toml` — documented server configuration.
- `docker-compose.yml` — backend deployment.

