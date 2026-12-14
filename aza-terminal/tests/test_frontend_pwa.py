"""
Frontend, DOM ID wiring, PWA manifest, and Service Worker integrity checks.

Verifies static assets under /home/droid/aza-terminal/static/ without needing
external browsers or Node.js dependencies.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = APP_DIR / "static"

REQUIRED_DOM_IDS = [
    "zoe-subtabs",
    "zoe-subview-chat",
    "zoe-subview-atelier",
    "zoe-subview-lab",
    "zoe-subview-notes",
    "zoe-lens",
    "zoe-model",
    "zoe-effort",
    "zoe-include-tel",
    "zoe-messages",
    "zoe-form",
    "zoe-input",
    "zoe-send",
    "zoe-stop",
    "zoe-poem-list",
    "zoe-poem-title",
    "zoe-poem-body",
    "zoe-poem-meter",
    "zoe-poem-save",
    "zoe-poem-publish",
    "zoe-canvas",
    "zoe-canvas-scene",
    "zoe-synth-toggle",
    "zoe-notes-list",
    "zoe-note-input",
    "zoe-subview-breadth",
    "zoe-breadth-regime",
    "zoe-breadth-readout",
    "zoe-breadth-tau",
    "zoe-breadth-tau-val",
    "zoe-breadth-svg",
    "zoe-breadth-bars",
    "zoe-breadth-prompt",
    "zoe-breadth-lens",
    "zoe-breadth-k",
    "zoe-breadth-mode",
    "zoe-breadth-run",
    "zoe-breadth-stop",
    "zoe-breadth-demo",
    "zoe-breadth-synth",
    "zoe-breadth-synth-box",
    "zoe-breadth-list",
    "zoe-kloster-phi",
    "zoe-kloster-value",
    "zoe-autonomy-pill",
    "zoe-autonomy-rationale",
]

RESONANCE_DOM_IDS = [
    "zoe-subview-resonance",
    "res-tab-pacer",
    "res-tab-mic",
    "res-btn-open-editor",
    "res-btn-save-atelier",
    "res-btn-toggle-chime",
    "res-icon-chime",
    "res-label-chime",
    "res-save-status",
    "res-preset-select",
    "res-atelier-select",
    "res-btn-prev",
    "res-btn-next",
    "res-btn-reset",
    "res-controls-pacer",
    "res-btn-play-pause",
    "res-label-play-pause",
    "res-btn-tap-beat",
    "res-chk-speak",
    "res-slider-wpm",
    "res-val-wpm",
    "res-controls-mic",
    "res-btn-toggle-mic",
    "res-label-mic",
    "res-chk-freespeak",
    "res-mic-status",
    "res-mic-notice",
    "res-poem-title",
    "res-poem-subtitle",
    "res-progress-pill",
    "res-poem-stage",
    "res-live-transcript-bar",
    "res-live-transcript-text",
    "res-inspect-word",
    "res-inspect-subwords",
    "res-inspect-stream-badge",
    "res-inspect-chill-tag",
    "res-factor-meter",
    "res-factor-surprisal",
    "res-factor-fastmap",
    "res-factor-voice",
    "res-neural-preds-row",
    "res-inspect-top-preds",
    "res-inspect-entropy-shift",
    "res-inspect-narrative",
    "res-waveform-label",
    "res-cadence-readout",
    "res-waveform-canvas",
    "res-kpi-resonance",
    "res-bar-resonance",
    "res-kpi-chill-state",
    "res-kpi-chill-count",
    "res-bandpass-phase-badge",
    "res-val-a0-sparse",
    "res-val-a-tau-band",
    "res-val-tail-leak",
    "res-val-k-band",
    "res-val-kloster",
    "res-accessible-vol-svg",
    "res-svg-tau-max-guide",
    "res-svg-tau-min-guide",
    "res-svg-candidate-bars",
    "res-svg-staircase-softmax",
    "res-svg-staircase-area",
    "res-svg-staircase-bandpass",
    "res-slider-alpha",
    "res-val-alpha",
    "res-slider-lambda",
    "res-val-lambda",
    "res-slider-tau-max",
    "res-val-tau-max",
    "res-chk-closed-loop",
    "res-btn-sample-bandpass",
    "res-node-auditory",
    "res-pct-auditory",
    "res-node-dorsal",
    "res-pct-dorsal",
    "res-node-n400",
    "res-pct-n400",
    "res-node-dmn",
    "res-pct-dmn",
    "res-node-nacc",
    "res-pct-nacc",
    "res-goldilocks-zone-label",
    "res-goldilocks-svg",
    "res-svg-curve-silent",
    "res-svg-curve-spoken",
    "res-svg-sweet-line",
    "res-svg-word-dot",
    "res-svg-sweet-label",
    "res-slider-sweet-spot",
    "res-val-sweet-spot",
    "res-slider-voice-gain",
    "res-val-voice-gain",
    "res-trajectory-canvas",
    "res-neural-status-pill",
    "res-webgpu-cap-badge",
    "res-neural-substatus",
    "res-neural-model-select",
    "res-neural-device-select",
    "res-btn-load-neural",
    "res-label-load-neural",
    "res-neural-progress-wrap",
    "res-neural-progress-text",
    "res-neural-progress-pct",
    "res-neural-progress-bar",
    "res-editor-modal",
    "res-btn-close-editor",
    "res-input-custom-title",
    "res-input-custom-body",
    "res-btn-cancel-editor",
    "res-btn-apply-custom-poem",
]

REQUIRED_STATIC_FILES = [
    "index.html",
    "styles.css",
    "app.js",
    "creative_studio.js",
    "resonance_studio.js",
    "flow_studio.js",
    "manifest.json",
    "sw.js",
    "icon.svg",
    "vendor/xterm.min.js",
    "vendor/xterm.min.css",
    "vendor/addon-fit.min.js",
]


def _extract_html_ids(html_text: str) -> set[str]:
    return set(re.findall(r"""\bid\s*=\s*["']([^"']+)["']""", html_text))


def _extract_local_asset_refs(html_text: str) -> list[str]:
    refs: list[str] = []
    for attr in ("src", "href"):
        for val in re.findall(rf"""\b{attr}\s*=\s*["']([^"']+)["']""", html_text):
            refs.append(val)
    return refs


class TestFrontendAndPWA(unittest.TestCase):
    def test_required_static_files_exist(self) -> None:
        for rel in REQUIRED_STATIC_FILES:
            p = STATIC_DIR / rel
            self.assertTrue(p.is_file(), f"Missing static asset: {p}")
            self.assertGreater(p.stat().st_size, 0, f"Empty static asset: {p}")

    def test_index_html_branding_dom_ids_and_script_order(self) -> None:
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")

        # Creative Intelligence (Zoe) branding
        self.assertIn("Creative Intelligence", html_text)
        self.assertIn("Zoe", html_text)

        # Zero external CDN links in script/link tags
        for ref in _extract_local_asset_refs(html_text):
            self.assertFalse(
                ref.startswith(("http://", "https://", "//")),
                f"External CDN / remote reference prohibited: {ref}",
            )

        # Every local static asset referenced in index.html must exist on disk
        for ref in _extract_local_asset_refs(html_text):
            clean = ref.split("?", 1)[0].split("#", 1)[0]
            if not clean or clean.startswith(("data:", "javascript:", "#")):
                continue
            if clean in ("/zine", "/zine/", "/poems/zine", "/poems/zine/") or clean.startswith(("/api/", "/ws/", "/download/")):
                continue
            rel = "index.html" if clean == "/" else clean.lstrip("/")
            self.assertTrue(
                (STATIC_DIR / rel).is_file(),
                f"index.html references missing static file: {ref} -> {STATIC_DIR / rel}",
            )

        # Script load order: creative_studio.js, resonance_studio.js, and flow_studio.js MUST load before app.js
        idx_studio = html_text.find("creative_studio.js")
        idx_res = html_text.find("resonance_studio.js")
        idx_flow = html_text.find("flow_studio.js")
        idx_app = html_text.find("app.js")
        self.assertNotEqual(idx_studio, -1, "creative_studio.js not loaded in index.html")
        self.assertNotEqual(idx_res, -1, "resonance_studio.js not loaded in index.html")
        self.assertNotEqual(idx_flow, -1, "flow_studio.js not loaded in index.html")
        self.assertNotEqual(idx_app, -1, "app.js not loaded in index.html")
        self.assertLess(idx_studio, idx_app, "creative_studio.js must be loaded before app.js")
        self.assertLess(idx_res, idx_app, "resonance_studio.js must be loaded before app.js")
        self.assertLess(idx_flow, idx_app, "flow_studio.js must be loaded before app.js")

        # All required stable DOM IDs present (including Resonance Studio)
        html_ids = _extract_html_ids(html_text)
        missing = [dom_id for dom_id in REQUIRED_DOM_IDS + RESONANCE_DOM_IDS if dom_id not in html_ids]
        self.assertEqual(missing, [], f"Missing required DOM IDs in index.html: {missing}")

        # Core 4-mode navigation shell & 7 Zoe subtabs present
        self.assertIn("Shell", html_text)
        self.assertIn("Antigravity", html_text)
        self.assertIn("Ablation", html_text)
        self.assertIn('data-subtab="breadth"', html_text)
        self.assertIn('data-subtab="resonance"', html_text)
        self.assertIn('data-subtab="flow"', html_text)

        # Centerpiece equation & Kloster kernel selector markup (static ID not in REQUIRED_DOM_IDS)
        self.assertIn('id="zoe-breadth-equation"', html_text)
        self.assertIn("𝒦", html_text)
        self.assertIn("τ", html_text)
        self.assertIn("φ", html_text)
        self.assertIn("𝟏", html_text)
        self.assertRegex(html_text, r"A_τ|A</var><sub><var>τ</var></sub>")
        self.assertRegex(html_text, r"φ'\(τ\)|φ</var>′\(<var>τ</var>\)")
        for phi_id, phi_label in (
            ("shannon", "Shannon"),
            ("gini", "Gini"),
            ("sqrt", "Sqrt"),
            ("sharp", "Sharp"),
        ):
            self.assertIn(f'data-phi="{phi_id}"', html_text)
            self.assertIn(phi_label, html_text)

    def test_manifest_json_integrity(self) -> None:
        manifest_path = STATIC_DIR / "manifest.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(data.get("name"), "Creative Intelligence (Zoe) · AZA Terminal")
        self.assertIn("Zoe", data.get("short_name", ""))
        self.assertEqual(data.get("start_url"), "/")
        self.assertEqual(data.get("scope"), "/")
        self.assertEqual(data.get("display"), "standalone")
        self.assertTrue(data.get("background_color"))
        self.assertTrue(data.get("theme_color"))

        icons = data.get("icons", [])
        self.assertGreater(len(icons), 0, "manifest.json must declare at least one icon")
        for icon in icons:
            src = str(icon.get("src", "")).split("?", 1)[0].lstrip("/")
            self.assertTrue(
                (STATIC_DIR / src).is_file(),
                f"manifest.json icon missing on disk: {icon.get('src')}",
            )

    def test_sw_js_core_assets_integrity(self) -> None:
        sw_text = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")

        self.assertRegex(
            sw_text,
            r"""CACHE_NAME\s*=\s*["']aza-terminal-v10["']""",
            "sw.js CACHE_NAME must be bumped to aza-terminal-v10",
        )

        m = re.search(r"CORE_ASSETS\s*=\s*\[([^\]]+)\]", sw_text, re.DOTALL)
        self.assertIsNotNone(m, "sw.js must define CORE_ASSETS array")
        assets = re.findall(r"""["']([^"']+)["']""", m.group(1))
        expected_core_assets = [
            "/",
            "/styles.css",
            "/creative_studio.js",
            "/resonance_studio.js",
            "/flow_studio.js",
            "/selftest.js",
            "/app.js",
            "/manifest.json",
            "/icon.svg",
            "/vendor/xterm.min.js",
            "/vendor/xterm.min.css",
            "/vendor/addon-fit.min.js",
        ]
        self.assertEqual(len(assets), 12, f"CORE_ASSETS must list all 12 core assets, got {assets}")
        for req_asset in expected_core_assets:
            self.assertIn(req_asset, assets, f"sw.js CORE_ASSETS must include {req_asset}")

        for asset in assets:
            rel = "index.html" if asset == "/" else asset.lstrip("/")
            self.assertTrue(
                (STATIC_DIR / rel).is_file(),
                f"sw.js CORE_ASSETS entry missing on disk: {asset}",
            )

        # Cross-origin & live API/WS skip + ignoreSearch fallback
        self.assertIn("url.origin !== self.location.origin", sw_text)
        self.assertIn('url.pathname.startsWith("/api/")', sw_text)
        self.assertIn('url.pathname.startsWith("/ws/")', sw_text)
        self.assertIn("ignoreSearch: true", sw_text)

    def test_creative_studio_and_app_js_wiring(self) -> None:
        studio_js = (STATIC_DIR / "creative_studio.js").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

        # Bridge contract: CreativeStudio exported and initialized from app.js
        self.assertIn("CreativeStudio", studio_js)
        self.assertIn("CreativeStudio", app_js)
        self.assertIn("init", studio_js)

        # Ensure creative_studio.js references expected DOM IDs
        for dom_id in REQUIRED_DOM_IDS:
            self.assertIn(
                dom_id,
                studio_js,
                f"creative_studio.js should wire DOM ID '{dom_id}'",
            )

        # Resource discipline: RAF stops on hidden / inactive Lab view
        self.assertIn("cancelAnimationFrame", studio_js)
        self.assertIn("hidden", studio_js)

        # WebSocket endpoints wired cleanly
        self.assertIn("/ws/zoe", studio_js)
        self.assertIn("/ws/pty/", app_js)
        self.assertIn("/ws/ablate", app_js)

        # Breadth Explorer API & isolated WS wiring
        for token in (
            "/api/zoe/breadth",
            "/api/zoe/breadth/evaluate",
            "/api/zoe/breadth/synthesize",
            "zoe-subview-breadth",
            "zoeBreadthWs",
            "zoe-breadth-svg",
        ):
            self.assertIn(token, studio_js, f"creative_studio.js missing Breadth Explorer wiring: {token}")

        # Escaper regression check: esc() must escape both " and ' and never short-circuit to unquoted bridge.escapeHtml
        m_esc = re.search(r"function\s+esc\s*\([^)]*\)\s*\{.*?\n  \}", studio_js, re.DOTALL)
        self.assertIsNotNone(m_esc, "creative_studio.js must define function esc(s)")
        esc_block = m_esc.group(0)
        self.assertIn("&quot;", esc_block, "esc() must escape double quotes to &quot;")
        self.assertRegex(esc_block, r"&#0?39;", "esc() must escape single quotes to &#39;")
        self.assertNotIn(
            "return studio.bridge.escapeHtml",
            esc_block,
            "esc() must not return bridge.escapeHtml without escaping quotes",
        )

        # Branding check in JS/CSS
        self.assertIn("Creative Intelligence", studio_js + app_js)

        # Kloster Functional & Autonomy Gate JS + CSS wiring
        css_text = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        for css_sel in (
            ".breadth-equation",
            ".autonomy-pill",
            ".autonomy-pill.act",
            ".autonomy-pill.explore",
            ".autonomy-pill.recalibrate",
        ):
            self.assertIn(css_sel, css_text, f"styles.css missing selector: {css_sel}")
        self.assertNotRegex(
            css_text,
            r"""url\(\s*["']?(?:https?:|//)""",
            "External CDN URLs prohibited in styles.css",
        )

        for js_tok in (
            "computeKlosterClient",
            "renderKloster",
            "breadthPhi",
            '"shannon"',
            '"gini"',
            '"sqrt"',
            '"sharp"',
            "phi: studio.breadthPhi",
        ):
            self.assertIn(js_tok, studio_js, f"creative_studio.js missing Kloster wiring: {js_tok}")
        self.assertNotRegex(
            studio_js + app_js,
            r"""https?://(?!www\.w3\.org/(?:2000/svg|1999/xlink))|//cdn\.""",
            "External CDN URLs prohibited in JS files",
        )

    def test_resonance_studio_js_and_offline_pwa_wiring(self) -> None:
        studio_js = (STATIC_DIR / "creative_studio.js").read_text(encoding="utf-8")
        res_js = (STATIC_DIR / "resonance_studio.js").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        css_text = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")

        # CreativeStudio registers resonance subview, exports refreshPoems/getBreadthPhi, forwards lifecycle
        self.assertRegex(studio_js, r"""resonance:\s*["']zoe-subview-resonance["']""")
        self.assertIn("refreshPoems:", studio_js)
        self.assertIn("getBreadthPhi:", studio_js)
        self.assertIn("window.ResonanceStudio", studio_js)

        # Offline badge wiring in app.js
        self.assertIn("Offline · Local Zoe", app_js)
        self.assertIn("setOfflineBadge", app_js)

        # resonance_studio.js wires every RESONANCE_DOM_IDS (except container zoe-subview-resonance which is in creative_studio.js)
        for dom_id in RESONANCE_DOM_IDS:
            if dom_id == "zoe-subview-resonance":
                continue
            self.assertIn(dom_id, res_js, f"resonance_studio.js missing DOM ID '{dom_id}'")

        # No top-level static ES import from CDN
        self.assertNotRegex(
            res_js,
            r"""^\s*import\s+.*from\s+["']https?://""",
            "resonance_studio.js must not have top-level static CDN imports",
        )

        # Dynamic import of @huggingface/transformers strictly gated inside loadAndRunNeuralModel after navigator.onLine
        self.assertRegex(
            res_js,
            r"""\$\(\s*["']res-btn-load-neural["']\s*\)\?\.addEventListener\(\s*["']click["']\s*,\s*loadAndRunNeuralModel\s*\)""",
        )
        m_load = re.search(r"async\s+function\s+loadAndRunNeuralModel\s*\(\)\s*\{(.*?)\n  \}", res_js, re.DOTALL)
        self.assertIsNotNone(m_load, "resonance_studio.js must define loadAndRunNeuralModel")
        load_body = m_load.group(1)
        idx_online = load_body.find("!navigator.onLine")
        idx_import = load_body.find('await import("https://cdn.jsdelivr.net/npm/@huggingface/transformers')
        self.assertNotEqual(idx_online, -1, "loadAndRunNeuralModel must check !navigator.onLine")
        self.assertNotEqual(idx_import, -1, "loadAndRunNeuralModel must dynamically import @huggingface/transformers")
        self.assertLess(idx_online, idx_import, "!navigator.onLine guard must precede dynamic import")

        # Strict resource teardown discipline
        for token in (
            "cancelAnimationFrame",
            "document.hidden",
            "stopPacer",
            "speechSynthesis.cancel",
            "stopMicrophone",
            "getTracks().forEach",
        ):
            self.assertIn(token, res_js, f"resonance_studio.js missing teardown token: {token}")

        # Canvas2D waveform & trajectory chart + client-side KKT & Kloster K_phi(p*)
        for token in (
            'getContext("2d")',
            "res-waveform-canvas",
            "res-trajectory-canvas",
            "solveBandpassKKT",
            "computeKlosterOverProbs",
            "klosterPhiEval",
            '"shannon"',
            '"gini"',
            '"sqrt"',
            '"sharp"',
        ):
            self.assertIn(token, res_js, f"resonance_studio.js missing core feature: {token}")

        # Stylesheet includes Resonance selectors
        for sel in (".res-topbar", ".word-chip.is-current", ".word-chip.is-chill", ".word-chip.is-novel", ".brain-node", ".res-traj-canvas"):
            self.assertIn(sel, css_text, f"styles.css missing Resonance selector: {sel}")

    def test_v2_1_frontend_hooks_sync_fingerprint_and_haptics(self) -> None:
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        studio_js = (STATIC_DIR / "creative_studio.js").read_text(encoding="utf-8")
        res_js = (STATIC_DIR / "resonance_studio.js").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        css_text = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")

        html_ids = _extract_html_ids(html_text)
        for dom_id in (
            "res-btn-export-fingerprint",
            "res-fingerprint-modal",
            "res-fingerprint-preview",
            "res-fingerprint-meta",
            "res-fingerprint-download",
            "res-fingerprint-close",
            "btn-haptics-toggle",
            "aza-toast-host",
            "btn-shell-uploads",
            "shell-uploads-drawer",
        ):
            self.assertIn(dom_id, html_ids, f"index.html missing v2.1 DOM ID: {dom_id}")

        # Zero external CDN <script>/<link> tags
        for ref in _extract_local_asset_refs(html_text):
            self.assertFalse(
                ref.startswith(("http://", "https://", "//")),
                f"External CDN / remote reference prohibited: {ref}",
            )

        # Zero http:// or https:// literals (except SVG XML namespace) in creative_studio.js + app.js
        self.assertNotRegex(
            studio_js + app_js,
            r"""https?://(?!www\.w3\.org/(?:2000/svg|1999/xlink))|//cdn\.""",
            "http:// or https:// literals prohibited in creative_studio.js and app.js",
        )

        # Offline sync, share-sheet, uploads, and haptics hooks in app.js + creative_studio.js
        combined_core_js = studio_js + "\n" + app_js
        for token in (
            "aza_offline_poems_v1",
            "aza_offline_notes_v1",
            "getOfflineSyncStore",
            "setOfflineSyncStore",
            "syncOfflineDrafts",
            "Synced ",
            "consumePendingShare",
            "aza-share-pending",
            "aza-route-intent",
            "window.azaHaptic",
            "aza_haptics_enabled",
            "btn-haptics-toggle",
            "azaToast",
            "aza-toast-host",
            "/api/uploads",
        ):
            self.assertIn(token, combined_core_js, f"creative_studio.js/app.js missing v2.1 token: {token}")

        # Resonance Studio v2.1 hooks: share text loader, client/server fingerprint export, haptics
        for token in (
            "res-btn-export-fingerprint",
            "res-fingerprint-modal",
            "buildClientFingerprintSvg",
            "/api/zoe/resonance/fingerprint",
            "loadSharedText",
            "aza_offline_poems_v1",
            "azaHaptic",
        ):
            self.assertIn(token, res_js, f"resonance_studio.js missing v2.1 token: {token}")

        # Toast/modal styling present in styles.css
        self.assertTrue(
            "aza-toast" in css_text or "#aza-toast-host" in css_text,
            "styles.css missing toast styling",
        )

    def test_v2_3_ablation_update_check_and_trim_wiring(self) -> None:
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

        html_ids = _extract_html_ids(html_text)
        for dom_id in (
            "btn-run-update-check",
            "btn-run-trim",
            "btn-run-optimize",
            "btn-run-radar",
            "btn-run-autopilot",
            "btn-run-simd",
            "btn-download-apk",
        ):
            self.assertIn(dom_id, html_ids, f"index.html missing DOM ID: #{dom_id}")
            self.assertIn(dom_id, app_js, f"app.js missing event wiring for #{dom_id}")

        self.assertIn("update_check", app_js, "app.js must wire update_check action")
        self.assertRegex(app_js, r"""["']trim["']""", "app.js must wire trim action")
        self.assertRegex(app_js, r"""["']optimize["']""", "app.js must wire optimize action")


if __name__ == "__main__":
    unittest.main()
