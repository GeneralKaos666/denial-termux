# Denial on Termux with Project Chameleon — Design

**Date:** 2026-12-31
**Status:** Approved for planning
**Scope:** Native Termux/bionic port of Denial to run a real DRM/KMS session
under Project Chameleon, built in CI and installed on device from a Termux
package.

## Intent and why

Run Denial on an Android phone as a Linux Wayland desktop without root, proot,
proot-distro, or a glibc userland. Project Chameleon supplies the standard
Linux device interfaces Termux programs normally lack—DRM/KMS card, render
node, GBM, EGL/GLES, Vulkan, udev/evdev and input—backed by public Android
APIs. Denial already runs on Linux ARM64 as a Smithay/DRM compositor, so the
port is about moving Denial's runtime to Android bionic, not writing a new
compositor.

The port is developed on the user's existing fork
(`GeneralKaos666/denial-termux`). Device work installs CI-built artifacts; the
Flutter engine, Dart shell, Rust workspace and Settings are all built in CI,
never on the phone.

## Goals

- `chameleon denial-session` starts a real Denial DRM/KMS session on the
  Chameleon card, not a nested Wayland compositor.
- Denial's Flutter shell renders and accepts input.
- At least one Wayland client launches and draws through Denial.
- Display resize/rotation from Chameleon reaches Denial as connector mode
  change/hotplug and works.
- Settings (`denial-settings`, including Welcome) builds for bionic, opens on
  the real session, changes a setting live, and persists it across restart.
- CI produces verified, installable Termux `.deb` artifacts containing all
  runtime components for aarch64.
- Existing Linux builds and behavior remain intact.

## Non-goals for the first milestone

- Droidloom and Android app windows.
- Android notification, fingerprint, mobile data, telephony, haptics and other
  Denial Mobile bridges.
- Systemd user-manager integration, systemd-oomd protection, logind lock/sleep,
  PAM/Polkit authentication stack.
- Xwayland and native X11 applications.
- Stagecraft Vulkan as the default rendering path (validated after GLES is
  stable).
- Plugin manager, portal, protocol/permission work, Android clipboard bridge
  and input-method-v1 compatibility.
- Upstreaming the port to denialwm/denial or changing Chameleon's design.

## Constraints and known facts

- Chameleon runs native Termux/bionic programs and explicitly does not support
  glibc distros or proot/chroot for its device layer. Existing Denial Linux
  binaries (glibc 2.39 baseline) cannot launch under Chameleon.
- Chameleon provides: one KMS connector/CRTC, primary and cursor planes,
  atomic commits/page flips/fences, binary syncobjs, no timeline syncobjs, no
  `ADDFB2` modifiers, 8-bit scanout, PRIME/dumb buffers, render node, libgbm
  AHardwareBuffers, EGL/GLES vendor, Vulkan ICD with DMA-BUF external memory
  and DRM format modifiers where the Android GPU driver supports them, udev
  shim and evdev devices, `LIBSEAT_BACKEND=noop`, and a D-Bus session.
- Chameleon's Android clipboard bridge uses KWin's `ext_data_control_v1`;
  Denial does not implement that protocol. Internal Wayland clipboard can work;
  Android clipboard exchange is later work.
- Chameleon's `chameleon-ime` targets `zwp_input_method_v1`; Denial has its own
  on-screen keyboard and input-method-v2 implementation. First milestone uses
  Denial's keyboard and treats Chameleon IME adapter as later work.
- Denial's Flutter engine is a custom fork (`denial/3.50.3`) exporting raw
  embedder symbols and Stagecraft hooks. A stock Flutter Termux engine,
  including the GTK `libflutter_linux_gtk.so` built by flutter-for-termux,
  cannot replace it. The fork's upstream framework revision matches the
  Termux 3.50.3 Flutter base, so the Termux bionic patches can be ported onto
  the Denial fork.
- Settings is a GPUI application from denial-apps pinned by
  `settings/SOURCE_LOCK.json`; it renders with Vulkan and needs a working
  Chameleon Vulkan device/Wayland WSI. Settings binaries and assets must be
  built in CI for bionic alongside Denial.
- The reference device is arm64, Android 16, with Chameleon 0.2.0 and Termux
  libraries already installed. Other aarch64 Android 10+ devices are intended
  to work to the extent Chameleon does.
- The reference Chameleon target is the installed `chameleon 0.2.0` package.
  The user's `GeneralKaos666/Project-Chameleon` `termux-fork` (currently commit
  `16ed36e`) is newer than the installed package; treat it as a possible future
  target, not the first-milestone baseline. Record the package version and
  `chameleon --report` output with acceptance results.
