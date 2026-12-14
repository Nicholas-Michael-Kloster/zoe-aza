# Pixel 7 `ZoeAZA.apk` v2.5.0 Audit & Non-Destructive NextOS Sync Guide

**Date:** 2026-12-09
**Organization:** Nuclide Research (`nuclide-research.com`)
**9-Sister Honeycomb Council:** Lead: Tosi `(1, -1)` | Support: Zoe `(0, 0)` | Verifier: Mono `(2, -1)`
**Device Audited:** Google Pixel 7 (`panther`, ADB serial `2A111FDH200CZY`)

## Constitutional & Safety Invariants

- Epistemic Firewall: `measurement != evidence != belief update != action`
- Non-clinical computational research and personal workflow tooling only:
  `operational_metacognition_verified=True`, `advisory_only=True`, `clinical_action_authorized=False`, `cure_claim=False`, `wet_lab_validation_required=True`, `sentience_claimed=False`, `zoe_clone_claimed=False`, `l5_agi_qualified=False`.
- **Hard Guardrails:**
  1. **NEVER** downgrade or uninstall `com.zoe.aza.terminal` (`v2.5.0`, `versionCode=6`) on the Pixel 7.
  2. **NEVER** overwrite desktop `aza-terminal/static/`, `aza-terminal/dist/ZoeAZA.apk`, `aza-terminal/android-app/zoe-aza.keystore`, or `poems/` with partial fragments before pulling the full `v2.5.0` source tree from `/home/droid`.
  3. Always drop privileges inside the Pixel 7 AVF VM via `/usr/bin/setpriv --reuid=droid --regid=users --init-groups` (zero `su` invocations).

---

## 1. Exact Version, Size, Signing & SHA-256 Delta (`v2.5.0` vs Desktop `v2.2.0`)

Pulled read-only from Pixel 7 `/sdcard/Download/ZoeAZA.apk` and inspected alongside desktop `/home/cowboy/zoe-aza/aza-terminal/dist/ZoeAZA.apk` using Android SDK Build-Tools `36.0.0` (`aapt`, `apksigner`, `dexdump`) and `diff -ru`.

| Property | Pixel 7 APK (`v2.5.0`) | Desktop Mirror APK (`v2.2.0`) | Delta |
| :--- | :--- | :--- | :--- |
| Package Name | `com.zoe.aza.terminal` | `com.zoe.aza.terminal` | Identical |
| `versionName` / `versionCode` | `2.5.0` / `6` | `2.2.0` / `3` | `+0.3.0` (`+3` codes) |
| `minSdk` / `targetSdk` / `compileSdk` | `26` / `34` / `34` | `26` / `34` / `34` | Identical |
| File Timestamp | `2026-12-06 19:23` (installed `2026-12-06 20:07:13`) | `2026-12-04 15:32:00` | Pixel is 2 days newer |
| APK Compressed Size | `276,302` bytes (`269.8 KiB`) | `255,751` bytes (`249.8 KiB`) | `+20,551` bytes |
| APK Archive Entries / Uncompressed | `26` files / `928,313` bytes | `25` files / `849,269` bytes | `+1` file / `+79,044` bytes |
| APK SHA-256 | `38db00576943a92a8106c828b78ac0a262ee3fa9e044ec7e96086470267bf036` | `b58e65773e7f6bd73253242f0b803876b4d7280add613fdc575b50c0b8f8a8d8` | Diverged (Pixel ahead) |
| Signing Certificate SHA-256 | `0a1e45edde7f6ce5805f9bd079fe070f1fb51e686251238b6bc13aa684376dad` | `0a1e45edde7f6ce5805f9bd079fe070f1fb51e686251238b6bc13aa684376dad` | **Identical keystore** |
| Signer DN | `CN=Zoe AZA Terminal, OU=Creative Intelligence, O=NextOS, L=Local, ST=Android, C=US` | `CN=Zoe AZA Terminal, OU=Creative Intelligence, O=NextOS, L=Local, ST=Android, C=US` | Identical |
| Installed Package State on Pixel 7 | `versionCode=6`, `versionName=2.5.0`, `firstInstallTime=2026-12-04 16:02:11`, `lastUpdateTime=2026-12-06 20:07:13` | N/A | Live & intact |

