# Denial on Termux with Project Chameleon

This guide covers installing and manually accepting the first-milestone
Termux/bionic build of Denial on the reference NX789J phone under Project
Chameleon. The compositor, Flutter engine, Dart shell, Rust workspace, Settings
and `.deb` package are built in CI on GitHub-hosted Ubuntu runners in
`GeneralKaos666/denial-termux`; the phone only installs the resulting artifact.

## CI workflow and artifacts

The workflow is `.github/workflows/termux.yml`. It runs on pushes to
`termux-chameleon-port` and `main` when the port's build inputs change, and on
`workflow_dispatch`. The jobs are:

- `guard`: checks that the workflow stays hosted-only and read-only.
- `engine`: builds the raw Denial Flutter engine for `aarch64-linux-android`.
- `shell`: assembles the AOT Dart shell bundle from the engine artifact.
- `rust`: cross-builds `deniald` and `denialctl`.
- `settings`: cross-builds `denial-settings`/Welcome and its assets.
- `package`: assembles and verifies `denial_<version>_aarch64.deb`.

Artifacts are retained for 14 days and are not published or signed. Download
the `termux-package` artifact from a successful workflow run; it contains
`denial_0.0.0+termux.<run-id>.<run-attempt>_aarch64.deb`. No signed Termux APT
repository or `pkg install` channel exists yet.

## Install on the reference phone

Download the artifact into `$HOME` (for example `~/downloads`), or run
`termux-setup-storage` once and allow storage access if you prefer
`~/storage/downloads`. Install the downloaded `.deb` in Termux on the NX789J
reference phone. The package depends on `chameleon (>= 0.2.0)`, `bash`,
`coreutils`, `xkeyboard-config`, `ttf-dejavu` (Settings fonts) and Termux
runtime libraries, so use `apt` to
resolve dependencies if they are not already installed. `xkeyboard-config`
(and `libxkbcommon`) come from the Termux x11 repository; enable it once with
`pkg install x11-repo` if apt cannot find those packages:

```sh
pkg install x11-repo  # only needed if xkeyboard-config is not found
cd ~/downloads        # or ~/storage/downloads after termux-setup-storage
apt install ./denial_0.0.0+termux.<run-id>.<run-attempt>_aarch64.deb
```

`dpkg -i` also works once the dependencies are present:

```sh
dpkg -i denial_0.0.0+termux.<run-id>.<run-attempt>_aarch64.deb
```

If `dpkg -i` reports missing dependencies, finish with `apt install -f`.

The package installs under `$PREFIX`:

- `$PREFIX/bin/denial-session`, `$PREFIX/bin/denialctl`,
  `$PREFIX/bin/denial-settings`;
- `$PREFIX/opt/denial/bin/deniald` and `denial-settings`;
- `$PREFIX/opt/denial/bundle/` for the Flutter engine, `libapp.so` and assets;
- `$PREFIX/opt/denial/etc/session.conf` and `outputs.conf`;
- Settings and Welcome desktop entries, icons and license files under
  `$PREFIX/share/`. The packaged desktop entries are rewritten for Termux to
  run `denial-settings` and `denial-settings --welcome`.

`denial-session` uses the Termux bash interpreter at
`/data/data/com.termux/files/usr/bin/bash` and requires the `bash` and
`coreutils` packages. It exports `XDG_DATA_DIRS` with `$PREFIX/share` first so
the shell's desktop-app discovery finds the packaged Settings and Welcome
entries and icons, and ensures `XDG_RUNTIME_DIR` is an absolute writable
directory (creating a mode-0700 `$PREFIX/tmp/denial-runtime` when it is unset
or relative; an absolute inherited value is preserved).

The package does not bundle Chameleon or the standard graphics, DRM, input or
Wayland libraries; Chameleon provides its device layer at runtime.

## Check the device layer first

Run `chameleon --probe` before starting a session and record its output.
Confirm that the GLES probe passes and record whether Vulkan is reported as
available. The first milestone renders Denial with GLES regardless of Vulkan
availability, but Settings uses Vulkan Wayland WSI and needs a working Vulkan
device.

```sh
chameleon --probe | tee chameleon-probe.txt
```

Validate the installed layout without starting a compositor:

```sh
denial-session --check
```

## Start and inspect the session

Start Denial through the installed launcher. It enters Chameleon when needed:

```sh
denial-session
```

or explicitly through Chameleon:

```sh
chameleon denial-session
```

`denial-session` defaults the first milestone to the GLES path with
`DENIAL_NO_VULKAN=1`, uses libseat's `noop` backend because Termux has no
logind or seatd, passes `--no-xwayland --no-polkit-agent` to `deniald`,
and selects the DRM devices from Chameleon's shifted node numbers. It also
removes `$PREFIX/lib` from the session's `LD_LIBRARY_PATH` so Chameleon's
runtime does not pick Termux's Mesa EGL/GLES libraries over Android's system
ones, and drops inherited `VK_DRIVER_FILES`, `VK_ICD_FILENAMES` and
`VK_LOADER_DRIVERS_SELECT` overrides so Chameleon's Vulkan ICD is used. The
packaged Denial binaries carry `$PREFIX/lib` in their RUNPATH.

