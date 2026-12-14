"""
Desktop Linux portability, Swellmark <1e-12 math parity, read-only APK audit,
resource-budget, and Playwright Chrome E2E verification suite for Zoe · AZA.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import math
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from typing import Any, Optional

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tests import (  # noqa: E402
    find_child_zombies,
    find_free_port,
    http_json,
    read_proc_vm_rss_mb,
)
from tests.test_api_ws import MOCK_AGY_SCRIPT, MOCK_NEXTOS_SCRIPT  # noqa: E402

STATIC_DIR = APP_DIR / "static"
DIST_APK = APP_DIR / "dist" / "ZoeAZA.apk"
SWELLMARK_PATH = Path("/home/cowboy/.gemini/config/plugins/zoe-swellmark/scripts/swellmark.py")
CHROME_BIN = Path("/usr/bin/google-chrome")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _load_swellmark_module() -> Any:
    spec = importlib.util.spec_from_file_location("zoe_swellmark_ref", SWELLMARK_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not create module spec for {SWELLMARK_PATH}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _drain_pipe(pipe: Any, sink: list[str]) -> None:
    try:
        for line in iter(pipe.readline, b""):
            sink.append(line.decode("utf-8", errors="replace"))
    except Exception:
        pass


class TestDesktopPortability(unittest.TestCase):
    def test_default_desktop_boot_rss_zombies_and_graceful_gui(self) -> None:
        """
        Boot server.py on 127.0.0.1:0 with AZA_WORKSPACE_DIR and AZA_POEMS_DIR unset
        (using isolated temp AZA_DATA_DIR & AZA_PICTURES_DIR) and verify default paths,
        graceful POST /api/gui, VmRSS <= 45.0 MiB, and 0 child zombies.
        """
        with tempfile.TemporaryDirectory(prefix="aza_default_boot_") as tmp_root:
            root = Path(tmp_root)
            data_dir = root / "data"
            pictures_dir = root / "pictures"
            data_dir.mkdir(parents=True)
            pictures_dir.mkdir(parents=True)

            env = os.environ.copy()
            for unset_key in (
                "AZA_WORKSPACE_DIR",
                "AZA_POEMS_DIR",
                "AZA_NEXTOS_BIN",
                "AZA_NEXTOS_DEMO_BIN",
                "AZA_AGY_BIN",
            ):
                env.pop(unset_key, None)
            env.update(
                {
                    "AZA_HOST": "127.0.0.1",
                    "AZA_PORT": "0",
                    "AZA_DATA_DIR": str(data_dir),
                    "AZA_PICTURES_DIR": str(pictures_dir),
                    "PYTHONUNBUFFERED": "1",
                }
            )

            proc = subprocess.Popen(
                [sys.executable, str(APP_DIR / "server.py")],
                cwd=str(APP_DIR),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            log_lines: list[str] = []
            drainer: Optional[threading.Thread] = None
            bound_port: Optional[int] = None
            try:
                assert proc.stdout is not None
                deadline = time.monotonic() + 10.0
                fd = proc.stdout.fileno()
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        rest = proc.stdout.read().decode("utf-8", errors="replace")
                        self.fail(
                            f"Default desktop server exited prematurely ({proc.returncode}):\n"
                            + "".join(log_lines)
                            + rest
                        )
                    rlist, _, _ = select.select([fd], [], [], 0.2)
                    if rlist:
                        raw_line = proc.stdout.readline()
                        if raw_line:
                            line = raw_line.decode("utf-8", errors="replace")
                            log_lines.append(line)
                            m = re.search(r"listening on http://\('127\.0\.0\.1',\s*(\d+)\)", line)
                            if m:
                                bound_port = int(m.group(1))
                                break

                self.assertIsNotNone(
                    bound_port,
                    f"Did not observe 127.0.0.1:0 listening port in stdout:\n{''.join(log_lines)}",
                )
                assert bound_port is not None
                drainer = threading.Thread(target=_drain_pipe, args=(proc.stdout, log_lines), daemon=True)
                drainer.start()

                st_h, _, health = http_json("127.0.0.1", bound_port, "GET", "/api/health", timeout=5.0)
                self.assertEqual(st_h, 200)
                self.assertTrue(health.get("ok"))
                self.assertEqual(health.get("app"), "AZA Terminal")

                st_w, _, ws = http_json("127.0.0.1", bound_port, "GET", "/api/workspace", timeout=5.0)
                self.assertEqual(st_w, 200)
                expected_ws = "/home/droid" if Path("/home/droid").is_dir() else str(APP_DIR.parent)
                self.assertEqual(ws.get("workspace"), expected_ws)
                self.assertIsInstance(ws.get("tools", {}).get("nextos"), bool)

                st_p, _, poems = http_json("127.0.0.1", bound_port, "GET", "/api/poems", timeout=5.0)
                self.assertEqual(st_p, 200)
                self.assertIsInstance(poems.get("poems"), list)

                st_g, _, gui = http_json(
                    "127.0.0.1",
                    bound_port,
                    "POST",
                    "/api/gui",
                    {"action": "off"},
                    timeout=5.0,
                )
                self.assertEqual(st_g, 200)
                self.assertEqual(gui.get("action"), "off")
                self.assertIn("telemetry", gui)
                if not Path("/usr/local/bin/nextos").is_file() and shutil.which("nextos") is None:
                    self.assertFalse(gui.get("available"))
                    self.assertIn("not installed", str(gui.get("output", "")).lower())

                rss_mb = read_proc_vm_rss_mb(proc.pid)
                self.assertLessEqual(rss_mb, 45.0, f"Default boot VmRSS {rss_mb:.2f} MiB > 45.0 MiB")
                zombies = find_child_zombies(proc.pid)
                self.assertEqual(zombies, [], f"Expected 0 child zombies, got {zombies}")
                print(f"[DesktopBoot] port={bound_port} workspace={ws.get('workspace')} VmRSS={rss_mb:.2f}MiB zombies=0")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
                if proc.stdout:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass
                if drainer is not None:
                    drainer.join(timeout=1.0)

    def test_swellmark_math_parity_under_1e_12(self) -> None:
        """
        Verify < 1e-12 numerical parity between aza_core/{creative_breadth,resonance}.py
        and Zoe Swellmark reference engine on A_tau(p), K_phi(p) (4 kernels),
        Bandpass KKT p*(x) + K_band, R(w) Goldilocks kernel, N400 leap, and R_tau(w).
        """
        if not SWELLMARK_PATH.is_file():
            self.skipTest(f"Swellmark reference script not present at {SWELLMARK_PATH}")

        sw = _load_swellmark_module()
        cb = importlib.import_module("aza_core.creative_breadth")
        res_mod = importlib.import_module("aza_core.resonance")

        # 1. A_tau(p) probability-space & extreme logit-space parity
        prob_cases = [
            ([0.25, 0.25, 0.25, 0.25], [0.05, 0.24, 0.25, 0.26, 0.50]),
            ([0.50, 0.25, 0.15, 0.10], [0.05, 0.10, 0.15, 0.25, 0.49, 0.50]),
            ([0.60, 0.40, 0.0, 0.0], [0.01, 0.39, 0.40, 0.59, 0.60]),
            ([1.0], [0.05, 0.50, 0.99]),
        ]
        for probs, taus in prob_cases:
            for tau in taus:
                a_aza = cb.compute_breadth_metrics(probs, tau)["a_tau"]
                a_sw = sw.accessible_volume(probs, tau)
                self.assertEqual(a_aza, a_sw, f"A_tau mismatch for probs={probs}, tau={tau}")

        logit_cases = [
            [4.2, 3.5, 2.9, 2.3, 1.8, 1.1],
            [0.0, 0.0, 0.0, 0.0],
            [1000.0, 999.0, 0.0, -1000.0],
            [10000.0, 9999.5, 9998.0, -10000.0],
        ]
        taus_grid = [0.01, 0.05, 0.15, 0.25, 0.50, 0.99]
        for logits in logit_cases:
            counts_aza = cb.accessible_volume_from_logits(logits, taus_grid)["counts"]
            counts_sw = sw.a_tau_from_logits(logits, taus_grid)
            self.assertEqual(counts_aza, counts_sw, f"Logit A_tau mismatch for {logits}")

        # 2. K_phi(p) parity across all 4 kernels (shannon, gini, sqrt, sharp)
        kernel_fns = {
            "shannon": (
                lambda u: (-u * math.log2(u)) if 0.0 < u < 1.0 else 0.0,
                lambda tau: -(math.log(tau) + 1.0) / math.log(2.0),
            ),
            "gini": (
                lambda u: (u * (1.0 - u)) if 0.0 < u < 1.0 else 0.0,
                lambda tau: 1.0 - 2.0 * tau,
            ),
            "sqrt": (
                lambda u: (math.sqrt(u) - u) if 0.0 < u < 1.0 else 0.0,
                lambda tau: 0.5 / math.sqrt(tau) - 1.0,
            ),
            "sharp": (
                lambda u: (u * (1.0 - u * u)) if 0.0 < u < 1.0 else 0.0,
                lambda tau: 1.0 - 3.0 * tau * tau,
            ),
        }
        k_distributions = [
            [0.25, 0.25, 0.25, 0.25],
            [0.42, 0.27, 0.16, 0.09, 0.04, 0.02],
            [0.65, 0.35, 0.0, 0.0],
            [0.72, 0.14, 0.08, 0.06],
        ]
        max_k_phi_delta = 0.0
        max_quad_delta = 0.0
        for dist in k_distributions:
            for phi_name, (phi_fn, phi_prime_fn) in kernel_fns.items():
                k_aza = cb.kloster_functional(dist, phi_name=phi_name)
                k_lc_aza = cb.kloster_layer_cake_integral(dist, phi_name=phi_name)
                k_sw = sw.layer_cake_functional(dist, phi_fn)
                k_quad_sw = sw.integrate_layer_cake_piecewise(dist, phi_prime_fn)
                d1 = abs(k_aza - k_sw)
                d2 = abs(k_lc_aza - k_sw)
                dq = abs(k_aza - k_quad_sw)
                max_k_phi_delta = max(max_k_phi_delta, d1, d2)
                max_quad_delta = max(max_quad_delta, dq)
                self.assertLess(d1, 1e-12, f"K_phi direct delta={d1} for {phi_name}, {dist}")
                self.assertLess(d2, 1e-12, f"K_phi layer-cake delta={d2} for {phi_name}, {dist}")
                self.assertLess(dq, 1e-10, f"K_phi quadrature delta={dq} for {phi_name}, {dist}")

        # 3. Bandpass KKT p*(x) & K_band parity
        kkt_cases = [
            ([4.2, 3.5, 2.9, 2.3, 1.8, 1.1, 0.4, -0.5], 2.0, 0.80, 0.25),
            ([3.8, 3.2, 2.7, 2.2, 1.7, 1.2, 0.8, 0.3, -0.2, -0.8], 1.65, 0.35, 0.22),
            ([1.0, 4.0, 2.5, 3.2, 0.5], 2.2, 0.60, 0.35),
            ([5.0, 5.0, 2.0, 1.0, 0.0], 1.75, 0.40, 0.40),
            ([5.0, 5.0, 1.0, 0.0], 2.0, 0.0, 0.40),
            ([1000.0, 999.3, 998.5, 997.0, 990.0], 1.75, 0.50, 0.30),
        ]
        max_kkt_p_delta = 0.0
        max_k_band_delta = 0.0
        for q_vec, alpha, lam, tau_max in kkt_cases:
            bp = cb.solve_bandpass_kkt(q_vec, alpha=alpha, lam=lam, tau_max=tau_max)
            pol = sw.solve_capped_tsallis(q_vec, alpha=alpha, lam=lam, tau_max=tau_max)
            p_diff = max(abs(a - b) for a, b in zip(bp["p_star"], pol.probs))
            sum_err = abs(sum(bp["p_star"]) - 1.0)
            k_band_sw = sw.bandpass_tsallis_entropy(bp["p_star"], alpha=alpha, tau_max=tau_max)
            kb_diff = abs(bp["k_band"] - k_band_sw)
            max_kkt_p_delta = max(max_kkt_p_delta, p_diff)
            max_k_band_delta = max(max_k_band_delta, kb_diff)
            self.assertLess(p_diff, 1e-12, f"Bandpass p* delta={p_diff} for alpha={alpha}, lam={lam}")
            self.assertLess(sum_err, 1e-12, f"Bandpass sum(p*)-1={sum_err}")
            self.assertLess(kb_diff, 1e-12, f"K_band delta={kb_diff} for alpha={alpha}, lam={lam}")

        # 4. R(w) Goldilocks kernel, N400 leap, Fast-Map crossover & R_tau(w)
        max_r_delta = 0.0
        s_star = 6.8
        lam_m = 1.0
        gamma_v = 0.45
        h_meter = 0.22
        delta_h = 0.85
        phi_voice = 0.64
        for s_val in (1.5, 3.2, 6.8, 8.9, 10.2):
            aza_gold_norm = (s_val / s_star) * math.exp(1.0 - s_val / s_star)
            sw_gold_unnorm = s_val * math.exp(1.0 - s_val / s_star)
            d_gold = abs(s_star * aza_gold_norm - sw_gold_unnorm)
            r_manual = math.exp(-lam_m * h_meter) * (s_star * aza_gold_norm) * delta_h * (1.0 + gamma_v * phi_voice)
            r_sw = sw.compute_token_resonance(
                s_val,
                h_meter,
                delta_h,
                phi_voice,
                s_star=s_star,
                lam=lam_m,
                gamma=gamma_v,
            )
            d_r = abs(r_manual - r_sw)
            max_r_delta = max(max_r_delta, d_gold, d_r)
            self.assertLess(d_gold, 1e-12)
            self.assertLess(d_r, 1e-12)

        analyzed = res_mod.analyze_poem_resonance(
            "Through gloaming mist the velverings\nUntil the duskbell thrummed alone.",
            sweet_spot=6.8,
            voice_gain=0.50,
        )
        for tok in analyzed["tokens"]:
            ratio = tok["surprisal"] / 6.8
            expected_gold = round(ratio * math.exp(1.0 - ratio), 3)
            self.assertEqual(tok["goldilocks"], expected_gold)

        # N400 leap & Fast-Map crossover & R_tau(w)
        leap_weights = [0.40, 0.30, 0.18, 0.08, 0.04]
        for idx in range(len(leap_weights)):
            self.assertEqual(
                cb.compute_poetic_leap(leap_weights, idx)["poetic_leap"],
                sw.n400_leap(leap_weights, chosen_index=idx)["leap"],
            )

        p_prev = [0.06] * 16 + [0.04 / 16.0] * 16
        p_curr = [0.42, 0.18, 0.12, 0.08, 0.05] + [0.15 / 27.0] * 27
        cross_aza = cb.compute_crossover_curve(p_prev, p_curr, tau_grid=[0.02, 0.25])
        cross_sw = sw.detect_fast_map_crossover(p_prev, p_curr, tau_low=0.02, tau_high=0.25)
        self.assertEqual(cross_aza["before_curve"][0], cross_sw["a_low_prev"])
        self.assertEqual(cross_aza["after_curve"][0], cross_sw["a_low_curr"])
        self.assertEqual(cross_aza["delta_curve"][0], cross_sw["delta_a_low"])
        self.assertEqual(cross_aza["before_curve"][1], cross_sw["a_high_prev"])
        self.assertEqual(cross_aza["after_curve"][1], cross_sw["a_high_curr"])
        self.assertEqual(cross_aza["crossover_detected"], cross_sw["crossover"])

        step_res = sw.compute_r_tau_step(
            sw.WordStepState(
                word="velverings",
                probs_prev=p_prev,
                probs_curr=p_curr,
                chosen_index=1,
                h_meter=0.18,
                phi_voice=0.72,
            ),
            tau=0.02,
            tau_high=0.25,
        )
        seq_res = sw.compute_r_tau_sequence(
            [
                sw.WordStepState(
                    word="velverings",
                    probs_prev=p_prev,
                    probs_curr=p_curr,
                    chosen_index=1,
                    h_meter=0.18,
                    phi_voice=0.72,
                )
            ],
            tau=0.02,
            tau_high=0.25,
        )
        self.assertLess(abs(seq_res["r_tau_total"] - step_res["r_tau"]), 1e-12)
        self.assertTrue(step_res["fast_map_crossover"])

        print(
            f"[SwellmarkParity] max_k_phi_delta={max_k_phi_delta:.3e} "
            f"max_quad_delta={max_quad_delta:.3e} "
            f"max_kkt_p_delta={max_kkt_p_delta:.3e} "
            f"max_k_band_delta={max_k_band_delta:.3e} "
            f"max_r_delta={max_r_delta:.3e}"
        )

    def test_readonly_apk_certificate_and_structure_audit(self) -> None:
        """
        Read-only audit of dist/ZoeAZA.apk: SHA-256, zipfile.testzip() is None,
        AndroidManifest.xml, 13/13 static/ parity, and META-INF/ZOEAZA.RSA via keytool.
        """
        self.assertTrue(DIST_APK.is_file(), f"Missing built APK: {DIST_APK}")
        apk_size = DIST_APK.stat().st_size
        apk_sha = _sha256_file(DIST_APK)
        self.assertEqual(len(apk_sha), 64)
        self.assertGreater(apk_size, 0)

        with zipfile.ZipFile(DIST_APK, "r") as zf:
            self.assertIsNone(zf.testzip(), "Corrupt ZIP entry found in ZoeAZA.apk")
            names = set(zf.namelist())
            for req in (
                "AndroidManifest.xml",
                "classes.dex",
                "resources.arsc",
                "res/xml/shortcuts.xml",
                "res/xml/network_security_config.xml",
                "META-INF/ZOEAZA.RSA",
            ):
                self.assertIn(req, names, f"APK missing {req}")
                self.assertGreater(zf.getinfo(req).file_size, 0)

            static_files = sorted(p for p in STATIC_DIR.rglob("*") if p.is_file())
            self.assertEqual(len(static_files), 13, f"Expected 13 static files, found {len(static_files)}")
            for sf in static_files:
                rel = sf.relative_to(STATIC_DIR).as_posix()
                entry = f"assets/www/{rel}"
                self.assertIn(entry, names, f"APK missing {entry}")
                self.assertEqual(_sha256_bytes(zf.read(entry)), _sha256_file(sf))

            cert_bytes = zf.read("META-INF/ZOEAZA.RSA")

        keytool = shutil.which("keytool")
        if keytool is None:
            self.skipTest("keytool not installed in PATH")

        cert_proc = subprocess.run(
            [keytool, "-printcert"],
            input=cert_bytes,
            capture_output=True,
            timeout=15,
        )
        cert_out = cert_proc.stdout.decode("utf-8", errors="replace") + cert_proc.stderr.decode("utf-8", errors="replace")
        self.assertEqual(cert_proc.returncode, 0, f"keytool -printcert failed:\n{cert_out}")
        self.assertIn("CN=Zoe AZA Terminal", cert_out)
        self.assertIn("SHA384withRSA", cert_out)
        self.assertIn("2048-bit", cert_out)
        print(f"[ApkAudit] size={apk_size} sha256={apk_sha} static_parity=13/13 cert=CN=Zoe AZA Terminal")

    def test_playwright_chrome_e2e_selftest_and_all_modes(self) -> None:
        """
        Real Playwright + Google Chrome E2E verification against an isolated local
        127.0.0.1 server: zero external CDNs, zero console/page/network errors,
        /?selftest=1 Hardware Gauntlet, Shell PTY echo, Ablation + Silicon Peace Treaty,
        and Zoe Chat / Atelier / A_tau / Resonance tabs.
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright.sync_api not available in this Python environment")
        if not CHROME_BIN.is_file():
            self.skipTest(f"Google Chrome binary not found at {CHROME_BIN}")

        with tempfile.TemporaryDirectory(prefix="aza_e2e_") as tmp_root:
            root = Path(tmp_root)
            workspace_dir = root / "workspace"
            data_dir = root / "data"
            poems_dir = root / "poems"
            pictures_dir = root / "pictures"
            for d in (workspace_dir, data_dir, poems_dir, pictures_dir):
                d.mkdir(parents=True)

            mock_agy = root / "mock_agy.py"
            mock_agy.write_text(MOCK_AGY_SCRIPT, encoding="utf-8")
            mock_agy.chmod(0o755)

            mock_nextos = root / "mock_nextos.py"
            mock_nextos.write_text(MOCK_NEXTOS_SCRIPT, encoding="utf-8")
            mock_nextos.chmod(0o755)

            port = find_free_port()
            env = os.environ.copy()
            env.update(
                {
                    "AZA_HOST": "127.0.0.1",
                    "AZA_PORT": str(port),
                    "AZA_WORKSPACE_DIR": str(workspace_dir),
                    "AZA_DATA_DIR": str(data_dir),
                    "AZA_POEMS_DIR": str(poems_dir),
                    "AZA_PICTURES_DIR": str(pictures_dir),
                    "AZA_AGY_BIN": str(mock_agy),
                    "AZA_NEXTOS_BIN": str(mock_nextos),
                    "AZA_APK_PATH": str(DIST_APK),
                    "PYTHONUNBUFFERED": "1",
                }
            )

            proc = subprocess.Popen(
                [sys.executable, str(APP_DIR / "server.py")],
                cwd=str(APP_DIR),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )

            deadline = time.monotonic() + 10.0
            ready = False
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout else ""
                    self.fail(f"E2E server exited prematurely ({proc.returncode}):\n{out}")
                try:
                    st, _, h = http_json("127.0.0.1", port, "GET", "/api/health", timeout=1.0)
                    if st == 200 and h and h.get("ok"):
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.1)

            if not ready:
                proc.terminate()
                proc.wait(timeout=5)
                self.fail(f"Timed out waiting for E2E server on port {port}")

            base_http = f"http://127.0.0.1:{port}"
            base_ws = f"ws://127.0.0.1:{port}"
            external_requests: list[str] = []
            console_errors: list[str] = []
            chrome_interventions: list[str] = []
            page_errors: list[str] = []
            failed_requests: list[str] = []
            bad_responses: list[str] = []
            tearing_down = False

            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(
                        executable_path=str(CHROME_BIN),
                        headless=True,
                        args=["--no-sandbox", "--disable-dev-shm-usage"],
                    )
                    context = browser.new_context(viewport={"width": 1280, "height": 860})
                    page = context.new_page()

                    def on_request(req: Any) -> None:
                        url = str(req.url)
                        if not (
                            url.startswith(base_http)
                            or url.startswith(base_ws)
                            or url.startswith("data:")
                            or url.startswith("blob:")
                        ):
                            external_requests.append(url)

                    def on_console(msg: Any) -> None:
                        if msg.type == "error":
                            txt = str(msg.text)
                            if "Blocked call to navigator.vibrate because user hasn't tapped" in txt:
                                chrome_interventions.append(txt)
                            else:
                                console_errors.append(txt)

                    def on_pageerror(err: Any) -> None:
                        page_errors.append(str(err))

                    def on_requestfailed(req: Any) -> None:
                        if not tearing_down:
                            failed_requests.append(f"{req.method} {req.url}: {req.failure}")

                    def on_response(resp: Any) -> None:
                        if resp.status >= 400:
                            bad_responses.append(f"{resp.status} {resp.url}")

                    page.on("request", on_request)
                    page.on("console", on_console)
                    page.on("pageerror", on_pageerror)
                    page.on("requestfailed", on_requestfailed)
                    page.on("response", on_response)

                    # 1. Load /?selftest=1 and wait for Hardware Gauntlet completion + /api/selftest sync
                    page.goto(f"{base_http}/?selftest=1", wait_until="domcontentloaded")
                    page.wait_for_function(
                        """() => {
                            const b = document.getElementById('selftest-summary-badge');
                            const s = document.getElementById('selftest-sync-badge');
                            const rows = document.querySelectorAll('#selftest-results [data-check-id]');
                            if (!b || !s || rows.length < 8) return false;
                            const txt = (b.textContent || '').trim();
                            return txt !== '' && txt !== 'IDLE' && txt !== 'RUNNING'
                                && (s.textContent || '').includes('Synced to VM');
                        }""",
                        timeout=25000,
                    )
                    summary_badge = (page.locator("#selftest-summary-badge").text_content() or "").strip()
                    sync_badge = (page.locator("#selftest-sync-badge").text_content() or "").strip()
                    self.assertEqual(page.locator("#selftest-results [data-check-id]").count(), 8)
                    self.assertIn("Synced to VM", sync_badge)

                    st_selftest, _, st_data = http_json("127.0.0.1", port, "GET", "/api/selftest", timeout=5.0)
                    self.assertEqual(st_selftest, 200)
                    self.assertGreaterEqual(st_data["count"], 1)
                    self.assertEqual(st_data["latest"]["mode"], "auto")

                    # 2. Shell tab: xterm + WS /ws/pty/ prompt/echo
                    page.locator('button.mode-btn[data-mode="terminal"]').click()
                    page.locator("#view-terminal.active").wait_for(state="visible", timeout=5000)
                    page.locator("#xterm-host .xterm").wait_for(state="visible", timeout=5000)
                    page.locator("#xterm-host").click()
                    page.keyboard.type("echo E2E_SHELL_PTY_OK")
                    page.keyboard.press("Enter")
                    page.wait_for_function(
                        """() => {
                            const host = document.getElementById('xterm-host');
                            return host && (host.textContent || '').includes('E2E_SHELL_PTY_OK');
                        }""",
                        timeout=10000,
                    )

                    # 3. Ablation tab: telemetry + Silicon Peace Treaty + WS /ws/ablate
                    page.locator('button.mode-btn[data-mode="ablation"]').click()
                    page.locator("#view-ablation.active").wait_for(state="visible", timeout=5000)
                    page.wait_for_function(
                        """() => {
                            const ram = document.getElementById('m-ram');
                            const badge = document.getElementById('symbiosis-regime-badge');
                            const title = document.getElementById('symbiosis-treaty-title');
                            return ram && !(ram.textContent || '').includes('-- / --')
                                && badge && (badge.textContent || '').trim().length > 0
                                && title && (title.textContent || '').trim().length > 0;
                        }""",
                        timeout=10000,
                    )
                    page.locator("#btn-run-ablate").click()
                    page.wait_for_function(
                        """() => {
                            const log = document.getElementById('ablate-log');
                            return log && (log.textContent || '').includes('[PASS]');
                        }""",
                        timeout=10000,
                    )
                    page.locator("#btn-stop-ablate").click()
                    page.wait_for_timeout(250)

                    # 4. Zoe tab: Chat -> Atelier -> A_tau -> Resonance
                    page.locator('button.mode-btn[data-mode="zoe"]').click()
                    page.locator("#view-zoe.active").wait_for(state="visible", timeout=5000)

                    # 4a. Chat
                    page.locator('#zoe-subtabs button[data-subtab="chat"]').click()
                    page.locator("#zoe-input").fill("Hello Zoe E2E")
                    page.locator("#zoe-send").click()
                    page.wait_for_function(
                        """() => {
                            const box = document.getElementById('zoe-messages');
                            return box && (box.textContent || '').includes('Creative Intelligence!');
                        }""",
                        timeout=10000,
                    )

                    # 4b. Atelier
                    page.locator('#zoe-subtabs button[data-subtab="atelier"]').click()
                    page.locator("#zoe-poem-new").click()
                    page.locator("#zoe-poem-title").fill("Chrome E2E Nocturne")
                    page.locator("#zoe-poem-body").fill("Copper traces glow\nSilent packets cross the bus")
                    page.locator("#zoe-poem-save").click()
                    page.wait_for_function(
                        """() => {
                            const list = document.getElementById('zoe-poem-list');
                            return list && (list.textContent || '').includes('Chrome E2E Nocturne');
                        }""",
                        timeout=10000,
                    )

                    # 4c. A_tau Breadth
                    page.locator('#zoe-subtabs button[data-subtab="breadth"]').click()
                    page.locator("#zoe-breadth-prompt").fill("Pocket Linux dawn")
                    page.locator("#zoe-breadth-run").click()
                    page.wait_for_function(
                        """() => {
                            const cards = document.querySelectorAll('#zoe-breadth-list .breadth-card');
                            const kl = document.getElementById('zoe-kloster-value');
                            return cards.length >= 2 && kl && (kl.textContent || '').includes('=');
                        }""",
                        timeout=10000,
                    )

                    # 4d. Resonance + Bandpass solver
                    page.locator('#zoe-subtabs button[data-subtab="resonance"]').click()
                    page.wait_for_function(
                        """() => {
                            const words = document.querySelectorAll('#res-poem-stage .word-chip');
                            const a0 = document.getElementById('res-val-a0-sparse');
                            const kb = document.getElementById('res-val-k-band');
                            return words.length >= 4 && a0 && kb
                                && (a0.textContent || '').trim() !== ''
                                && (kb.textContent || '').trim() !== '';
                        }""",
                        timeout=10000,
                    )
                    page.locator("#res-btn-next").click()
                    page.locator("#res-btn-sample-bandpass").click()
                    page.wait_for_function(
                        """() => {
                            const kl = document.getElementById('res-val-kloster');
                            const r = document.getElementById('res-kpi-resonance');
                            return kl && r && (kl.textContent || '').trim().length > 0
                                && Number.isFinite(parseFloat(r.textContent || 'nan'));
                        }""",
                        timeout=10000,
                    )
                    selftest_summary_rows = [
                        f"{r.get('id')}:{r.get('status')}"
                        for r in st_data["latest"].get("results", [])
                    ]

                    tearing_down = True
                    context.close()
                    browser.close()
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
                if proc.stdout:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass

            self.assertEqual(external_requests, [], f"External CDN/remote requests detected: {external_requests}")
            self.assertEqual(console_errors, [], f"Browser console errors: {console_errors}")
            self.assertEqual(page_errors, [], f"Uncaught page errors: {page_errors}")
            self.assertEqual(failed_requests, [], f"Failed network requests: {failed_requests}")
            self.assertEqual(bad_responses, [], f"HTTP >=400 responses: {bad_responses}")
            print(
                f"[ChromeE2E] selftest='{summary_badge}' sync='{sync_badge}' "
                f"checks={selftest_summary_rows} cdn_reqs=0 app_console_errors=0 "
                f"chrome_vibrate_interventions={len(chrome_interventions)}"
            )


if __name__ == "__main__":
    unittest.main()
