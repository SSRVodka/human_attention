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

## Build the application

Install FVM and the native toolchain for your target:

- **Android:** Android SDK, command-line/build tools, and a compatible JDK (Android Studio
  includes one). This project manages the Android SDK with `android`.
- **Linux:** build on Linux with Clang, CMake, Ninja, pkg-config, GTK 3 development
  libraries, and the C++ standard-library development packages. See
  [Flutter's Linux setup](https://docs.flutter.dev/platform-integration/linux/setup).
- **Windows x64:** build on Windows with Visual Studio's **Desktop development with C++**
  workload and Windows SDK. See
  [Flutter's Windows setup](https://docs.flutter.dev/platform-integration/windows/setup).

From the repository root, install the Flutter version pinned in `.fvmrc` and fetch dependencies:

```sh
fvm install
cd app
fvm flutter pub get
fvm flutter doctor -v
```

Resolve the toolchain issues reported for your target. Run the following build commands from `app/`;
an emulator or connected device is not required.

### Android APK

Accept Android SDK licenses if prompted:

```sh
fvm flutter doctor --android-licenses
fvm flutter build apk --release
```

The APK is `app/build/app/outputs/flutter-apk/app-release.apk` (relative to the repository root).
Copy it to the device and open it to install, allowing installation from that source when prompted.

For smaller, architecture-specific APKs:

```sh
fvm flutter build apk --release --split-per-abi
```

These appear in the same directory as `app-arm64-v8a-release.apk`,
`app-armeabi-v7a-release.apk`, and `app-x86_64-release.apk`. Choose the APK matching
the device; most current phones use ARM64.

The current Gradle configuration signs release builds with the debug key.
For distribution, configure your own release signing key in
`app/android/app/build.gradle.kts` using
[Flutter's signing instructions](https://docs.flutter.dev/deployment/android#sign-the-app).
Keep that key for future updates and keep it outside Git.

### Linux executable

```sh
fvm flutter build linux --release
./build/linux/x64/release/bundle/human_attention
```

On an x64 host, the distributable directory is `app/build/linux/x64/release/bundle/`.
Ship the entire directory, including `lib/` and `data/`. The destination machine needs
the matching architecture and compatible Linux runtime libraries, including GTK 3.

### Windows executable

Run in PowerShell on the Windows build machine:

```powershell
fvm flutter build windows --release
.\build\windows\x64\runner\Release\human_attention.exe
```

Distribute the entire `app/build/windows/x64/runner/Release/` directory, including
the DLLs and `data/`. The destination machine needs the Microsoft Visual C++ x64 runtime.
See [Flutter's Windows deployment guide](https://docs.flutter.dev/deployment/windows).

### Backend connection

Set the backend URL in the app's settings after installation. To supply a different initial
default, append `--dart-define=API_URL=http://YOUR_SERVER:8787` to any build command.
Use an address reachable from the device; `127.0.0.1` refers to that device itself.
A saved connection setting takes precedence over the build-time default.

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