### Manifest, XML Resources & Binary Assets Parity (`aapt dump xmltree`)

- `AndroidManifest.xml` (`5,024` B in both): Only `android:versionCode` (`0x3` -> `0x6`) and `android:versionName` (`"2.2.0"` -> `"2.5.0"`) changed. All permissions (`INTERNET`, `ACCESS_NETWORK_STATE`, `RECORD_AUDIO`, `MODIFY_AUDIO_SETTINGS`, `VIBRATE`), features, and `MainActivity` declarations are identical.
- `res/xml/shortcuts.xml` (`2,504` B): Byte-for-byte identical.
- `res/xml/network_security_config.xml` (`664` B): Byte-for-byte identical.
- Launcher mipmaps (`ic_launcher.png` across mdpi through xxxhdpi) and `resources.arsc` (`2,624` B): Byte-for-byte identical.

---

## 2. Complete `v2.5.0` Asset & Native Feature Inventory (`diff -ru` vs Desktop `static/`)

### 2.1 File-by-File Delta (`assets/www/` vs Desktop `aza-terminal/static/`)

| File | Desktop `v2.2.0` (bytes) | Pixel `v2.5.0` (bytes) | Line Delta | Status |
| :--- | ---: | ---: | :--- | :--- |
| `flow_studio.js` | (absent) | `59,451` | `+1,707` lines | **NEW** Flow Cinema Studio module |
| `index.html` | `63,859` | `72,573` | `+146 / -1` | Flow tab + view + export modal + Cockpit actions + macros |
| `styles.css` | `57,250` | `61,777` | `+220 / -0` | Flow Studio layout, viewfinder, timeline & modal styles |
| `app.js` | `65,494` | `68,822` | `+48 / -14` | Flow tab wiring, extended hardware telemetry, PSI/headroom treaty, 9 Cockpit buttons |
| `selftest.js` | `37,379` | `38,193` | `+17 / -1` | `APP_VERSION="2.5.0"` + 9 new device telemetry sanitization & summary fields |
| `creative_studio.js` | `124,750` | `125,036` | `+7 / -2` | Flow Studio welcome badge + `FlowStudio.init` / `onVisibilityChange` hooks |
| `sw.js` | `1,922` | `1,944` | `+2 / -1` | `CACHE_NAME = "aza-terminal-v10"` + precache `/flow_studio.js` |
| `icon.svg`, `manifest.json`, `resonance_studio.js`, `vendor/*` | Identical | Identical | `0` | Unchanged (`0` new external CDN references added in `v2.5.0`) |
| `classes.dex` (`MainActivity`) | `36,056` | `37,764` | `type_ids` `125 -> 131` | Extended Android native hardware telemetry bridge + `v2.5.0` version/flow routing |

### 2.2 Detailed Feature Additions Present in `v2.5.0` (Must Be Preserved)

1. **Subview 7: Flow Studio (`flow_studio.js`, `index.html`, `styles.css`, `creative_studio.js`, `sw.js`)**:
   - Registers `"flow"` in `VALID_ZOE_TABS`, mounts `#zoe-subview-flow` (`Flow Director · Hybrid Cinema Studio`), precaches `/flow_studio.js` in Service Worker `aza-terminal-v10`, and hooks image uploads into `window.FlowStudio?.refreshKeyframes?.()`.
   - **Scene & Director Controls:** 3 built-in presets (`neon_monologue`, `cyber_atelier`, `desert_horizon`), 2-6 shot selector, aspect ratio (`9:16`, `16:9`, `1:1`), backend selector (`hybrid`, `google_flow`, `open_weights`), director planner (`auto`, `gemini`, `local`), and character anchor keyframe selector wired to `GET /api/uploads`.
   - **Live Cinema Viewfinder & Local Math:** 360x420 Canvas 2D renderer (`#flow-viewfinder-canvas`) with camera transform rig, lighting palettes, timecode HUD, shot continuity timeline, Veo & Open-Weights JSON spec inspector (`#flow-spec-preview` + copy button), saved storyboards list (`localStorage` key `aza_flow_storyboards_v1`, max 20, plus VM sync), and 540x960 dark AMOLED Animatic SVG export modal (`#flow-export-modal`).
   - **Offline-Capable Continuity Scoring:** Implements `buildInt8AnchorEmbedding`, `int8CosineSimilarity`, and `computeShotKloster` (`A_tau` / `K` telemetry pills) locally, with 4 backend endpoints expected from the `v2.5.0` VM server:
     - `GET /api/zoe/flow/state`
     - `POST /api/zoe/flow/storyboard`
     - `POST /api/zoe/flow/render`
     - `DELETE /api/zoe/flow/storyboards/<id>`
