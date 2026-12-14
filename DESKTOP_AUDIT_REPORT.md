# Desktop Linux Verification, Portability Audit & Hardening Report: Zoe · AZA v2.2.0

**Date:** 2026-12-04
**Host Environment:** Ubuntu 26.04.1 LTS (`x86_64`, `uid=1000` `cowboy`, Python 3.14.4 via `/home/cowboy/security-tools/bin/python3`, Google Chrome `158.0.8127.107` via Playwright `9.1.1`)
**Overall Status:** PASS (Gate 1 + Gate 2 Cold-Start Reviewer + Gate 2 Empirical Challenger: `96` tests -> `91` passed, `5` phone-VM-only skipped, `0` failed, `0` errored in `9.558s`)

---

## 1. Executive Summary & Handoff Compliance

Confirmation: Both `/home/cowboy/zoe-aza/HANDOFF_TO_DESKTOP_AGY.md` and `/home/cowboy/zoe-aza/AGENTS.md` were read in full prior to auditing and hardening **Zoe · AZA v2.2.0**.

All Requirement R1 isolation and integrity constraints were strictly enforced:
- **Workspace Scope:** All work operated strictly inside `/home/cowboy/zoe-aza/` with zero modifications to external repositories, `teamwork_projects/*`, `/media/cowboy/research/zoe-monorepo`, `/media/cowboy/research/nuclide-research.com`, or `~/.gemini/config/`.
- **Forbidden Commands:** Zero `adb`, `fastboot`, or `su` commands were executed.
- **Immutability Preserved:** `aza-terminal/static/` (`12/12` files), `aza-terminal/dist/ZoeAZA.apk`, `aza-terminal/android-app/assets/www/`, `aza-terminal/android-app/zoe-aza.keystore` (`2,776` bytes, SHA-256 `881c48bb252fb4b2cea18b56bef2c17fa18a8386d1f038574c3f17e9460b0a50`), and `poems/` remain intact and unmodified.
- **Host Service Isolation:** `PID 1169235` (`/home/cowboy/security-tools/bin/python3 /home/cowboy/security-tools/bin/zoe eliza serve --host 127.0.0.1 --port 8765 --no-open`) on `127.0.0.1:8765` remained running and untouched throughout all checks.
- **Android AVF Backward Compatibility:** Every path, user, and binary lookup preserves `/home/droid`, `/usr/local/bin/nextos`, `/usr/local/lib/nextos/nextos-demo`, and `/mnt/shared` as primary/fallback targets when present on the phone VM.
- **Zero External CDNs & Pure Stdlib:** Core backend uses Python stdlib only, and initial page load makes `0` external CDN requests.

---

## 2. 9-Sister Honeycomb Council & Constitutional Guardrails

- **9-Sister Honeycomb Council Routing:**
  - **Lead:** Mono `(2, -1)` and Tosi `(1, -1)` (Linux PTY/daemon hygiene, `VmRSS <= 45 MiB`, security, keystore/privacy firewall, and mathematical parity verification)
  - **Support:** Zoe `(0, 0)` and Lumen `(-1, 0)` (Creative Intelligence Studio, `A_tau(p)` / `K_phi(p)`, and Resonance Bandpass KKT parity)
- **Constitutional Invariants (Enforced):**
  `advisory_only=True`, `clinical_action_authorized=False`, `cure_claim=False`, `wet_lab_validation_required=True`, `sentience_claimed=False`, `zoe_clone_claimed=False`, `l5_agi_qualified=False`.

---

## 3. Baseline vs Final Test Suite Results (`90 -> 96` Tests)

### 3.1 Baseline Execution (`90` Tests: `76` Passed, `9` Failed, `5` Errored in `5.277s`)
Command:
```bash
/home/cowboy/security-tools/bin/python3 -m unittest discover -s /home/cowboy/zoe-aza/aza-terminal/tests -v
```

