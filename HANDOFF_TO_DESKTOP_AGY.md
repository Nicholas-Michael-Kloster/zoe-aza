# Handoff Brief for Antigravity CLI (`agy`) on Desktop — `Zoe · AZA v2.2.0`

## 1. Project Overview
We built **Creative Intelligence (Zoe) · AZA Terminal (`v2.2.0`)** on an Android 16 phone running the Debian 13 (`aarch64`) Linux Terminal AVF VM (`/home/droid`). It unifies:
- **Real Mobile Linux PTY Terminal (`>_ Shell`)**: Pure Python 3.13 stdlib `asyncio` HTTP + RFC-6455 WebSocket + `pty.openpty()` server with locally vendored `xterm.js` + `FitAddon`, mobile extra-keys bar, macros, and scrollback replay.
- **Antigravity CLI Integration (`✦ Antigravity`)**: Interactive `agy` PTY sessions (`New`, `Continue -c`, `Zoe Live PTY`, conversation `Resume -r <id>`), cached `/api/agy/models`.
- **NextOS Ablation & Hardware Cockpit (`◈ Ablation`)**: Live `/proc` telemetry, 1-tap `nextos gui on/off`, streaming `WS /ws/ablate` (`nextos ablate`, `bench`, `bench vs`, `cage`), **The Silicon Peace Treaty** bidirectional Phone ↔ VM Symbiosis engine (`GET/POST /api/symbiosis`), and **🧪 On-Device Hardware Gauntlet** (`POST/GET/DELETE /api/selftest`, `aza selftest`).
- **Creative Intelligence Studio (`◉ Zoe`)**:
  - **Chat**: Streaming `WS /ws/zoe` across 5 lenses (`companion`, `poet`, `alchemist`, `demoscene`, `storyteller`) with live phone + VM telemetry context.
  - **Atelier**: Poetry & Zine Studio (`/home/droid/poems/*.md` + XSS-escaped `/zine` chapbook) with syllable/cadence & lexical $A_{0.02}$ / N400 Leap meters.
  - **`◈ A_τ` (Operational Metacognition)**: Centerpiece equations:
    $$A_\tau(p) = \bigl|\{x \in X : p(x) > \tau\}\bigr| = \sum_{x \in X} \mathbf{1}[p(x) > \tau], \qquad \mathcal{K}_\phi(p) = \int_0^1 \phi'(\tau)\, A_\tau(p)\, d\tau$$
    Exact piecewise layer-cake Kloster functional across 4 kernels (`shannon`, `gini`, `sqrt`, `sharp`, residual `< 1e-12`), three-regime poetic separation, N400 Poetic Leap ($A_{p_t(w_t)}(p_t)$), Fast-Map Crossover SVG ($\Delta A_\tau$), log-space sweeps ($z_x > \ln Z + \ln \tau$), and Autonomy Gate (`ACT` / `EXPLORE` / `RECALIBRATE`).
  - **`♪ Resonance` (Poetic Resonance Live Studio)**: Zero-CDN offline engine with exact **Bandpass KKT Variational Solver** $p^*(x) = \text{clip}([(\alpha-1)(Q(x)-\mu)/(\alpha\lambda)]_+^{1/(\alpha-1)}, 0, \tau_{\max})$, Closed-Loop **Diverge → Crystallize**, Right-Continuous Staircase $A_\tau(p^*)$ vs Softmax, Pace/Beat-Tap (`Space`), Live Mic + Waveform + Speech Follow / Free-Speak, WebAudio harmonic chimes, 5-node Cortical Strip, Goldilocks N400 SVG, pure Canvas2D Trajectory Chart, optional on-demand Transformers.js WebGPU/WASM logits, and `800×520` **Poetic Fingerprint SVG Card** export to `/home/droid/poems/fingerprints/` + `/mnt/shared/Pictures/`.
  - **Lab & Notes**: Auto-pausing Canvas2D (`Plasma`/`3D Torus`/`Starfield`/`Game of Life`), 8-step Pocket Telemetry Synth, Machine Portrait SVG, native C `nextos-demo` bridge, tagged Notes + 1-tap Run in Shell.
- **Signed Native Android 16 App (`com.zoe.aza.terminal`, `Zoe · AZA`, `v2.2.0`, `versionCode=3`)**:
  - Built directly via `javac` + `D8` (`r8.jar`) + `aapt` + `zipalign` + `apksigner` (APK Signature Scheme v2 + v3, `minSdkVersion=26`, `targetSdkVersion=34`, keystore `android-app/zoe-aza.keystore`).
  - Dual-mode: connects to live `http://127.0.0.1:8765` when VM is running, or boots bundled offline `https://zoe.local/?offline_apk=1` when VM is off / Airplane Mode (with `SharedPreferences` automatic Offline ↔ VM draft sync).
  - Features: `ZoeAndroid.getDeviceTelemetry()` (`BatteryManager`, `PowerManager` thermal, `ActivityManager.MemoryInfo`, `ConnectivityManager` — zero extra permissions), `ZoeAndroid.haptic(kind)` (`VIBRATE`), `ACTION_SEND` Share-Sheet (text → `♪ Resonance`, image → `POST /api/uploads/image` → `/home/droid/uploads/`), and 4 long-press home-screen shortcuts (`shortcuts.xml`).

