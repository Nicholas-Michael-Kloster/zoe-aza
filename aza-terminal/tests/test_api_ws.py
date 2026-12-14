"""
Isolated end-to-end HTTP REST API and RFC-6455 WebSocket verification suite.

Runs server.py on an ephemeral localhost port with isolated TemporaryDirectory
overrides (AZA_DATA_DIR, AZA_POEMS_DIR, AZA_WORKSPACE_DIR, AZA_AGY_BIN) so
production user data is never touched.
"""

from __future__ import annotations

import base64
import gzip
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tests import SimpleWSClient, find_free_port, http_json, raw_http_request  # noqa: E402

MOCK_AGY_SCRIPT = r"""#!/usr/bin/env python3
import json
import re
import sys
import time

args = sys.argv[1:]

if args[:2] == ["conversations", "list"]:
    print("11111111-1111-1111-1111-111111111111 | Mock Workspace Tour | 2m ago | active")
    print("22222222-2222-2222-2222-222222222222 | Mock Poetry Session | 1h ago | idle")
    sys.exit(0)

if args[:1] == ["models"]:
    sys.stdout.write("\r\x1b[2KLoading models...\r\x1b[2K")
    print("\x1b[32mgemini-2.5-pro\x1b[0m  Gemini 2.5 Pro")
    print("claude-3.7-sonnet  Claude 3.7 Sonnet")
    sys.exit(0)

prompt = ""
fmt = "text"
if "-p" in args:
    idx = args.index("-p")
    if idx + 1 < len(args):
        prompt = args[idx + 1]
if "--output-format" in args:
    idx = args.index("--output-format")
    if idx + 1 < len(args):
        fmt = args[idx + 1]

if "SLOW_STREAM_TEST" in prompt and fmt == "stream-json":
    print(json.dumps({
        "event": "step_update",
        "step_update": {"step_type": "agent_response", "text_delta": "Starting... "}
    }), flush=True)
    time.sleep(20)
    print(json.dumps({
        "event": "result",
        "result": {"status": "SUCCESS", "response": "Finished"}
    }), flush=True)
    sys.exit(0)

if "SLOW_BREADTH_TEST" in prompt:
    time.sleep(20)
    print("[]", flush=True)
    sys.exit(0)

lower_p = prompt.lower()
if (
    "json" in lower_p
    and any(tok in lower_p for tok in ("angle", "candidate", "branch"))
    and "synthes" not in lower_p
):
    k_match = re.search(r"\b([2-9]|1[0-2])\b(?=\s+(?:maximally\s+)?(?:distinct|creative|diverse|candidates|branches|items|entries))", lower_p)
    if not k_match:
        k_match = re.search(r"(?:array\s+of|count[:\s]+|k\s*=\s*)\b([2-9]|1[0-2])\b", lower_p)
    k = int(k_match.group(1)) if k_match else 5
    catalog = [
        ("cgroup-cage", "Memory Cage Telemetry", "Bound burst RAM with systemd memory max and inspect live zram swap pressure cleanly.", 0.92),
        ("haiku-cadence", "Silicon Nocturne", "Warm silicon hums / compressed pages drift in silence / pocket kernel wakes.", 0.86),
        ("ebpf-probe", "Tracepoint Lantern", "Attach lightweight tracepoints to page faults and stream concise latency histograms.", 0.78),
        ("plasma-shader", "Fixed-Point Plasma", "Precompute 256-entry sine lookup tables for zero-float terminal color cycling.", 0.64),
        ("micro-fiction", "Midnight Commit", "At 02:14 UTC the pocket daemon pruned stale caches and left a clean commit.", 0.52),
        ("zero-copy-io", "Pipe Splice Loop", "Stream socket bytes without extra user-space copies to hold RSS under thirty megabytes.", 0.44),
        ("zen-couplet", "Cold Boot Mirror", "Silent copper trace, / single heartbeat on the bus.", 0.36),
        ("bbr-network", "Pacing Window", "Measure RTT jitter across local loopback before widening send buffers.", 0.28),
        ("ascii-raymarch", "Signed Distance Horizon", "Raymarch two spheres onto 40x12 braille cells at sixty frames per second.", 0.24),
        ("field-log", "Station Note 09", "Ambient thermals steady; background unit exited cleanly with zero zombies.", 0.20),
        ("minimal-patch", "Delta Guard", "Validate strict numeric bounds at the API boundary before touching storage.", 0.16),
        ("spoken-rhythm", "Pulse & Breath", "Measure every line against breath, pause, and crisp mechanical click.", 0.12),
    ]
    branches = [
        {"angle": ang, "title": title, "text": txt, "quality": qual}
        for ang, title, txt, qual in catalog[:k]
    ]
    print(json.dumps(branches))
    sys.exit(0)

if "synthes" in lower_p and fmt == "text":
    print("Synthesized Creative Intelligence Draft:\nUnifying the surviving branches into one crisp, grounded artifact.")
    sys.exit(0)

if fmt == "stream-json":
    for chunk in ("Creative ", "Intelligence!"):
        print(json.dumps({
            "event": "step_update",
            "step_update": {"step_type": "agent_response", "text_delta": chunk}
        }), flush=True)
        time.sleep(0.02)
    print(json.dumps({
        "event": "result",
        "result": {"status": "SUCCESS", "response": "Creative Intelligence!"}
    }), flush=True)
    sys.exit(0)

print("Mock Zoe reply: Creative Intelligence is alive.")
"""

MOCK_NEXTOS_SCRIPT = r"""#!/usr/bin/env python3
import subprocess
import sys
import time

args = sys.argv[1:]
sub = args[0] if args else "hud"

if sub == "hud":
    print("NextOS Hardware Cockpit HUD (mock)", flush=True)
    print("[PASS] Memory budget <= 45 MiB", flush=True)
    print("[PASS] Zero zombie processes", flush=True)
    sys.exit(0)

if sub == "ablate":
    print("NextOS Ablation & Hole-Finder Suite (mock)", flush=True)
    print("[PASS] Loopback hygiene OK", flush=True)
    time.sleep(20)
    print("[PASS] Ablation completed", flush=True)
    sys.exit(0)

if sub == "bench":
    if len(args) > 1 and args[1] == "vs":
        print("Full Power vs 48 MiB Cage Arena (mock)", flush=True)
    else:
        print("ARM64 Native Benchmark (mock)", flush=True)
    print("[PASS] Benchmark finished", flush=True)
    sys.exit(0)

if sub == "cage":
    if "--" in args:
        idx = args.index("--")
        cmd = args[idx + 1 :]
        if cmd:
            rc = subprocess.call(cmd)
            sys.exit(rc)
    print("[PASS] Cage finished", flush=True)
    sys.exit(0)

if sub == "gui":
    print("GUI state updated (mock)", flush=True)
    sys.exit(0)

if sub == "update":
    print("NextOS Update & Build Check (mock)", flush=True)
    print("[PASS] Version 2.5.0 verified", flush=True)
    sys.exit(0)

if sub == "trim":
    print("NextOS Memory & Cache Trim (mock)", flush=True)
    print("[PASS] Trim completed", flush=True)
    sys.exit(0)

if sub == "optimize":
    print("NextOS Pixel Hardware Optimizer (mock)", flush=True)
    print("[PASS] Hardware optimization completed", flush=True)
    sys.exit(0)

if sub == "radar":
    print("NextOS eBPF / PSI / BBR Microsecond Radar (mock)", flush=True)
    print("[PASS] RADAR SUMMARY 0 HOLE", flush=True)
    sys.exit(0)

if sub == "autopilot":
    print("Pixel Wattage & Thermal Autopilot (mock)", flush=True)
    print("[PASS] AUTOPILOT SUMMARY 0 HOLE", flush=True)
    sys.exit(0)

if sub == "simd":
    print("Tensor ARMv8.2 C/NEON SIMD Math Benchmark (mock)", flush=True)
    print("[PASS] SIMD BENCH SUMMARY 0 HOLE", flush=True)
    sys.exit(0)

print(f"nextos mock: {args}", flush=True)
sys.exit(0)
"""


def _find_child_mock_pids(parent_pid: int, needle: str) -> list[int]:
    """Return any live child PIDs of parent_pid whose cmdline contains needle."""
    found: list[int] = []
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return found
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            rparen = stat.rfind(")")
            if rparen == -1:
                continue
            fields = stat[rparen + 2 :].split()
            ppid = int(fields[1])
            if ppid != parent_pid:
                continue
            cmdline = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace")
            if needle in cmdline:
                found.append(pid)
        except OSError:
            continue
    return found


def _find_child_mock_agy_pids(parent_pid: int) -> list[int]:
    """Return any live child PIDs of parent_pid running mock_agy.py."""
    return _find_child_mock_pids(parent_pid, "mock_agy.py")