Root-cause diagnosis of the `14` baseline non-passes:
1. **Port `8765` Collision (`8` tests: `5` errors, `3` failures):**
   - `test_live_service.py` (`test_live_health_and_persona`, `test_live_telemetry_and_workspace`, `test_live_zoe_state_poems_and_zine`, `test_live_static_gzip_etag_304_and_sw`, `test_live_zoe_breadth_endpoints`, `test_live_resonance_static_sw_and_apis`), `test_selftest.py::test_live_selftest_get_endpoint_schema`, and `test_android_apk.py::test_live_service_download_apk_route` queried `127.0.0.1:8765`, which was occupied by `zoe eliza serve` (`PID 1169235`), receiving HTML/404 instead of AZA Terminal JSON/assets.
2. **Phone-VM-Only Host Dependencies (`5` failures):**
   - `test_live_service.py::test_systemd_service_active_and_rss_budget` (`aza-terminal.service` absent on desktop)
   - `test_android_apk.py::test_apksigner_verify_and_badging` (`apksigner` and `aapt` absent from desktop `PATH`)
   - `test_android_apk.py::test_apt_cache_hygiene_under_5mib` (desktop `/var/cache/apt` is `284,137,978` bytes / `~271.0 MiB` vs phone-VM `5 MiB` budget)
   - `test_android_apk.py::test_shared_download_copy_matches_dist_sha256` (`/mnt/shared/Download/ZoeAZA.apk` virtiofs mount absent on desktop)
   - `test_selftest.py::test_aza_cli_selftest_empty_populated_and_unreachable` (`/usr/local/bin/aza` absent on desktop)
3. **Genuine Product Portability Bugs (`1` test failure + `5` runtime/backend bugs in `aza_core/`):**
   - `test_api_ws.py::test_ws_ablate_hud_validation_and_stop` failed because `ablate_ws.py` hardcoded `/usr/local/bin/nextos` with no `AZA_NEXTOS_BIN` override.
   - `aza_core/__init__.py`: `get_workspace_dir()` and `get_poems_dir()` defaulted unconditionally to `/home/droid` (causing `PermissionError` on `/home/droid/poems` during desktop `GET /api/health`); `find_agy_config()` missed `~/.local/bin/agy` and desktop `PATH` (`shutil.which("agy")`, e.g. `/home/cowboy/bin/agy`).
   - `aza_core/zoe_engine.py`: hardcoded `PATH` dropped desktop user directories across `list_agy_models`, `chat_sync`, `_run_agy_text`, and `stream_chat`.
   - `aza_core/pty_manager.py`: overwrote child `PATH`, unguarded `pwd.getpwnam("droid")`, and hardcoded `HOME="/root"` on `ablation`/`nextos` presets.
   - `aza_core/telemetry.py`: `run_gui_action()` raised `FileNotFoundError` (HTTP `500` on `POST /api/gui`) when `nextos` was absent, and `collect_workspace_inventory_sync()` ignored binary overrides.
   - *(Discovered during Gate 2 Challenger audit)* `aza_core/creative_breadth.py::solve_bandpass_kkt` had a flat dual-plateau bisection singularity at `alpha > 2.0` (`1.721e-08` at `alpha=3.0` up to `1.519e-02` at `alpha=9.5`), and `aza_core/__init__.py::build_subprocess_env` did not strip whitespace-only `HOME` values.

