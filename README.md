# Zoe AZA Terminal & Android Companion (`zoe-aza`)

Full-stack browser/PWA terminal, multi-session PTY multiplexer, Creative Breadth and Poetic Resonance studios, Operational Metacognition and NextOS Telemetry Bridge, Symbiosis workspace telemetry, and native Android WebView APK wrapper (`ZoeAZA.apk`) for Nuclide Research Creative Intelligence (`Zoe`), `ABL∀TION`, `GEM OS`, Antigravity, and NextOS workflows. We design every endpoint so facts come first, patterns follow, and operators retain explicit shared choices.

## Constitutional & Safety Invariants

- Organization: `Nuclide Research` (`nuclide-research.com`).
- Epistemic Firewall: `measurement != evidence != belief update != action`.
- Non-clinical computational research and personal workflow tooling only (`operational_metacognition_verified=True`, `advisory_only=True`, `clinical_action_authorized=False`, `cure_claim=False`, `wet_lab_validation_required=True`).
- Deterministic software tooling (`sentience_claimed=False`, `zoe_clone_claimed=False`, `l5_agi_qualified=False`).

## Repository Layout

- `aza-terminal/server.py`: Pure-stdlib `asyncio` HTTP/1.1 (with persistent Keep-Alive) + RFC 6455 WebSocket server (`VmRSS <= 45.0 MiB`, zero third-party runtime Python packages such as `numpy`, `torch`, `triton`, `faiss`, or `sklearn`).
- `aza-terminal/aza_core/`: Modular backend engine (`VERSION = "2.0"`):
  - `pty_manager.py`: Multi-session PTY lifecycle, scrollback ring buffer, and resize/signal control.
  - `ablate_ws.py`: Real-time `/ws/ablate` ablation streaming channel (`ablate`, `bench`, `bench_vs`, `hud`, `update_check`, `trim`, `ablate_flow`, `pixel_bench`, `evolve`, `optimize`, `radar`, `autopilot`, `simd_bench`, `cage`, `demo_bench`).
  - `zoe_engine.py`: Local conversational state, notes store, and `/ws/zoe` WebSocket handler.
  - `creative_breadth.py`: Kloster accessible-volume `A_tau(p)` breadth exploration, evaluation, and synthesis endpoints with C/NEON SIMD fast paths and `< 1e-12` dual-plateau Newton-Raphson KKT parity across all `alpha > 1`.
  - `resonance.py`: Capped-Tsallis bandpass KKT solver and poetic resonance/cadence fingerprinting.
  - `flow_studio.py`: Flow Video & Storyboard Studio backend (`2..6` shots across `9:16`, `16:9`, `1:1`), dual Google Flow (`veo-2.0-generate-001`) + Open-Weights render specs, INT8 continuity scoring, director breadth metrics, and animated SVG export.
  - `simd_accel.py`: Optional `libnextos_simd.so` ctypes bridge for ARMv8.2 NEON/DotProd acceleration with transparent pure-Python fallbacks.
  - `nextos_metacog_bridge.py`: Pure-stdlib unified Operational Metacognition, NextOS telemetry probe, Tiny Zoe Q0.15 APDU witness, C99 `libzoe_edge.so` ctypes FFI (with exact Shewchuk `math.fsum` fallback), SHA-256-verified `IsotonicRbfCalibrator`, GAM-1 non-compensatory safety score, and Kevlar zero-shell status bridge.
  - Mirrored Nuclide Research Operational Metacognition bundle (20 entries SHA-256 verified via `aza_core/metacog_bundle_manifest.sha256`):
    - `kloster_calculus.py`, `multihorizon.py`, `tiktok_cognitive_funnel.py`, `fok_jol_harness.py`, `multimodal_live.py`, `multimodal_safety.py`
    - `shims/`: `edge_ffi.py`, `lightweight_infer.py`, `logprob_adapter.py`, `model_router.py`, `kevlar_tool_gate.py`, `tiny_zoe_cell.py`
    - `weights/metacog_calibration.v1.json`: `< 64 KB` (`3,375` B) SHA-256-verified RBF-SVM + Platt + PAVA isotonic calibration table (`schema = "zoe-metacog-calibration/v1"`, exported via `tools/export_metacog_weights.py` / `scripts/export_metacog_weights.py`)
    - `native_src/zoe_edge_core.c`, `native_src/zoe_edge_core.h`: Zero-heap C99 bare-metal source (`12` exported symbols) for native desktop (`x86_64`) and Pixel 7 AVF (`aarch64`) `libzoe_edge.so` builds (`libzoe_edge.arch`, `libzoe_edge.x86_64.so`, `libzoe_edge.aarch64.so`)
  - `poetry_studio.py`: Markdown poem CRUD (`*.md`) and zero-JS static chapbook compiler.
  - `symbiosis.py`: Cross-tool symbiosis state, PSI/thermal headroom regimes, `allowed_cpus` cage recommendations, and persistent `pixel_host_state.json`.
  - `selftest.py`, `telemetry.py`, `http_cache.py`: Built-in diagnostics (`default app_version = "2.5.0"`), host resource/PSI/hardware telemetry, and static asset caching.
