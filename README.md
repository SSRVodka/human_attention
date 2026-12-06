# Human Attention

**A personal feed for things worth your attention.**

Bring news, research, repositories, and wallpapers into one place. Choose your sources,
set their budgets, and let optional AI help you decide what deserves a closer look.

Built with Flutter, FastAPI, and PostgreSQL. Clients support **Android, Linux, and Windows**;
iOS is planned.

## What it does

- Collects GitHub Trending and topic searches, arXiv papers, and Timeline wallpapers.
- Adds your RSS/Atom, Google News, Telegram, Reddit, and X subscriptions on demand.
- Shares daily source limits and subscription weights across clients, with separate manual-refresh allowances.
- Deduplicates before AI processing. Jev/Laya can score news; OpenAI-compatible models can summarize and discover related material within a search budget. Each module is optional.
- Presents a lazy-loaded waterfall feed with date navigation, bookmarks, list/card views, and configurable colors.

Source credentials are configured on the server. Integrations that require missing credentials stay disabled.

## Start the backend

Requires Docker with Compose. On a fresh checkout:

```sh
cp backend/server.example.toml backend/server.local.toml
```

Edit the TOML for your sources, schedule, and optional AI endpoints. Create a root `.env` file:

```dotenv
POSTGRES_PASSWORD=replace-with-a-long-random-password
```

Then start PostgreSQL, the API, and both workers:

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
docker compose logs -f api collection ai
docker compose restart api collection ai  # Reload edited TOML
docker compose down                       # Keep database data
```

## Run the client

Install FVM and the native toolchain for your target platform. The Flutter version is pinned
in `.fvmrc`; manage the Android SDK with `android`.

```sh
fvm install
cd app
fvm flutter pub get
fvm flutter run
```

Choose a device, set the backend URL in the app, and configure your subscriptions.
Source settings are shared; appearance and connection preferences stay on each device.

## Project layout

- `app/` — Flutter client.
- `backend/human_attention/` — API, application services, domain rules, adapters, and persistence.
- `backend/server.example.toml` — documented server configuration.
- `docker-compose.yml` — backend deployment.