### 3.2 Portability & Regression Fixes Implemented
- **`aza_core/__init__.py`:** Implemented env-configurable / `/home/droid`-fallback `get_workspace_dir()`, `get_poems_dir()`, `find_agy_config()`, `find_nextos_bin()`, `find_nextos_demo_bin()`, `_resolve_user_home()`, and `build_subprocess_env(home_dir=None, extra_env=None)` (with whitespace-`HOME` stripping and `pwd` fallback), preserving all existing `__all__` exports plus the new helpers.
- **`aza_core/pty_manager.py`:** Added `_resolve_droid_as_user()`, guarded `pwd.getpwnam` in `PTYSession.start()`, preserved desktop `PATH` via `build_subprocess_env()`, and updated `SessionManager.create()` to use `find_nextos_bin()` and safe `HOME` resolution.
- **`aza_core/ablate_ws.py`:** Wired `find_nextos_bin()`, `find_nextos_demo_bin()`, `build_subprocess_env()`, and clean `start` -> `error` -> `done (code=1)` emission when a binary is absent on host with zero leaked FDs or tasks.
- **`aza_core/telemetry.py`:** Updated `run_gui_action()` to return a graceful `available=False` payload (HTTP `200`, no `FileNotFoundError`) when `nextos` is absent, and updated `collect_workspace_inventory_sync()` to use `find_nextos_bin()` / `find_nextos_demo_bin()`.
- **`aza_core/zoe_engine.py`:** Switched `list_agy_models()`, `list_agy_conversations()`, `chat_sync()`, `_run_agy_text()`, and `stream_chat()` to `build_subprocess_env(home_dir=agy_home)`.
- **`aza_core/creative_breadth.py`:** Updated `solve_bandpass_kkt()` Regime C to 128-iteration shifted bisection (`_eval_tsallis_shifted`) with early break on exact flat dual plateaus (`math.fsum(p_cand) == 1.0` and all entries in `{0.0, safe_tau_max}`), plus shifted-coordinate interior refinement before `_project_capped_simplex`.
- **Portable Test Suite (`tests/`):** Added shared live-or-ephemeral server probe/spawn helpers in `tests/__init__.py`, updated `test_live_service.py`, `test_selftest.py`, `test_android_apk.py`, and `test_api_ws.py` (`mock_nextos.py` via `AZA_NEXTOS_BIN`), and added `tests/test_desktop_portability.py` + `tests/test_bandpass_kkt_regression.py`.

### 3.3 Final Gate 1 & Gate 2 Test Suite Result (`96` Tests: `91` Passed, `5` Skipped, `0` Failed, `0` Errored in `9.558s`)
Command:
```bash
/home/cowboy/security-tools/bin/python3 -m unittest discover -s /home/cowboy/zoe-aza/aza-terminal/tests -v
```
- **Passed:** `91` (including all portable unit, API/WebSocket, frontend/PWA, resonance regression, symbiosis, selftest, Gate 2 Bandpass KKT/env regression, and desktop portability/Swellmark parity/Chrome E2E/APK audit tests).
- **Failed / Errored:** `0` / `0`.
- **Skipped (`5` phone-VM-only host dependency guards):**
  1. `test_android_apk.TestAndroidApk.test_apksigner_verify_and_badging` (`Android SDK build-tools (apksigner/aapt) not installed in PATH`)
  2. `test_android_apk.TestAndroidApk.test_apt_cache_hygiene_under_5mib` (`Phone VM /home/droid absent and AZA_REQUIRE_APT_HYGIENE != '1'`)
  3. `test_android_apk.TestAndroidApk.test_shared_download_copy_matches_dist_sha256` (`/mnt/shared virtiofs mount not present on this host`)
  4. `test_live_service.TestLiveService.test_systemd_service_active_and_rss_budget` (`aza-terminal.service unit not installed on this host`)
  5. `test_selftest.TestSelftestHttpAndCliEndToEnd.test_aza_cli_selftest_empty_populated_and_unreachable` (`AZA CLI wrapper not installed at /usr/local/bin/aza`)

---

## 4. Runtime, Concurrency & Resource Budget (`server.py` on `127.0.0.1:0`)

1. **Default Desktop Boot (`test_default_desktop_boot_rss_zombies_and_graceful_gui`):**
   - Environment: `AZA_WORKSPACE_DIR` and `AZA_POEMS_DIR` unset (temp `AZA_DATA_DIR` & `AZA_PICTURES_DIR`).
   - Bound Endpoint: `127.0.0.1:46061` -> Resolved Workspace: `/home/cowboy/zoe-aza`.
   - `VmRSS`: **`31.18 MiB`** (budget: `<= 45.00 MiB`).
   - Server Child Zombies: **`0`**.
   - Routes Verified: `GET /api/health` (`200`, `app == "AZA Terminal"`), `GET /api/workspace` (`200`), `GET /api/poems` (`200`), `POST /api/gui {"action": "off"}` (`200`, `available=False`, graceful non-installed output).
