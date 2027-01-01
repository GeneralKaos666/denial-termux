# Denial Termux Chameleon Port Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build, package and run Denial as a native Termux/bionic DRM/KMS compositor on Project Chameleon, with Denial shell, input, a Wayland client and Settings working on the reference phone.

**Architecture:** Keep Denial's existing Smithay DRM/GBM/EGL/Vulkan/udev/libinput paths, cross-build its Rust workspace, raw Flutter engine, Dart shell and Settings for `aarch64-linux-android` in CI, and run `deniald` under Chameleon's standard device layer. Bionic-only patches and source pins live in this repository; Linux builds and locks stay unchanged.

**Tech Stack:** Rust/Smithay, Flutter engine fork (`denial/3.50.3`), Dart AOT shell, GPUI Settings, Project Chameleon 0.2.0, Termux bionic sysroot, Android NDK r30/clang, GitHub Actions, Termux `.deb`/dpkg.

**Spec:** [docs/specs/2026-12-31-denial-termux-chameleon-port-design.md](../specs/2026-12-31-denial-termux-chameleon-port-design.md)

## Global Constraints

- Target: arm64 Android 10+ Termux/bionic only. No proot, proot-distro, chroot, glibc or Linux ARM64 binaries.
- All artifacts (engine, shell, Rust workspace, Settings, `.deb`) are built in CI on GitHub-hosted Ubuntu in `GeneralKaos666/denial-termux`; Termux only installs artifacts.
- Never edit `settings/SOURCE_LOCK.json` or the Linux engine lock; keep bionic-only source pins and patch series under `packaging/termux/`.
- CI clones Flutter, denial-apps and GPUI read-only; no workflow pushes to another repository.
- First milestone renders Denial with GLES: default `DENIAL_NO_VULKAN=1`. No Xwayland, systemd user manager, PAM/Polkit stack, portal, plugin manager, Droidloom or Android Mobile bridges.
- Settings is included: build `denial-settings`/Welcome for bionic and verify it opens and persists a setting on the device session. Do not build the Polkit agent or plugin manager in the first milestone.
- Runtime links Termux syroot ABI only; do not include Chameleon headers or bundle copies of Chameleon/standard graphics libraries.
- Chameleon baseline is the installed `chameleon 0.2.0` package. Do not modify Chameleon unless a verified standard-interface gap requires it.
- Existing Linux builds, tests and package metadata must remain unchanged in behavior.
- CI verifies artifacts only; real-device acceptance is manual on the reference NX789J device.

## Review Focus

- A packaged binary links glibc or wrong architecture: package verification must reject every non-aarch64 or glibc-dependent ELF, including the engine, Rust binaries, Settings and any `.so`.
- Stock or incomplete Flutter engine artifact is packaged: engine checks must require Denial raw embedder exports, not just `libflutter_engine.so` existence.
- Chameleon exposes only implicit KMS modifiers with an explicit-linear EGL/Vulkan format set: scanout negotiation must fall back to a compatible implicit/linear format and unit tests must pin it.
- Termux has no systemd/logind/Polkit/Xwayland: `denial-session` must start without calling them or requiring those binaries.
- Chameleon shifts DRM node numbers (`CHAMELEON_DRM_CARD=2`, `CHAMELEON_DRM_RENDER=130`): session startup must pass the shifted nodes to `deniald`.
- Settings is a Vulkan Wayland client: package/build checks must keep it in the artifact and device acceptance must confirm Vulkan WSI works independently of Denial's GLES path.

---

### Task 1: Termux build contract, source lock and sysroot

**Files:**
- Create: `packaging/termux/source-lock.json`
- Create: `packaging/termux/sysroot.toml`
- Create: `packaging/termux/sysroot.py`
- Create: `tools/denial-termux`
- Test: `tools/test-denial-termux`

**Interfaces:**
- `tools/denial-termux lock <path>` prints a lock value (`flutter.revision`, `flutter_for_termux.revision`, `chameleon.minimum_package_version`).
- `tools/denial-termux cache-key engine|settings` prints a deterministic 64-hex SHA-256 cache key. It hashes the relevant source-lock fields, patch files, and `settings/SOURCE_LOCK.json` plus any bionic `settings` lock overrides for settings.
- `tools/denial-termux sysroot --out DIR` populates a Termux aarch64 sysroot from `packaging/termux/sysroot.toml` using Python tooling pinned by `flutter_for_termux` and `sysroot.py`; output contains `DIR/usr` linked to the Termux payload and `DIR/usr/lib/pkgconfig`.
- `DENIAL_TERMUX_ROOT` overrides the repository root for tests; default is the checkout root.

- [ ] **Step 1: Write the failing contract test**

