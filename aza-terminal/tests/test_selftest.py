"""
Black-box acceptance & regression tests for 🧪 On-Device Hardware Gauntlet
+ Live Report-Back (v2.2.0).

Covers:
1. Pure-stdlib `aza_core.selftest` validation, server-computed summary, recursive
   null-byte / non-finite / bool / bounds rejection, atomic tmp+rename persistence,
   rolling 20-report cap, clear, and corrupt-file recovery in isolated `AZA_DATA_DIR`.
2. Isolated HTTP server `/api/selftest` (`POST` -> 201, `GET` -> 200, `DELETE` -> 200,
   >64 KiB body -> 400, null-byte -> 400, malformed JSON -> 400).
3. `/usr/local/bin/aza selftest` CLI against isolated local HTTP server via `AZA_PORT`
   (empty state, populated report state, unreachable port exit 1).
4. Frontend static & regex contracts (`static/selftest.js`, `index.html`, `styles.css`,
   `app.js`, `sw.js`) and Android `MainActivity.java` bridge sync-key whitelist.
5. Non-destructive live service check (`GET http://127.0.0.1:8765/api/selftest`).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import gzip
import importlib
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Optional
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tests import find_free_port, http_json, raw_http_request, resolve_live_or_ephemeral_server  # noqa: E402

STATIC_DIR = APP_DIR / "static"
AZA_CLI = Path(os.environ.get("AZA_CLI_PATH") or "/usr/local/bin/aza")
MAIN_ACTIVITY_PATH = APP_DIR / "android-app" / "src" / "com" / "zoe" / "aza" / "terminal" / "MainActivity.java"

EXPECTED_CHECK_IDS = (
    "bridge_telemetry",
    "haptics",
    "webaudio",
    "mic_rms",
    "canvas_fps",
    "webgpu_probe",
    "math_parity",
    "storage_and_vm",
)


def _sample_results() -> list[dict[str, Any]]:
    return [
        {"id": "bridge_telemetry", "name": "Bridge & Telemetry", "status": "pass", "detail": "ZoeAndroid APK", "ms": 2.1},
        {"id": "haptics", "name": "Haptics Cadence", "status": "pass", "detail": "tick -> key -> beat -> chill", "ms": 141.5},
        {"id": "webaudio", "name": "WebAudio Triad", "status": "pass", "detail": "Triad 523/659/784 Hz OK", "ms": 196.2},
        {"id": "mic_rms", "name": "Microphone RMS", "status": "skip", "detail": "Skipped (Mic Probe disabled)", "ms": 0.4},
        {"id": "canvas_fps", "name": "Canvas2D FPS", "status": "pass", "detail": "16 frames · 16.6 ms/frame (~60 FPS)", "ms": 265.8},
        {"id": "webgpu_probe", "name": "WebGPU Probe", "status": "warn", "detail": "navigator.gpu unsupported", "ms": 1.2},
        {"id": "math_parity", "name": "Math Parity", "status": "pass", "detail": "sum=1.000000, max|Δ|=1.1e-16", "ms": 3.4},
        {"id": "storage_and_vm", "name": "Storage & VM", "status": "pass", "detail": "localStorage=OK · SharedPrefs=OK", "ms": 18.7},
    ]


def _sample_report(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "mode": "interactive",
        "app_version": "2.2.0",
        "user_agent": "Mozilla/5.0 (Linux; Android 16) ZoeAZA/2.2.0",
        "phone_telemetry": {
            "source": "android_webview",
            "model": "Pixel 9 Pro",
            "battery_pct": 78,
            "is_charging": False,
            "battery_temp_c": 32.4,
            "thermal_status": "none",
            "thermal_code": 0,
            "ram_avail_mb": 3420.0,
            "ram_total_mb": 7820.0,
            "transport": "wifi",
            "webgpu_supported": True,
            "offline_apk": False,
        },
        "results": _sample_results(),
        "summary": {"pass": 6, "warn": 1, "fail": 0, "skip": 1},
        "duration_ms": 629.3,
    }
    payload.update(overrides)
    return payload


def _build_utf8_selftest_body(target_bytes: int) -> bytes:
    """Build a valid UTF-8 JSON body containing multi-byte characters of exact byte length."""
    prefix = b'{"results":[{"id":"bridge_telemetry","status":"pass","detail":"\xf0\x9f\xa7\xaa"}],"extra":"'
    suffix = b'"}'
    pad_len = target_bytes - len(prefix) - len(suffix)
    assert pad_len >= 4
    two_byte_count, rem = divmod(pad_len, 2)
    body = prefix + (b"\xc3\xa9" * two_byte_count) + (b"a" * rem) + suffix
    assert len(body) == target_bytes
    body.decode("utf-8")
    return body


def _raw_http_post_bytes(
    host: str,
    port: int,
    path: str,
    body: bytes,
    *,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, str], bytes]:
    req_headers: dict[str, str] = {
        "Host": f"{host}:{port}",
        "Connection": "close",
        "Content-Type": "application/json",
        "Content-Length": str(len(body)),
    }
    if headers:
        req_headers.update(headers)
    head = (
        "\r\n".join([f"POST {path} HTTP/1.1"] + [f"{k}: {v}" for k, v in req_headers.items()])
        + "\r\n\r\n"
    ).encode("latin-1")
    raw_req = head + body

    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        try:
            sock.sendall(raw_req)
        except (BrokenPipeError, ConnectionResetError):
            pass
        buf = bytearray()
        while True:
            try:
                chunk = sock.recv(65536)
            except (ConnectionResetError, socket.timeout):
                break
            if not chunk:
                break
            buf.extend(chunk)
            sep = bytes(buf).find(b"\r\n\r\n")
            if sep != -1:
                head_txt = bytes(buf[:sep]).decode("latin-1")
                cl_match = re.search(r"(?im)^content-length:\s*(\d+)\s*$", head_txt)
                if cl_match and len(buf) >= sep + 4 + int(cl_match.group(1)):
                    break

    raw_resp = bytes(buf)
    sep = raw_resp.find(b"\r\n\r\n")
    if sep == -1:
        raise AssertionError(f"Malformed HTTP response from POST {path}: {raw_resp[:200]!r}")
    head_lines = raw_resp[:sep].decode("latin-1").split("\r\n")
    status = int(head_lines[0].split(" ", 2)[1])
    resp_headers: dict[str, str] = {}
    for line in head_lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            resp_headers[k.strip().lower()] = v.strip()
    resp_body = raw_resp[sep + 4 :]
    if "content-length" in resp_headers:
        resp_body = resp_body[: int(resp_headers["content-length"])]
    return status, resp_headers, resp_body


class TestSelftestCoreUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.core = importlib.import_module("aza_core")
        self.st = importlib.import_module("aza_core.selftest")
        self.tmp = tempfile.TemporaryDirectory(prefix="aza_selftest_unit_")
        self.data_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_validate_valid_report_and_server_computed_summary(self) -> None:
        # Even if client sends mismatched summary counts, server computes authoritative summary
        raw = _sample_report(
            summary={"pass": 99, "warn": 99, "fail": 99, "skip": 99},
            results=[
                {"id": "bridge_telemetry", "status": " PASS ", "ms": 1.234},
                {"id": "haptics", "name": "Haptics", "status": "warn", "detail": "desktop", "ms": 0},
                {"id": "mic_rms", "status": "SKIP"},
                {"id": "math_parity", "status": "fail", "detail": "mismatch", "ms": 4.567},
            ],
            duration_ms=None,
        )
        validated = self.st.validate_selftest_report(raw)
        self.assertEqual(len(validated["id"]), 12)
        self.assertIsInstance(validated["ts"], float)
        self.assertTrue(validated["created_at"].endswith("Z"))
        self.assertEqual(validated["summary"], {"pass": 1, "warn": 1, "fail": 1, "skip": 1})
        self.assertEqual(validated["duration_ms"], round(1.23 + 0.0 + 0.0 + 4.57, 2))
        self.assertEqual(validated["results"][0]["status"], "pass")
        self.assertEqual(validated["results"][0]["name"], "bridge_telemetry")
        self.assertEqual(validated["results"][0]["ms"], 1.23)
        self.assertIsInstance(validated["phone_telemetry"], dict)
        self.assertEqual(validated["phone_telemetry"]["model"], "Pixel 9 Pro")

        # Omitted phone_telemetry -> stored as None
        no_phone = self.st.validate_selftest_report(
            {"results": [{"id": "math_parity", "status": "pass"}]}
        )
        self.assertIsNone(no_phone["phone_telemetry"])
        self.assertEqual(no_phone["mode"], "interactive")
        self.assertIn(no_phone["app_version"], ("2.2.0", "2.3.0", "2.4.0", "2.5.0"))
        self.assertEqual(no_phone["summary"], {"pass": 1, "warn": 0, "fail": 0, "skip": 0})

    def test_validation_rejects_bad_results_status_numbers_and_null_bytes(self) -> None:
        BadReq = self.core.BadRequestError

        # Non-dict root
        for bad_root in (None, [], "str", 123, True):
            with self.assertRaises(BadReq):
                self.st.validate_selftest_report(bad_root)

        # Empty or >32 checks
        with self.assertRaises(BadReq):
            self.st.validate_selftest_report({"results": []})
        with self.assertRaises(BadReq):
            self.st.validate_selftest_report({"results": "not-a-list"})
        too_many = [{"id": f"c{i}", "status": "pass"} for i in range(33)]
        with self.assertRaises(BadReq):
            self.st.validate_selftest_report({"results": too_many})

        # Boundary: 32 checks is allowed
        ok_32 = self.st.validate_selftest_report({"results": [{"id": f"c{i}", "status": "pass"} for i in range(32)]})
        self.assertEqual(ok_32["summary"]["pass"], 32)

        # Bad check items & statuses
        for bad_item in (
            "not-a-dict",
            {"id": "", "status": "pass"},
            {"id": "   ", "status": "pass"},
            {"id": 123, "status": "pass"},
            {"id": "x", "status": "ok"},
            {"id": "x", "status": "error"},
            {"id": "x", "status": 200},
            {"id": "x", "status": "pass", "name": 42},
            {"id": "x", "status": "pass", "detail": ["list"]},
        ):
            with self.assertRaises(BadReq, msg=f"Should reject check {bad_item!r}"):
                self.st.validate_selftest_report({"results": [bad_item]})

        # Bool / NaN / Inf / negative numbers in ms, duration_ms, summary
        for bad_num in (True, False, -1, -0.01, float("nan"), float("inf"), float("-inf"), "12"):
            with self.assertRaises(BadReq, msg=f"Should reject ms={bad_num!r}"):
                self.st.validate_selftest_report({"results": [{"id": "x", "status": "pass", "ms": bad_num}]})
            with self.assertRaises(BadReq, msg=f"Should reject duration_ms={bad_num!r}"):
                self.st.validate_selftest_report(
                    {"results": [{"id": "x", "status": "pass"}], "duration_ms": bad_num}
                )

        for bad_sum in (
            "bad",
            {"pass": True},
            {"warn": False},
            {"fail": -1},
            {"skip": 1.5},
            {"pass": "2"},
        ):
            with self.assertRaises(BadReq, msg=f"Should reject summary={bad_sum!r}"):
                self.st.validate_selftest_report(
                    {"results": [{"id": "x", "status": "pass"}], "summary": bad_sum}
                )

        # Invalid phone_telemetry type or nested field
        with self.assertRaises(BadReq):
            self.st.validate_selftest_report(
                {"results": [{"id": "x", "status": "pass"}], "phone_telemetry": "invalid"}
            )
        with self.assertRaises(BadReq):
            self.st.validate_selftest_report(
                {"results": [{"id": "x", "status": "pass"}], "phone_telemetry": {"battery_pct": True}}
            )

        # Recursive null-byte rejection in keys, strings, nested lists/dicts
        null_cases = [
            {"mode": "auto\x00evil", "results": [{"id": "x", "status": "pass"}]},
            {"results": [{"id": "x\x00y", "status": "pass"}]},
            {"results": [{"id": "x", "status": "pass", "detail": "ok\x00bad"}]},
            {"results": [{"id": "x", "status": "pass"}], "extra\x00key": 1},
            {"results": [{"id": "x", "status": "pass"}], "extra": ["ok", {"nested": "a\x00b"}]},
            {"results": [{"id": "x", "status": "pass"}], "extra": {"deep": [{"k\x00": 1}]}},
        ]
        for bad_payload in null_cases:
            with self.assertRaises(BadReq, msg=f"Should reject null byte in {bad_payload!r}"):
                self.st.validate_selftest_report(bad_payload)

    def test_atomic_persistence_rolling_20_cap_clear_and_corrupt_recovery(self) -> None:
        async def run_flow() -> None:
            empty = await self.st.get_selftest_reports()
            self.assertEqual(empty, {"ok": True, "latest": None, "history": [], "count": 0})

            # Record 25 reports -> rolling cap keeps latest 20 (newest first)
            for idx in range(25):
                res = await self.st.record_selftest_report(
                    _sample_report(mode=f"run-{idx:02d}")
                )
                self.assertTrue(res["ok"])
                self.assertEqual(res["total_reports"], min(idx + 1, 20))

            stored = await self.st.get_selftest_reports()
            self.assertEqual(stored["count"], 20)
            self.assertEqual(len(stored["history"]), 20)
            self.assertEqual(stored["latest"]["mode"], "run-24")
            self.assertEqual(stored["history"][0]["mode"], "run-24")
            self.assertEqual(stored["history"][-1]["mode"], "run-05")

            # Verify atomic persistence left selftest_reports.json and zero .tmp files
            report_path = self.st.get_selftest_path()
            self.assertEqual(report_path, self.data_dir / "selftest_reports.json")
            self.assertTrue(report_path.is_file())
            leftover_tmps = [p.name for p in self.data_dir.iterdir() if ".tmp." in p.name]
            self.assertEqual(leftover_tmps, [])

            # Corrupt JSON recovery -> returns empty cleanly without raising
            report_path.write_text("{corrupt-json!!", encoding="utf-8")
            recovered = await self.st.get_selftest_reports()
            self.assertEqual(recovered, {"ok": True, "latest": None, "history": [], "count": 0})

            # Non-list JSON recovery -> returns empty cleanly
            report_path.write_text('{"not": "a list"}', encoding="utf-8")
            recovered_obj = await self.st.get_selftest_reports()
            self.assertEqual(recovered_obj, {"ok": True, "latest": None, "history": [], "count": 0})

            # Stale temp file + report file cleaned by clear_selftest_reports
            stale_tmp = self.data_dir / ".selftest_reports.json.tmp.deadbe"
            stale_tmp.write_text("[]", encoding="utf-8")
            await self.st.record_selftest_report(_sample_report(mode="before-clear"))
            cleared = await self.st.clear_selftest_reports()
            self.assertEqual(cleared, {"ok": True, "cleared": True})
            self.assertFalse(report_path.exists())
            self.assertFalse(stale_tmp.exists())

            # Negative zero (-0.0) normalized to +0.0 (no -0.0)
            neg_zero_res = self.st.validate_selftest_report(
                {"results": [{"id": "x", "status": "pass", "ms": -0.0}], "duration_ms": -0.0}
            )
            self.assertGreater(math.copysign(1.0, neg_zero_res["results"][0]["ms"]), 0.0)
            self.assertGreater(math.copysign(1.0, neg_zero_res["duration_ms"]), 0.0)

            # Concurrent async store operations under _selftest_lock
            async def worker(i: int) -> None:
                await self.st.record_selftest_report(_sample_report(mode=f"conc-{i}"))
                await self.st.get_selftest_reports()
                if i % 5 == 0:
                    await self.st.clear_selftest_reports()

            await asyncio.gather(*(worker(i) for i in range(15)))
            final_state = await self.st.get_selftest_reports()
            self.assertTrue(final_state["ok"])
            self.assertLessEqual(final_state["count"], 20)
            leftover = [p.name for p in self.data_dir.iterdir() if ".tmp." in p.name]
            self.assertEqual(leftover, [])

        with mock.patch.dict(os.environ, {"AZA_DATA_DIR": str(self.data_dir)}):
            asyncio.run(run_flow())


class TestSelftestHttpAndCliEndToEnd(unittest.TestCase):
    temp_dir: tempfile.TemporaryDirectory[str]
    port: int
    proc: subprocess.Popen[bytes]
    data_dir: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="aza_selftest_api_")
        root = Path(cls.temp_dir.name)
        workspace_dir = root / "workspace"
        cls.data_dir = root / "data"
        poems_dir = root / "poems"
        pictures_dir = root / "pictures"
        for d in (workspace_dir, cls.data_dir, poems_dir, pictures_dir):
            d.mkdir(parents=True)

        cls.port = find_free_port()
        env = os.environ.copy()
        env.update(
            {
                "AZA_HOST": "127.0.0.1",
                "AZA_PORT": str(cls.port),
                "AZA_WORKSPACE_DIR": str(workspace_dir),
                "AZA_DATA_DIR": str(cls.data_dir),
                "AZA_POEMS_DIR": str(poems_dir),
                "AZA_PICTURES_DIR": str(pictures_dir),
                "PYTHONUNBUFFERED": "1",
            }
        )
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
                st, _, data = http_json("127.0.0.1", cls.port, "GET", "/api/health", timeout=1.0)
                if st == 200 and data and data.get("ok"):
                    return
            except Exception as exc:
                last_err = exc
            time.sleep(0.1)
        cls.tearDownClass()
        raise RuntimeError(f"Timed out waiting for isolated server on port {cls.port}: {last_err}")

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

    def setUp(self) -> None:
        st, _, _ = http_json("127.0.0.1", self.port, "DELETE", "/api/selftest")
        self.assertEqual(st, 200)

    def test_http_selftest_post_get_delete_and_validation_400(self) -> None:
        # 1. Empty GET -> 200
        s0, _, d0 = http_json("127.0.0.1", self.port, "GET", "/api/selftest")
        self.assertEqual(s0, 200)
        self.assertEqual(d0, {"ok": True, "latest": None, "history": [], "count": 0})

        # 2. POST valid report -> 201
        payload = _sample_report(summary={"pass": 0, "warn": 0, "fail": 0, "skip": 0})
        s1, _, d1 = http_json("127.0.0.1", self.port, "POST", "/api/selftest", payload)
        self.assertEqual(s1, 201)
        self.assertTrue(d1["ok"])
        self.assertEqual(d1["total_reports"], 1)
        self.assertEqual(d1["report"]["summary"], {"pass": 6, "warn": 1, "fail": 0, "skip": 1})

        # 3. GET reflects stored report -> 200
        s2, _, d2 = http_json("127.0.0.1", self.port, "GET", "/api/selftest")
        self.assertEqual(s2, 200)
        self.assertEqual(d2["count"], 1)
        self.assertEqual(d2["latest"]["id"], d1["report"]["id"])
        self.assertEqual(len(d2["history"]), 1)

        # 4. > 64 KiB body -> 400 (race-free Content-Length > 65536 check)
        s_big, _, _, b_big = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/selftest",
            headers={"Content-Type": "application/json", "Content-Length": "65537"},
            body=None,
        )
        self.assertEqual(s_big, 400)
        self.assertIn("error", json.loads(b_big.decode("utf-8")))

        # 5. Raw null byte in body -> 400
        s_nul, _, _, b_nul = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/selftest",
            headers={"Content-Type": "application/json"},
            body=b'{"results":[{"id":"x\x00y","status":"pass"}]}',
        )
        self.assertEqual(s_nul, 400)
        self.assertIn("error", json.loads(b_nul.decode("utf-8")))

        # 6. Malformed JSON, NaN, empty results, >32 checks -> 400
        for raw_bad in (b"{not-json", b'{"results":[{"id":"x","status":"pass","ms":NaN}]}', b"[]"):
            s_bad, _, _, _ = raw_http_request(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/selftest",
                headers={"Content-Type": "application/json"},
                body=raw_bad,
            )
            self.assertEqual(s_bad, 400, f"Expected 400 for {raw_bad!r}")

        for bad_json in (
            {"results": []},
            {"results": [{"id": f"c{i}", "status": "pass"} for i in range(33)]},
            {"results": [{"id": "x", "status": "bogus"}]},
            {"results": [{"id": "x", "status": "pass", "ms": True}]},
        ):
            s_val, _, _ = http_json("127.0.0.1", self.port, "POST", "/api/selftest", bad_json)
            self.assertEqual(s_val, 400, f"Expected 400 for {bad_json!r}")

        # 7. DELETE clears stored reports -> 200
        s_del, _, d_del = http_json("127.0.0.1", self.port, "DELETE", "/api/selftest")
        self.assertEqual(s_del, 200)
        self.assertEqual(d_del, {"ok": True, "cleared": True})
        s_after, _, d_after = http_json("127.0.0.1", self.port, "GET", "/api/selftest")
        self.assertEqual(s_after, 200)
        self.assertEqual(d_after["count"], 0)
        self.assertIsNone(d_after["latest"])

    def test_http_selftest_utf8_boundaries_edge_inputs_concurrency_and_static(self) -> None:
        # 1. Exact 65536-byte multi-byte UTF-8 body -> 201; actual 65537-byte UTF-8 body -> 400
        exact_64k = _build_utf8_selftest_body(65536)
        s_ok, _, b_ok = _raw_http_post_bytes("127.0.0.1", self.port, "/api/selftest", exact_64k)
        self.assertEqual(s_ok, 201, f"Expected 201 for exact 65536-byte UTF-8 body, got {s_ok}: {b_ok!r}")
        d_ok = json.loads(b_ok.decode("utf-8"))
        self.assertTrue(d_ok["ok"])
        self.assertEqual(d_ok["report"]["results"][0]["detail"], "🧪")

        over_64k = _build_utf8_selftest_body(65537)
        s_over, _, b_over = _raw_http_post_bytes("127.0.0.1", self.port, "/api/selftest", over_64k)
        self.assertEqual(s_over, 400, f"Expected 400 for 65537-byte UTF-8 body, got {s_over}: {b_over!r}")
        self.assertIn("error", json.loads(b_over.decode("utf-8")))

        # 2. Absent Content-Length on POST /api/selftest -> 400
        s_no_cl, _, _, b_no_cl = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/selftest",
            headers={"Content-Type": "application/json"},
            body=None,
        )
        self.assertEqual(s_no_cl, 400)
        self.assertIn("error", json.loads(b_no_cl.decode("utf-8")))

        # 3. Infinity / -Infinity / NaN over HTTP -> 400
        for raw_non_finite in (
            b'{"results":[{"id":"x","status":"pass","ms":Infinity}]}',
            b'{"results":[{"id":"x","status":"pass","ms":-Infinity}]}',
            b'{"results":[{"id":"x","status":"pass"}],"duration_ms":Infinity}',
            b'{"results":[{"id":"x","status":"pass"}],"duration_ms":-Infinity}',
            b'{"results":[{"id":"x","status":"pass"}],"summary":{"pass":Infinity}}',
            b'{"results":[{"id":"x","status":"pass"}],"summary":{"pass":1,"extra":Infinity}}',
        ):
            s_nf, _, _, _ = raw_http_request(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/selftest",
                headers={"Content-Type": "application/json"},
                body=raw_non_finite,
            )
            self.assertEqual(s_nf, 400, f"Expected 400 for {raw_non_finite!r}")

        # 4. Deeply nested JSON (>64 levels & RecursionError >1100 levels) -> 400 (never 500)
        deep_66: Any = "leaf"
        for _ in range(66):
            deep_66 = {"n": deep_66}
        s_deep66, _, d_deep66 = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/selftest",
            {"results": [{"id": "x", "status": "pass"}], "deep": deep_66},
        )
        self.assertEqual(s_deep66, 400)
        self.assertIn("error", d_deep66)

        deep_rec_body = (
            b'{"results":[{"id":"x","status":"pass"}],"deep":'
            + (b"[" * 1200)
            + b"1"
            + (b"]" * 1200)
            + b"}"
        )
        s_rec, _, b_rec = _raw_http_post_bytes("127.0.0.1", self.port, "/api/selftest", deep_rec_body)
        self.assertEqual(s_rec, 400)
        self.assertIn("error", json.loads(b_rec.decode("utf-8")))

        # 5. -0.0 normalized to +0.0 (never serialized as -0.0)
        s_nz, _, _, b_nz = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/selftest",
            headers={"Content-Type": "application/json"},
            body=b'{"results":[{"id":"x","status":"pass","ms":-0.0}],"duration_ms":-0.0}',
        )
        self.assertEqual(s_nz, 201)
        nz_text = b_nz.decode("utf-8")
        self.assertNotIn("-0.0", nz_text)
        nz_data = json.loads(nz_text)
        self.assertGreater(math.copysign(1.0, nz_data["report"]["results"][0]["ms"]), 0.0)
        self.assertGreater(math.copysign(1.0, nz_data["report"]["duration_ms"]), 0.0)

        # 6. Out-of-bounds phone_telemetry rejected (400) & extra keys in summary stripped to authoritative counts
        for bad_phone in (
            {"battery_pct": 101},
            {"battery_pct": -1},
            {"thermal_code": 7},
            {"battery_temp_c": 95.0},
            {"ram_avail_mb": -1.0},
            {"ram_used_pct": 100.5},
        ):
            s_bp, _, _ = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/selftest",
                {"results": [{"id": "x", "status": "pass"}], "phone_telemetry": bad_phone},
            )
            self.assertEqual(s_bp, 400, f"Expected 400 for out-of-bounds phone_telemetry={bad_phone!r}")

        s_extra_sum, _, d_extra_sum = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/selftest",
            {"results": [{"id": "x", "status": "pass"}], "summary": {"pass": 9, "unexpected_key": 42}},
        )
        self.assertEqual(s_extra_sum, 201)
        self.assertEqual(d_extra_sum["report"]["summary"], {"pass": 1, "warn": 0, "fail": 0, "skip": 0})
        self.assertNotIn("unexpected_key", d_extra_sum["report"]["summary"])

        # 7. Concurrent POST / GET / DELETE /api/selftest lock-safety
        def http_worker(idx: int) -> int:
            op = idx % 3
            if op == 0:
                st, _, res = http_json(
                    "127.0.0.1",
                    self.port,
                    "POST",
                    "/api/selftest",
                    _sample_report(mode=f"thread-{idx}"),
                )
                self.assertEqual(st, 201)
                self.assertTrue(res["ok"])
                return st
            if op == 1:
                st, _, res = http_json("127.0.0.1", self.port, "GET", "/api/selftest")
                self.assertEqual(st, 200)
                self.assertTrue(res["ok"])
                self.assertLessEqual(res["count"], 20)
                return st
            st, _, res = http_json("127.0.0.1", self.port, "DELETE", "/api/selftest")
            self.assertEqual(st, 200)
            self.assertTrue(res["ok"])
            return st

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(http_worker, range(24)))
        self.assertEqual(len(statuses), 24)
        s_end, _, d_end = http_json("127.0.0.1", self.port, "GET", "/api/selftest")
        self.assertEqual(s_end, 200)
        self.assertTrue(d_end["ok"])
        self.assertLessEqual(d_end["count"], 20)

        # 8. GET /selftest.js static serving (200, JS MIME, gzip, ETag -> 304 Not Modified)
        st_js, _, hdrs_js, body_js = raw_http_request(
            "127.0.0.1",
            self.port,
            "GET",
            "/selftest.js",
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(st_js, 200)
        self.assertIn("application/javascript", hdrs_js.get("content-type", ""))
        self.assertEqual(hdrs_js.get("content-encoding"), "gzip")
        etag_js = hdrs_js.get("etag")
        self.assertTrue(etag_js, "Expected ETag on /selftest.js")
        plain_js = gzip.decompress(body_js)
        self.assertEqual(plain_js, (STATIC_DIR / "selftest.js").read_bytes())

        st_304, _, _, body_304 = raw_http_request(
            "127.0.0.1",
            self.port,
            "GET",
            "/selftest.js",
            headers={"If-None-Match": etag_js},
        )
        self.assertEqual(st_304, 304)
        self.assertEqual(body_304, b"")

    def test_aza_cli_selftest_empty_populated_and_unreachable(self) -> None:
        cli_path = Path(os.environ.get("AZA_CLI_PATH") or str(AZA_CLI))
        if not cli_path.is_file():
            self.skipTest(f"AZA CLI wrapper not installed at {cli_path}")
        if shutil.which("curl") is None:
            self.skipTest("curl not available in PATH")

        env = os.environ.copy()
        env["AZA_PORT"] = str(self.port)

        # 1. Empty state -> exit 0 + helpful message
        res_empty = subprocess.run(
            [str(cli_path), "selftest"],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(res_empty.returncode, 0, res_empty.stderr)
        self.assertIn("No hardware gauntlet reports recorded yet", res_empty.stdout)

        # 2. Populated state -> exit 0 + summary, phone line, check rows
        st, _, _ = http_json("127.0.0.1", self.port, "POST", "/api/selftest", _sample_report())
        self.assertEqual(st, 201)

        res_pop = subprocess.run(
            [str(cli_path), "selftest"],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(res_pop.returncode, 0, res_pop.stderr)
        out = res_pop.stdout
        self.assertIn("v2.2.0", out)
        self.assertIn("PASS=6 WARN=1 FAIL=0 SKIP=1", out)
        self.assertIn("Phone:", out)
        self.assertIn("Pixel 9 Pro", out)
        for cid in EXPECTED_CHECK_IDS:
            self.assertIn(cid, out)
        self.assertIn("[PASS] bridge_telemetry", out)
        self.assertIn("[SKIP] mic_rms", out)
        self.assertIn("[WARN] webgpu_probe", out)

        # 3. Unreachable port -> exit 1
        dead_port = find_free_port()
        dead_env = os.environ.copy()
        dead_env["AZA_PORT"] = str(dead_port)
        res_dead = subprocess.run(
            [str(cli_path), "selftest"],
            env=dead_env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(res_dead.returncode, 1)
        self.assertIn("unable to reach", res_dead.stderr)

        # 4. CLI usage line advertises selftest
        res_help = subprocess.run(
            [str(cli_path), "--help"],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(res_help.returncode, 1)
        self.assertIn("selftest", res_help.stdout)

        # 5. Shell metacharacters in results[].detail printed verbatim without shell expansion
        meta_detail = "$(id) `uname -a` 'single' \"double\" $HOME \nline2"
        st_meta, _, _ = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/selftest",
            _sample_report(
                results=[
                    {
                        "id": "bridge_telemetry",
                        "name": "Bridge & Telemetry",
                        "status": "pass",
                        "detail": meta_detail,
                        "ms": 1.0,
                    }
                ]
            ),
        )
        self.assertEqual(st_meta, 201)
        res_meta = subprocess.run(
            [str(cli_path), "selftest"],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(res_meta.returncode, 0, res_meta.stderr)
        self.assertIn("$(id)", res_meta.stdout)
        self.assertIn("`uname -a`", res_meta.stdout)
        self.assertIn("'single'", res_meta.stdout)
        self.assertIn('"double"', res_meta.stdout)
        self.assertIn("$HOME", res_meta.stdout)
        self.assertIn("line2", res_meta.stdout)
        self.assertNotIn("uid=", res_meta.stdout)


class TestSelftestFrontendAndAndroidContracts(unittest.TestCase):
    def test_frontend_selftest_static_dom_js_css_and_sw_contracts(self) -> None:
        selftest_path = STATIC_DIR / "selftest.js"
        self.assertTrue(selftest_path.is_file(), f"Missing {selftest_path}")
        self.assertGreater(selftest_path.stat().st_size, 0)

        selftest_js = selftest_path.read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        css_text = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        sw_text = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")

        # 1. All 8 check IDs present in selftest.js
        for cid in EXPECTED_CHECK_IDS:
            self.assertIn(cid, selftest_js, f"selftest.js missing check ID: {cid}")

        # 2. Storage keys, API endpoint, and public API surface in selftest.js
        for token in (
            "aza_last_selftest_v1",
            "aza_selftest_probe_v1",
            "/api/selftest",
            "AzaSelftest",
            "runGauntlet",
            "getLastReport",
            "syncPendingReport",
            "Standalone Offline OK",
            "getTracks",
        ):
            self.assertIn(token, selftest_js, f"selftest.js missing contract token: {token}")

        # 3. app.js boot & auto-sync wiring (?selftest=1, AzaSelftest.init, syncPendingReport)
        for token in (
            "AzaSelftest",
            "selftest=1",
            "syncPendingReport",
            "runGauntlet",
        ):
            self.assertIn(token, app_js, f"app.js missing selftest wiring: {token}")

        # 4. DOM IDs & load order in index.html
        for dom_id in (
            "selftest-card",
            "btn-selftest-run",
            "chk-selftest-mic",
            "selftest-summary-badge",
            "selftest-sync-badge",
            "selftest-results",
        ):
            self.assertRegex(
                html_text,
                rf"""id\s*=\s*["']{re.escape(dom_id)}["']""",
                f"index.html missing #{dom_id}",
            )
        self.assertRegex(
            html_text,
            r"""<input[^>]*id\s*=\s*["']chk-selftest-mic["'][^>]*\bchecked\b""",
            "#chk-selftest-mic should be checked by default",
        )
        idx_res = html_text.find("resonance_studio.js")
        idx_st = html_text.find("selftest.js")
        idx_app = html_text.find("app.js")
        self.assertNotEqual(idx_st, -1, "selftest.js not loaded in index.html")
        self.assertLess(idx_res, idx_st, "selftest.js should load after resonance_studio.js")
        self.assertLess(idx_st, idx_app, "selftest.js must load before app.js")

        # 5. Zero external CDN <script>/<link> tags in index.html
        for attr in ("src", "href"):
            for val in re.findall(rf"""\b{attr}\s*=\s*["']([^"']+)["']""", html_text):
                self.assertFalse(
                    val.startswith(("http://", "https://", "//")),
                    f"External CDN / remote reference prohibited in index.html: {val}",
                )

        # 6. Zero http:// or https:// literals (except SVG XML namespace) in selftest.js + app.js
        self.assertNotRegex(
            selftest_js + "\n" + app_js,
            r"""https?://(?!www\.w3\.org/(?:2000/svg|1999/xlink))|//cdn\.""",
            "http:// or https:// literals prohibited in selftest.js and app.js",
        )

        # 7. styles.css selftest selectors
        for sel in (".selftest-card", ".selftest-controls", ".selftest-list", ".selftest-row"):
            self.assertIn(sel, css_text, f"styles.css missing {sel}")

        # 8. sw.js v10 & /selftest.js precache
        self.assertIn('CACHE_NAME = "aza-terminal-v10"', sw_text)
        self.assertIn('"/selftest.js"', sw_text)

        # 9. MainActivity.java whitelists aza_last_selftest_v1 & aza_selftest_probe_v1
        java_text = MAIN_ACTIVITY_PATH.read_text(encoding="utf-8")
        self.assertIn("aza_last_selftest_v1", java_text)
        self.assertIn("aza_selftest_probe_v1", java_text)
        self.assertIn("isAllowedSyncKey", java_text)

        # 10. Repair Iteration 1 hardening in static/selftest.js and static/app.js
        # - Late getUserMedia resolution after timeout stops all tracks
        self.assertRegex(
            selftest_js,
            r"(?s)gumPromise\.then\(\(s\)\s*=>\s*\{\s*if\s*\(timedOut\b.*?s\.getTracks\(\)",
            "selftest.js must stop MediaStream tracks if getUserMedia resolves after timedOut",
        )
        # - syncPendingReport guards against concurrent runGauntlet and stale saved_at overwrite
        self.assertRegex(
            selftest_js,
            r"if\s*\(state\.isRunning\s*\|\|\s*state\.syncInFlight\)",
            "syncPendingReport must guard against state.isRunning",
        )
        self.assertIn("current.saved_at === record.saved_at", selftest_js)
        # - STORAGE_KEY_PROBE SharedPreferences cleanup removes key with null (not empty string)
        self.assertIn("setOfflineSyncStore(STORAGE_KEY_PROBE, null)", selftest_js)
        # - ensureBrowserProbes uses bounded raceTimeout with clearTimeout cleanup
        m_probes = re.search(
            r"async\s+function\s+ensureBrowserProbes\s*\(\)\s*\{.*?\n  \}",
            app_js,
            re.DOTALL,
        )
        self.assertIsNotNone(m_probes, "app.js must define ensureBrowserProbes()")
        probes_body = m_probes.group(0)
        self.assertIn("raceTimeout", probes_body)
        self.assertIn("clearTimeout(tid)", probes_body)


class TestSelftestLiveService(unittest.TestCase):
    @unittest.skipIf(
        os.environ.get("AZA_SKIP_LIVE_SELFTEST") == "1",
        "Skipping live /api/selftest check (AZA_SKIP_LIVE_SELFTEST=1)",
    )
    def test_live_selftest_get_endpoint_schema(self) -> None:
        with resolve_live_or_ephemeral_server() as srv:
            status, _, data = http_json(srv.host, srv.port, "GET", "/api/selftest")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))
        self.assertIn("latest", data)
        self.assertIn("history", data)
        self.assertIsInstance(data.get("history"), list)
        self.assertIsInstance(data.get("count"), int)
        self.assertEqual(data["count"], len(data["history"]))


if __name__ == "__main__":
    unittest.main()