2. **NextOS Hardware Cockpit & Terminal Macro Expansion (`index.html`, `app.js`)**:
   - **3 New Terminal Macro Chips:** `nextos radar`, `nextos optimize`, `nextos update`.
   - **9 New Ablation / Cockpit WebSocket Actions (`sendAblateAction`):** `optimize` (`Optimize HW`), `ablate_flow` (`Ablate Flow`), `pixel_bench` (`Pixel Tensor`), `evolve` (`Self-Evolve`), `update_check` (`Update Check`), `trim` (`Trim Hygiene`), `radar` (`eBPF/PSI Radar`), `autopilot` (`Watt Autopilot`), and `simd_bench` (`SIMD Bench`).
   - **APK Download Pill:** `#btn-download-apk` (`href="/download/ZoeAZA.apk"`, label `APK v2.5`) with toast feedback.
   - **5 New Hardware Tuning Telemetry Chips:** `nextos v2.5.0`, `simd=NEON-C/py`, `flash=nonrot/rot` (`vda_rotational`), `mglru=<ms>`, and `psi=<mem_some>%`.
3. **Silicon Peace Treaty & Hardware Telemetry Upgrades (`classes.dex`, `app.js`, `selftest.js`)**:
   - Native Android `MainActivity.getDeviceTelemetry` (`classes.dex`) adds `Build.DEVICE`, `Build.SOC_MANUFACTURER`, `Build.SOC_MODEL`, battery `voltage_mv` and `power_mw`, `PowerManager.getThermalHeadroom`, `Display.getRefreshRate` (`display_hz`), and `StatFs` `Environment.getDataDirectory()` `storage_free_gb` / `storage_total_gb`.
   - `app.js` incorporates `thermal_headroom >= 0.95` into `thermal_truce`, `psi.mem_some >= 10.0` into `ram_triage`, per-regime `allowed_cpus` budgets (`0-7` for `zen_overclock`, `0-5` for `balanced_treaty`/`ram_triage`, `0-3` for `battery_bunker`/`thermal_truce`/`standalone_hibernation`), and live wattage (`W`) + headroom (`HR`) status readouts.
   - `selftest.js` bumps `APP_VERSION` to `"2.5.0"` and validates/displays `device`, `soc_manufacturer`, `soc_model`, `voltage_mv`, `power_mw`, `thermal_headroom`, `display_hz`, `storage_free_gb`, and `storage_total_gb`.

---

## 3. Upgraded ARM64 NextOS Metacognition Pack Receipt (Pre-Compiled ELF Ready)

The self-contained overlay pack has been rebuilt with a host cross-compiled ARM64 ELF shared library (`native_bin/libzoe_edge_aarch64.so`) and pushed + SHA-256 verified onto the connected Pixel 7 (`2A111FDH200CZY`):