Create `tools/test-denial-termux` as a Python `unittest` script that:
- asserts the lock values are `flutter.revision=d427f684692103d52943240a392c0d009e91987c`, `flutter_for_termux.revision=8ec83ba8c39f47e956b4a982520ccf1a325566c9`, `chameleon.minimum_package_version=0.2.0`;
- checks `cache-key engine` is a 64-hex value, deterministic, and changes when a temporary copy of `packaging/termux/patches/flutter/termux-engine.patch` changes;
- checks `cache-key settings` changes when `settings/SOURCE_LOCK.json` changes in a temporary root;
- checks `packaging/termux/sysroot.toml` includes `libseat`, `libinput`, `libudev-zero`, `libandroid-stub`, `libdrm`, `libglvnd`, `vulkan-loader-generic`, `libwayland`, `libxkbcommon`, `fontconfig` and `dbus`.

- [ ] **Step 2: Run the test to verify it fails**

Run: `python3 tools/test-denial-termux`
Expected: FAIL because `packaging/termux/source-lock.json` and `tools/denial-termux` do not exist.

- [ ] **Step 3: Implement the lock and CLI contract**

Create `packaging/termux/source-lock.json`:

```json
{
  "schema_version": 1,
  "flutter": {
    "repository": "https://github.com/denialwm/flutter.git",
    "revision": "d427f684692103d52943240a392c0d009e91987c"
  },
  "flutter_for_termux": {
    "repository": "https://github.com/GeneralKaos666/flutter-for-termux.git",
    "revision": "8ec83ba8c39f47e956b4a982520ccf1a325566c9"
  },
  "chameleon": {
    "minimum_package_version": "0.2.0"
  }
}
```

