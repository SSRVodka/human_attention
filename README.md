# Human Attention

<img src="./figures/overview.png" />

**A personal feed for things worth your attention.**

A tool that helps you break free from algorithmic influence and focus on specific sources of information.

Bring news, research and repositories into one place. Choose your sources,
set their budgets, and let optional AI help you decide what deserves a closer look.

Built with Flutter, FastAPI, and PostgreSQL. Clients support **Android, Linux, and Windows**.

## What it does

- **Aggregations**: Collects GitHub Trending and topic searches, arXiv papers.
- **Sources**: Adds your RSS/Atom, Google News, Hacker News, Telegram, Reddit, and X subscriptions on demand.
- **Configurations and rules**: Shares daily source limits and subscription weights across clients, with separate manual-refresh allowances. Presents feeds with configurable themes.
- **AI processing**: Deduplicates before AI processing. Jev (system-1) can score news; OpenAI-compatible models can summarize and discover related material within a search budget. Each module is optional.
- **AI Chats**: Reference cards to ask the AI questions and engage in discussion.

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


## Development Documentation

See [docs/dev/](docs/dev/README.md).

