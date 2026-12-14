"""
Black-box acceptance & regression tests for the Zoe · AZA native Android APK
(`com.zoe.aza.terminal`), build hygiene, shared Downloads copy, frontend offline
hooks, and `/download/ZoeAZA.apk` HTTP delivery.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Optional

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tests import find_free_port, http_json, raw_http_request, resolve_live_or_ephemeral_server  # noqa: E402

STATIC_DIR = APP_DIR / "static"
DIST_APK = APP_DIR / "dist" / "ZoeAZA.apk"
SHARED_APK = Path("/mnt/shared/Download/ZoeAZA.apk")
APT_CACHE_DIR = Path("/var/cache/apt")
APT_CACHE_MAX_BYTES = 5 * 1024 * 1024

REQUIRED_MIPMAP_DENSITIES = ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi")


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


def _start_isolated_server(
    apk_path: Path,
) -> tuple[tempfile.TemporaryDirectory[str], int, subprocess.Popen[bytes]]:
    temp_dir = tempfile.TemporaryDirectory(prefix="aza_apk_test_")
    root = Path(temp_dir.name)
    workspace_dir = root / "workspace"
    data_dir = root / "data"
    poems_dir = root / "poems"
    workspace_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)
    poems_dir.mkdir(parents=True)

    port = find_free_port()
    env = os.environ.copy()
    env.update(
        {
            "AZA_HOST": "127.0.0.1",
            "AZA_PORT": str(port),
            "AZA_WORKSPACE_DIR": str(workspace_dir),
            "AZA_DATA_DIR": str(data_dir),
            "AZA_POEMS_DIR": str(poems_dir),
            "AZA_APK_PATH": str(apk_path),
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
    last_err: Optional[Exception] = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout else ""
            _stop_isolated_server(temp_dir, proc)
            raise RuntimeError(f"Test server exited prematurely ({proc.returncode}):\n{out}")
        try:
            status, _, data = http_json("127.0.0.1", port, "GET", "/api/health", timeout=1.0)
            if status == 200 and data and data.get("ok"):
                return temp_dir, port, proc
        except Exception as exc:
            last_err = exc
        time.sleep(0.1)

    _stop_isolated_server(temp_dir, proc)
    raise RuntimeError(f"Timed out waiting for isolated server on port {port}: {last_err}")


def _stop_isolated_server(
    temp_dir: Optional[tempfile.TemporaryDirectory[str]],
    proc: Optional[subprocess.Popen[bytes]],
) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    if proc is not None and proc.stdout:
        try:
            proc.stdout.close()
        except Exception:
            pass
    if temp_dir is not None:
        temp_dir.cleanup()


class TestAndroidApk(unittest.TestCase):
    def test_apk_archive_contents_and_bundled_static_parity(self) -> None:
        self.assertTrue(DIST_APK.is_file(), f"Missing built APK: {DIST_APK}")
        self.assertGreater(DIST_APK.stat().st_size, 0, f"Empty APK file: {DIST_APK}")
        self.assertTrue(zipfile.is_zipfile(DIST_APK), f"Not a valid ZIP archive: {DIST_APK}")

        with zipfile.ZipFile(DIST_APK, "r") as zf:
            bad_entry = zf.testzip()
            self.assertIsNone(bad_entry, f"Corrupt ZIP entry in APK: {bad_entry}")

            names = set(zf.namelist())
            required_core = [
                "AndroidManifest.xml",
                "classes.dex",
                "resources.arsc",
                "res/xml/shortcuts.xml",
            ]
            for entry in required_core:
                self.assertIn(entry, names, f"APK missing required entry: {entry}")
                self.assertGreater(zf.getinfo(entry).file_size, 0, f"APK entry is empty: {entry}")

            for density in REQUIRED_MIPMAP_DENSITIES:
                candidates = [
                    f"res/mipmap-{density}/ic_launcher.png",
                    f"res/mipmap-{density}-v4/ic_launcher.png",
                ]
                matched = next((c for c in candidates if c in names), None)
                self.assertIsNotNone(matched, f"APK missing launcher icon for density {density}")
                self.assertGreater(zf.getinfo(matched).file_size, 0, f"APK icon is empty: {matched}")

            # Every file under static/ (including vendor/*) must match assets/www/* byte-for-byte
            static_files = sorted(p for p in STATIC_DIR.rglob("*") if p.is_file())
            self.assertGreater(len(static_files), 0, "Expected static files under static/")
            for static_file in static_files:
                rel = static_file.relative_to(STATIC_DIR).as_posix()
                apk_entry = f"assets/www/{rel}"
                self.assertIn(apk_entry, names, f"APK missing bundled static asset: {apk_entry}")
                disk_sha = _sha256_file(static_file)
                apk_sha = _sha256_bytes(zf.read(apk_entry))
                self.assertEqual(
                    apk_sha,
                    disk_sha,
                    f"SHA-256 mismatch between {static_file} and APK {apk_entry}",
                )

    def test_apksigner_verify_and_badging(self) -> None:
        self.assertTrue(DIST_APK.is_file(), f"Missing built APK: {DIST_APK}")
        apksigner = shutil.which("apksigner")
        aapt = shutil.which("aapt")
        if apksigner is None or aapt is None:
            self.skipTest("Android SDK build-tools (apksigner/aapt) not installed in PATH")

        sig_res = subprocess.run(
            [apksigner, "verify", "--verbose", "--print-certs", str(DIST_APK)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        sig_out = f"{sig_res.stdout}\n{sig_res.stderr}"
        self.assertEqual(sig_res.returncode, 0, f"apksigner verify failed:\n{sig_out}")
        self.assertRegex(
            sig_out,
            r"v2 scheme.*:\s*true",
            f"Expected v2 signature verification in apksigner output:\n{sig_out}",
        )
        self.assertRegex(
            sig_out,
            r"v3 scheme.*:\s*true",
            f"Expected v3 signature verification in apksigner output:\n{sig_out}",
        )

        badging_res = subprocess.run(
            [aapt, "dump", "badging", str(DIST_APK)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        badging_out = f"{badging_res.stdout}\n{badging_res.stderr}"
        self.assertEqual(badging_res.returncode, 0, f"aapt dump badging failed:\n{badging_out}")

        for expected_token in (
            "name='com.zoe.aza.terminal'",
            "versionCode='6'",
            "versionName='2.5.0'",
            "sdkVersion:'26'",
            "targetSdkVersion:'34'",
            "application-label:'Zoe · AZA'",
            "uses-permission: name='android.permission.VIBRATE'",
        ):
            self.assertIn(
                expected_token,
                badging_out,
                f"Expected {expected_token!r} in aapt badging output:\n{badging_out}",
            )

        xmltree_res = subprocess.run(
            [aapt, "dump", "xmltree", str(DIST_APK), "AndroidManifest.xml"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        xmltree_out = f"{xmltree_res.stdout}\n{xmltree_res.stderr}"
        self.assertEqual(xmltree_res.returncode, 0, f"aapt dump xmltree failed:\n{xmltree_out}")
        for manifest_tok in (
            "android.permission.VIBRATE",
            "android.app.shortcuts",
            "android.intent.action.SEND",
            "text/plain",
            "image/*",
            "android.intent.action.VIEW",
            "zoe",
            "aza",
        ):
            self.assertIn(
                manifest_tok,
                xmltree_out,
                f"Expected {manifest_tok!r} in aapt dump xmltree AndroidManifest.xml:\n{xmltree_out}",
            )
        self.assertRegex(
            xmltree_out,
            r"launchMode.*(?:0x1|singleTop)",
            f"Expected launchMode=singleTop (0x1) in aapt dump xmltree:\n{xmltree_out}",
        )

    def test_shared_download_copy_matches_dist_sha256(self) -> None:
        if not Path("/mnt/shared").exists():
            self.skipTest("/mnt/shared virtiofs mount not present on this host")
        self.assertTrue(DIST_APK.is_file(), f"Missing built APK: {DIST_APK}")
        dist_sha = _sha256_file(DIST_APK)

        if os.geteuid() == 0:
            py_cmd = (
                "import hashlib, pathlib; "
                f"p = pathlib.Path({str(SHARED_APK)!r}); "
                "assert p.is_file(), f'Missing shared APK: {p}'; "
                "print(hashlib.sha256(p.read_bytes()).hexdigest())"
            )
            inner_cmd = f"{shlex.quote(sys.executable)} -c {shlex.quote(py_cmd)}"
            res = subprocess.run(
                ["/usr/bin/setpriv", "--reuid=droid", "--regid=users", "--init-groups", "/bin/bash", "-c", inner_cmd],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(
                res.returncode,
                0,
                f"Failed to read {SHARED_APK} as user droid:\nstdout={res.stdout}\nstderr={res.stderr}",
            )
            shared_sha = res.stdout.strip().splitlines()[-1].strip()
        else:
            self.assertTrue(SHARED_APK.is_file(), f"Missing shared APK: {SHARED_APK}")
            shared_sha = _sha256_file(SHARED_APK)

        self.assertEqual(
            shared_sha,
            dist_sha,
            f"SHA-256 mismatch: {SHARED_APK} ({shared_sha}) != {DIST_APK} ({dist_sha})",
        )

    def test_isolated_server_download_route_200_and_404(self) -> None:
        self.assertTrue(DIST_APK.is_file(), f"Missing built APK: {DIST_APK}")
        dist_bytes = DIST_APK.read_bytes()
        dist_sha = _sha256_bytes(dist_bytes)

        # 1. Present APK -> 200 with package-archive MIME, attachment filename, exact Content-Length & SHA-256
        temp_dir, port, proc = _start_isolated_server(DIST_APK)
        try:
            status, _, hdrs, body = raw_http_request(
                "127.0.0.1",
                port,
                "GET",
                "/download/ZoeAZA.apk",
                timeout=15.0,
            )
            self.assertEqual(status, 200)
            self.assertEqual(
                hdrs.get("content-type"),
                "application/vnd.android.package-archive",
            )
            self.assertEqual(
                hdrs.get("content-disposition"),
                'attachment; filename="ZoeAZA.apk"',
            )
            self.assertEqual(int(hdrs.get("content-length", "-1")), len(dist_bytes))
            self.assertEqual(len(body), len(dist_bytes))
            self.assertEqual(_sha256_bytes(body), dist_sha)
        finally:
            _stop_isolated_server(temp_dir, proc)

        # 2. Missing APK -> 404 JSON error
        with tempfile.TemporaryDirectory(prefix="aza_apk_missing_") as missing_root:
            missing_apk = Path(missing_root) / "nonexistent" / "ZoeAZA.apk"
            temp_dir2, port2, proc2 = _start_isolated_server(missing_apk)
            try:
                status_404, _, hdrs_404, body_404 = raw_http_request(
                    "127.0.0.1",
                    port2,
                    "GET",
                    "/download/ZoeAZA.apk",
                    timeout=10.0,
                )
                self.assertEqual(status_404, 404)
                self.assertIn("application/json", hdrs_404.get("content-type", ""))
                err_payload = json.loads(body_404.decode("utf-8"))
                self.assertIn("error", err_payload)
            finally:
                _stop_isolated_server(temp_dir2, proc2)

    def test_apt_cache_hygiene_under_5mib(self) -> None:
        if not Path("/home/droid").exists() and os.environ.get("AZA_REQUIRE_APT_HYGIENE") != "1":
            self.skipTest("Phone VM /home/droid absent and AZA_REQUIRE_APT_HYGIENE != '1'")
        if not APT_CACHE_DIR.exists():
            return
        total_bytes = 0
        for p in APT_CACHE_DIR.rglob("*"):
            if p.is_file() and not p.is_symlink():
                total_bytes += p.stat().st_size
        self.assertLessEqual(
            total_bytes,
            APT_CACHE_MAX_BYTES,
            f"/var/cache/apt size {total_bytes} bytes exceeds 5 MiB ({APT_CACHE_MAX_BYTES} bytes)",
        )

    def test_frontend_offline_apk_hooks(self) -> None:
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        studio_js = (STATIC_DIR / "creative_studio.js").read_text(encoding="utf-8")
        res_js = (STATIC_DIR / "resonance_studio.js").read_text(encoding="utf-8")

        self.assertRegex(
            html_text,
            r"""id\s*=\s*["']btn-connect-vm["']""",
            "static/index.html missing #btn-connect-vm button",
        )

        for token in (
            "isOfflineApk",
            "ZoeAndroid",
            "tryConnectVm",
            "Standalone Zoe (Offline)",
            "btn-connect-vm",
        ):
            self.assertIn(token, app_js, f"static/app.js missing offline APK hook: {token}")

        self.assertIn(
            "isOfflineApk",
            studio_js,
            "static/creative_studio.js missing isOfflineApk bridge hook",
        )
        self.assertIn(
            "isOfflineApk",
            res_js,
            "static/resonance_studio.js missing isOfflineApk bridge hook",
        )
        for v21_tok in ("consumePendingShare", "getOfflineSyncStore", "setOfflineSyncStore", "azaHaptic"):
            self.assertIn(v21_tok, app_js + studio_js + res_js, f"Frontend missing v2.1 APK bridge hook: {v21_tok}")

    def test_android_v2_1_source_contracts(self) -> None:
        android_dir = APP_DIR / "android-app"
        manifest_path = android_dir / "AndroidManifest.xml"
        shortcuts_path = android_dir / "res" / "xml" / "shortcuts.xml"
        strings_path = android_dir / "res" / "values" / "strings.xml"
        main_java_path = android_dir / "src" / "com" / "zoe" / "aza" / "terminal" / "MainActivity.java"

        for p in (manifest_path, shortcuts_path, strings_path, main_java_path):
            self.assertTrue(p.is_file(), f"Missing Android v2.1 source file: {p}")

        manifest_text = manifest_path.read_text(encoding="utf-8")
        ET.fromstring(manifest_text)
        for tok in (
            'android:versionCode="6"',
            'android:versionName="2.5.0"',
            'android.permission.VIBRATE',
            'android:launchMode="singleTop"',
            'android.app.shortcuts',
            '@xml/shortcuts',
            'android.intent.action.SEND',
            'text/plain',
            'image/*',
            'android:scheme="zoe"',
            'android:host="aza"',
        ):
            self.assertIn(tok, manifest_text, f"AndroidManifest.xml missing v2.1 contract: {tok}")

        shortcuts_text = shortcuts_path.read_text(encoding="utf-8")
        shortcuts_root = ET.fromstring(shortcuts_text)
        shortcut_elems = shortcuts_root.findall("shortcut")
        self.assertEqual(len(shortcut_elems), 4, f"Expected 4 static shortcuts in shortcuts.xml, got {len(shortcut_elems)}")
        for tok in (
            "resonance",
            "breadth",
            "antigravity",
            "shell",
            "@string/shortcut_resonance_short",
            "@string/shortcut_breadth_short",
            "@string/shortcut_antigravity_short",
            "@string/shortcut_shell_short",
            "zoe://aza/route",
            "aza_route",
        ):
            self.assertIn(tok, shortcuts_text, f"shortcuts.xml missing v2.1 entry: {tok}")

        strings_text = strings_path.read_text(encoding="utf-8")
        strings_root = ET.fromstring(strings_text)
        string_names = {el.attrib.get("name") for el in strings_root.findall("string")}
        for key in (
            "app_name",
            "shortcut_resonance_short",
            "shortcut_resonance_long",
            "shortcut_breadth_short",
            "shortcut_breadth_long",
            "shortcut_antigravity_short",
            "shortcut_antigravity_long",
            "shortcut_shell_short",
            "shortcut_shell_long",
        ):
            self.assertIn(key, string_names, f"strings.xml missing required key: {key}")

        java_text = main_java_path.read_text(encoding="utf-8")
        for tok in (
            'APP_VERSION = "2.5.0"',
            '"flow"',
            "consumePendingShare",
            "haptic(",
            "getOfflineSyncStore",
            "setOfflineSyncStore",
            "ACTION_SEND",
            "onNewIntent",
            "MAX_IMAGE_BYTES",
            "getThermalHeadroom",
            "SOC_MODEL",
            "StatFs",
        ):
            self.assertIn(tok, java_text, f"MainActivity.java missing contract: {tok}")

        m_tabs = re.search(r"ALLOWED_TABS\s*=.*?\);", java_text, re.DOTALL)
        self.assertIsNotNone(m_tabs, "MainActivity.java missing ALLOWED_TABS declaration")
        self.assertIn('"flow"', m_tabs.group(0), 'MainActivity.java ALLOWED_TABS must include "flow"')

    @unittest.skipIf(
        os.environ.get("AZA_SKIP_LIVE_APK") == "1",
        "Skipping live /download/ZoeAZA.apk check (AZA_SKIP_LIVE_APK=1)",
    )
    def test_live_service_download_apk_route(self) -> None:
        self.assertTrue(DIST_APK.is_file(), f"Missing built APK: {DIST_APK}")
        dist_bytes = DIST_APK.read_bytes()
        dist_sha = _sha256_bytes(dist_bytes)

        with resolve_live_or_ephemeral_server(apk_path=DIST_APK) as srv:
            status, _, hdrs, body = raw_http_request(
                srv.host,
                srv.port,
                "GET",
                "/download/ZoeAZA.apk",
                timeout=15.0,
            )
        self.assertEqual(status, 200, "Live service /download/ZoeAZA.apk did not return 200")
        self.assertEqual(
            hdrs.get("content-type"),
            "application/vnd.android.package-archive",
        )
        self.assertEqual(
            hdrs.get("content-disposition"),
            'attachment; filename="ZoeAZA.apk"',
        )
        self.assertEqual(int(hdrs.get("content-length", "-1")), len(dist_bytes))
        self.assertEqual(_sha256_bytes(body), dist_sha)


if __name__ == "__main__":
    unittest.main()