- Termux supplies the standard development/runtime libraries and headers:
  `libdrm`, `libinput`, `libseat`, `libudev-zero`, `libwayland`,
  `libxkbcommon`, Fontconfig, `libglvnd`, `vulkan-loader-generic`,
  `libandroid-stub`, etc. Chameleon supplies runtime preloads/shims and
  glvnd/ICD JSON files from its package; it publishes no development headers
  Denial should link against.
- CI runs on GitHub-hosted Ubuntu runners in the fork. No self-hosted runner or
  GCP builder credentials are assumed available to the fork.
- CI acceptance is artifact verification only. Real-device acceptance is
  manual; CI does not need adb or a phone runner.

## Approaches considered

1. **Native bionic DRM port under Chameleon (chosen).** Cross-build Denial
   and Settings for Termux/bionic in CI, install a Termux package, and run
   `deniald` under `chameleon` using the fake DRM card. Real session, real
   scanout, meets the goal.
2. **Nested Denial inside KWin on Chameleon.** Only userspace portability is
   exercised; avoids KMS behavior but is not a real session and misses scanout,
   hotplug and output handling. Useful only as an optional early fallback
   diagnostic.
3. **Run existing glibc Denial in a proot/chroot.** Rejected by scope and by
   Chameleon's inability to load Android GPU drivers into glibc programs.

## Chosen design

### Build and packaging

- Add a Termux/bionic build path separate from the Linux Arch/Debian/Fedora
  builders. Reuse the Termux sysroot, NDK and bionic patch knowledge from
  `GeneralKaos666/flutter-for-termux` at commit
  `8ec83ba8c39f47e956b4a982520ccf1a325566c9` (tag `3.50.3-1`), whose
  `patches/engine.patch`, `patches/dart.patch` and `patches/skia.patch` are the
  starting point.
- Keep all bionic-only changes as patch series plus a bionic source lock in
  this repository (for example under `packaging/termux/`). Do not edit the
  Linux `settings/SOURCE_LOCK.json`, and do not require CI to push to another
  repository.
  - Engine base: Denial's Flutter fork `denial/3.50.3` at
    `d427f684692103d52943240a392c0d009e91987c` (`denialwm/flutter`), with the
    Termux bionic patches ported on top in the port repository.
  - Settings base: the denial-apps/GPUI commits in
    `settings/SOURCE_LOCK.json`; bionic patches live in the port repository
    and apply to read-only clones in CI. If a change must live in a fork, pin
    that fork commit in the bionic lock.
  - CI clones public sources read-only with its repository token.
- Cross-build Rust for `aarch64-linux-android`; build the Flutter engine and
  Dart shell with the Termux clang/bionic toolchain; build Settings with its
  pinned denial-apps and GPUI commits for `aarch64-linux-android`.
- First milestone compiles the Denial compositor without Xwayland
  (`--no-default-features --features flutter`) and builds the Settings binary
  only (`denial-settings`/Welcome are one program). Polkit agent and plugin
  manager from the same denial-apps workspace are later work.

### Runtime library contract

- Rust, engine and Settings link only against the standard ABI of the Termux
  sysroot packages (headers and `pkg-config` from the Termux rootfs) and common
  Android/bionic libraries. Do not include or link Chameleon-internal headers
  such as `chameleon_proto.h`; Denial is an ordinary program under the
  standard interfaces.
- Chameleon owns the runtime device layer in `$PREFIX/lib/chameleon`:
  `libchameleon.so`, `libchameleon_udev.so`, its `libgbm.so`, the EGL vendor
  JSON and the Vulkan ICD JSON. The `chameleon` launcher sets `LD_PRELOAD`,
  `LD_LIBRARY_PATH`, `__EGL_VENDOR_LIBRARY_FILENAMES`, `VK_ADD_DRIVER_FILES`
  and `LIBSEAT_BACKEND=noop` for the session. Denial and Settings use the
  normal sonames (`libEGL.so.1`, `libGLESv2.so.2`, `libgbm.so`, Vulkan loader,
  etc.); Chameleon resolves them at runtime.
- Do not bundle a duplicate `libgbm`, EGL/GLES, Vulkan loader, DRM, input,
  seat, udev, Wayland or XKB library in the Denial `.deb`. The package depends
  on `chameleon` and the needed Termux packages; CI derives/checks the
  dependency set from the built ELFs' needed libraries and the standard Termux
  package names. No Chameleon headers or ABI version are needed at build time
  beyond the installed Termux sysroot.
