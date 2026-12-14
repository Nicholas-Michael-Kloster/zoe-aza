"""
Read-only / non-destructive live service health verification against live
aza-terminal.service (phone VM) or an isolated ephemeral server (desktop).
"""

from __future__ import annotations

import gzip
import shutil
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tests import (  # noqa: E402
    ResolvedServer,
    find_child_zombies,
    http_json,
    raw_http_request,
    read_proc_vm_rss_mb,
    resolve_live_or_ephemeral_server,
)


class TestLiveService(unittest.TestCase):
    server: ResolvedServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = resolve_live_or_ephemeral_server()

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "server", None) is not None:
            cls.server.close()

    def test_systemd_service_active_and_rss_budget(self) -> None:
        if shutil.which("systemctl") is None:
            self.skipTest("systemctl not available on this host")
        cat_res = subprocess.run(
            ["systemctl", "cat", "aza-terminal.service"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if cat_res.returncode != 0:
            self.skipTest("aza-terminal.service unit not installed on this host")

        res = subprocess.run(
            ["systemctl", "is-active", "aza-terminal.service"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(res.returncode, 0, f"aza-terminal.service not active: {res.stdout} {res.stderr}")
        self.assertEqual(res.stdout.strip(), "active")

        pid_res = subprocess.run(
            ["systemctl", "show", "-p", "MainPID", "--value", "aza-terminal.service"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(pid_res.returncode, 0)
        pid = int(pid_res.stdout.strip())
        self.assertGreater(pid, 1, "MainPID must be a running process")

        rss_mb = read_proc_vm_rss_mb(pid)
        self.assertLessEqual(rss_mb, 45.0, f"Live service RSS too high: {rss_mb:.2f} MiB > 45 MiB")

        failed_res = subprocess.run(
            ["systemctl", "--failed", "--no-legend", "--plain"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(failed_res.returncode, 0)
        self.assertEqual(
            failed_res.stdout.strip(),
            "",
            f"Expected 0 failed systemd units, got:\n{failed_res.stdout}",
        )

        ps_res = subprocess.run(
            ["ps", "-eo", "pid,stat,comm"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(ps_res.returncode, 0)
        zombies = [
            line for line in ps_res.stdout.splitlines()[1:]
            if len(line.split()) >= 2 and "Z" in line.split()[1]
        ]
        self.assertEqual(zombies, [], f"Expected 0 zombie processes, got: {zombies}")

    def test_live_health_and_persona(self) -> None:
        status, _, data = http_json(self.server.host, self.server.port, "GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))
        self.assertEqual(data.get("app"), "AZA Terminal")
        self.assertIn("Creative Intelligence (Zoe)", str(data.get("persona", "")))
        self.assertIsInstance(data.get("sessions"), int)
        self.assertIsInstance(data.get("poems_count"), int)

    def test_live_telemetry_and_workspace(self) -> None:
        status, _, tel = http_json(self.server.host, self.server.port, "GET", "/api/telemetry")
        self.assertEqual(status, 200)
        for key in (
            "os",
            "arch",
            "kernel",
            "nextos_version",
            "uptime",
            "load",
            "ram",
            "zram",
            "disk",
            "tuning",
            "psi",
            "hardware",
            "services",
            "gui",
            "top_procs",
            "timestamp",
        ):
            self.assertIn(key, tel)
        self.assertIsInstance(tel["nextos_version"], str)
        self.assertTrue(tel["nextos_version"].strip())
        self.assertGreater(tel["ram"]["total_mb"], 0)
        self.assertGreater(tel["disk"]["total_gb"], 0)
        self.assertIsInstance(tel["psi"], dict)
        self.assertIsInstance(tel["hardware"], dict)

        w_status, _, ws = http_json(self.server.host, self.server.port, "GET", "/api/workspace")
        self.assertEqual(w_status, 200)
        self.assertIsInstance(ws.get("projects"), list)
        self.assertIsInstance(ws.get("tools"), dict)

        is_phone_vm = (not self.server.is_ephemeral) and Path("/home/droid").is_dir()
        if is_phone_vm:
            self.assertEqual(tel["hardware"]["vda_rotational"], 0)
            self.assertGreaterEqual(tel["hardware"]["mglru_min_ttl_ms"], 1000)
            self.assertIs(tel["hardware"].get("simd_accelerated"), True)
            self.assertEqual(tel["services"].get("zombies"), 0)
            self.assertEqual(tel["services"].get("failed"), 0)
            self.assertEqual(ws.get("workspace"), "/home/droid")
            self.assertTrue(ws["tools"].get("nextos"))
        else:
            self.assertIsInstance(tel["hardware"].get("vda_rotational"), int)
            self.assertIsInstance(tel["hardware"].get("simd_accelerated"), bool)
            self.assertIsInstance(tel["services"].get("zombies"), int)
            self.assertIsInstance(tel["services"].get("failed"), int)
            expected_ws = (
                str(self.server.workspace_dir)
                if self.server.workspace_dir is not None
                else str(APP_DIR.parent)
            )
            self.assertEqual(ws.get("workspace"), expected_ws)
            self.assertIsInstance(ws["tools"].get("nextos"), bool)
            if self.server.proc is not None:
                self.assertEqual(find_child_zombies(self.server.proc.pid), [])
                rss_mb = read_proc_vm_rss_mb(self.server.proc.pid)
                self.assertLessEqual(rss_mb, 45.0, f"Ephemeral server RSS too high: {rss_mb:.2f} MiB > 45 MiB")

    def test_live_zoe_state_poems_and_zine(self) -> None:
        z_status, _, zstate = http_json(self.server.host, self.server.port, "GET", "/api/zoe/state")
        self.assertEqual(z_status, 200)
        persona = zstate.get("persona", {})
        self.assertEqual(persona.get("name"), "Zoe")
        self.assertEqual(persona.get("title"), "Creative Intelligence")
        self.assertGreaterEqual(len(persona.get("lenses", [])), 5)
        self.assertEqual(zstate.get("zine_url"), "/zine")

        p_status, _, poems = http_json(self.server.host, self.server.port, "GET", "/api/poems")
        self.assertEqual(p_status, 200)
        self.assertIsInstance(poems.get("poems"), list)
        self.assertIsInstance(poems.get("streak"), int)
        self.assertEqual(poems.get("zine_url"), "/zine")

        zine_status, _, zine_hdrs, zine_body = raw_http_request(self.server.host, self.server.port, "GET", "/zine")
        self.assertEqual(zine_status, 200)
        self.assertIn("text/html", zine_hdrs.get("content-type", ""))
        self.assertIn("Daily Chapbook", zine_body.decode("utf-8", errors="replace"))

    def test_live_static_gzip_etag_304_and_sw(self) -> None:
        status, _, hdrs, body = raw_http_request(
            self.server.host,
            self.server.port,
            "GET",
            "/vendor/xterm.min.js",
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("content-encoding"), "gzip")
        etag = hdrs.get("etag")
        self.assertTrue(etag, "Expected ETag header on /vendor/xterm.min.js")
        self.assertLess(len(body), 145000, "Expected >50% gzip compression on xterm.min.js")
        plain = gzip.decompress(body)
        self.assertEqual(len(plain), (APP_DIR / "static/vendor/xterm.min.js").stat().st_size)

        status_304, _, _, body_304 = raw_http_request(
            self.server.host,
            self.server.port,
            "GET",
            "/vendor/xterm.min.js",
            headers={"If-None-Match": etag},
        )
        self.assertEqual(status_304, 304)
        self.assertEqual(body_304, b"")

        sw_status, _, sw_hdrs, _ = raw_http_request(self.server.host, self.server.port, "GET", "/sw.js")
        self.assertEqual(sw_status, 200)
        self.assertEqual(sw_hdrs.get("service-worker-allowed"), "/")

    def test_live_zoe_breadth_endpoints(self) -> None:
        bs, _, breadth = http_json(
            self.server.host,
            self.server.port,
            "POST",
            "/api/zoe/breadth",
            {
                "prompt": "Live pocket Linux creative breadth telemetry check",
                "lens": "poet",
                "k": 5,
                "tau": 0.15,
                "phi": "gini",
                "mode": "local",
                "synthesize": False,
            },
        )
        self.assertEqual(bs, 200)
        self.assertEqual(breadth.get("source"), "local")
        self.assertFalse(breadth.get("fallback_used"))
        self.assertEqual(len(breadth.get("candidates", [])), 5)
        self.assertGreaterEqual(breadth["metrics"]["a_tau"], 1)
        self.assertLess(breadth["metrics"]["entropy_residual"], 1e-6)
        self.assertIn("kloster", breadth)
        self.assertEqual(breadth["kloster"].get("phi"), "gini")
        self.assertLess(breadth["kloster"]["residual"], 1e-12)
        self.assertEqual(set(breadth["kloster"]["kernels"].keys()), {"shannon", "gini", "sqrt", "sharp"})
        self.assertEqual(breadth["kloster"]["autonomy"].get("phi_kernel"), "gini")
        self.assertIn(breadth["kloster"]["autonomy"].get("decision"), ("act", "explore", "recalibrate"))

        es, _, evaluated = http_json(
            self.server.host,
            self.server.port,
            "POST",
            "/api/zoe/breadth/evaluate",
            {
                "tau": 0.25,
                "phi": "sqrt",
                "lens": "poet",
                "deduplicate": False,
                "candidates": breadth["candidates"],
            },
        )
        self.assertEqual(es, 200)
        self.assertEqual(evaluated["metrics"]["tau"], 0.25)
        self.assertIn("crossover", evaluated)
        self.assertIn("kloster", evaluated)
        self.assertEqual(evaluated["kloster"].get("phi"), "sqrt")
        self.assertLess(evaluated["kloster"]["residual"], 1e-12)
        self.assertEqual(evaluated["kloster"]["autonomy"].get("phi_kernel"), "sqrt")
        self.assertIn(evaluated["kloster"]["autonomy"].get("decision"), ("act", "explore", "recalibrate"))

        ss, _, synth = http_json(
            self.server.host,
            self.server.port,
            "POST",
            "/api/zoe/breadth/synthesize",
            {
                "prompt": "Live pocket Linux creative breadth telemetry check",
                "lens": "poet",
                "tau": 0.15,
                "mode": "local",
                "candidates": breadth["candidates"],
            },
        )
        self.assertEqual(ss, 200)
        self.assertEqual(synth["synthesis"]["source"], "local")
        self.assertTrue(synth["synthesis"]["text"])

    def test_live_resonance_static_sw_and_apis(self) -> None:
        # 1. /resonance_studio.js served with gzip + ETag + 304
        rs_status, _, rs_hdrs, rs_body = raw_http_request(
            self.server.host,
            self.server.port,
            "GET",
            "/resonance_studio.js",
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(rs_status, 200)
        self.assertEqual(rs_hdrs.get("content-encoding"), "gzip")
        rs_etag = rs_hdrs.get("etag")
        self.assertTrue(rs_etag, "Expected ETag header on /resonance_studio.js")
        rs_plain = gzip.decompress(rs_body)
        self.assertEqual(len(rs_plain), (APP_DIR / "static/resonance_studio.js").stat().st_size)

        rs_304, _, _, rs_304_body = raw_http_request(
            self.server.host,
            self.server.port,
            "GET",
            "/resonance_studio.js",
            headers={"If-None-Match": rs_etag},
        )
        self.assertEqual(rs_304, 304)
        self.assertEqual(rs_304_body, b"")

        # 2. /sw.js contains aza-terminal-v10 and precaches /resonance_studio.js, /flow_studio.js & /selftest.js
        sw_status, _, sw_hdrs, sw_body = raw_http_request(self.server.host, self.server.port, "GET", "/sw.js")
        self.assertEqual(sw_status, 200)
        self.assertEqual(sw_hdrs.get("service-worker-allowed"), "/")
        sw_text = sw_body.decode("utf-8", errors="replace")
        self.assertIn("aza-terminal-v10", sw_text)
        self.assertIn("/resonance_studio.js", sw_text)
        self.assertIn("/flow_studio.js", sw_text)
        self.assertIn("/selftest.js", sw_text)

        # 3. POST /api/zoe/resonance/bandpass -> 200 OK
        bp_status, _, bp = http_json(
            self.server.host,
            self.server.port,
            "POST",
            "/api/zoe/resonance/bandpass",
            {
                "logits": [4.2, 3.5, 2.9, 2.3, 1.8, 1.1],
                "alpha": 2.0,
                "lam": 0.80,
                "tau_max": 0.25,
                "phi": "shannon",
            },
        )
        self.assertEqual(bp_status, 200)
        self.assertLess(abs(sum(bp["p_star"]) - 1.0), 1e-9)
        self.assertGreaterEqual(bp["a0"], 1)
        self.assertLess(bp["kloster"]["residual"], 1e-12)

        # 4. POST /api/zoe/resonance/analyze -> 200 OK
        an_status, _, analyzed = http_json(
            self.server.host,
            self.server.port,
            "POST",
            "/api/zoe/resonance/analyze",
            {"preset": "coined", "phi": "shannon"},
        )
        self.assertEqual(an_status, 200)
        self.assertGreaterEqual(analyzed["summary"]["novel_words_count"], 4)
        self.assertGreaterEqual(analyzed["summary"]["chill_peaks_count"], 1)
        self.assertLess(analyzed["summary"]["kloster"]["residual"], 1e-12)

        # 5. Non-destructive v2.1 endpoints: GET /api/uploads & POST /api/zoe/resonance/fingerprint (save_to_pictures=false)
        up_status, _, uploads_res = http_json(self.server.host, self.server.port, "GET", "/api/uploads")
        self.assertEqual(up_status, 200)
        self.assertTrue(uploads_res.get("ok"))
        self.assertIsInstance(uploads_res.get("uploads"), list)

        fp_status, _, fp_res = http_json(
            self.server.host,
            self.server.port,
            "POST",
            "/api/zoe/resonance/fingerprint",
            {"preset": "coined", "phi": "shannon", "save_to_pictures": False},
        )
        self.assertEqual(fp_status, 200)
        self.assertTrue(fp_res.get("ok"))
        self.assertIsNone(fp_res.get("saved_path"))
        self.assertIsNone(fp_res.get("saved_pictures_path"))
        fp_root = ET.fromstring(fp_res["svg"])
        self.assertEqual(fp_root.attrib.get("width"), "800")
        self.assertEqual(fp_root.attrib.get("height"), "520")


if __name__ == "__main__":
    unittest.main()