Create `packaging/termux/sysroot.toml` with the Termux main/x11 package lists needed by the engine and Rust/Settings builds. Start from the package list in flutter-for-termux `build.toml` at the locked revision, then add Denial's missing build dependencies (`libseat`, `libinput`, `libudev-zero`, `libandroid-stub`, `libpulse`, `xkeyboard-config`, `pulseaudio` only if needed by a link check). Create `packaging/termux/sysroot.py` as the small Termux apt-package extractor/lock writer for this file, using `dpkg-deb -x` and the same sysroot layout (`data/data/com.termux/files/usr` plus `usr -> data/data/com.termux/files/usr`). Implement `tools/denial-termux` with the `lock`, `cache-key` and `sysroot` subcommands and `set -euo pipefail`; create empty patch directories under `packaging/termux/patches/flutter/` and `packaging/termux/patches/settings/` with `.gitkeep` files.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python3 tools/test-denial-termux`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packaging/termux/source-lock.json packaging/termux/sysroot.toml packaging/termux/sysroot.py tools/denial-termux tools/test-denial-termux packaging/termux/patches
git commit -m "build: add termux bionic source lock and sysroot contract"
```

---

### Task 2: Bionic Flutter engine build in CI

**Files:**
- Create: `packaging/termux/patches/flutter/termux-engine.patch`
- Create: `packaging/termux/patches/flutter/termux-dart.patch`
- Create: `packaging/termux/patches/flutter/termux-skia.patch`
- Create: `packaging/termux/patches/flutter/denial-termux.patch` (only when Denial fork build files need additional changes)
- Modify: `tools/denial-termux` (add `engine` subcommand)
- Create/Modify: `.github/workflows/termux.yml` (engine job)
- Test: `tools/test-denial-termux`

**Interfaces:**
- `tools/denial-termux verify-engine DIR` exits 0 only when the target engine is AArch64 bionic with the required Denial exports and the host compiler tool exists.
- `tools/denial-termux engine --out DIR` prints nothing on stderr except diagnostics and writes:
  - `DIR/engine-view/flutter` symlink to the checked-out Denial Flutter fork source;
  - `DIR/engine-view/out/denial_host_release/libflutter_engine.so` (host x64 tools library);
  - `DIR/engine-view/out/denial_host_release/clang_x64/gen_snapshot` or the host output's equivalent compiler tools;
  - `DIR/engine-view/out/denial_linux_arm64_release/libflutter_engine.so` (bionic aarch64);
  - `DIR/engine-view/out/denial_linux_arm64_release/clang_x64/gen_snapshot` (host x64);
  - `DIR/manifest.json` with SHA-256 values for the target engine and host compilers.
- Cache root: `DENIAL_TERMUX_CACHE_ROOT` (default `${XDG_CACHE_HOME:-$HOME/.cache}/denial/termux`); engine cache key from `tools/denial-termux cache-key engine`.

- [ ] **Step 1: Add a failing artifact check**

Add a test case to `tools/test-denial-termux` that creates a fake engine output directory and asserts `tools/denial-termux verify-engine DIR` rejects a `libflutter_engine.so` missing the exports `FlutterEngineGetProcAddresses`, `DenialFlutterEngineRequestFrameForExternalTextures` and `DenialFlutterEngineScheduleFrameForExternalTextures`. Run `python3 tools/test-denial-termux`; expect a new failing case until the verifier is implemented.

- [ ] **Step 2: Port the Termux bionic patches onto Denial's Flutter fork**

Copy the structure of `patches/engine.patch`, `patches/dart.patch` and `patches/skia.patch` from `GeneralKaos666/flutter-for-termux` at the locked revision into the three patch files. Adapt hunks to Denial's fork; keep Denial's Stagecraft/Slimpeller embedder changes. Record any additional fork changes in `denial-termux.patch`. Verify all patches apply cleanly to a clean checkout of Denial's Flutter fork at the locked revision: clone the fork into a temporary directory, then for each patch run `git -C "$checkout" apply --check "$patch"`.
Expected: no output, exit 0 for every patch.

- [ ] **Step 3: Implement `tools/denial-termux engine`**

Check out the locked Denial Flutter fork into the cache, apply patches in filename order, provision the Termux sysroot/NDK from Task 1, and run GN/Ninja. Use flutter-for-termux's `_termux_gn_args` values (`is_termux=true`, `custom_sysroot`, Termux target toolchain, API 26, `is_desktop_linux=false`) plus Denial's Slimpeller/Fontconfig/Vulkan embedder flags. Build the host x64 release engine and the bionic aarch64 release engine with the Denial raw `libflutter_engine.so` target. Stage the engine view and write `manifest.json`. Verify all three Denial embedder exports and that the target ELF is AArch64; use the verifier tested in Step 1.

- [ ] **Step 4: Add the CI engine job**

Create `.github/workflows/termux.yml` with `permissions: contents: read`, `on: workflow_dispatch` and a push trigger for the port branch, the engine cache, Ubuntu runner setup (Python, Ninja, depot_tools, NDK r30, Termux sysroot), `tools/denial-termux engine --out "$RUNNER_TEMP/engine"`, verification, and `actions/upload-artifact` for the engine view/manifest. Do not require write access to other repositories.

- [ ] **Step 5: Run the CI job and verify artifacts**

Run the workflow (`workflow_dispatch`). Expected: engine job passes; artifact contains `engine-view/out/denial_linux_arm64_release/libflutter_engine.so`; `readelf -h` reports `AArch64`; `nm -D` contains the three Denial exports; `readelf -d` has no `libc.so.6`.
If the engine exceeds the hosted-runner timeout, stop and report the runner limit; do not move the build to the phone.

- [ ] **Step 6: Commit**

```bash
git add packaging/termux/patches/flutter tools/denial-termux tools/test-denial-termux .github/workflows/termux.yml
git commit -m "build: cross-build denial flutter engine for termux bionic"
```

---

### Task 3: Dart shell bundle assembly in CI

**Files:**
- Modify: `tools/denial-termux` (add `shell` and `verify-bundle` subcommands)
- Modify: `.github/workflows/termux.yml` (shell job)
- Test: `tools/test-denial-termux`

**Interfaces:**
- `tools/denial-termux shell --engine DIR --out DIR` consumes the engine view, checks out/reuses the pinned Denial Flutter SDK, runs `flutter assemble` with target `linux-arm64`, host engine `denial_host_release`, local engine `denial_linux_arm64_release`, and writes `DIR/lib/libapp.so`, `DIR/lib/libflutter_engine.so`, `DIR/data/icudtl.dat`, `DIR/data/flutter_assets/`.
- `tools/denial-termux verify-bundle DIR` exits 0 only when all four expected paths exist, `libapp.so` and `libflutter_engine.so` are AArch64 ELF, neither needs `libc.so.6`, and `flutter_assets` is non-empty.

- [ ] **Step 1: Write failing bundle-verifier tests**

Add fixture cases to `tools/test-denial-termux`: a complete fake bundle passes `verify-bundle`; removing `lib/libapp.so`, removing `data/icudtl.dat`, an empty `flutter_assets`, or a fake glibc-needed ELF fails. Run `python3 tools/test-denial-termux`; expect failures because `verify-bundle` is not implemented.

- [ ] **Step 2: Implement `verify-bundle` and the shell job**

Implement `verify-bundle` using `readelf`/`nm` from the CI toolchain (or the same ELF helper used by Task 2). Implement `tools/denial-termux shell` with `flutter pub get` in `dart_shell` and:

```sh
flutter assemble \
  --local-engine-src-path="$ENGINE_VIEW" \
  --local-engine=denial_linux_arm64_release \
  --local-engine-host=denial_host_release \
  --suppress-analytics \
  --resource-pool-size="$BUILD_JOBS" \
  --output="$OUT" \
  -dTargetFile=lib/main.dart \
  -dBuildMode=release \
  -dTargetPlatform=linux-arm64 \
  -dDartObfuscation=false \
  -dTrackWidgetCreation=true \
  -dTreeShakeIcons=true \
  release_bundle_linux_arm64_assets