- `/dev/dri/card${CHAMELEON_DRM_CARD}` (reference value `card2`);
- `/dev/dri/renderD${CHAMELEON_DRM_RENDER}` (reference value `renderD130`).

Override them with `DENIAL_DRM_DEVICE` and `DENIAL_RENDER_DEVICE` if needed.
The installed `session.conf` documents the other overrides (`DENIAL_OUTPUT_CONFIG`,
`DENIAL_FLUTTER_BUNDLE`, `DENIAL_SETTINGS_BINARY`, `DENIAL_SHELL_PROFILE` and
`DENIAL_SESSION_CONFIG`); values in the environment take precedence.

The packaged `$PREFIX/opt/denial/etc/outputs.conf` is a read-only declarative
template. On startup the launcher seeds or refreshes a writable user copy at
`$XDG_STATE_HOME/denial/outputs.conf` (default
`~/.local/state/denial/outputs.conf`) and passes that path to `deniald`, so
persistent display changes succeed. A writable regular file at
`$XDG_CONFIG_HOME/denial/outputs.conf` (default
`~/.config/denial/outputs.conf`) is used directly if present, and an explicit
`DENIAL_OUTPUT_CONFIG` override is used as given. `denial-session --check`
reports the selected output state path, the runtime directory and the data
search path.

Chameleon records the Wayland socket bound by the compositor so Denial is
discovered automatically. If socket discovery fails, keep
`CHAMELEON_WAYLAND_SOCKET` in the session environment as the diagnostic and
fallback path.

For reports, run the session under Chameleon's debug logger and collect
Chameleon's report:

```sh
chameleon --debug-log denial-session
```

and, in another Termux shell or after the session exits:

```sh
chameleon --report | tee chameleon-report.txt
```

Record the installed Chameleon package version and include the probe, debug log
and `chameleon --report` output with the acceptance results.

## Manual acceptance checklist

Perform these checks on the NX789J reference phone and record the evidence for
each item:

- [ ] **Install:** install the workflow `.deb` with
  `apt install ./denial_...aarch64.deb` (or `dpkg -i`); confirm the
  `denial-session`, `denialctl` and `denial-settings` commands and the
  `$PREFIX/opt/denial` layout are present, and `denial-session --check` passes.
- [ ] **Chameleon probe:** run `chameleon --probe` first; confirm the GLES probe
  passes and record the reported Vulkan availability and probe output.
- [ ] **Real DRM session:** run `denial-session` (or `chameleon denial-session`)
  with `DENIAL_NO_VULKAN=1`; confirm the Denial shell appears on the Chameleon
  real DRM card, `deniald` owns the Chameleon card, and atomic commits are
  presented. Record the probe, debug log and `chameleon --report` output.
- [ ] **Input and Wayland client:** confirm touch, mouse and hardware keyboard
  input work in the shell; launch a Wayland client inside the session and
  confirm it draws through Denial without crashing the compositor.
- [ ] **Rotation and resize:** rotate or resize the Chameleon app; confirm the
  connector mode change/hotplug reaches Denial and the shell follows the new
  connector mode and layout.
- [ ] **Settings:** open Settings on the real session (and confirm Welcome
  opens), change a setting live, restart the session, and confirm the change
  persisted. Confirm Settings renders through Chameleon's Vulkan Wayland WSI
  independently of Denial's GLES path.
- [ ] **Record limitations:** note the first-milestone limitations below with
  the acceptance results: no Android clipboard/IME bridge, no Droidloom, no
  Xwayland, and no Stagecraft Vulkan by default.

## First-milestone limitations

- No Android clipboard bridge: Chameleon's Android clipboard integration uses
  `ext_data_control_v1`, which Denial does not implement; internal Wayland
  clipboard may work, Android clipboard exchange does not.
- No Android IME bridge: Chameleon's `chameleon-ime` input-method-v1 adapter is
  not used; Denial's own touch keyboard and input-method-v2 support handle
  input in this milestone.
- No Droidloom or Android app windows, and no Android notification,
  fingerprint, telephony, haptics or other Denial Mobile bridges.
- No Xwayland or native X11 applications: the session starts with
  `--no-xwayland`.
- No Stagecraft Vulkan by default: Denial renders with GLES
  (`DENIAL_NO_VULKAN=1`). `DENIAL_NO_VULKAN=0` is only for later validation of
  Chameleon's Vulkan ICD, DMA-BUF external memory and KMS-compatible buffer
  import; Settings' own Vulkan Wayland WSI is still verified separately.
- No systemd user manager, logind, PAM/Polkit stack, portal, plugin manager or
  Droidloom services; `denial-session` starts `deniald` directly and does not
  require those binaries.
