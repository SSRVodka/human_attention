
## Build the App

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