```

Copy the target engine `libflutter_engine.so` and `icudtl.dat` into the bundle. Add the shell job to `termux.yml`, depending on the engine artifact, caching the Flutter SDK checkout, verifying the bundle, and uploading the bundle artifact.

- [ ] **Step 3: Run tests and the CI shell job**

Run: `python3 tools/test-denial-termux`
Expected: PASS.
Run the workflow. Expected: shell job passes and uploads `bundle/lib/libapp.so`, `bundle/lib/libflutter_engine.so`, `bundle/data/icudtl.dat`, `bundle/data/flutter_assets/`.

- [ ] **Step 4: Commit**

```bash
git add tools/denial-termux tools/test-denial-termux .github/workflows/termux.yml
git commit -m "build: assemble denial dart shell bundle for termux"
```

---

### Task 4: Rust compositor cross-build for bionic

**Files:**
- Modify: `tools/denial-termux` (add `rust` subcommand)
- Modify: `.github/workflows/termux.yml` (rust job)
- Modify as required by compile errors: `compositor/**` (bionic cfg/feature gaps only)
- Test: existing `compositor` tests plus CI artifact checks

**Interfaces:**
- `tools/denial-termux rust --out DIR` builds `deniald` and `denialctl` for `aarch64-linux-android` with `--no-default-features --features flutter --locked --release --bin deniald --bin denialctl`, against the Termux sysroot, and writes `DIR/deniald` and `DIR/denialctl`.
- Environment uses `DENIAL_TERMUX_SYSROOT`, `DENIAL_TERMUX_NDK`, `CC_aarch64_linux_android`, `AR_aarch64_linux_android`, `CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER`, `PKG_CONFIG_ALLOW_CROSS=1`, `PKG_CONFIG_SYSROOT_DIR`, and `PKG_CONFIG_LIBDIR` pointing at the Termux sysroot `.pc` files.

- [ ] **Step 1: Add the failing Rust build job**

Add a `rust` job to `termux.yml` running `tools/denial-termux rust --out "$RUNNER_TEMP/rust"`, then checking:
- `readelf -h` reports AArch64 for `deniald` and `denialctl`;
- `readelf -d` contains no `libc.so.6`, `libm.so.6`, `libpthread.so.0`, `libdl.so.2` or `libgcc_s.so.1`;
- `readelf -l` interpreter, when present, is `/system/bin/linker64`;
- the Cargo command succeeded with `--no-default-features --features flutter` and no Xwayland feature.

Run the job before implementing the subcommand; expect failure.

- [ ] **Step 2: Implement `tools/denial-termux rust`**

Configure `cc`/linker/pkg-config against the Termux sysroot and run the Cargo command for `aarch64-linux-android`. Add Rust target via `rustup target add aarch64-linux-android` if missing. Build only `deniald` and `denialctl`; do not build `denial-portal`. Keep all existing Linux commands untouched.

- [ ] **Step 3: Fix bionic compile/link gaps**

Run the job; fix compile/link failures in the responsible module. Keep changes capability/feature driven and minimal: no new `#[cfg(target_os = "android")]` blocks where an existing `target_env`/feature check fits, and no change to Linux behavior. Dynamically loaded libraries (`libpam.so.0`, `libpulse.so.0`, `libddcutil`) must remain optional at runtime. The build must not link `libX11`, `libxcb`, `libxwayland` or Xwayland crates.

- [ ] **Step 4: Verify host tests still pass**

Run the existing focused unit tests on the host, for example:

```sh
cd compositor
cargo test --locked -p denial-kms kms_state
```

Expected: PASS. Then rerun the CI rust job; expected: PASS and artifacts uploaded.

- [ ] **Step 5: Commit**

```bash
git add tools/denial-termux .github/workflows/termux.yml compositor
git commit -m "build: cross-build denial compositor for termux bionic"
```

---

### Task 5: Chameleon KMS implicit-modifier fallback

**Files:**
- Modify: `compositor/kms/src/kms_state.rs`
- Test: `compositor/kms/src/kms_state/tests.rs`

**Interfaces:**
- `compatible_scanout_formats(fourccs, plane_formats, render_formats) -> Vec<AtlasFormat>` must return `AtlasFormat { code: Fourcc::Xrgb8888, modifiers: vec![Modifier::Linear] }` when every plane advertises only `Format { code: Xrgb8888, modifier: Modifier::Invalid }` and the renderer advertises either only implicit `Invalid` or explicit `Linear` for Xrgb8888.
- Existing explicit modifier negotiation and 10-bit preference remain unchanged when explicit modifiers are common.

- [ ] **Step 1: Write the failing KMS tests**

Add to `compositor/kms/src/kms_state/tests.rs`:

```rust
#[test]
fn implicit_only_plane_accepts_linear_renderer() {
    let plane = formats(&[(Fourcc::Xrgb8888, Modifier::Invalid)]);
    let renderer = formats(&[(Fourcc::Xrgb8888, Modifier::Linear)]);
    assert_eq!(
        compatible_scanout_formats(&SCANOUT_FOURCCS, &[&plane], &renderer),
        vec![AtlasFormat {
            code: Fourcc::Xrgb8888,
            modifiers: vec![Modifier::Linear],
        }]
    );
}

#[test]
fn implicit_only_plane_and_renderer_keep_linear_fallback() {
    let plane = formats(&[(Fourcc::Xrgb8888, Modifier::Invalid)]);
    let renderer = formats(&[(Fourcc::Xrgb8888, Modifier::Invalid)]);
    assert_eq!(
        compatible_scanout_formats(&SCANOUT_FOURCCS, &[&plane], &renderer),
        vec![AtlasFormat {
            code: Fourcc::Xrgb8888,
            modifiers: vec![Modifier::Linear],
        }]
    );
}
```

- [ ] **Step 2: Run the tests to verify the linear-renderer case fails**

Run: `cd compositor && cargo test --locked -p denial-kms implicit_only_plane`
Expected: `implicit_only_plane_and_renderer_keep_linear_fallback` passes if the existing fallback applies; `implicit_only_plane_accepts_linear_renderer` fails with an empty format list.

- [ ] **Step 3: Implement the fallback**

In `compatible_modifiers`, when no common explicit modifier remains, allow the implicit fallback if every plane advertises the implicit `Invalid` format and the renderer advertises either the implicit format or explicit `Linear` for the same `code`. Push `Modifier::Linear` as the allocation modifier; retain the existing `renderer_has_explicit_modifiers` logic above it so explicit compressed/linear choices still win.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd compositor && cargo test --locked -p denial-kms implicit_only_plane`
Expected: PASS. Run `cargo test --locked -p denial-kms kms_state`; expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add compositor/kms/src/kms_state.rs compositor/kms/src/kms_state/tests.rs
git commit -m "kms: accept implicit-only plane with linear renderer"
```

---

### Task 6: Settings bionic build in CI

**Files:**
- Create: `packaging/termux/patches/settings/*.patch` (bionic changes needed by denial-apps/GPUI)
- Modify: `packaging/termux/source-lock.json` only if a patched fork revision must be pinned
- Modify: `tools/denial-termux` (add `settings` subcommand)
- Modify: `.github/workflows/termux.yml` (settings job)
- Test: `tools/test-denial-termux`

**Interfaces:**
- `tools/denial-termux settings --sources DIR --out DIR` builds only the `settings` package (`cargo build --release --locked -p settings --target aarch64-linux-android`) from denial-apps and GPUI at the revisions in `settings/SOURCE_LOCK.json`, after applying `packaging/termux/patches/settings/*.patch` in filename order. It copies the resulting binary to `DIR/denial-settings`, plus the Settings/Welcome desktop files, icons, licenses and `SOURCE_LOCK.json` under `DIR/assets/`.
- `tools/denial-termux verify-settings DIR` exits 0 only when `DIR/denial-settings` exists, is AArch64 ELF, needs no glibc library, and its interpreter (if any) is `/system/bin/linker64`.

- [ ] **Step 1: Write failing Settings verifier tests**

Add fixture cases to `tools/test-denial-termux`: `verify-settings` accepts a fake AArch64 bionic binary with required assets; rejects missing binary, wrong architecture, glibc needed library, and missing desktop/icon/license assets. Run `python3 tools/test-denial-termux`; expect failures until the verifier is implemented.

- [ ] **Step 2: Implement the Settings build and patch series**

Fetch denial-apps and GPUI at `settings/SOURCE_LOCK.json` revisions, apply the bionic patch series, configure the Termux sysroot/NDK for `aarch64-linux-android`, and build `-p settings` only (do not build `polkit` or `denial-plugins`). If the pinned commits cannot build bionic even with patches, create/pin a fork commit in the bionic `source-lock.json` and note it in the patch series; never edit `settings/SOURCE_LOCK.json`. Stage the binary and assets expected by the package layout.

- [ ] **Step 3: Add the CI Settings job**

Add a `settings` job to `termux.yml` running in parallel with the engine job, invoking `tools/denial-termux settings` and `verify-settings`, and uploading the Settings artifact.

- [ ] **Step 4: Run tests and the CI Settings job**

Run: `python3 tools/test-denial-termux`
Expected: PASS.
Run the workflow. Expected: settings job passes; artifact contains `denial-settings` and assets; `readelf -h` reports AArch64; no glibc dependency.

- [ ] **Step 5: Commit**

```bash
git add packaging/termux/patches/settings packaging/termux/source-lock.json tools/denial-termux tools/test-denial-termux .github/workflows/termux.yml
git commit -m "build: cross-build denial settings for termux bionic"
```

---

### Task 7: Termux session launcher

**Files:**
- Create: `packaging/termux/denial-session`
- Create: `packaging/termux/session.conf`
- Test: `tools/test-denial-termux-session`

**Interfaces:**
- `packaging/termux/denial-session` runs under Termux `$PREFIX/bin`. Run outside Chameleon (`CHAMELEON_INIT` unset), it re-execs `chameleon <resolved launcher> --inside-chameleon`; inside the session it resolves:
  - `DENIAL_DRM_DEVICE` if set, else `/dev/dri/card${CHAMELEON_DRM_CARD:-...}` (fallback first `/dev/dri/card[0-9]*`);
  - `DENIAL_RENDER_DEVICE` if set, else `/dev/dri/renderD${CHAMELEON_DRM_RENDER:-...}` when known;
  - bundle `$prefix/opt/denial/bundle`, settings `$prefix/opt/denial/bin/denial-settings`, session config `$prefix/opt/denial/etc/session.conf` (overridable with `DENIAL_SESSION_CONFIG`, `DENIAL_FLUTTER_BUNDLE`, `DENIAL_SETTINGS_BINARY`, `DENIAL_OUTPUT_CONFIG`).
  - output config: the packaged `$prefix/opt/denial/etc/outputs.conf` is a read-only declarative template; the launcher synchronizes it to writable `$XDG_STATE_HOME/denial/outputs.conf` (or a writable `$XDG_CONFIG_HOME/denial/outputs.conf` when present) and passes that path to `deniald` so display changes persist.
  - exports `XDG_DATA_DIRS` with `$prefix/share` first (keeping `$XDG_DATA_DIRS` or `/usr/local/share:/usr/share`) and ensures an absolute writable `XDG_RUNTIME_DIR` (private mode-0700 `$prefix/tmp/denial-runtime` when unset or relative).
- It sources the session config, exports `DENIAL_SHELL_PROFILE`, `DENIAL_NO_VULKAN` default `1` (preserving explicit `0`), `DENIAL_POLKIT_AGENT` default `0`, `DENIAL_SETTINGS_BINARY`, `DENIAL_CONTROL_TOOL`, and runs `$prefix/opt/denial/bin/deniald --device ... [--render-device ...] --output-config ... --wayland --flutter-bundle ... --no-xwayland --no-polkit-agent`.
- It supports `--check` without starting the compositor, and never requires `Xwayland`, `systemctl`, or `denial-polkit-agent`.

- [ ] **Step 1: Write the failing launcher test**

Create `tools/test-denial-termux-session` (Python stubs, like `tools/test-denial-session-launchers`) that:
- builds a fake package prefix with `bin/denial-session`, `opt/denial/bin/deniald` recording args/env, fake `chameleon`, fake `Xwayland` absent and fake `systemctl` that fails if called;
- runs the launcher outside Chameleon and asserts it execs `chameleon <launcher> --inside-chameleon`;
- runs it with `CHAMELEON_INIT=1`, `CHAMELEON_DRM_CARD=2`, `CHAMELEON_DRM_RENDER=130` and asserts args include `--device /dev/dri/card2 --render-device /dev/dri/renderD130 --no-xwayland --no-polkit-agent` and env has `DENIAL_NO_VULKAN=1`, `DENIAL_POLKIT_AGENT=0`, `DENIAL_SETTINGS_BINARY=.../opt/denial/bin/denial-settings`;
- asserts `DENIAL_DRM_DEVICE` overrides `CHAMELEON_DRM_CARD`, explicit `DENIAL_NO_VULKAN=0` is preserved, and `--check` does not launch `deniald`.

- [ ] **Step 2: Run the test to verify it fails**

Run: `python3 tools/test-denial-termux-session`
Expected: FAIL because the launcher does not exist.

- [ ] **Step 3: Implement the launcher and default config**

Create `packaging/termux/session.conf` with the defaults (`: "${DENIAL_SHELL_PROFILE:=desktop}"`, `: "${DENIAL_NO_VULKAN:=1}"`, `: "${DENIAL_POLKIT_AGENT:=0}"` and comments) and implement `packaging/termux/denial-session` with the interface above. Resolve the launcher path with `readlink -f`, derive `prefix` as two directories above `bin`, and run the compositor in the wait/restart loop needed for Denial's restart status 75. Use `DENIAL_CONTROL_TOOL` and `DENIAL_SETTINGS_BINARY` for the shell; do not invoke systemd, logind, PAM, Polkit, Xwayland or Chameleon-specific protocols.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python3 tools/test-denial-termux-session`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packaging/termux/denial-session packaging/termux/session.conf tools/test-denial-termux-session
git commit -m "termux: add chameleon real-drm session launcher"
```

---

### Task 8: Termux package assembly and verification

**Files:**
- Create: `packaging/termux/deb/control.in`
- Modify: `tools/denial-termux` (add `package` and `verify` subcommands)
- Create: `tools/verify-denial-termux-package`
- Create: `tools/test-denial-termux-package`
- Modify: `.github/workflows/termux.yml` (package job)

**Interfaces:**
- `tools/denial-termux package --engine DIR --bundle DIR --rust DIR --settings DIR --out DIR/deb --version VERSION` builds a Termux `.deb` using `dpkg-deb --build --root-owner-group` with layout:
  - `.../usr/bin/denial-session` (executable script);
  - `.../usr/bin/denialctl` and `.../usr/bin/denial-settings` (relative symlinks into `../opt/denial/bin/`);
  - `.../usr/opt/denial/bin/{deniald,denialctl,denial-settings}`;
  - `.../usr/opt/denial/bundle/lib/{libflutter_engine.so,libapp.so}`, `.../usr/opt/denial/bundle/data/{icudtl.dat,flutter_assets/}`;
  - `.../usr/opt/denial/etc/{session.conf,outputs.conf}`;
  - `.../usr/share/applications/org.denialwm.{Settings,Welcome}.desktop` rewritten for Termux (`Exec`/`TryExec` = `denial-settings`, Welcome with `--welcome`), Settings icons, licenses and source locks.
- `tools/verify-denial-termux-package --deb FILE` unpacks the package and verifies package metadata (`Package: denial`, `Architecture: aarch64`, `Depends` includes `chameleon (>= 0.2.0)`, `bash`, `coreutils`, `xkeyboard-config` and the Termux runtime packages), expected paths, Termux launcher shebang and rewritten desktop entries, that every ELF is AArch64, no glibc `DT_NEEDED`, interpreter if present is `/system/bin/linker64`, engine exports include the three Denial symbols, and bundle/asset files are present.

- [ ] **Step 1: Write the failing package verifier tests**

Create `tools/test-denial-termux-package` using a temporary fake `dpkg-deb`/`readelf`/`nm` PATH and fixture package tree: verifier accepts a complete bionic/aarch64 fixture with Denial exports; rejects missing `libapp.so`, missing `denial-session`, an x86_64 ELF, a `libc.so.6` dependency, a glibc interpreter, missing Denial exports, and wrong `Depends`. Run `python3 tools/test-denial-termux-package`; expect failures before implementation.

- [ ] **Step 2: Implement package and verifier**

Create `packaging/termux/deb/control.in` with `Package: denial`, `Architecture: aarch64`, `Maintainer: GeneralKaos666 <xkiller1177@gmail.com>`, `Section: x11`, `Priority: optional`, `Depends: chameleon (>= 0.2.0), bash, coreutils, xkeyboard-config, libandroid-stub, libglvnd, vulkan-loader-generic, libdrm, libinput, libseat, libudev-zero, libwayland, libxkbcommon, fontconfig, dbus, libc++` (adjust only from actual `DT_NEEDED` verification; keep the dependency set explicit and checked). Implement `tools/denial-termux package` to stage the layout, substitute `Version`, copy `packaging/arch/outputs.conf`, rewrite the Settings/Welcome desktop `Exec`/`TryExec` lines for Termux, and build the `.deb`. Implement `tools/verify-denial-termux-package` per the interface. Put the ELF/linker checks in a shared Python helper used by `verify`,`verify-bundle`, and `verify-settings`.

- [ ] **Step 3: Add the CI package job**

Add a `package` job to `termux.yml`, depending on engine, shell, rust and settings, downloading the artifacts, running `tools/denial-termux package ... --version "0.0.0+termux.${GITHUB_RUN_ID}.${GITHUB_RUN_ATTEMPT}"`, running `tools/verify-denial-termux-package`, and uploading the `.deb` artifact.

- [ ] **Step 4: Run tests and the CI package job**

Run: `python3 tools/test-denial-termux-package`
Expected: PASS.
Run the workflow. Expected: package job passes and uploads `denial_<version>_aarch64.deb` (matching the package name in `control.in`).

- [ ] **Step 5: Commit**

```bash
git add packaging/termux/deb tools/denial-termux tools/verify-denial-termux-package tools/test-denial-termux-package .github/workflows/termux.yml
git commit -m "build: package and verify denial for termux"
```

---

### Task 9: Final CI wiring, install and acceptance documentation

**Files:**
- Modify: `.github/workflows/termux.yml` (final triggers, concurrency, artifact retention and job wiring)
- Create: `docs/TERMUX_CHAMELEON.md`
- Test: `tools/test-denial-termux`, `tools/test-denial-termux-session`, `tools/test-denial-termux-package`

**Interfaces:**
- Workflow triggers on pushes to the port branch (`main` in `GeneralKaos666/denial-termux`) and `workflow_dispatch`; it uses path filters for `.github/workflows/termux.yml`, `packaging/termux/**`, `packaging/arch/outputs.conf`, `tools/denial-termux*`, `tools/lib/denial_termux_elf.py`, `tools/verify-denial-termux-package`, `rust-toolchain.toml`, `compositor/**`, `dart_shell/**`, `settings/SOURCE_LOCK.json`, `settings/org.denialwm.*.desktop` and `prebuilt/flutter-engine/SOURCE_LOCK.json`. Concurrency cancels superseded branch runs. Artifacts retain 14 days; no publishing/signing.
- `docs/TERMUX_CHAMELEON.md` documents: install the workflow `.deb` with `apt install ./denial_...aarch64.deb` (or `dpkg -i`), start with `denial-session` or `chameleon denial-session`, run `chameleon --probe` first, and use `chameleon --debug-log denial-session` plus `chameleon --report` for reports.

- [ ] **Step 1: Finalize workflow wiring**

Ensure all five jobs are connected (`engine` and `settings` run in parallel; `shell` depends on `engine`; `rust` independent; `package` depends on `engine`, `shell`, `rust`, `settings`), use `ubuntu-24.04`, `contents: read`, pinned action SHAs consistent with the repository, and no `pull_request` write permissions. Add a CI assertion that the checked-out workflow does not reference `self-hosted`, `denial-builder`, GCP secrets, or write tokens.

- [ ] **Step 2: Write the install/acceptance guide**

Create `docs/TERMUX_CHAMELEON.md` with exact commands and a manual acceptance checklist:
1. install package on the NX789J reference phone;
2. `chameleon --probe` passes GLES and reports Vulkan availability (record output);
3. `denial-session` opens the Denial shell on the Chameleon real DRM card with `DENIAL_NO_VULKAN=1`;
4. touch/mouse/keyboard input works; launch a Wayland client and confirm it draws;
5. rotate/resize the Chameleon app and confirm the shell follows the connector mode;
6. open Settings, change a setting live, restart the session, confirm persistence;
7. record limitations: no Android clipboard/IME bridge, no Droidloom, no Xwayland, no Stagecraft Vulkan by default.

- [ ] **Step 3: Run the full local test set**

Run:

```sh
python3 tools/test-denial-termux
python3 tools/test-denial-termux-session
python3 tools/test-denial-termux-package
```

Expected: all PASS.

- [ ] **Step 4: Run the completed CI workflow and inspect the artifact**

Run the workflow manually. Expected: all jobs pass; `.deb` artifact uploads; `verify-denial-termux-package` passes. Report the artifact name, job results and any hosted-runner timeout; do not deploy automatically.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/termux.yml docs/TERMUX_CHAMELEON.md
git commit -m "docs: document termux chameleon port install and acceptance"
```

---

## Self-Review

- **Spec coverage:** Tasks cover source lock/sysroot, bionic engine, Dart shell, Rust compositor, GLES/KMS fallback, Settings, session startup, `.deb` packaging/verification and CI/docs. Deferred items from the spec (portal, plugin manager, Xwayland, Stagecraft Vulkan, Android bridges) stay out of milestone 1.
- **Step scan:** Each task has an independently checkable deliverable: contract tests, engine exports/cache, bundle verification, bionic ELF/link checks, KMS unit tests, Settings verification, session launcher stub tests, package verifier tests, and final CI/doc checks.
- **Type consistency:** `tools/denial-termux` subcommands (`lock`, `cache-key`, `sysroot`, `engine`, `shell`, `verify-bundle`, `rust`, `settings`, `verify-settings`, `package`, `verify`) and path names are used consistently across tasks; package layout matches launcher paths.
- **Review Focus:** The six identified failure classes have tests in Tasks 2/3/5/7/8 and the device checklist in Task 9.
- **Proportion:** The plan pins interfaces, paths, assertions and commands; implementation bodies remain for the builder.