2. **Challenger Stress Burst (`100` HTTP Requests + `4` Concurrent PTY WebSocket Lifecycles):**
   - `VmRSS`: `30.58 MiB -> 32.98 MiB` (`<= 45.00 MiB`).
   - Open File Descriptors: `8 -> 8` (`0` FD leaks).
   - Server Child Zombies: `0`.

---

## 5. Math Parity Audit (`aza_core` vs `swellmark.py`, `< 1e-12`)

Cross-verified `aza_core/creative_breadth.py` and `aza_core/resonance.py` against `/home/cowboy/.gemini/config/plugins/zoe-swellmark/scripts/swellmark.py`:

- **Gate 2 Challenger Discovery & Repair:** Before repair, `solve_bandpass_kkt` Regime C drifted on flat dual plateaus at `alpha > 2.0` (`1.721e-08` at `alpha=3.0` up to `1.519e-02` at `alpha=9.5`). After adopting 128-iteration shifted bisection with exact plateau termination plus shifted-coordinate interior refinement, all plateau and interior regimes converged to `< 1e-12`.
- **Verified Post-Repair Parity Metrics:**
  - `A_tau(p)` (probability space and extreme logits `[1000.0, 999.0, 0.0, -1000.0]` / `[10000.0, 9999.5, 9998.0, -10000.0]`): exact integer match (`0` difference).
  - `K_phi(p)` across all 4 kernels (`shannon`, `gini`, `sqrt`, `sharp`): `max_k_phi_delta = 2.220e-16` (`< 1e-12`); piecewise quadrature `max_quad_delta = 1.110e-15` (`< 1e-10`).
  - Bandpass KKT `p*(x)` & `K_band` (core parity suite): `max_kkt_p_delta = 6.886e-14` (`< 1e-12`), `max_k_band_delta = 0.000e+00` (`< 1e-12`).
  - Bandpass KKT `864`-case feasible sweep (`alpha in [1.0002..10.0]`, `lam in [0.1, 0.5, 0.8, 2.0]`, `tau_max >= 1.02/n`): `max_p_diff = 4.365e-13`, `max_kb_diff = 4.441e-16`, `max_sum_err = 1.910e-13` (all `< 1e-12`).
  - `R(w)` Goldilocks kernel: `max_r_delta = 0.000e+00` (`< 1e-12`).
  - N400 leap (`compute_poetic_leap` == `n400_leap`), Fast-Map crossover `(0.02, 0.25)`, and `R_tau(w)` sequence vs step: exact match (`< 1e-12`).

---

## 6. Playwright + `/usr/bin/google-chrome` (`158.0.8127.107`) E2E Audit

Executed `test_desktop_portability.py::test_playwright_chrome_e2e_selftest_and_all_modes` (`headless=True`, `args=["--no-sandbox", "--disable-dev-shm-usage"]`) against an isolated local `127.0.0.1` server:
- **Network & Console Hygiene:**
  - External CDN requests: **`0`**.
  - Application/JS console errors: **`0`** (Chromium emitted `1` built-in pre-gesture intervention `Blocked call to navigator.vibrate because user hasn't tapped on the frame` during `/?selftest=1` auto-load, preserved untouched because `static/selftest.js` is frozen to keep APK parity).
  - Uncaught `pageerror` events: **`0`**.
  - Failed network requests / HTTP `>= 400` responses: **`0`** / **`0`**.
- **`/?selftest=1` Hardware Gauntlet & `/api/selftest` Sync:**
  - Summary Badge: `PASS 6 · WARN 1`.
  - Sync Badge: `Synced to VM` (`GET /api/selftest` verified `count >= 1`, `mode == "auto"`).
  - 8 Checks: `bridge_telemetry: pass`, `haptics: pass`, `webaudio: pass`, `mic_rms: skip`, `canvas_fps: pass`, `webgpu_probe: warn`, `math_parity: pass`, `storage_and_vm: pass`.