- Package a Termux `.deb` under `$PREFIX/opt/denial`:
  - compositor and control binaries (`deniald`, `denialctl`, etc.);
  - Flutter engine, Dart `libapp.so`, assets and ICU data;
  - Settings/Welcome binary, desktop entries, icons and license files;
  - session launcher, default session configuration and static assets.
- Expose `$PREFIX/bin/denial-session`, `$PREFIX/bin/denialctl` and
  `$PREFIX/bin/denial-settings`. No `/usr/bin` or systemd paths are required at
  runtime.
- First-milestone delivery is the workflow's `.deb` artifact, installed on the
  device with `apt install ./denial_...aarch64.deb`/`dpkg -i`. No signed Termux
  APT repository or `pkg install` channel is required yet.
- Keep the Linux package builders and existing source locks unchanged. The
  Termux build uses a dedicated bionic source lock/manifest for bionic-specific
  build inputs.

### CI pipeline

New GitHub Actions workflow in `GeneralKaos666/denial-termux` on GitHub-hosted
Ubuntu runners. Not on Termux. No self-hosted runner is assumed; keep the
engine job cacheable/splittable to fit hosted-runner limits, and use a larger
runner only if the engine cannot fit. Jobs:

1. **Engine:** provision Termux sysroot/NDK, check out the Denial Flutter fork,
   apply/retain the bionic patches and GN configuration, build the raw
   `libflutter_engine.so` plus host `gen_snapshot` and required tool artifacts.
   Cache by source commit + patch hash + GN args; rebuild only when engine
   inputs change.
2. **Shell:** using the engine artifacts and pinned Denial Flutter SDK,
   assemble the Dart shell AOT bundle on the CI runner. Produce `libapp.so`,
   `flutter_assets`, `icudtl.dat`.
3. **Rust:** cross-build the compositor/control workspace for
   `aarch64-linux-android` against the Termux sysroot. Run host-side checks and
   preserve existing Linux test coverage.
4. **Settings:** fetch denial-apps and GPUI at `settings/SOURCE_LOCK.json`
   commits, cross-build Settings for `aarch64-linux-android` against the
   Termux sysroot, and collect its runtime assets.
5. **Package:** assemble the `.deb`, verify aarch64 ELF architecture, bionic
   linkage/no glibc dependency, needed-library dependency mapping, checksums,
   and expected path layout. Upload the `.deb` as the workflow artifact.

Rust and Settings jobs can run beside the engine job. Shell and package depend
on engine. Trigger on pushes to the port branch and manual dispatch; path
filters avoid unnecessary work. CI verifies artifacts only; real-device
acceptance is manual on the reference phone.

### Session and startup

- `denial-session` is adapted to Termux paths and detects it is running inside
  a Chameleon session. It starts `deniald` directly and owns its lifecycle;
  systemd targets and service files are skipped.
- Chameleon preloads its device layer, libgbm, EGL vendor and Vulkan ICD into
  the whole session. Denial finds `card0`/`renderD128` (or the shifted
  Chameleon numbers) through udev as usual. No Chameleon-specific DRM backend
  is written.
- libseat uses Chameleon's `LIBSEAT_BACKEND=noop`. Seat activation stays
  compatible with the existing Denial lifecycle.
- Chameleon records the Wayland socket bound by the compositor. Denial should
  be discovered automatically; preserve `CHAMELEON_WAYLAND_SOCKET` as a
  diagnostic/fallback path if socket discovery fails.
- D-Bus is the session bus Chameleon provides. Denial may publish activation
  environment when available, but the first milestone does not depend on
  portals or a user systemd manager.
- Settings gains a bionic build; `denial-settings --welcome --autostart` and
  the Settings binary are launched from the existing compositor path. The
  Polkit agent is not required for the first milestone; any missing-helper path
  is disabled gracefully.

### Rendering and KMS

- First milestone uses Denial's GLES/EGL renderer
  (`DENIAL_NO_VULKAN=1` or capability fallback) through Chameleon's GBM/EGL
  stack. This keeps the first real session independent of Stagecraft's Vulkan
  requirements.
- Denial's KMS path must tolerate Chameleon's hardware surface:
  - one connector/CRTC;
  - primary + cursor plane only, no overlay planes;
  - implicit/no explicit DRM modifier support;
  - 8-bit scanout only, no HDR/10-bit;
  - binary syncobjs, no timeline syncobjs;
  - hotplug/mode changes when the Chameleon app rotates or resizes.