- **Pack Path (Desktop & Pixel 7):** `/tmp/zoe-unified-metacog-pack.tar.gz` -> `/sdcard/Download/zoe-unified-metacog-pack.tar.gz` (visible inside AVF VM at `/mnt/shared/Download/zoe-unified-metacog-pack.tar.gz`)
- **Pack Size & Verified SHA-256 (Local == Pixel 7):** `125,969` bytes, `eb1a34987aca2bf512357bd31d95539d7a97b6c3ba82cb4716378b1b2e493e68` (`20` files verified in `PACK_MANIFEST.sha256`)
- **Pre-Compiled ARM64 Binary (`native_bin/libzoe_edge_aarch64.so`):**
  - Compiler: `/usr/bin/aarch64-linux-gnu-gcc` (`Ubuntu 15.2.0`) with `-O3 -std=c99 -Wall -Wextra -Werror -fPIC -shared ... -lm`
  - ELF Header: `ELF 64-bit LSB shared object, ARM aarch64`, little-endian, `e_machine = 183` (`EM_AARCH64`, bytes `18..19 = 0xB7 0x00`), BuildID `6b581c34ad88cbed07f50ffa369b3ad6cd2fe394`
  - Size & SHA-256: `70,704` bytes, `f8fdb2ff2aa9f8fd606b0f1aac2d8ce4b1445db99ec14e43d5955b00b4ef7ed2`
  - Symbol Compatibility: Exports all `12` `zoe_*` C99 symbols; links only against `GLIBC_2.17` (`libc.so.6`, `ld-linux-aarch64.so.1`) and `GLIBC_2.29` (`libm.so.6`), fully compatible with NextOS Debian 13 (`aarch64`).
  - Installer Policy (`install_in_nextos_vm.sh`): Prefers native `gcc -O3 -march=native` when `gcc` is installed inside the VM; if `gcc` is absent or fails on `aarch64`/`arm64`, immediately copies `native_bin/libzoe_edge_aarch64.so` -> `aza_core/libzoe_edge.so` (zero Python fallback required).

---

## 4. Two-Command Non-Destructive Sync Procedure (Inside Pixel 7 NextOS Debian 13 `aarch64` AVF VM)

Run both commands inside the Pixel 7 AVF terminal (dropping privileges via `/usr/bin/setpriv --reuid=droid --regid=users --init-groups`; never invoke `su`).

### Command 1: Non-Destructive Metacognition & ARM64 C99 Overlay onto `/home/droid/aza-terminal/aza_core/`

Layers **only** pure-stdlib metacognition modules, Section 8 shims, `< 64 KB` calibration weights, C99 source, and native ARM64 `libzoe_edge.so` into `/home/droid/aza-terminal/aza_core/`. Existing `v2.5.0` `static/` PWA UI, `server.py`, and `aza_core/__init__.py` remain untouched.

```bash
/usr/bin/setpriv --reuid=droid --regid=users --init-groups /bin/bash -c \
  'rm -rf /tmp/zoe-pack && mkdir -p /tmp/zoe-pack && tar -xzf /mnt/shared/Download/zoe-unified-metacog-pack.tar.gz -C /tmp/zoe-pack && bash /tmp/zoe-pack/zoe-unified-metacog-pack/install_in_nextos_vm.sh /home/droid/aza-terminal'
```

Expected self-test confirmation: `PACK_MANIFEST.sha256` (`20/20 OK`), `ffi_mode=c99_ctypes` on `aarch64`, `VmRSS <= 45.0 MiB`, and an explicit log confirming `static/` and `server.py` were preserved untouched.

*(Compatibility note: If the VM's `v2.5.0` `aza_core/__init__.py` predates desktop portability helpers `find_nextos_bin` and `find_nextos_demo_bin`, the installer logs a non-destructive `NOTE` during self-test and reminds you to include those two helpers when additively wiring `/api/zoe/metacog/unified`, `/api/zoe/tiny-cell`, and `/api/nextos/metacog-probe` into `v2.5.0` `server.py`.)*

### Command 2: Export Full `v2.5.0` Source Snapshot from `/home/droid` for Clean Desktop Upgrade

Creates a clean source tarball on the shared Android Download mount so desktop `/home/cowboy/zoe-aza/aza-terminal` can be merged up to `v2.5.0` without losing any Flow Studio, Hardware Cockpit, or Android `MainActivity` work:

```bash
/usr/bin/setpriv --reuid=droid --regid=users --init-groups /bin/bash -c \
  'tar -czf /mnt/shared/Download/zoe-aza-v250-src.tar.gz --exclude="__pycache__" --exclude="*.pyc" --exclude="aza-terminal/dist/*.apk" -C /home/droid aza-terminal && sha256sum /mnt/shared/Download/zoe-aza-v250-src.tar.gz'
```

Then from desktop Linux (read-only pull; does not touch installed Pixel APK):

```bash
adb -s 2A111FDH200CZY pull /sdcard/Download/zoe-aza-v250-src.tar.gz /tmp/zoe-aza-v250-src.tar.gz && sha256sum /tmp/zoe-aza-v250-src.tar.gz
```
