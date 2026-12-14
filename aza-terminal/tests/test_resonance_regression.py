"""
Regression tests for Poetic Resonance & Bandpass KKT edge cases.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Optional

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from aza_core.creative_breadth import solve_bandpass_kkt  # noqa: E402
from aza_core.resonance import analyze_poem_resonance  # noqa: E402
from tests import find_free_port, http_json  # noqa: E402


class TestBandpassTsallisOverflowRegression(unittest.TestCase):
    def test_solve_bandpass_kkt_near_one_alpha_large_span_no_overflow(self) -> None:
        cases = [
            ([1000.0, 500.0, 0.0, -500.0, -1000.0], 1.0002, 0.80, 0.25),
            ([100.0, 0.0], 1.0002, 0.01, 0.55),
            ([500.0, 0.0, -500.0], 1.001, 0.10, 0.40),
            ([4.2, 3.3, 2.8, 2.2, 1.7, 1.1], 1.0002, 0.0001, 0.25),
        ]
        for logits, alpha, lam, tau_max in cases:
            res = solve_bandpass_kkt(logits, alpha=alpha, lam=lam, tau_max=tau_max)
            p_star = res["p_star"]
            self.assertEqual(len(p_star), len(logits))
            self.assertLess(abs(sum(p_star) - 1.0), 1e-9)
            self.assertTrue(all(0.0 <= p <= res["safe_tau_max"] + 1e-9 for p in p_star))

    def test_analyze_poem_resonance_near_one_alpha_small_lam_no_overflow(self) -> None:
        res = analyze_poem_resonance(
            "Through gloaming mist the velverings\nDid skirl and glimmeridge the stone",
            alpha=1.0002,
            lam=0.001,
            tau_max=0.25,
        )
        self.assertGreater(res["summary"]["total_tokens"], 0)
        self.assertLess(res["summary"]["kloster"]["residual"], 1e-12)

    def test_rest_resonance_near_one_alpha_no_500(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="aza_reg_res_")
        root = Path(tmp.name)
        for sub in ("workspace", "data", "poems"):
            (root / sub).mkdir()
        port = find_free_port()
        env = os.environ.copy()
        env.update(
            {
                "AZA_HOST": "127.0.0.1",
                "AZA_PORT": str(port),
                "AZA_WORKSPACE_DIR": str(root / "workspace"),
                "AZA_DATA_DIR": str(root / "data"),
                "AZA_POEMS_DIR": str(root / "poems"),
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
        try:
            deadline = time.monotonic() + 10.0
            last_err: Optional[Exception] = None
            while time.monotonic() < deadline:
                try:
                    st, _, data = http_json("127.0.0.1", port, "GET", "/api/health", timeout=1.0)
                    if st == 200 and data and data.get("ok"):
                        break
                except Exception as exc:
                    last_err = exc
                time.sleep(0.1)
            else:
                raise RuntimeError(f"Server did not start: {last_err}")

            st_bp, _, d_bp = http_json(
                "127.0.0.1",
                port,
                "POST",
                "/api/zoe/resonance/bandpass",
                {"logits": [1000.0, -1000.0], "alpha": 1.0002, "lam": 0.80, "tau_max": 0.25},
            )
            self.assertEqual(st_bp, 200, f"Expected 200, got {st_bp}: {d_bp}")
            self.assertLess(abs(sum(d_bp["p_star"]) - 1.0), 1e-9)

            st_an, _, d_an = http_json(
                "127.0.0.1",
                port,
                "POST",
                "/api/zoe/resonance/analyze",
                {"preset": "coined", "alpha": 1.0002, "lam": 0.001, "tau_max": 0.25},
            )
            self.assertEqual(st_an, 200, f"Expected 200, got {st_an}: {d_an}")
            self.assertGreater(d_an["summary"]["total_tokens"], 0)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            if proc.stdout:
                proc.stdout.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