---

## 2. File Map on the Phone VM (`/home/droid`)
- `/home/droid/AGENTS.md` — Permanent workspace rules (*Lean, Creative, and Alive*, $A_\tau(p)$ / $\mathcal{K}_\phi(p)$, `/teamwork`, strict technical grounding).
- `/home/droid/aza-terminal/server.py` — Main HTTP + WebSocket server (`0.0.0.0:8765`).
- `/home/droid/aza-terminal/aza_core/` — Modular pure-Python stdlib backend:
  - `creative_breadth.py`, `resonance.py`, `symbiosis.py`, `selftest.py`, `zoe_engine.py`, `poetry_studio.py`, `pty_manager.py`, `ablate_ws.py`, `telemetry.py`, `http_cache.py`.
- `/home/droid/aza-terminal/static/` — Zero-CDN offline PWA (`sw.js` `aza-terminal-v7`):
  - `index.html`, `styles.css`, `app.js`, `creative_studio.js`, `resonance_studio.js`, `selftest.js`, `manifest.json`, `icon.svg`, `vendor/xterm.*`.
- `/home/droid/aza-terminal/android-app/` — Native Android APK project:
  - `AndroidManifest.xml`, `src/com/zoe/aza/terminal/MainActivity.java`, `res/xml/shortcuts.xml`, `res/xml/network_security_config.xml`, `res/values/{styles,strings}.xml`, `gen_icons.py`, `fetch_sdk.sh`, `build_apk.sh`, `zoe-aza.keystore`, `.sdk/{android-34/android.jar,r8.jar}`.
- `/home/droid/aza-terminal/dist/ZoeAZA.apk` & `/mnt/shared/Download/ZoeAZA.apk` — Latest signed `v2.2.0` APK.
- `/home/droid/aza-terminal/tests/` — **90 automated tests** (`test_unit_core.py`, `test_api_ws.py`, `test_frontend_pwa.py`, `test_resonance_regression.py`, `test_android_apk.py`, `test_symbiosis.py`, `test_selftest.py`, `test_live_service.py`).
- `/usr/local/bin/aza` & `/etc/systemd/system/aza-terminal.service` — CLI & systemd unit.
- `/home/droid/poems/` — Poetry Studio files & archived `poetic_resonance_studio.html`.

---

## 3. Verified Baseline State
- **Tests**: `90/90` passing (`python3 -m unittest discover -s /home/droid/aza-terminal/tests -v`).
- **NextOS Ablation**: `17 PASS · 0 WARN · 0 HOLE` (`85 MiB` OS PSS, `0` zombies, `0` failed systemd units, `/var/cache/apt` = `1 MiB`).
- **Live Stress Test**: `200/200` HTTP 200 in `0.47s` (`426.3 req/s`), `6/6` concurrent PTY WebSocket lifecycles OK, `VmRSS ~30 MiB`, `0` FD/PAM/zombie leaks.

---

## 4. Critical Engineering Constraints to Preserve
1. **Zero external CDN `<script>`/`<link>` tags** at page load (core PWA/APK must work 100% offline; Transformers.js WebGPU is strictly on-demand on button click).
2. **Never use `su -s /bin/bash droid`** on the Android AVF Debian VM (it leaks PAM `sleep 1d` + `(sd-pam)` processes!). Always use `/usr/bin/setpriv --reuid=droid --regid=users --init-groups`.
3. **Keep `VmRSS <= 45 MiB`**, `0` zombies, `0` failed systemd units, and `/var/cache/apt <= 5 MiB`.
4. **Always sign APKs with `zoe-aza.keystore`** (incrementing `versionCode` in `AndroidManifest.xml`, `build_apk.sh`, and `tests/test_android_apk.py`) so Android upgrades in-place without losing offline drafts.
5. **User workflow preference**: Prefer `/teamwork` for substantial builds, keep everything strictly technically grounded, and run full automated verification (`build_apk.sh`, `aza restart`, `unittest discover`, `nextos ablate`).

---

## 5. How to Transfer Files from Phone to Desktop & Work via ADB
### Pull source from phone to your computer (via USB/Wireless ADB):
On the phone terminal (optional single archive into Downloads):
```bash
tar --exclude='aza-terminal/android-app/.sdk' --exclude='aza-terminal/android-app/build' -czf /home/droid/zoe-aza-src.tar.gz -C /home/droid aza-terminal AGENTS.md poems && cp /home/droid/zoe-aza-src.tar.gz /mnt/shared/Download/
```
Then on your computer (with USB debugging or Wireless Debugging enabled):
```bash
adb pull /sdcard/Download/zoe-aza-src.tar.gz .
adb pull /sdcard/Download/ZoeAZA.apk .
tar -xzf zoe-aza-src.tar.gz
```
### Install & inspect on the phone directly from your computer via ADB:
```bash
adb install -r ZoeAZA.apk
adb shell am start -n com.zoe.aza.terminal/.MainActivity --es aza_route "?selftest=1"
adb logcat -s Chromium WebView ZoeAZA
```
### Run full verification inside the phone VM:
```bash
bash /home/droid/aza-terminal/android-app/build_apk.sh
aza restart
python3 -m unittest discover -s /home/droid/aza-terminal/tests -v
aza selftest
nextos ablate
```