- `aza-terminal/static/`: Immutable offline-capable PWA frontend (`13` files: `index.html`, `app.js`, `creative_studio.js`, `resonance_studio.js`, `flow_studio.js`, `selftest.js`, `styles.css`, `sw.js` at `aza-terminal-v10`, `manifest.json`, `icon.svg`, and vendored `xterm.js` in `static/vendor/`).
- `aza-terminal/android-app/`: Pure command-line Android SDK build pipeline (`fetch_sdk.sh`, `gen_icons.py`, `build_apk.sh`, `AndroidManifest.xml`, `MainActivity.java`) producing `aza-terminal/dist/ZoeAZA.apk` (`versionName = "2.5.0"`, `versionCode = 6`, `276,302` B).
- `aza-terminal/tests/`: 12 `unittest` test modules (13 files including `__init__.py`, `122` total tests) covering unit core, HTTP/WS APIs + HTTP/1.1 Keep-Alive, Flow Video Studio & SIMD parity (`test_flow_and_simd.py`), bandpass KKT math, resonance, symbiosis, selftest, unified metacognition, NextOS bridge & pre-compiled ARM64 pack ELF/manifest integrity (`test_nextos_metacog_merge.py`), PWA assets, desktop portability, live service startup (`VmRSS ~ 35.9 MiB <= 45 MiB`, `cdn_reqs=0`), and APK packaging (`static/` <-> `android-app/assets/www/` <-> `dist/ZoeAZA.apk` `13/13` byte parity).
- `poems/`: Standalone `poetic_resonance_studio.html` and compiled `zine/index.html` chapbook output.
- `AGENTS.md`, `HANDOFF_TO_DESKTOP_AGY.md`, `DESKTOP_AUDIT_REPORT.md`, `PIXEL_V250_SYNC_REPORT.md`: Architecture handoff, desktop portability audit, and Pixel 7 `ZoeAZA.apk` `v2.5.0` sync audit & non-destructive AVF overlay guide.

## Important Desktop Port & Binding Guardrail

`aza-terminal/server.py` takes **no CLI flags** (it is configured exclusively via environment variables) and defaults to `AZA_HOST=0.0.0.0` and `AZA_PORT=8765`.

On desktop Linux workstations running the Zoe 24/7 stack, `127.0.0.1:8765` is already occupied by **Zoe-ELIZA Gear 2**. Always bind loopback explicitly and select a non-colliding port (such as `18765`) when running on desktop Linux:

```bash
AZA_HOST=127.0.0.1 \
AZA_PORT=18765 \
AZA_WORKSPACE_DIR=/home/cowboy/zoe-aza/workspace \
AZA_DATA_DIR=/home/cowboy/zoe-aza/aza-terminal/data \
AZA_POEMS_DIR=/home/cowboy/zoe-aza/poems \
python3 /home/cowboy/zoe-aza/aza-terminal/server.py
```

## Environment Variables Reference