- Implement these as capability-driven fallbacks in Denial (probe DRM
  properties/caps and negotiated formats), not as scattered Chameleon-only
  branches. Detect and disable unsupported HDR, color pipeline, overlay
  direct-scanout and VRR features.
- The renderer must find a format shared between EGL/GBM rendering and the
  Chameleon primary plane. If the existing explicit-modifier path is required,
  add an implicit/linear fallback compatible with Chameleon's card instead of
  forcing explicit modifiers.
- Stagecraft Vulkan is validated after GLES works, using Chameleon's Vulkan
  ICD. It requires Vulkan 1.3, DMA-BUF external memory, DRM format modifiers
  and KMS-compatible buffer import; if those are unavailable on a phone or
  conflict with implicit KMS modifiers, Denial stays on GLES.
- Settings uses Chameleon's Vulkan Wayland WSI independently; verify that the
  Vulkan device and swapchain work even when Denial's own renderer uses GLES.

### Input and phone behavior

- Chameleon exposes touchscreen, touchpad, mouse and hardware keyboard as evdev
  devices. Denial's libinput backend reads them without a Chameleon-specific
  input backend.
- Use Denial's native touch keyboard/input-method-v2 support initially. Do not
  require `chameleon-ime`; adapting Chameleon's input method later is separate
  work.
- Chameleon connector changes on app rotation/keyboard resize should arrive as
  hotplug + connector mode change. Verify the shell and Settings respond.
- Phone-specific Denial Mobile integrations remain unavailable through
  Chameleon until a dedicated bridge exists.

### Chameleon changes

Prefer zero Chameleon changes. Denial should consume the standard interface
Chameleon already exposes. Only if a required standard behavior is missing or
wrong (for example Wayland socket discovery, DRM modifier/plane negotiation or
fence semantics) should a minimal, separately tested Chameleon fix be
considered. Do not fork Chameleon as the default plan.

## Milestones and acceptance

1. **CI foundation:** Termux sysroot/NDK provisioning, bionic engine build,
   shell build, Rust cross-build, Settings cross-build and package job all
   succeed in CI and upload artifacts.
2. **First real DRM frame:** install `.deb` on the reference phone, run
   `chameleon denial-session`, confirm deniald owns the Chameleon card and an
   atomic commit is presented. Use GLES path.
3. **Interactive session:** touch/mouse/keyboard input works; a Wayland client
   launches; shell responds; no compositor crash.
4. **Phone geometry:** rotation/resize/hotplug updates connector mode and
   layouts.
5. **Settings:** open Settings and Welcome on the real session, change a setting
   live, restart session, confirm persistence.
6. **Later:** clipboard bridge, input-method-v1 adapter, portal, plugin manager,
   Xwayland, Stagecraft Vulkan, Android integrations.

First milestone acceptance on the reference device: CI-built Termux package
installs; `chameleon denial-session` shows Denial shell on real DRM; input and
Wayland client launch work; rotation/resize works; Settings opens and persists
a change.

## Risks

- **KMS/format negotiation:** Chameleon's implicit modifiers, limited planes
  and 8-bit scanout may not match Denial's existing renderer/KMS assumptions.
  Mitigate with the earliest real-frame test before porting peripheral features.
- **Engine fork merge:** Denial's Flutter fork changes must coexist with Termux
  bionic GN/toolchain patches. Keep patches split by purpose and cache the
  engine build; verify raw embedder exports and ABI at package time.
- **CI time:** engine builds are long. Cache rigorously and split jobs; use a
  stronger runner if needed. Never build engine on the phone.
- **Settings/Vulkan:** Settings requires Vulkan while Denial's first milestone
  uses GLES. Prove Chameleon Vulkan WSI works independently and report failure
  without silently dropping Settings from scope.
- **Missing desktop services:** no systemd/logind/PAM/Polkit portal stack in
  Termux. Keep these optional and avoid startup hard dependencies.
- **Android/Chameleon integration gaps:** clipboard, IME, notifications and
  Droidloom are outside the first milestone; document them as limitations
  rather than faking support.

## Decisions left to the builder

- Exact Termux `.deb` package name/versioning and install directory layout
  details.
- Exact workflow file names, runner class, cache keys and artifact retention.
- Whether to share CI setup scripts with flutter-for-termux by copying or
  referencing a pinned version.
- How to structure bionic capability checks in Rust and Dart without disturbing
  Linux builds.
- Exact GLES fallback and DRM format/modifier negotiation implementation.
- Whether Settings first milestone builds only `denial-settings` or also the
  Welcome entry wrapper (same binary).