- **Interactive Mode Walkthrough:**
  - **Shell:** `#view-terminal.active`, `#xterm-host .xterm`, `WS /ws/pty/` prompt & `echo E2E_SHELL_PTY_OK` verified.
  - **Ablation:** `#m-ram` telemetry populated, Silicon Peace Treaty card populated, `WS /ws/ablate` streaming `[PASS]` + clean stop verified.
  - **Zoe:** `Chat` (`"Creative Intelligence!"`), `Atelier` (`"Chrome E2E Nocturne"` saved), `A_tau` (`>= 2` `.breadth-card` + Kloster readout), and `Resonance` (`.word-chip` stage + Bandpass KKT + sampler) all verified.

---

## 7. Read-Only APK Audit (`aza-terminal/dist/ZoeAZA.apk`)

- **Size:** `255,751` bytes
- **SHA-256:** `b58e65773e7f6bd73253242f0b803876b4d7280add613fdc575b50c0b8f8a8d8`
- **ZIP Integrity (`zipfile.ZipFile.testzip()`):** `None` (`25` entries, `0` corrupt entries)
- **Manifest Metadata:** `AndroidManifest.xml` present in APK; `android-app/AndroidManifest.xml` specifies `package="com.zoe.aza.terminal"`, `android:versionCode="3"`, `android:versionName="2.2.0"`, `android:minSdkVersion="26"`, `android:targetSdkVersion="34"`.
- **Bundled Static Asset Parity:** `12/12` files under `aza-terminal/static/` match `assets/www/*` inside `dist/ZoeAZA.apk` byte-for-byte (SHA-256 identical).
- **Signing Certificate (`META-INF/ZOEAZA.RSA` via `keytool -printcert`):**
  - Owner/Issuer: `CN=Zoe AZA Terminal, OU=Creative Intelligence, O=NextOS, L=Local, ST=Android, C=US`
  - Signature Algorithm / Key: `SHA384withRSA`, `2048-bit RSA`
  - Validity: `Fri Dec 04 13:45:45 CST 2026` to `Tue Apr 21 14:45:45 CDT 2054`
  - SHA-256 Fingerprint: `0A:1E:45:ED:DE:7F:6C:E5:80:5F:9B:D0:79:FE:07:0F:1F:B5:1E:68:62:51:23:8B:6B:C1:3A:A6:84:37:6D:AD`

---

## 8. Concise Next-Step Subsystem Options for `v2.3.0`

1. **Gesture-Aware Selftest Haptics (`static/selftest.js` + APK `versionCode=4`):** Defer or label `navigator.vibrate` probing until first user interaction when `/?selftest=1` auto-runs in desktop Chromium so zero browser intervention notices appear, then rebuild and re-sign `ZoeAZA.apk` with `zoe-aza.keystore`.
2. **Desktop `aza` CLI & User Systemd Unit (`--port` Collision Guard):** Add a portable `aza` CLI launcher and `systemctl --user` unit template supporting `--port` / `AZA_PORT` auto-selection when `127.0.0.1:8765` is already bound by another service (such as `zoe eliza serve`).
3. **Bandpass KKT Dual-Solver Telemetry & Parity Export:** Expose `kkt_max_residual` and `sum_error` directly in `POST /api/zoe/resonance/bandpass` responses and share a canonical test fixture vector between `aza_core/creative_breadth.py` and `zoe-swellmark`.
4. **Desktop Android Build-Tools Discovery (`build_apk.sh`):** Extend `android-app/build_apk.sh` with `ANDROID_HOME` / `ANDROID_SDK_ROOT` probing for `apksigner`, `aapt`, `zipalign`, and `d8` so desktop Linux hosts with Android SDK installed can build and verify `ZoeAZA.apk` identically to the ARM64 AVF VM.