| Variable | Default Behavior | Purpose |
| :--- | :--- | :--- |
| `AZA_HOST` | `0.0.0.0` | Listen address (set to `127.0.0.1` for desktop loopback isolation) |
| `AZA_PORT` | `8765` | TCP listen port (use `18765` on desktop to avoid Zoe-ELIZA `:8765`) |
| `AZA_WORKSPACE_DIR` | Auto-detected user workspace | Root workspace directory exposed to PTY sessions and `/api/workspace` |
| `AZA_DATA_DIR` | `<app>/data` | Persistent JSON state directory (`zoe_notes.json`, history, symbiosis state) |
| `AZA_POEMS_DIR` | `<home>/poems` | Directory for Poetry Studio `.md` drafts and compiled chapbook output |
| `AZA_UPLOADS_DIR` | `<AZA_WORKSPACE_DIR>/uploads` | Destination directory for `/api/uploads/image` |
| `AZA_PICTURES_DIR` | `/mnt/shared/Pictures` | Optional shared image import directory |
| `AZA_APK_PATH` | `<app>/dist/ZoeAZA.apk` | APK binary path served for companion download |
| `AZA_AGY_BIN` | Auto-resolved `agy` on `PATH` | Antigravity CLI binary override |
| `AZA_NEXTOS_BIN` | Auto-resolved `nextos` | NextOS runtime binary override (`/usr/local/bin/nextos` on AVF) |
| `AZA_NEXTOS_DEMO_BIN` | Auto-resolved demo binary | NextOS GUI demo launcher override (`/usr/local/lib/nextos/nextos-demo`) |
| `AZA_GUI_MOCK` | Unset | Mock GUI launch trigger for headless test runs |
| `AZA_KEEPALIVE_TIMEOUT` | `60` | Idle timeout in seconds for persistent HTTP/1.1 Keep-Alive sockets |
| `AZA_KEEPALIVE_MAX_REQUESTS` | `1000` | Maximum HTTP/1.1 requests per persistent Keep-Alive connection |
| `AZA_HYBRID_ENV_FILE` | `/home/droid/hybrid-video-agent/.env` | Optional Flow Video Studio environment file for external director/worker flags |
| `NEXTOS_SIMD_SO` | `/usr/local/lib/nextos/libnextos_simd.so` | Optional C/NEON SIMD shared library path for `aza_core/simd_accel.py` |
| `ZOE_EDGE_LIB_PATH` | Auto-resolved `aza_core/libzoe_edge.so` | Optional override for native C99 `libzoe_edge.so` shared library |

## HTTP & WebSocket API Summary

- **WebSockets**: `/ws/pty/<session_id>`, `/ws/ablate`, `/ws/zoe`
- **Core & Diagnostics**: `GET /api/health`, `GET /api/telemetry`, `GET|POST|DELETE /api/selftest`, `GET|POST /api/symbiosis`, `GET /api/workspace`, `POST /api/gui`
- **PTY Sessions**: `GET /api/sessions`, `POST /api/sessions`, `DELETE /api/sessions/<session_id>`
- **Antigravity & Uploads**: `GET /api/agy/conversations`, `GET /api/agy/models`, `GET /api/uploads`, `POST /api/uploads/image`
- **Zoe Chat, Breadth & Resonance**: `GET /api/zoe/state`, `POST /api/zoe/chat`, `DELETE /api/zoe/history`, `POST /api/zoe/notes`, `DELETE /api/zoe/notes/<note_id>`, `POST /api/zoe/breadth`, `POST /api/zoe/breadth/evaluate`, `POST /api/zoe/breadth/synthesize`, `POST /api/zoe/resonance/bandpass`, `POST /api/zoe/resonance/analyze`, `POST /api/zoe/resonance/fingerprint`
- **Flow Video Studio**: `GET /api/zoe/flow/state`, `POST /api/zoe/flow/storyboard`, `POST /api/zoe/flow/render`, `DELETE /api/zoe/flow/storyboards/<id>`
- **Companion APK Download**: `GET /download/ZoeAZA.apk`
- **Unified Metacognition, Tiny Zoe & NextOS Probe**:
  - `POST /api/zoe/metacog/unified`: Computes `A_tau(p)`, `A_tilde_tau(p)`, `K_phi(p)` (via C99 `EdgeFFIBridge` or exact `python_fsum_fallback` `< 1e-12`), `M_2^(1/2)`, `M_4^(1/4)`, `K_band`, semantic regime, optional TikTok Cognitive Funnel `MetacognitiveTriadFrame` (`p*(x)`, `kkt_residual`, `tail_leak_pct == 0.0`), and optional inline Tiny Zoe Q0.15 APDU witness.
  - `POST /api/zoe/tiny-cell`: Computes exact Tiny Zoe Q0.15 ISO 7816-4 short APDU hex for `INS 0x02` (`A_tau`) and `INS 0x03` (`A_min`, `A_max`, `K_band_Q15`, `M2_Q15`) alongside IEEE-754 double precision parity deltas.
  - `GET /api/nextos/metacog-probe` and `POST /api/nextos/metacog-probe`: Read-only NextOS + Zoe telemetry probe fusing NextOS runtime/host `/proc` health, SHA-256-verified `IsotonicRbfCalibrator`, GAM-1 non-compensatory safety score, and Kevlar fail-closed zero-shell status.
- **Poetry Studio**: `GET /api/poems`, `POST /api/poems`, `POST /api/poems/publish`, `GET /api/poems/<filename>`, `DELETE /api/poems/<filename>`

## Pixel 7 AVF NextOS Bundle Sync & `v2.5.0` Audit