class TestIsolatedApiAndWebSockets(unittest.TestCase):
    temp_dir: tempfile.TemporaryDirectory[str]
    port: int
    proc: subprocess.Popen[bytes]
    workspace_dir: Path
    data_dir: Path
    poems_dir: Path
    pictures_dir: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="aza_test_")
        root = Path(cls.temp_dir.name)
        cls.workspace_dir = root / "workspace"
        cls.data_dir = root / "data"
        cls.poems_dir = root / "poems"
        cls.pictures_dir = root / "pictures"
        cls.workspace_dir.mkdir(parents=True)
        (cls.workspace_dir / "sample-proj").mkdir()
        (cls.workspace_dir / "sample-proj" / "README.md").write_text("# Sample\n", encoding="utf-8")
        cls.data_dir.mkdir(parents=True)
        cls.poems_dir.mkdir(parents=True)
        cls.pictures_dir.mkdir(parents=True)

        mock_agy = root / "mock_agy.py"
        mock_agy.write_text(MOCK_AGY_SCRIPT, encoding="utf-8")
        mock_agy.chmod(0o755)

        cls.port = find_free_port()
        env = os.environ.copy()
        env.update(
            {
                "AZA_HOST": "127.0.0.1",
                "AZA_PORT": str(cls.port),
                "AZA_WORKSPACE_DIR": str(cls.workspace_dir),
                "AZA_DATA_DIR": str(cls.data_dir),
                "AZA_POEMS_DIR": str(cls.poems_dir),
                "AZA_PICTURES_DIR": str(cls.pictures_dir),
                "AZA_AGY_BIN": str(mock_agy),
                "PYTHONUNBUFFERED": "1",
            }
        )
        if not Path("/usr/local/bin/nextos").is_file() and shutil.which("nextos") is None:
            mock_nextos = root / "mock_nextos.py"
            mock_nextos.write_text(MOCK_NEXTOS_SCRIPT, encoding="utf-8")
            mock_nextos.chmod(0o755)
            env["AZA_NEXTOS_BIN"] = str(mock_nextos)

        cls.proc = subprocess.Popen(
            [sys.executable, str(APP_DIR / "server.py")],
            cwd=str(APP_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

        deadline = time.monotonic() + 10.0
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            if cls.proc.poll() is not None:
                out = cls.proc.stdout.read().decode("utf-8", errors="replace") if cls.proc.stdout else ""
                raise RuntimeError(f"Test server exited prematurely ({cls.proc.returncode}):\n{out}")
            try:
                status, _, data = http_json("127.0.0.1", cls.port, "GET", "/api/health", timeout=1.0)
                if status == 200 and data and data.get("ok"):
                    return
            except Exception as exc:
                last_err = exc
            time.sleep(0.1)

        cls.tearDownClass()
        raise RuntimeError(f"Timed out waiting for test server on port {cls.port}: {last_err}")

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "proc", None) is not None and cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait(timeout=5)
        if getattr(cls, "proc", None) is not None and cls.proc.stdout:
            try:
                cls.proc.stdout.close()
            except Exception:
                pass
        if getattr(cls, "temp_dir", None) is not None:
            cls.temp_dir.cleanup()

    def test_health_telemetry_workspace(self) -> None:
        status, _, health = http_json("127.0.0.1", self.port, "GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])
        self.assertEqual(health["app"], "AZA Terminal")
        self.assertIn("Creative Intelligence (Zoe)", health["persona"])
        self.assertIn(health["version"], ("2.0", "2.3.0", "2.4.0", "2.5.0"))
        self.assertIsInstance(health["sessions"], int)
        self.assertIsInstance(health["poems_count"], int)

        t_status, _, tel = http_json("127.0.0.1", self.port, "GET", "/api/telemetry")
        self.assertEqual(t_status, 200)
        for key in ("os", "arch", "kernel", "nextos_version", "uptime", "load", "ram", "zram", "disk", "tuning", "psi", "hardware", "services", "gui", "top_procs", "active_sessions", "timestamp"):
            self.assertIn(key, tel)

        w_status, _, ws = http_json("127.0.0.1", self.port, "GET", "/api/workspace")
        self.assertEqual(w_status, 200)
        self.assertEqual(ws["workspace"], str(self.workspace_dir))
        self.assertTrue(any(p["name"] == "sample-proj" for p in ws["projects"]))
        self.assertIsInstance(ws["tools"]["agy"], bool)
        self.assertIsInstance(ws["tools"]["nextos"], bool)

    def test_static_gzip_etag_304_and_path_traversal(self) -> None:
        status, _, hdrs, body = raw_http_request(
            "127.0.0.1",
            self.port,
            "GET",
            "/vendor/xterm.min.js",
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("content-encoding"), "gzip")
        self.assertIn("accept-encoding", hdrs.get("vary", "").lower())
        etag = hdrs.get("etag")
        self.assertTrue(etag)
        self.assertLess(len(body), 145000)
        plain = gzip.decompress(body)
        self.assertEqual(len(plain), (APP_DIR / "static/vendor/xterm.min.js").stat().st_size)

        status_304, _, _, body_304 = raw_http_request(
            "127.0.0.1",
            self.port,
            "GET",
            "/vendor/xterm.min.js",
            headers={"If-None-Match": etag},
        )
        self.assertEqual(status_304, 304)
        self.assertEqual(body_304, b"")

        sw_status, _, sw_hdrs, _ = raw_http_request("127.0.0.1", self.port, "GET", "/sw.js")
        self.assertEqual(sw_status, 200)
        self.assertEqual(sw_hdrs.get("service-worker-allowed"), "/")

        for bad_path in ("/../server.py", "/%2e%2e/server.py", "/vendor/../../server.py"):
            b_status, _, _, b_body = raw_http_request("127.0.0.1", self.port, "GET", bad_path)
            self.assertIn(b_status, (400, 403, 404), f"Traversal should be blocked for {bad_path}, got {b_status}")
            self.assertNotIn(b"handle_client", b_body)

    def test_malformed_http_and_flag_injection_guards(self) -> None:
        # Malformed JSON body -> 400 (never 500)
        s1, _, _, b1 = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/chat",
            headers={"Content-Type": "application/json"},
            body=b"{not-valid-json",
        )
        self.assertEqual(s1, 400)
        self.assertIn("error", json.loads(b1.decode("utf-8")))

        # Invalid negative Content-Length -> 400
        s2, _, _, _ = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/chat",
            headers={"Content-Length": "-5"},
        )
        self.assertEqual(s2, 400)

        # Invalid effort -> 400
        s3, _, d3 = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/chat",
            {"message": "hi", "effort": "invalid_effort"},
        )
        self.assertEqual(s3, 400)
        self.assertIn("error", d3)

        # CLI flag-injection in model -> 400
        for bad_model in ("-rf", "--help", "bad model", "foo\x00bar"):
            sm, _, _ = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/chat",
                {"message": "hi", "model": bad_model},
            )
            self.assertEqual(sm, 400, f"Unsafe model '{bad_model}' should return 400")

        # CLI flag-injection in resume_id & bad cols -> 400
        sr, _, _ = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/sessions",
            {"preset": "antigravity", "resume_id": "--exec=evil"},
        )
        self.assertEqual(sr, 400)

        sc, _, _ = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/sessions",
            {"preset": "shell", "cols": "not-an-int"},
        )
        self.assertEqual(sc, 400)

        # Invalid GUI action -> 400
        sg, _, _ = http_json("127.0.0.1", self.port, "POST", "/api/gui", {"action": "explode"})
        self.assertEqual(sg, 400)

    def test_agy_models_and_conversations(self) -> None:
        ms, _, models_data = http_json("127.0.0.1", self.port, "GET", "/api/agy/models")
        self.assertEqual(ms, 200)
        ids = [m["id"] for m in models_data["models"]]
        self.assertIn("gemini-2.5-pro", ids)
        self.assertTrue(models_data.get("default"))
        # ANSI escapes must be stripped
        for m in models_data["models"]:
            self.assertNotIn("\x1b", m["id"])
            self.assertNotIn("\r", m["label"])

        cs, _, convs_data = http_json("127.0.0.1", self.port, "GET", "/api/agy/conversations")
        self.assertEqual(cs, 200)
        conv_ids = [c["id"] for c in convs_data["conversations"]]
        self.assertIn("11111111-1111-1111-1111-111111111111", conv_ids)

    def test_sessions_crud_and_ws_pty_clean_exit(self) -> None:
        gs, _, list_data = http_json("127.0.0.1", self.port, "GET", "/api/sessions")
        self.assertEqual(gs, 200)
        self.assertGreaterEqual(len(list_data["sessions"]), 1)

        cs, _, created = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/sessions",
            {"preset": "custom", "title": "PTY Test", "command": "/bin/sh", "cols": 90, "rows": 25},
        )
        self.assertEqual(cs, 201)
        sid = created["session"]["id"]

        with SimpleWSClient("127.0.0.1", self.port, f"/ws/pty/{sid}", timeout=8.0) as ws:
            ws.send_json({"type": "resize", "cols": 100, "rows": 30})
            ws.send_json({"type": "input", "data": "echo AZA_PTY_OK; exit 0\n"})

            seen_output = bytearray()
            exit_msg: Optional[dict[str, Any]] = None
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                opcode, payload = ws.recv_frame(timeout=max(0.5, deadline - time.monotonic()))
                if opcode == 0x2:
                    seen_output.extend(payload)
                elif opcode == 0x1:
                    txt = payload.decode("utf-8", errors="replace")
                    if txt.startswith("{"):
                        msg = json.loads(txt)
                        if msg.get("type") == "exit":
                            exit_msg = msg
                            break
                elif opcode == 0x8:
                    break

            self.assertIn(b"AZA_PTY_OK", bytes(seen_output))
            self.assertIsNotNone(exit_msg, "Did not receive PTY exit event")
            self.assertEqual(exit_msg["code"], 0)

        ds, _, del_res = http_json("127.0.0.1", self.port, "DELETE", f"/api/sessions/{sid}")
        self.assertEqual(ds, 200)
        self.assertTrue(del_res["deleted"])

        ds2, _, del_res2 = http_json("127.0.0.1", self.port, "DELETE", f"/api/sessions/{sid}")
        self.assertEqual(ds2, 404)
        self.assertFalse(del_res2["deleted"])

        # Spawn sleeping session and kill it to verify clean teardown
        cs2, _, created2 = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/sessions",
            {"preset": "custom", "title": "Sleep Test", "command": "sleep 30"},
        )
        self.assertEqual(cs2, 201)
        sid2 = created2["session"]["id"]
        ds3, _, del_res3 = http_json("127.0.0.1", self.port, "DELETE", f"/api/sessions/{sid2}")
        self.assertEqual(ds3, 200)
        self.assertTrue(del_res3["deleted"])

    def test_zoe_rest_chat_notes_and_history(self) -> None:
        ss, _, state = http_json("127.0.0.1", self.port, "GET", "/api/zoe/state")
        self.assertEqual(ss, 200)
        self.assertEqual(state["persona"]["name"], "Zoe")
        self.assertEqual(state["persona"]["title"], "Creative Intelligence")
        self.assertEqual(len(state["persona"]["lenses"]), 5)
        self.assertEqual(state["zine_url"], "/zine")

        # Notes CRUD
        ns, _, note_created = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/notes",
            {"text": "Pin this creative spark", "tag": "spark"},
        )
        self.assertEqual(ns, 201)
        nid = note_created["note"]["id"]
        self.assertTrue(any(n["id"] == nid for n in note_created["notes"]))

        nds, _, note_del = http_json("127.0.0.1", self.port, "DELETE", f"/api/zoe/notes/{nid}")
        self.assertEqual(nds, 200)
        self.assertTrue(note_del["deleted"])
        self.assertFalse(any(n["id"] == nid for n in note_del["notes"]))

        # REST Chat
        cs, _, chat_res = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/chat",
            {
                "message": "Compose a short greeting",
                "include_telemetry": True,
                "effort": "low",
                "lens": "poet",
                "model": "gemini-2.5-pro",
            },
        )
        self.assertEqual(cs, 200)
        self.assertEqual(chat_res["reply"]["role"], "zoe")
        self.assertIn("Creative Intelligence", chat_res["reply"]["text"])
        self.assertGreaterEqual(len(chat_res["history"]), 2)

        # Clear history
        hs, _, hist_del = http_json("127.0.0.1", self.port, "DELETE", "/api/zoe/history")
        self.assertEqual(hs, 200)
        self.assertTrue(hist_del["cleared"])

        _, _, state2 = http_json("127.0.0.1", self.port, "GET", "/api/zoe/state")
        self.assertEqual(state2["history"], [])

    def test_ws_zoe_streaming_and_stop_cancellation(self) -> None:
        with SimpleWSClient("127.0.0.1", self.port, "/ws/zoe", timeout=8.0) as ws:
            ws.send_json(
                {
                    "action": "chat",
                    "message": "Say hello in stream mode",
                    "include_telemetry": False,
                    "effort": "medium",
                    "lens": "companion",
                    "model": "gemini-2.5-pro",
                }
            )

            events: list[dict[str, Any]] = []
            while True:
                msg = ws.recv_json(timeout=5.0)
                events.append(msg)
                if msg.get("type") in ("done", "error"):
                    break

            types = [e["type"] for e in events]
            self.assertEqual(types[0], "start")
            self.assertIn("delta", types)
            self.assertEqual(types[-1], "done")
            done_evt = events[-1]
            self.assertEqual(done_evt["reply"]["text"], "Creative Intelligence!")

            # Now test mid-stream cancellation via {"action": "stop"}
            ws.send_json(
                {
                    "action": "chat",
                    "message": "SLOW_STREAM_TEST",
                    "include_telemetry": False,
                    "effort": "low",
                    "lens": "companion",
                }
            )
            first = ws.recv_json(timeout=5.0)
            self.assertEqual(first["type"], "start")

            # Send stop immediately while mock_agy sleeps 20s
            ws.send_json({"action": "stop"})
            t0 = time.monotonic()
            cancelled_done: Optional[dict[str, Any]] = None
            while time.monotonic() - t0 < 4.0:
                msg = ws.recv_json(timeout=4.0)
                if msg.get("type") == "done":
                    cancelled_done = msg
                    break
            self.assertIsNotNone(cancelled_done, "WS /ws/zoe did not emit done after stop")
            self.assertTrue(cancelled_done.get("cancelled"))
            self.assertIsNone(cancelled_done.get("reply"))

    def test_poems_crud_publish_and_zine(self) -> None:
        # Create poem
        ps, _, created = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/poems",
            {
                "title": "Neon Kernel",
                "body": "Silicon whispers in the dark\nPackets dance like fireflies\nPocket Linux hums",
                "date": "2026-12-04",
            },
        )
        self.assertEqual(ps, 201)
        fname = created["poem"]["file"]
        self.assertTrue(fname.endswith(".md"))

        # List poems
        ls, _, listed = http_json("127.0.0.1", self.port, "GET", "/api/poems")
        self.assertEqual(ls, 200)
        self.assertTrue(any(p["file"] == fname for p in listed["poems"]))
        self.assertGreater(listed["total_words"], 0)
        self.assertEqual(listed["zine_url"], "/zine")

        # Read poem detail + cadence analysis
        gs, _, detail = http_json("127.0.0.1", self.port, "GET", f"/api/poems/{fname}")
        self.assertEqual(gs, 200)
        self.assertEqual(detail["title"], "Neon Kernel")
        self.assertIn("analysis", detail)

        # Update poem
        us, _, updated = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/poems",
            {
                "file": fname,
                "title": "Neon Kernel II",
                "body": "Updated cadence line one\nUpdated line two",
                "date": "2026-12-04",
            },
        )
        self.assertEqual(us, 200)
        self.assertEqual(updated["poem"]["title"], "Neon Kernel II")

        # Path traversal rejection
        for bad_poem in ("../secret.md", ".hidden.md", "sub/a.md", "not_md.txt"):
            bs, _, _ = http_json("127.0.0.1", self.port, "GET", f"/api/poems/{bad_poem}")
            self.assertEqual(bs, 400, f"Expected 400 for unsafe poem path {bad_poem}, got {bs}")

        # Publish and view /zine
        pubs, _, pub_res = http_json("127.0.0.1", self.port, "POST", "/api/poems/publish", {})
        self.assertEqual(pubs, 200)
        self.assertTrue(pub_res["published"])
        self.assertGreaterEqual(pub_res["count"], 1)

        zs, _, zhdrs, zbody = raw_http_request("127.0.0.1", self.port, "GET", "/zine")
        self.assertEqual(zs, 200)
        self.assertIn("text/html", zhdrs.get("content-type", ""))
        zhtml = zbody.decode("utf-8")
        self.assertIn("Daily Chapbook", zhtml)
        self.assertIn("Neon Kernel II", zhtml)

        # Delete poem
        ds, _, del_res = http_json("127.0.0.1", self.port, "DELETE", f"/api/poems/{fname}")
        self.assertEqual(ds, 200)
        self.assertTrue(del_res["deleted"])

    def test_ws_ablate_hud_validation_and_stop(self) -> None:
        with SimpleWSClient("127.0.0.1", self.port, "/ws/ablate", timeout=20.0) as ws:
            # 1. Empty cage command returns warn + done(1) cleanly
            ws.send_json({"action": "cage", "ram_mb": 64, "cpu_pct": 50, "command": ""})
            got_done = False
            for _ in range(10):
                msg = ws.recv_json(timeout=5.0)
                if msg.get("type") == "done":
                    self.assertEqual(msg["code"], 1)
                    got_done = True
                    break
            self.assertTrue(got_done)

            # 2. HUD runs to completion
            ws.send_json({"action": "hud"})
            types: list[str] = []
            while True:
                msg = ws.recv_json(timeout=10.0)
                types.append(msg.get("type", ""))
                if msg.get("type") == "done":
                    break
            self.assertEqual(types[0], "start")
            self.assertIn("line", types)
            self.assertEqual(types[-1], "done")

            # 3. update_check completes cleanly (start -> line -> done, code == 0)
            ws.send_json({"action": "update_check"})
            uc_types: list[str] = []
            uc_done: Optional[dict[str, Any]] = None
            while True:
                msg = ws.recv_json(timeout=15.0)
                uc_types.append(msg.get("type", ""))
                if msg.get("type") == "done":
                    uc_done = msg
                    break
            self.assertEqual(uc_types[0], "start")
            self.assertIn("line", uc_types)
            self.assertEqual(uc_types[-1], "done")
            self.assertIsNotNone(uc_done)
            self.assertEqual(uc_done["code"], 0)

            # 4. trim completes cleanly (done with code == 0)
            ws.send_json({"action": "trim"})
            tr_types: list[str] = []
            tr_done: Optional[dict[str, Any]] = None
            while True:
                msg = ws.recv_json(timeout=15.0)
                tr_types.append(msg.get("type", ""))
                if msg.get("type") == "done":
                    tr_done = msg
                    break
            self.assertEqual(tr_types[0], "start")
            self.assertEqual(tr_types[-1], "done")
            self.assertIsNotNone(tr_done)
            self.assertEqual(tr_done["code"], 0)

            # 4b. optimize completes cleanly (start -> line -> done, code == 0)
            ws.send_json({"action": "optimize"})
            opt_types: list[str] = []
            opt_done: Optional[dict[str, Any]] = None
            while True:
                msg = ws.recv_json(timeout=20.0)
                opt_types.append(msg.get("type", ""))
                if msg.get("type") == "done":
                    opt_done = msg
                    break
            self.assertEqual(opt_types[0], "start")
            self.assertIn("line", opt_types)
            self.assertEqual(opt_types[-1], "done")
            self.assertIsNotNone(opt_done)
            self.assertEqual(opt_done["code"], 0)

            # 5. Demo bench Scene 1, Scene 5 (Accessible Volume Wave), and boundary Scene 6 error
            if Path("/usr/local/lib/nextos/nextos-demo").is_file():
                ws.send_json({"action": "demo_bench", "scene": 1, "frames": 10})
                d_types: list[str] = []
                d_done: Optional[dict[str, Any]] = None
                while True:
                    msg = ws.recv_json(timeout=10.0)
                    d_types.append(msg.get("type", ""))
                    if msg.get("type") == "done":
                        d_done = msg
                        break
                self.assertEqual(d_types[0], "start")
                self.assertEqual(d_types[-1], "done")
                self.assertIsNotNone(d_done)
                self.assertEqual(d_done["code"], 0)

                ws.send_json({"action": "demo_bench", "scene": 5, "frames": 10})
                s5_events: list[dict[str, Any]] = []
                while True:
                    msg = ws.recv_json(timeout=10.0)
                    s5_events.append(msg)
                    if msg.get("type") == "done":
                        break
                s5_types = [e.get("type", "") for e in s5_events]
                self.assertEqual(s5_types[0], "start")
                self.assertIn("line", s5_types)
                self.assertEqual(s5_types[-1], "done")
                self.assertEqual(s5_events[-1]["code"], 0)
                s5_combined = "\n".join(
                    str(e.get("text") or e.get("label") or "") for e in s5_events
                )
                self.assertIn("Accessible Volume", s5_combined)

            ws.send_json({"action": "demo_bench", "scene": 6, "frames": 10})
            s6_err = ws.recv_json(timeout=5.0)
            self.assertEqual(s6_err.get("type"), "error")
            self.assertIn("message", s6_err)

            # 6. Concurrent stop during ablate does not deadlock
            ws.send_json({"action": "ablate"})
            first = ws.recv_json(timeout=5.0)
            self.assertEqual(first["type"], "start")
            ws.send_json({"action": "stop"})
            t0 = time.monotonic()
            ablate_done: Optional[dict[str, Any]] = None
            while time.monotonic() - t0 < 5.0:
                msg = ws.recv_json(timeout=5.0)
                if msg.get("type") == "done":
                    ablate_done = msg
                    break
            self.assertIsNotNone(ablate_done, "WS /ws/ablate did not emit done after stop")
            self.assertTrue(ablate_done.get("cancelled"), f"Expected cancelled=True on ablate stop, got {ablate_done}")
            time.sleep(0.15)
            self.assertEqual(
                _find_child_mock_pids(self.proc.pid, "mock_nextos.py"),
                [],
                "Leaked mock_nextos.py child process after WS ablate stop",
            )

    def test_zoe_breadth_rest_local_and_agy_and_stateless(self) -> None:
        _, _, before_state = http_json("127.0.0.1", self.port, "GET", "/api/zoe/state")
        before_history = before_state["history"]

        # 1. Local mode with synthesize=True
        st_loc, _, res_loc = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/breadth",
            {
                "prompt": "Write a nocturnal poem about pocket Linux and zram",
                "lens": "poet",
                "k": 5,
                "tau": 0.15,
                "mode": "local",
                "synthesize": True,
            },
        )
        self.assertEqual(st_loc, 200)
        self.assertEqual(res_loc["source"], "local")
        self.assertFalse(res_loc["fallback_used"])
        self.assertEqual(res_loc["lens"], "poet")
        self.assertEqual(res_loc["k_requested"], 5)
        metrics = res_loc["metrics"]
        self.assertEqual(metrics["tau"], 0.15)
        self.assertEqual(metrics["theoretical_ceiling"], 6)
        self.assertIn("layer_cake_entropy", metrics)
        self.assertLess(metrics["entropy_residual"], 1e-6)
        self.assertIn(metrics["regime"], ("mode_collapse", "optimal_breadth", "noise_floor_zero"))
        self.assertIn("crossover", res_loc)
        self.assertIn("tau_grid", res_loc["crossover"])

        # Strict > tau split and per-candidate poetic_leap
        survivors = res_loc["survivors"]
        pruned = res_loc["pruned"]
        self.assertEqual(len(survivors), metrics["a_tau"])
        self.assertEqual(len(survivors) + len(pruned), len(res_loc["candidates"]))
        for c in survivors:
            self.assertGreater(c["p"], 0.15)
            self.assertTrue(c["survived"])
            self.assertEqual(c["status"], "surviving")
            self.assertIn("poetic_leap", c)
            self.assertIn("leap_zone", c)
        for c in pruned:
            self.assertLessEqual(c["p"], 0.15)
            self.assertFalse(c["survived"])
            self.assertEqual(c["status"], "pruned")
        self.assertIsNotNone(res_loc["synthesis"])
        self.assertEqual(res_loc["synthesis"]["a_tau"], len(survivors))

        # 2. AGY mode via MOCK_AGY_SCRIPT
        st_agy, _, res_agy = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/breadth",
            {
                "prompt": "Optimize zram and cgroups on pocket Linux",
                "lens": "alchemist",
                "k": 4,
                "tau": 0.20,
                "mode": "agy",
                "effort": "medium",
                "model": "gemini-2.5-pro",
                "synthesize": False,
            },
        )
        self.assertEqual(st_agy, 200)
        self.assertEqual(res_agy["source"], "agy")
        self.assertFalse(res_agy["fallback_used"])
        self.assertEqual(len(res_agy["candidates"]), 4)
        self.assertIsNone(res_agy["synthesis"])

        # Statelessness invariant: zoe_history.json must NOT be mutated
        _, _, after_state = http_json("127.0.0.1", self.port, "GET", "/api/zoe/state")
        self.assertEqual(after_state["history"], before_history)

    def test_zoe_breadth_evaluate_and_synthesize_rest(self) -> None:
        cands = [
            {"id": "c1", "angle": "haiku", "title": "Peak", "text": "Peak branch", "weight": 0.40},
            {"id": "c2", "angle": "elegy", "title": "Second", "text": "Second branch", "weight": 0.30},
            {"id": "c3", "angle": "cage", "title": "Third", "text": "Third branch", "weight": 0.20},
            {"id": "c4", "angle": "log", "title": "Tail", "text": "Tail branch", "weight": 0.10},
        ]

        # tau = 0.05 -> all 4 survive -> optimal_breadth
        s1, _, e1 = http_json(
            "127.0.0.1", self.port, "POST", "/api/zoe/breadth/evaluate",
            {"tau": 0.05, "deduplicate": False, "candidates": cands},
        )
        self.assertEqual(s1, 200)
        self.assertEqual(e1["metrics"]["a_tau"], 4)
        self.assertEqual(e1["metrics"]["regime"], "optimal_breadth")

        # tau = 0.35 -> only 0.40 survives -> mode_collapse
        s2, _, e2 = http_json(
            "127.0.0.1", self.port, "POST", "/api/zoe/breadth/evaluate",
            {"tau": 0.35, "deduplicate": False, "candidates": cands},
        )
        self.assertEqual(s2, 200)
        self.assertEqual(e2["metrics"]["a_tau"], 1)
        self.assertEqual(e2["metrics"]["regime"], "mode_collapse")

        # tau = 0.45 -> 0 survive -> noise_floor_zero
        s3, _, e3 = http_json(
            "127.0.0.1", self.port, "POST", "/api/zoe/breadth/evaluate",
            {"tau": 0.45, "deduplicate": False, "candidates": cands},
        )
        self.assertEqual(s3, 200)
        self.assertEqual(e3["metrics"]["a_tau"], 0)
        self.assertEqual(e3["metrics"]["regime"], "noise_floor_zero")

        # weights shorthand + chosen_index N400 leap
        sw, _, ew = http_json(
            "127.0.0.1", self.port, "POST", "/api/zoe/breadth/evaluate",
            {"tau": 0.15, "weights": [0.5, 0.3, 0.2], "chosen_index": 1},
        )
        self.assertEqual(sw, 200)
        self.assertEqual(ew["metrics"]["a_tau"], 3)
        self.assertEqual(ew["n400_leap"]["poetic_leap"], 1)
        self.assertEqual(ew["n400_leap"]["leap_zone"], "sweet_spot_turn")

        # logits shorthand
        sl, _, el = http_json(
            "127.0.0.1", self.port, "POST", "/api/zoe/breadth/evaluate",
            {"tau": 0.20, "logits": [3.0, 2.0, 0.5]},
        )
        self.assertEqual(sl, 200)
        self.assertEqual(len(el["candidates"]), 3)
        self.assertGreaterEqual(el["metrics"]["a_tau"], 1)

        # Synthesize with empty prompt="" and local mode -> 200
        ss_loc, _, synth_loc = http_json(
            "127.0.0.1", self.port, "POST", "/api/zoe/breadth/synthesize",
            {"prompt": "", "lens": "poet", "tau": 0.15, "mode": "local", "candidates": cands},
        )
        self.assertEqual(ss_loc, 200)
        self.assertEqual(synth_loc["synthesis"]["source"], "local")
        self.assertFalse(synth_loc["synthesis"]["fallback_used"])
        self.assertEqual(synth_loc["synthesis"]["a_tau"], 3)

        # Synthesize with mode="agy" -> 200 via mock_agy
        ss_agy, _, synth_agy = http_json(
            "127.0.0.1", self.port, "POST", "/api/zoe/breadth/synthesize",
            {"prompt": "Pocket Linux", "lens": "poet", "tau": 0.15, "mode": "agy", "candidates": cands},
        )
        self.assertEqual(ss_agy, 200)
        self.assertEqual(synth_agy["synthesis"]["source"], "agy")
        self.assertIn("Synthesized", synth_agy["synthesis"]["text"])

        # Synthesize with 0 survivors -> 400
        ss_zero, _, synth_zero = http_json(
            "127.0.0.1", self.port, "POST", "/api/zoe/breadth/synthesize",
            {
                "prompt": "Empty",
                "tau": 0.90,
                "mode": "local",
                "candidates": [{"id": "a", "weight": 0.5}, {"id": "b", "weight": 0.5}],
            },
        )
        self.assertEqual(ss_zero, 400)
        self.assertIn("error", synth_zero)

    def test_zoe_breadth_validation_errors(self) -> None:
        bad_breadth_payloads: list[dict[str, Any]] = [
            {"prompt": ""},
            {"prompt": "   "},
            {"prompt": "valid", "tau": 0},
            {"prompt": "valid", "tau": 1},
            {"prompt": "valid", "tau": -0.1},
            {"prompt": "valid", "tau": True},
            {"prompt": "valid", "k": 1},
            {"prompt": "valid", "k": 99},
            {"prompt": "valid", "k": True},
            {"prompt": "valid", "lens": "unknown_lens"},
            {"prompt": "valid", "effort": "turbo"},
            {"prompt": "valid", "model": "-rf"},
            {"prompt": "valid", "mode": "bogus"},
        ]
        for payload in bad_breadth_payloads:
            st, _, err = http_json("127.0.0.1", self.port, "POST", "/api/zoe/breadth", payload)
            self.assertEqual(st, 400, f"Expected 400 for /api/zoe/breadth payload={payload!r}, got {st}")
            self.assertIn("error", err)

        # Negative weights, bad chosen_index, unknown chosen_id on evaluate -> 400
        for eval_payload in (
            {"tau": 0.15, "weights": [0.5, -0.1]},
            {"tau": 0.15, "weights": [0.5, 0.5], "chosen_index": 9},
            {"tau": 0.15, "weights": [0.5, 0.5], "chosen_id": "missing-id"},
            {"tau": 0.0, "weights": [0.5, 0.5]},
        ):
            st_ev, _, err_ev = http_json("127.0.0.1", self.port, "POST", "/api/zoe/breadth/evaluate", eval_payload)
            self.assertEqual(st_ev, 400, f"Expected 400 for evaluate payload={eval_payload!r}, got {st_ev}")
            self.assertIn("error", err_ev)

        # Malformed JSON -> 400 (never 500)
        st_raw, _, _, raw_body = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/breadth",
            headers={"Content-Type": "application/json"},
            body=b"{not-valid-json",
        )
        self.assertEqual(st_raw, 400)
        self.assertIn("error", json.loads(raw_body.decode("utf-8")))

    def test_ws_zoe_breadth_synthesize_and_stop_cancellation(self) -> None:
        with SimpleWSClient("127.0.0.1", self.port, "/ws/zoe", timeout=10.0) as ws:
            # 1. WS action: "breadth" (local)
            ws.send_json(
                {
                    "action": "breadth",
                    "prompt": "Pocket Linux nocturne",
                    "lens": "poet",
                    "k": 5,
                    "tau": 0.15,
                    "mode": "local",
                    "synthesize": True,
                }
            )
            events: list[dict[str, Any]] = []
            while True:
                msg = ws.recv_json(timeout=5.0)
                events.append(msg)
                if msg.get("type") in ("done", "error"):
                    break
            types = [e.get("type") for e in events]
            self.assertEqual(types[0], "start")
            self.assertEqual(events[0].get("mode"), "breadth")
            self.assertIn("breadth_progress", types)
            self.assertIn("breadth_result", types)
            self.assertEqual(types[-1], "done")
            self.assertEqual(events[-1].get("mode"), "breadth")
            result = events[-1]["result"]
            self.assertEqual(len(result["candidates"]), 5)
            self.assertIsNotNone(result.get("synthesis"))

            # 2. WS action: "synthesize"
            ws.send_json(
                {
                    "action": "synthesize",
                    "prompt": "",
                    "lens": "poet",
                    "tau": 0.15,
                    "mode": "local",
                    "survivors": result["survivors"],
                }
            )
            synth_events: list[dict[str, Any]] = []
            while True:
                msg = ws.recv_json(timeout=5.0)
                synth_events.append(msg)
                if msg.get("type") in ("done", "error"):
                    break
            self.assertEqual(synth_events[0].get("type"), "start")
            self.assertEqual(synth_events[0].get("mode"), "synthesize")
            self.assertEqual(synth_events[-1].get("type"), "done")
            self.assertEqual(synth_events[-1].get("mode"), "synthesize")
            self.assertTrue(synth_events[-1]["synthesis"]["text"])

            # 3. WS action: "stop" mid-agy branch generation
            ws.send_json(
                {
                    "action": "breadth",
                    "prompt": "SLOW_BREADTH_TEST",
                    "lens": "companion",
                    "k": 4,
                    "tau": 0.15,
                    "mode": "agy",
                }
            )
            first = ws.recv_json(timeout=5.0)
            self.assertEqual(first["type"], "start")

            # Wait briefly for mock_agy subprocess to spawn, then send stop
            time.sleep(0.15)
            ws.send_json({"action": "stop"})
            t0 = time.monotonic()
            cancelled_done: Optional[dict[str, Any]] = None
            while time.monotonic() - t0 < 4.0:
                msg = ws.recv_json(timeout=4.0)
                if msg.get("type") == "done":
                    cancelled_done = msg
                    break
            self.assertIsNotNone(cancelled_done, "WS /ws/zoe did not emit done after breadth stop")
            self.assertTrue(cancelled_done.get("cancelled"))

            # Verify no leaked mock_agy subprocess remains
            time.sleep(0.15)
            self.assertEqual(
                _find_child_mock_agy_pids(self.proc.pid),
                [],
                "Leaked mock_agy.py child process after WS breadth stop",
            )

    def test_zoe_breadth_kloster_phi_and_statelessness(self) -> None:
        _, _, before_state = http_json("127.0.0.1", self.port, "GET", "/api/zoe/state")
        before_history = before_state["history"]
        before_notes = before_state["notes"]

        hist_path = self.data_dir / "zoe_history.json"
        notes_path = self.data_dir / "zoe_notes.json"
        before_hist_bytes = hist_path.read_bytes() if hist_path.is_file() else None
        before_notes_bytes = notes_path.read_bytes() if notes_path.is_file() else None

        # POST /api/zoe/breadth across all 4 phi kernels
        for phi in ("shannon", "gini", "sqrt", "sharp"):
            st, _, res = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/breadth",
                {
                    "prompt": "Kloster functional breadth check on pocket Linux",
                    "lens": "poet",
                    "k": 5,
                    "tau": 0.15,
                    "mode": "local",
                    "phi": phi,
                    "synthesize": False,
                },
            )
            self.assertEqual(st, 200)
            self.assertIn("kloster", res)
            kl = res["kloster"]
            self.assertEqual(kl["phi"], phi)
            self.assertLess(kl["residual"], 1e-12)
            self.assertEqual(set(kl["kernels"].keys()), {"shannon", "gini", "sqrt", "sharp"})
            self.assertAlmostEqual(kl["value"], kl["kernels"][phi], places=12)
            aut = kl["autonomy"]
            self.assertEqual(aut["phi_kernel"], phi)
            self.assertIn(aut["decision"], ("act", "explore", "recalibrate"))
            self.assertTrue(0.0 <= aut["readiness_pct"] <= 100.0)
            self.assertTrue(aut["rationale"])

        # POST /api/zoe/breadth/evaluate reflects tau and phi sensitivity
        weights_sens = [0.72, 0.14, 0.08, 0.06]
        s_sh, _, ev_sh = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/breadth/evaluate",
            {"tau": 0.15, "phi": "shannon", "weights": weights_sens},
        )
        self.assertEqual(s_sh, 200)
        self.assertEqual(ev_sh["kloster"]["phi"], "shannon")
        self.assertEqual(ev_sh["kloster"]["autonomy"]["decision"], "act")
        self.assertLess(ev_sh["kloster"]["residual"], 1e-12)

        s_sq, _, ev_sq = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/breadth/evaluate",
            {"tau": 0.15, "phi": "sqrt", "weights": weights_sens},
        )
        self.assertEqual(s_sq, 200)
        self.assertEqual(ev_sq["kloster"]["phi"], "sqrt")
        self.assertEqual(ev_sq["kloster"]["autonomy"]["decision"], "recalibrate")
        self.assertNotEqual(
            ev_sh["kloster"]["autonomy"]["kloster_normalized"],
            ev_sq["kloster"]["autonomy"]["kloster_normalized"],
        )

        # Changing tau updates autonomy.a_tau and decision
        s_tau, _, ev_tau = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/breadth/evaluate",
            {"tau": 0.12, "phi": "shannon", "weights": weights_sens},
        )
        self.assertEqual(s_tau, 200)
        self.assertEqual(ev_tau["kloster"]["autonomy"]["a_tau"], 2)
        self.assertEqual(ev_tau["kloster"]["autonomy"]["decision"], "explore")

        # Statelessness: neither zoe_history.json nor zoe_notes.json was mutated
        _, _, after_state = http_json("127.0.0.1", self.port, "GET", "/api/zoe/state")
        self.assertEqual(after_state["history"], before_history)
        self.assertEqual(after_state["notes"], before_notes)
        self.assertEqual(hist_path.read_bytes() if hist_path.is_file() else None, before_hist_bytes)
        self.assertEqual(notes_path.read_bytes() if notes_path.is_file() else None, before_notes_bytes)

    def test_ws_zoe_breadth_kloster_and_invalid_phi(self) -> None:
        # Invalid phi on POST /api/zoe/breadth and /api/zoe/breadth/evaluate -> 400
        for bad_phi in ("bogus", 123, True, "shannon\x00"):
            st_b, _, err_b = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/breadth",
                {"prompt": "Check invalid phi", "phi": bad_phi},
            )
            self.assertEqual(st_b, 400, f"Expected 400 for /api/zoe/breadth phi={bad_phi!r}, got {st_b}")
            self.assertIn("error", err_b)

            st_e, _, err_e = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/breadth/evaluate",
                {"tau": 0.15, "phi": bad_phi, "weights": [0.6, 0.4]},
            )
            self.assertEqual(st_e, 400, f"Expected 400 for /api/zoe/breadth/evaluate phi={bad_phi!r}, got {st_e}")
            self.assertIn("error", err_e)

        # WS /ws/zoe "breadth" with valid phi="gini" and invalid phi -> {"type": "error"}
        with SimpleWSClient("127.0.0.1", self.port, "/ws/zoe", timeout=10.0) as ws:
            ws.send_json(
                {
                    "action": "breadth",
                    "prompt": "WS Kloster gini kernel verification",
                    "lens": "alchemist",
                    "k": 5,
                    "tau": 0.15,
                    "mode": "local",
                    "phi": "gini",
                    "synthesize": False,
                }
            )
            events: list[dict[str, Any]] = []
            while True:
                msg = ws.recv_json(timeout=5.0)
                events.append(msg)
                if msg.get("type") in ("done", "error"):
                    break

            self.assertEqual(events[0].get("type"), "start")
            self.assertEqual(events[0].get("phi"), "gini")

            br_evts = [e for e in events if e.get("type") == "breadth_result"]
            self.assertEqual(len(br_evts), 1)
            self.assertEqual(br_evts[0]["result"]["kloster"]["phi"], "gini")
            self.assertLess(br_evts[0]["result"]["kloster"]["residual"], 1e-12)

            done_evt = events[-1]
            self.assertEqual(done_evt.get("type"), "done")
            self.assertEqual(done_evt["result"]["kloster"]["phi"], "gini")
            self.assertEqual(done_evt["result"]["kloster"]["autonomy"]["phi_kernel"], "gini")

            # Invalid phi on WS /ws/zoe "breadth" -> {"type": "error"}
            for bad_ws_phi in ("unknown_kernel", True):
                ws.send_json(
                    {
                        "action": "breadth",
                        "prompt": "Invalid WS phi",
                        "phi": bad_ws_phi,
                    }
                )
                err_msg = ws.recv_json(timeout=5.0)
                self.assertEqual(err_msg.get("type"), "error")
                self.assertTrue(err_msg.get("message"))

    def test_zoe_resonance_bandpass_rest_and_validation(self) -> None:
        # Preserve health["version"] == "2.0"
        hs, _, health = http_json("127.0.0.1", self.port, "GET", "/api/health")
        self.assertEqual(hs, 200)
        self.assertEqual(health["version"], "2.0")

        # 1. Happy path with default parameters
        logits = [4.2, 3.5, 2.9, 2.3, 1.8, 1.1, 0.4, -0.5]
        s1, _, bp = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/bandpass",
            {"logits": logits},
        )
        self.assertEqual(s1, 200)
        self.assertEqual(len(bp["p_star"]), len(logits))
        self.assertEqual(len(bp["p_softmax"]), len(logits))
        self.assertLess(abs(sum(bp["p_star"]) - 1.0), 1e-9)
        self.assertTrue(all(0.0 <= p <= bp["safe_tau_max"] + 1e-9 for p in bp["p_star"]))
        self.assertLessEqual(bp["a0"], len(logits))
        self.assertGreaterEqual(bp["tail_leak_sm"], 0.0)
        self.assertEqual(bp["params"], {
            "alpha": 2.0,
            "lam": 0.8,
            "tau_max": 0.25,
            "tau_min_rho": 0.08,
            "phi": "shannon",
        })
        self.assertEqual(bp["kloster"]["phi"], "shannon")
        self.assertLess(bp["kloster"]["residual"], 1e-12)
        self.assertEqual(set(bp["kloster"]["kernels"].keys()), {"shannon", "gini", "sqrt", "sharp"})

        # 2. Aliases (logits_desc / scores / lambda), unsorted input, all 4 phi kernels & edge regimes
        s2, _, bp_gini = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/bandpass",
            {
                "logits_desc": [1.0, 4.0, 2.5, 3.2],
                "alpha": 1.0,
                "lambda": 0.6,
                "tau_max": 0.35,
                "tau_min_rho": 0.10,
                "phi": "gini",
            },
        )
        self.assertEqual(s2, 200)
        self.assertEqual(bp_gini["params"]["phi"], "gini")
        self.assertEqual(bp_gini["kloster"]["phi"], "gini")
        self.assertLess(bp_gini["kloster"]["residual"], 1e-12)
        self.assertGreater(bp_gini["p_star"][1], bp_gini["p_star"][0])  # index 1 had highest logit 4.0

        s_wf, _, bp_wf = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/bandpass",
            {"scores": [5.0, 5.0, 1.0, 0.0], "lam": 0.0, "tau_max": 0.40, "phi": "sqrt"},
        )
        self.assertEqual(s_wf, 200)
        self.assertAlmostEqual(bp_wf["p_star"][0], 0.40, places=9)
        self.assertAlmostEqual(bp_wf["p_star"][1], 0.40, places=9)
        self.assertAlmostEqual(bp_wf["p_star"][2], 0.20, places=9)
        self.assertEqual(bp_wf["kloster"]["phi"], "sqrt")

        s_empty, _, bp_empty = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/bandpass",
            {"logits": [], "phi": "sharp"},
        )
        self.assertEqual(s_empty, 200)
        self.assertEqual(bp_empty["p_star"], [])
        self.assertEqual(bp_empty["a0"], 0)
        self.assertEqual(bp_empty["kloster"]["phi"], "sharp")

        # 3. Validation errors -> 400 (never 500)
        bad_payloads: list[dict[str, Any]] = [
            {},
            {"logits": "not-a-list"},
            {"logits": [0.1] * 10_001},
            {"logits": [1.0, True]},
            {"logits": [1.0, None]},
            {"logits": [1.0, "abc"]},
            {"logits": [3.0, 2.0], "alpha": 0.5},
            {"logits": [3.0, 2.0], "alpha": 10.5},
            {"logits": [3.0, 2.0], "lam": -0.2},
            {"logits": [3.0, 2.0], "lam": 25.0},
            {"logits": [3.0, 2.0], "tau_max": 0.0},
            {"logits": [3.0, 2.0], "tau_max": 1.2},
            {"logits": [3.0, 2.0], "tau_min_rho": -0.1},
            {"logits": [3.0, 2.0], "tau_min_rho": 1.0},
            {"logits": [3.0, 2.0], "phi": "bogus"},
        ]
        for payload in bad_payloads:
            st, _, err = http_json("127.0.0.1", self.port, "POST", "/api/zoe/resonance/bandpass", payload)
            self.assertEqual(st, 400, f"Expected 400 for bandpass payload={payload!r}, got {st}")
            self.assertIn("error", err)

        # Malformed JSON & null bytes -> 400
        for raw_body in (b"{bad-json", b'{"logits": [1.0]}\x00'):
            st_raw, _, _, resp_raw = raw_http_request(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/resonance/bandpass",
                headers={"Content-Type": "application/json"},
                body=raw_body,
            )
            self.assertEqual(st_raw, 400)
            self.assertIn("error", json.loads(resp_raw.decode("utf-8")))

    def test_zoe_resonance_analyze_rest_and_statelessness(self) -> None:
        _, _, before_state = http_json("127.0.0.1", self.port, "GET", "/api/zoe/state")
        before_history = before_state["history"]
        before_notes = before_state["notes"]

        hist_path = self.data_dir / "zoe_history.json"
        notes_path = self.data_dir / "zoe_notes.json"
        before_hist_bytes = hist_path.read_bytes() if hist_path.is_file() else None
        before_notes_bytes = notes_path.read_bytes() if notes_path.is_file() else None
        before_poems = sorted(p.name for p in self.poems_dir.iterdir())

        # 1. Preset coined vs prose
        sc, _, coined = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/analyze",
            {"preset": "coined", "phi": "gini"},
        )
        self.assertEqual(sc, 200)
        self.assertEqual(coined["title"], "Coined-Word Ballad")
        self.assertTrue(coined["is_metered"])
        self.assertGreaterEqual(coined["summary"]["novel_words_count"], 4)
        self.assertGreaterEqual(coined["summary"]["chill_peaks_count"], 1)
        self.assertGreater(coined["summary"]["phase_counts"]["diverge"], 0)
        self.assertGreater(coined["summary"]["phase_counts"]["crystallize"], 0)
        self.assertEqual(coined["summary"]["kloster"]["phi"], "gini")
        self.assertLess(coined["summary"]["kloster"]["residual"], 1e-12)

        sp, _, prose = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/analyze",
            {"preset": "prose"},
        )
        self.assertEqual(sp, 200)
        self.assertFalse(prose["is_metered"])
        self.assertGreater(coined["summary"]["mean_resonance"], prose["summary"]["mean_resonance"])

        # 2. Custom text + overrides (text takes precedence over preset; closed_loop=False)
        st_cust, _, custom = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/analyze",
            {
                "preset": "prose",
                "text": "Silver embers drift,\nA velverings bell wakes the dusk.",
                "title": "Pocket Nocturne",
                "is_metered": True,
                "sweet_spot": 7.2,
                "voice_gain": 0.65,
                "alpha": 2.2,
                "lam": 0.9,
                "tau_max": 0.30,
                "tau_min_rho": 0.08,
                "closed_loop": False,
                "phi": "sqrt",
            },
        )
        self.assertEqual(st_cust, 200)
        self.assertEqual(custom["title"], "Pocket Nocturne")
        self.assertEqual(custom["summary"]["total_lines"], 2)
        self.assertEqual(custom["summary"]["phase_counts"]["crystallize"], 0)
        self.assertEqual(custom["summary"]["kloster"]["phi"], "sqrt")
        for tok in custom["tokens"]:
            for key in ("cortical", "bandpass", "subwords", "syllables", "surprisal", "resonance", "phase_mode"):
                self.assertIn(key, tok)

        # 3. Validation errors -> 400
        bad_analyze: list[dict[str, Any]] = [
            {},
            {"text": "   "},
            {"preset": "unknown_preset"},
            {"text": 123},
            {"text": "valid line", "is_metered": "false"},
            {"text": "valid line", "is_metered": 0},
            {"text": "valid line", "closed_loop": "true"},
            {"text": "valid line", "closed_loop": 1},
            {"text": "valid line", "sweet_spot": 0.5},
            {"text": "valid line", "sweet_spot": 31.0},
            {"text": "valid line", "voice_gain": -0.1},
            {"text": "valid line", "voice_gain": 2.5},
            {"text": "valid line", "alpha": 0.9},
            {"text": "valid line", "lam": -0.1},
            {"text": "valid line", "tau_max": 0.0},
            {"text": "valid line", "tau_min_rho": 1.0},
            {"text": "valid line", "phi": "invalid_phi"},
        ]
        for payload in bad_analyze:
            st, _, err = http_json("127.0.0.1", self.port, "POST", "/api/zoe/resonance/analyze", payload)
            self.assertEqual(st, 400, f"Expected 400 for analyze payload={payload!r}, got {st}")
            self.assertIn("error", err)

        for raw_body in (b"{bad-json", b'{"text": "hi\\u0000there"}'):
            st_raw, _, _, resp_raw = raw_http_request(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/resonance/analyze",
                headers={"Content-Type": "application/json"},
                body=raw_body,
            )
            self.assertEqual(st_raw, 400)
            self.assertIn("error", json.loads(resp_raw.decode("utf-8")))

        # 4. Statelessness: zoe_history.json, zoe_notes.json, and poems_dir remain unmutated
        _, _, after_state = http_json("127.0.0.1", self.port, "GET", "/api/zoe/state")
        self.assertEqual(after_state["history"], before_history)
        self.assertEqual(after_state["notes"], before_notes)
        self.assertEqual(hist_path.read_bytes() if hist_path.is_file() else None, before_hist_bytes)
        self.assertEqual(notes_path.read_bytes() if notes_path.is_file() else None, before_notes_bytes)
        self.assertEqual(sorted(p.name for p in self.poems_dir.iterdir()), before_poems)

    def test_uploads_image_and_list_endpoints(self) -> None:
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 16
        jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
        webp_bytes = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00" + b"\x00" * 12

        # 1. JSON base64 PNG upload -> 201
        s_png, _, up_png = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/uploads/image",
            {
                "filename": "pocket-shot.png",
                "mime_type": "image/png",
                "data_base64": base64.b64encode(png_bytes).decode("ascii"),
            },
        )
        self.assertEqual(s_png, 201)
        self.assertTrue(up_png["ok"])
        self.assertEqual(up_png["mime_type"], "image/png")
        self.assertEqual(up_png["size_bytes"], len(png_bytes))
        self.assertTrue(up_png["filename"].endswith(".png"))
        self.assertTrue(up_png["ref"].startswith("@"))
        saved_png = Path(up_png["path"])
        self.assertTrue(saved_png.is_file())
        self.assertEqual(saved_png.parent, self.workspace_dir / "uploads")
        self.assertEqual(saved_png.read_bytes(), png_bytes)

        # 2. JSON data-URI JPEG with "base64" alias and image/jpg -> normalized to image/jpeg + .jpg
        s_jpg, _, up_jpg = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/uploads/image",
            {
                "filename": "camera.jpeg",
                "mime_type": "image/jpg",
                "base64": "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode("ascii"),
            },
        )
        self.assertEqual(s_jpg, 201)
        self.assertEqual(up_jpg["mime_type"], "image/jpeg")
        self.assertTrue(up_jpg["filename"].endswith(".jpg"))
        self.assertEqual(Path(up_jpg["path"]).read_bytes(), jpeg_bytes)

        # 3. JSON with mime_type=None, "image/*", or "application/octet-stream" relies on magic bytes
        for wildcard_mime in (None, "image/*", "application/octet-stream"):
            payload: dict[str, Any] = {
                "filename": "magic-check",
                "data_base64": base64.b64encode(webp_bytes).decode("ascii"),
            }
            if wildcard_mime is not None:
                payload["mime_type"] = wildcard_mime
            s_w, _, up_w = http_json("127.0.0.1", self.port, "POST", "/api/uploads/image", payload)
            self.assertEqual(s_w, 201, f"Expected 201 for mime_type={wildcard_mime!r}, got {s_w}")
            self.assertEqual(up_w["mime_type"], "image/webp")
            self.assertTrue(up_w["filename"].endswith(".webp"))

        # 4. multipart/form-data upload -> 201
        boundary = "----AzaTestBoundary7391"
        mp_body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="clip.webp"\r\n'
            f"Content-Type: image/webp\r\n\r\n"
        ).encode("utf-8") + webp_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
        s_mp, _, _, mp_resp = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/uploads/image",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            body=mp_body,
        )
        self.assertEqual(s_mp, 201)
        up_mp = json.loads(mp_resp.decode("utf-8"))
        self.assertEqual(up_mp["mime_type"], "image/webp")
        self.assertEqual(Path(up_mp["path"]).read_bytes(), webp_bytes)

        # 5. Raw binary upload with X-Filename -> 201
        s_raw, _, _, raw_resp = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/uploads/image",
            headers={"Content-Type": "application/octet-stream", "X-Filename": "rawsnap.png"},
            body=png_bytes,
        )
        self.assertEqual(s_raw, 201)
        up_raw = json.loads(raw_resp.decode("utf-8"))
        self.assertEqual(up_raw["mime_type"], "image/png")
        self.assertIn("rawsnap", up_raw["filename"])

        # 6. GET /api/uploads lists saved images newest-first
        s_list, _, listed = http_json("127.0.0.1", self.port, "GET", "/api/uploads")
        self.assertEqual(s_list, 200)
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["uploads_dir"], str(self.workspace_dir / "uploads"))
        fnames = [u["filename"] for u in listed["uploads"]]
        self.assertIn(up_png["filename"], fnames)
        self.assertIn(up_raw["filename"], fnames)
        for u in listed["uploads"]:
            self.assertTrue(u["ref"].startswith("@"))

        # 7. Rejections -> 400 (never 500)
        # 7a. Path traversal & disallowed extension
        for bad_fname in ("../evil.png", "..\\evil.png", "sub/evil.png", "evil\x00.png", "evil.svg", "evil.html", "bad.exe"):
            s_fn, _, err_fn = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/uploads/image",
                {"filename": bad_fname, "data_base64": base64.b64encode(png_bytes).decode("ascii")},
            )
            self.assertEqual(s_fn, 400, f"Expected 400 for filename={bad_fname!r}, got {s_fn}")
            self.assertIn("error", err_fn)

        # 7b. Bad magic bytes (SVG / HTML / PDF / empty)
        for bad_bytes in (b"<svg><script>alert(1)</script></svg>", b"<html>hi</html>", b"%PDF-1.7", b"not-an-image", b""):
            s_mb, _, _, mb_resp = raw_http_request(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/uploads/image",
                headers={"Content-Type": "image/png"},
                body=bad_bytes,
            )
            self.assertEqual(s_mb, 400, f"Expected 400 for magic bytes {bad_bytes[:20]!r}")
            self.assertIn("error", json.loads(mb_resp.decode("utf-8")))

        # 7c. Disallowed or mismatched MIME type
        for bad_mime in ("image/svg+xml", "text/html", "application/pdf", "image/jpeg"):
            s_mm, _, err_mm = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/uploads/image",
                {
                    "filename": "mismatch.png",
                    "mime_type": bad_mime,
                    "data_base64": base64.b64encode(png_bytes).decode("ascii"),
                },
            )
            self.assertEqual(s_mm, 400, f"Expected 400 for mime_type={bad_mime!r}, got {s_mm}")
            self.assertIn("error", err_mm)

        # 7d. Over 10 MiB limit -> 400
        oversized_png = png_bytes[:8] + b"\x00" * (10 * 1024 * 1024 - 7)
        self.assertGreater(len(oversized_png), 10 * 1024 * 1024)
        s_big, _, _, big_resp = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/uploads/image",
            headers={"Content-Type": "image/png", "X-Filename": "huge.png"},
            body=oversized_png,
            timeout=15.0,
        )
        self.assertEqual(s_big, 400)
        self.assertIn("error", json.loads(big_resp.decode("utf-8")))

    def test_zoe_notes_client_id_idempotency(self) -> None:
        cid = "note-test-idemp-001"
        # 1. First POST with client_id -> 201 Created, deduplicated: false
        s1, _, r1 = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/notes",
            {"text": "Offline spark synchronized once", "tag": "spark", "client_id": cid},
        )
        self.assertEqual(s1, 201)
        self.assertFalse(r1.get("deduplicated"))
        note_id = r1["note"]["id"]
        count_after_first = len(r1["notes"])

        # 2. Second POST with identical client_id -> 200 OK, deduplicated: true, no duplicate created
        s2, _, r2 = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/notes",
            {"text": "Offline spark synchronized once", "tag": "spark", "client_id": cid},
        )
        self.assertEqual(s2, 200)
        self.assertTrue(r2.get("deduplicated"))
        self.assertEqual(r2["note"]["id"], note_id)
        self.assertEqual(len(r2["notes"]), count_after_first)
        self.assertEqual(sum(1 for n in r2["notes"] if n["id"] == note_id), 1)

        # 3. Invalid client_id -> 400
        for bad_cid in ("", 123, "../bad", "bad space", "bad\x00id", "x" * 81):
            sb, _, err_b = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/notes",
                {"text": "Invalid cid", "client_id": bad_cid},
            )
            self.assertEqual(sb, 400, f"Expected 400 for client_id={bad_cid!r}, got {sb}")
            self.assertIn("error", err_b)

        # 4. Request without client_id preserves v2.0 behavior -> 201
        s_plain, _, r_plain = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/notes",
            {"text": "Plain note without client_id", "tag": "note"},
        )
        self.assertEqual(s_plain, 201)
        self.assertEqual(len(r_plain["notes"]), count_after_first + 1)

        # Cleanup created test notes
        for del_id in (note_id, r_plain["note"]["id"]):
            sd, _, _ = http_json("127.0.0.1", self.port, "DELETE", f"/api/zoe/notes/{del_id}")
            self.assertEqual(sd, 200)

    def test_zoe_resonance_fingerprint_rest_and_export(self) -> None:
        # 1. save_to_pictures=False returns valid XML SVG with null saved paths
        s1, _, fp1 = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/fingerprint",
            {
                "preset": "coined",
                "alpha": 2.0,
                "lam": 0.80,
                "tau_max": 0.25,
                "phi": "gini",
                "save_to_pictures": False,
            },
        )
        self.assertEqual(s1, 200)
        self.assertTrue(fp1["ok"])
        self.assertTrue(fp1["filename"].endswith("-fingerprint.svg"))
        self.assertIsNone(fp1["saved_path"])
        self.assertIsNone(fp1["saved_pictures_path"])
        root1 = ET.fromstring(fp1["svg"])
        self.assertEqual(root1.attrib.get("width"), "800")
        self.assertEqual(root1.attrib.get("height"), "520")

        # 2. Optional slider params + XSS-safe title + save_to_pictures=True with existing AZA_PICTURES_DIR
        self.pictures_dir.mkdir(parents=True, exist_ok=True)
        s2, _, fp2 = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/resonance/fingerprint",
            {
                "text": "Silver velverings glow\nHushbound embers wake",
                "title": 'Card <script>alert(1)</script> & "test"',
                "sweet_spot": 7.1,
                "voice_gain": 0.6,
                "tau_min_rho": 0.08,
                "closed_loop": True,
                "is_metered": True,
                "alpha": 2.2,
                "lam": 0.9,
                "tau_max": 0.30,
                "phi": "sqrt",
                "save_to_pictures": True,
            },
        )
        self.assertEqual(s2, 200)
        self.assertTrue(fp2["ok"])
        self.assertIsNotNone(fp2["saved_path"])
        self.assertIsNotNone(fp2["saved_pictures_path"])
        saved_p = Path(fp2["saved_path"])
        pic_p = Path(fp2["saved_pictures_path"])
        self.assertTrue(saved_p.is_file())
        self.assertTrue(pic_p.is_file())
        self.assertEqual(saved_p.parent, self.poems_dir / "fingerprints")
        self.assertEqual(pic_p.parent, self.pictures_dir)
        self.assertEqual(saved_p.read_text(encoding="utf-8"), fp2["svg"])
        self.assertEqual(pic_p.read_text(encoding="utf-8"), fp2["svg"])
        ET.fromstring(fp2["svg"])
        self.assertNotIn("<script>", fp2["svg"])

        # 3. save_to_pictures=True when AZA_PICTURES_DIR is unavailable -> 200, saved_pictures_path=None (no 500!)
        shutil.rmtree(self.pictures_dir)
        try:
            s3, _, fp3 = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/resonance/fingerprint",
                {"preset": "lyric", "save_to_pictures": True},
            )
            self.assertEqual(s3, 200)
            self.assertTrue(fp3["ok"])
            self.assertIsNotNone(fp3["saved_path"])
            self.assertTrue(Path(fp3["saved_path"]).is_file())
            self.assertIsNone(fp3["saved_pictures_path"])
        finally:
            self.pictures_dir.mkdir(parents=True, exist_ok=True)

        # 4. Validation errors -> 400
        for bad_fp in (
            {},
            {"text": "   "},
            {"preset": "unknown"},
            {"preset": "coined", "save_to_pictures": "yes"},
            {"preset": "coined", "phi": "bogus"},
            {"preset": "coined", "alpha": 0.5},
            {"preset": "coined", "sweet_spot": 0.2},
            {"preset": "coined", "is_metered": "true"},
        ):
            sb, _, err_fp = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/resonance/fingerprint",
                bad_fp,
            )
            self.assertEqual(sb, 400, f"Expected 400 for fingerprint payload={bad_fp!r}, got {sb}")
            self.assertIn("error", err_fp)

    def test_http_keep_alive_connection_reuse_and_semantics(self) -> None:
        # 1. Persistent HTTP/1.1 connection reuses the exact same socket across GET, gzip+ETag, 304, POST, 400, and 404
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10.0)
        try:
            conn.request("GET", "/api/health")
            r1 = conn.getresponse()
            b1 = json.loads(r1.read().decode("utf-8"))
            self.assertEqual(r1.status, 200)
            self.assertTrue(b1.get("ok"))
            self.assertEqual((r1.getheader("Connection") or "").lower(), "keep-alive")
            self.assertIn("timeout=", r1.getheader("Keep-Alive") or "")
            self.assertIsNotNone(conn.sock)
            sock_id = id(conn.sock)
            sock_fd = conn.sock.fileno()

            # Static asset with gzip + ETag
            conn.request("GET", "/styles.css", headers={"Accept-Encoding": "gzip"})
            r2 = conn.getresponse()
            raw_gz = r2.read()
            self.assertEqual(r2.status, 200)
            self.assertEqual((r2.getheader("Connection") or "").lower(), "keep-alive")
            self.assertEqual(r2.getheader("Content-Encoding"), "gzip")
            etag = r2.getheader("ETag")
            self.assertTrue(etag)
            self.assertGreater(len(gzip.decompress(raw_gz)), 0)
            self.assertEqual(id(conn.sock), sock_id)
            self.assertEqual(conn.sock.fileno(), sock_fd)

            # 304 Not Modified on same persistent socket
            conn.request("GET", "/styles.css", headers={"If-None-Match": etag})
            r3 = conn.getresponse()
            self.assertEqual(r3.status, 304)
            self.assertEqual(r3.read(), b"")
            self.assertEqual((r3.getheader("Connection") or "").lower(), "keep-alive")
            self.assertEqual(id(conn.sock), sock_id)

            # POST JSON on same persistent socket
            payload = json.dumps({"logits": [4.0, 3.0, 2.0, 1.0], "phi": "shannon"}).encode("utf-8")
            conn.request(
                "POST",
                "/api/zoe/resonance/bandpass",
                body=payload,
                headers={"Content-Type": "application/json"},
            )
            r4 = conn.getresponse()
            bp = json.loads(r4.read().decode("utf-8"))
            self.assertEqual(r4.status, 200)
            self.assertEqual((r4.getheader("Connection") or "").lower(), "keep-alive")
            self.assertLess(abs(sum(bp["p_star"]) - 1.0), 1e-9)
            self.assertEqual(id(conn.sock), sock_id)

            # 400 validation error after full body read keeps stream in sync
            bad_payload = json.dumps({"logits": "not-a-list"}).encode("utf-8")
            conn.request(
                "POST",
                "/api/zoe/resonance/bandpass",
                body=bad_payload,
                headers={"Content-Type": "application/json"},
            )
            r5 = conn.getresponse()
            err = json.loads(r5.read().decode("utf-8"))
            self.assertEqual(r5.status, 400)
            self.assertIn("error", err)
            self.assertEqual((r5.getheader("Connection") or "").lower(), "keep-alive")
            self.assertEqual(id(conn.sock), sock_id)

            # 404 + final follow-up GET /api/health confirm zero stream desync
            conn.request("GET", "/does-not-exist-keepalive")
            r6 = conn.getresponse()
            self.assertEqual(r6.status, 404)
            r6.read()
            self.assertEqual((r6.getheader("Connection") or "").lower(), "keep-alive")
            self.assertEqual(id(conn.sock), sock_id)

            conn.request("GET", "/api/health")
            r7 = conn.getresponse()
            b7 = json.loads(r7.read().decode("utf-8"))
            self.assertEqual(r7.status, 200)
            self.assertTrue(b7.get("ok"))
            self.assertEqual(id(conn.sock), sock_id)

            # Explicit Connection: close closes the connection cleanly
            conn.request("GET", "/api/health", headers={"Connection": "close"})
            r8 = conn.getresponse()
            self.assertEqual(r8.status, 200)
            r8.read()
            self.assertEqual((r8.getheader("Connection") or "").lower(), "close")
            self.assertTrue(r8.will_close)
        finally:
            conn.close()

        # 2. HTTP/1.0 defaults to Connection: close unless Connection: keep-alive is sent
        with socket.create_connection(("127.0.0.1", self.port), timeout=5.0) as s10:
            s10.settimeout(5.0)
            s10.sendall(b"GET /api/health HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
            chunks = []
            while True:
                c = s10.recv(4096)
                if not c:
                    break
                chunks.append(c)
            resp10 = b"".join(chunks).decode("latin-1")
            self.assertIn("HTTP/1.1 200 OK", resp10)
            self.assertIn("Connection: close", resp10)

        # 3. Malformed request forces Connection: close and closes immediately
        with socket.create_connection(("127.0.0.1", self.port), timeout=5.0) as sbad:
            sbad.settimeout(5.0)
            sbad.sendall(b"BROKEN\r\n\r\n")
            chunks = []
            while True:
                c = sbad.recv(4096)
                if not c:
                    break
                chunks.append(c)
            resp_bad = b"".join(chunks).decode("latin-1")
            self.assertIn("400 Bad Request", resp_bad)
            self.assertIn("Connection: close", resp_bad)


if __name__ == "__main__":
    unittest.main()