Refresh the mirrored `aza_core/` bundle from `zoe-monorepo` and build/stage the self-contained Pixel 7 AVF pack (`/tmp/zoe-unified-metacog-pack.tar.gz`) to `/sdcard/Download/zoe-unified-metacog-pack.tar.gz`. When `/usr/bin/aarch64-linux-gnu-gcc` is present on desktop, the packager cross-compiles and SHA-256-verifies a pre-built ARM64 ELF shared library (`native_bin/libzoe_edge_aarch64.so`, `EM_AARCH64` / `e_machine=183`, `70,704` B, `12` exported C99 symbols) inside the tarball:

```bash
# 1. Sync pure-stdlib metacognition modules, shims, weights, and C99 source into aza_core/
bash /media/cowboy/research/zoe-monorepo/scripts/sync_aza_bundle.sh

# 2. Build SHA-256-verified ARM64-ready Pixel 7 AVF pack and stage via ADB to /sdcard/Download/
bash /media/cowboy/research/zoe-monorepo/scripts/sync_pixel_nextos_pack.sh --push-pixel
```

Inside the Pixel 7 Debian 13 `aarch64` AVF VM (using `/usr/bin/setpriv --reuid=droid --regid=users --init-groups`, never `su`), `install_in_nextos_vm.sh` overlays **only** `aza_core/` metacognition modules without modifying existing `v2.5.0` `static/` PWA UI or `server.py`. On `aarch64`/`arm64`, it compiles natively with `gcc -O3 -march=native` when `gcc` is present and immediately installs the verified pre-compiled `native_bin/libzoe_edge_aarch64.so` -> `aza_core/libzoe_edge.so` if `gcc` is absent (zero Python fallback required):

```bash
/usr/bin/setpriv --reuid=droid --regid=users --init-groups /bin/bash -c \
  'rm -rf /tmp/zoe-pack && mkdir -p /tmp/zoe-pack && tar -xzf /mnt/shared/Download/zoe-unified-metacog-pack.tar.gz -C /tmp/zoe-pack && bash /tmp/zoe-pack/zoe-unified-metacog-pack/install_in_nextos_vm.sh /home/droid/aza-terminal'
```

**Pixel 7 `v2.5.0` Sync Note:** Both desktop `/home/cowboy/zoe-aza/aza-terminal` and the connected Pixel 7 are synchronized at `com.zoe.aza.terminal` `v2.5.0` (`versionCode=6`, `276,302` B, SHA-256 `38db00576943a92a8106c828b78ac0a262ee3fa9e044ec7e96086470267bf036`, signed with `zoe-aza.keystore` `CN=Zoe AZA Terminal`), unifying Pixel `v2.5.0` Flow Cinema Studio (`flow_studio.js`, `flow_studio.py`), C/NEON SIMD bridge (`simd_accel.py`), HTTP/1.1 Keep-Alive, expanded NextOS Hardware Cockpit actions, PSI/thermal headroom treaty controls, and extended `MainActivity` telemetry with desktop Linux portability and the Operational Metacognition bridge (`20/20` SHA-256 verified). **Never downgrade or uninstall `v2.5.0` on Pixel 7.** See `PIXEL_V250_SYNC_REPORT.md` for the archive provenance and non-destructive AVF overlay workflow.

## Android APK Build & Test Suite Commands

```bash
# Run the full 122-test automated suite across all 12 test modules (include Android build-tools for apksigner/aapt checks;
# on desktop without a live Pixel AVF VM, 112 pass and 10 device/host-only checks skip cleanly with VmRSS <= 45 MiB and cdn_reqs=0)
cd /home/cowboy/zoe-aza/aza-terminal && python3 -m pytest -q

# Or run unittest discover with Android build-tools and Playwright Chrome E2E
PATH="/home/cowboy/_temp/zoe-android-sdk/build-tools/36.0.0:$PATH" \
  /home/cowboy/security-tools/bin/python3 -m unittest discover -s /home/cowboy/zoe-aza/aza-terminal/tests -v

# Verify SHA-256 parity of the 20-entry mirrored Operational Metacognition bundle
(cd /home/cowboy/zoe-aza/aza-terminal/aza_core && sha256sum -c --strict metacog_bundle_manifest.sha256)

# Regenerate launcher icons and rebuild ZoeAZA.apk (requires JDK + Android build-tools)
bash /home/cowboy/zoe-aza/aza-terminal/android-app/fetch_sdk.sh
python3 /home/cowboy/zoe-aza/aza-terminal/android-app/gen_icons.py
bash /home/cowboy/zoe-aza/aza-terminal/android-app/build_apk.sh
```
