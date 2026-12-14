"""
Black-box acceptance, unit, and contract tests for Bidirectional Phone <-> Zoe AZA
Symbiosis ("The Silicon Peace Treaty").

Covers:
1. Strict input validation & safe clamping/truncation (`normalize_phone_snapshot` & `POST /api/symbiosis`)
2. Exhaustive 6-regime policy coverage, phone_to_app, app_to_phone, WebGPU metadata,
   Kloster A_tau(p)/K_phi(p) 6-move ranking, and grounded witty treaty output
3. Isolation & safety: depth-1 hygiene_scan via temp env overrides, TTL cache + invalidation,
   mocked GUI actions (`AZA_GUI_MOCK=1` / mocked `run_gui_action`), and Zoe prompt host hook
4. End-to-end isolated HTTP server `/api/symbiosis` GET/POST contract
5. Static contract checks on `MainActivity.java`, `AndroidManifest.xml`, and `static/`
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tests import find_free_port, http_json, raw_http_request  # noqa: E402

STATIC_DIR = APP_DIR / "static"
ANDROID_DIR = APP_DIR / "android-app"
MAIN_ACTIVITY_PATH = ANDROID_DIR / "src" / "com" / "zoe" / "aza" / "terminal" / "MainActivity.java"
MANIFEST_PATH = ANDROID_DIR / "AndroidManifest.xml"

ALL_SIX_REGIMES = (
    "standalone_hibernation",
    "thermal_truce",
    "battery_bunker",
    "ram_triage",
    "zen_overclock",
    "balanced_treaty",
)

EXPECTED_KLOSTER_MOVES = {
    "gui_off",
    "cage_throttle",
    "wasm_or_heuristic",
    "poll_backoff",
    "offline_hibernate",
    "steady_cruise",
}

EXPECTED_APP_TO_PHONE_IDS = {
    "gui_off",
    "cage_offload",
    "bbr_gzip_etags",
    "hygiene_scan",
    "standalone_hibernation",
}


def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return asyncio.run(value)
    return value


def _make_vm_tel(
    *,
    weston: bool = False,
    pulseaudio: bool = False,
    ram_pct: float = 42.0,
    ram_used_mb: float = 1640.0,
    ram_total_mb: float = 3907.0,
    os_pss_mb: float = 215.0,
    zram_ratio: float = 8.1,
) -> dict[str, Any]:
    return {
        "os": "Debian GNU/Linux 13 (trixie)",
        "arch": "aarch64",
        "kernel": "6.12.93-android16",
        "uptime": "2h 15m",
        "load": "0.24 0.20 0.18",
        "ram": {
            "used_mb": ram_used_mb,
            "total_mb": ram_total_mb,
            "pct": ram_pct,
            "os_pss_mb": os_pss_mb,
        },
        "zram": {
            "active": True,
            "algo": "zstd",
            "orig_mb": 160.0,
            "compr_mb": round(160.0 / zram_ratio, 2) if zram_ratio > 0 else 0.0,
            "ratio": zram_ratio,
            "label": f"zstd 160.0 -> {160.0 / zram_ratio:.1f} MiB ({zram_ratio:.1f}x)",
        },
        "disk": {"used_gb": 3.2, "total_gb": 103.0, "free_gb": 99.8, "pct": 5.0},
        "tuning": {
            "swappiness": "100",
            "page_cluster": "0",
            "vfs_cache_pressure": "50",
            "tcp_cc": "bbr",
        },
        "services": {"running": 122, "failed": 0, "zombies": 0},
        "gui": {"weston": weston, "pulseaudio": pulseaudio},
        "top_procs": [{"pid": 11101, "comm": "python3", "rss_mb": 24.0}],
        "active_sessions": 1,
        "timestamp": time.time(),
    }


def _collect_numeric_leaves(obj: Any, *, skip_keys: tuple[str, ...] = ("scanned_at", "ts", "timestamp")) -> list[float]:
    nums: list[float] = []
    if isinstance(obj, bool):
        return nums
    if isinstance(obj, (int, float)):
        nums.append(float(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip_keys:
                continue
            nums.extend(_collect_numeric_leaves(v, skip_keys=skip_keys))
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            nums.extend(_collect_numeric_leaves(v, skip_keys=skip_keys))
    return nums


class TestSymbiosisValidationUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.core = importlib.import_module("aza_core")
        self.sym = importlib.import_module("aza_core.symbiosis")

    def test_rejects_non_dict_phone(self) -> None:
        for bad in (None, [], "android", 123, True, False):
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject non-dict {bad!r}"):
                self.sym.normalize_phone_snapshot(bad)  # type: ignore[arg-type]

    def test_rejects_bool_in_numeric_fields(self) -> None:
        numeric_fields = (
            ("battery_pct", True),
            ("battery_pct", False),
            ("thermal_code", False),
            ("thermal_code", True),
            ("ram_avail_mb", True),
            ("ram_total_mb", False),
            ("ram_used_pct", True),
            ("threshold_mb", False),
            ("battery_temp_c", True),
            ("current_ua", False),
            ("sdk_int", True),
            ("ts", False),
            ("webgpu_max_buffer_mb", True),
        )
        for field, bad_val in numeric_fields:
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject bool {field}={bad_val!r}"):
                self.sym.normalize_phone_snapshot({field: bad_val})

    def test_rejects_non_finite_floats(self) -> None:
        for bad_float in (float("nan"), float("inf"), float("-inf")):
            for field in (
                "battery_pct",
                "battery_temp_c",
                "ram_avail_mb",
                "ram_total_mb",
                "ram_used_pct",
                "threshold_mb",
                "webgpu_max_buffer_mb",
            ):
                with self.assertRaises(
                    self.core.BadRequestError,
                    msg=f"Should reject non-finite {field}={bad_float!r}",
                ):
                    self.sym.normalize_phone_snapshot({field: bad_float})

    def test_rejects_null_bytes_and_invalid_string_or_bool_types(self) -> None:
        str_fields = (
            "source",
            "model",
            "hardware",
            "abi",
            "battery_status",
            "plugged",
            "thermal_status",
            "transport",
            "webgpu_vendor",
            "webgpu_arch",
            "webgpu_device",
            "webgpu_description",
        )
        for field in str_fields:
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject NUL in {field}"):
                self.sym.normalize_phone_snapshot({field: "ok\x00bad"})
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject non-str in {field}"):
                self.sym.normalize_phone_snapshot({field: 12345})

        bool_fields = (
            "is_charging",
            "power_save_mode",
            "low_memory",
            "metered",
            "validated",
            "webgpu_supported",
            "webgpu_f16",
            "offline_apk",
        )
        for field in bool_fields:
            for bad in ("true", "false", 1, 0, []):
                with self.assertRaises(self.core.BadRequestError, msg=f"Should reject non-bool {field}={bad!r}"):
                    self.sym.normalize_phone_snapshot({field: bad})

    def test_rejects_out_of_range_metrics(self) -> None:
        bad_cases = [
            {"battery_pct": -1},
            {"battery_pct": 101},
            {"thermal_code": -1},
            {"thermal_code": 7},
            {"battery_temp_c": -25.0},
            {"battery_temp_c": 95.0},
            {"ram_avail_mb": -0.1},
            {"ram_total_mb": -1.0},
            {"threshold_mb": -1.0},
            {"webgpu_max_buffer_mb": -1.0},
            {"ram_used_pct": -0.1},
            {"ram_used_pct": 100.1},
        ]
        for payload in bad_cases:
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject out-of-range {payload!r}"):
                self.sym.normalize_phone_snapshot(payload)

    def test_safe_clamping_truncation_and_neutral_defaults(self) -> None:
        neutral = self.sym.normalize_phone_snapshot({})
        self.assertEqual(neutral["source"], "browser_unknown")
        self.assertIsNone(neutral["battery_pct"])
        self.assertIsNone(neutral["thermal_code"])
        self.assertIsNone(neutral["ram_avail_mb"])

        long_model = "   Pixel-9-Pro-" + ("X" * 120) + "   "
        long_desc = "  Mali-G715-Immortalis-" + ("Z" * 120) + "  "
        norm = self.sym.normalize_phone_snapshot(
            {
                "source": "  android_webview_" + ("A" * 100),
                "model": long_model,
                "hardware": "tensor_g4_" + ("H" * 100),
                "abi": "arm64-v8a-" + ("B" * 100),
                "webgpu_vendor": "arm-" + ("V" * 100),
                "webgpu_arch": "valhall-" + ("R" * 100),
                "webgpu_device": "gpu0-" + ("D" * 100),
                "webgpu_description": long_desc,
                "current_ua": -99_999_999,
                "ts": -42,
                "sdk_int": 999,
                "thermal_status": "SEVERE",
                "transport": "CELLULAR",
                "battery_pct": 75,
            }
        )
        self.assertEqual(norm["current_ua"], -20_000_000)
        self.assertEqual(norm["ts"], 0)
        self.assertEqual(norm["sdk_int"], 100)
        self.assertEqual(norm["thermal_status"], "severe")
        self.assertEqual(norm["transport"], "cellular")
        for s_field in (
            "source",
            "model",
            "hardware",
            "abi",
            "webgpu_vendor",
            "webgpu_arch",
            "webgpu_device",
            "webgpu_description",
        ):
            self.assertLessEqual(len(norm[s_field]), 80, f"{s_field} exceeded 80 chars")
            self.assertEqual(norm[s_field], norm[s_field].strip())

        norm_hi = self.sym.normalize_phone_snapshot(
            {
                "current_ua": 99_999_999,
                "ts": 99_999_999_999_999,
                "sdk_int": -5,
                "thermal_status": "unknown_exotic_state",
                "transport": "starlink_laser",
            }
        )
        self.assertEqual(norm_hi["current_ua"], 20_000_000)
        self.assertEqual(norm_hi["ts"], 10_000_000_000_000)
        self.assertEqual(norm_hi["sdk_int"], 0)
        self.assertEqual(norm_hi["thermal_status"], "unknown")
        self.assertEqual(norm_hi["transport"], "unknown")


class TestSymbiosisPolicyUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.core = importlib.import_module("aza_core")
        self.sym = importlib.import_module("aza_core.symbiosis")

    def _plan(
        self,
        phone_raw: dict[str, Any],
        *,
        weston: bool = False,
        ram_pct: float = 42.0,
        hygiene: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        phone = self.sym.normalize_phone_snapshot(phone_raw)
        vm_tel = _make_vm_tel(weston=weston, ram_pct=ram_pct)
        return self.sym.compute_symbiosis_plan(phone, vm_tel, hygiene)

    def test_all_six_regimes_and_priority_order(self) -> None:
        # 1. standalone_hibernation (offline_apk OR battery<=12 & not charging)
        p_off = self._plan({"offline_apk": True, "thermal_code": 5, "power_save_mode": True})
        self.assertEqual(p_off["regime"], "standalone_hibernation")

        p_crit = self._plan({"battery_pct": 12, "is_charging": False, "thermal_code": 4})
        self.assertEqual(p_crit["regime"], "standalone_hibernation")

        # Charging at 12% does NOT force standalone_hibernation
        p_crit_chg = self._plan({"battery_pct": 12, "is_charging": True, "thermal_code": 0})
        self.assertNotEqual(p_crit_chg["regime"], "standalone_hibernation")

        # 2. thermal_truce (thermal_code>=3 OR battery_temp_c>=41.0; beats battery_bunker)
        p_th1 = self._plan({"thermal_code": 3, "power_save_mode": True, "battery_pct": 18})
        self.assertEqual(p_th1["regime"], "thermal_truce")

        p_th2 = self._plan({"thermal_code": 1, "battery_temp_c": 41.2, "power_save_mode": True})
        self.assertEqual(p_th2["regime"], "thermal_truce")

        # 3. battery_bunker (power_save_mode OR battery<=22 & not charging; beats ram_triage)
        p_bat1 = self._plan({"power_save_mode": True, "low_memory": True, "battery_pct": 80})
        self.assertEqual(p_bat1["regime"], "battery_bunker")

        p_bat2 = self._plan({"battery_pct": 22, "is_charging": False, "low_memory": True})
        self.assertEqual(p_bat2["regime"], "battery_bunker")

        # 4. ram_triage (low_memory OR vm ram >= 82% OR (weston and ram_avail_mb < 1400))
        p_ram1 = self._plan({"low_memory": True, "is_charging": True, "battery_pct": 90})
        self.assertEqual(p_ram1["regime"], "ram_triage")

        p_ram2 = self._plan({"battery_pct": 90, "is_charging": True}, ram_pct=82.5)
        self.assertEqual(p_ram2["regime"], "ram_triage")

        p_ram3 = self._plan({"ram_avail_mb": 1350.0, "battery_pct": 85}, weston=True)
        self.assertEqual(p_ram3["regime"], "ram_triage")

        # 5. zen_overclock
        p_zen = self._plan(
            {
                "battery_pct": 82,
                "is_charging": False,
                "thermal_code": 0,
                "low_memory": False,
                "metered": False,
                "webgpu_supported": True,
                "ram_avail_mb": 2600.0,
            },
            weston=False,
        )
        self.assertEqual(p_zen["regime"], "zen_overclock")

        p_zen_chg = self._plan(
            {
                "battery_pct": 35,
                "is_charging": True,
                "thermal_code": None,
                "low_memory": False,
                "metered": False,
            },
            weston=False,
        )
        self.assertEqual(p_zen_chg["regime"], "zen_overclock")

        # 6. balanced_treaty catch-all: neutral browser_unknown, mid-battery 40%, thermal=1, metered, weston w/ ample RAM
        for case_name, phone_raw, weston_flag in (
            ("neutral_unknown", {}, False),
            ("mid_battery_40", {"battery_pct": 40, "is_charging": False, "thermal_code": 0}, False),
            ("moderate_thermal", {"battery_pct": 90, "is_charging": True, "thermal_code": 1}, False),
            ("metered_radio", {"battery_pct": 90, "is_charging": True, "thermal_code": 0, "metered": True}, False),
            ("weston_ample_ram", {"battery_pct": 90, "is_charging": True, "thermal_code": 0, "ram_avail_mb": 2400.0}, True),
        ):
            p_bal = self._plan(phone_raw, weston=weston_flag)
            self.assertEqual(p_bal["regime"], "balanced_treaty", f"Expected balanced_treaty for {case_name}")

    def test_phone_to_app_directives_across_all_six_regimes(self) -> None:
        expected_matrix = {
            "zen_overclock": {
                "phone": {"battery_pct": 85, "thermal_code": 0, "metered": False, "webgpu_supported": True, "ram_avail_mb": 2600.0},
                "weston": False,
                "poll_ms": 4000,
                "fps": 60,
                "skip": 0,
                "scrollback": 5000,
                "cage": {"ram_mb": 256, "cpu_pct": 100, "allowed_cpus": "0-7"},
                "neural": "webgpu",
            },
            "balanced_treaty": {
                "phone": {"battery_pct": 40, "thermal_code": 0, "metered": True, "webgpu_supported": True, "ram_avail_mb": 2400.0},
                "weston": False,
                "poll_ms": 4000,
                "fps": 30,
                "skip": 1,
                "scrollback": 5000,
                "cage": {"ram_mb": 128, "cpu_pct": 65, "allowed_cpus": "0-5"},
                "neural": "webgpu",
            },
            "ram_triage": {
                "phone": {"low_memory": True, "ram_avail_mb": 900.0, "battery_pct": 60},
                "weston": False,
                "poll_ms": 8000,
                "fps": 30,
                "skip": 1,
                "scrollback": 2000,
                "cage": {"ram_mb": 48, "cpu_pct": 50, "allowed_cpus": "0-5"},
                "neural": "heuristic_only",
            },
            "battery_bunker": {
                "phone": {"battery_pct": 18, "is_charging": False, "thermal_code": 0, "webgpu_supported": True, "ram_avail_mb": 2200.0},
                "weston": False,
                "poll_ms": 10000,
                "fps": 15,
                "skip": 3,
                "scrollback": 2000,
                "cage": {"ram_mb": 64, "cpu_pct": 35, "allowed_cpus": "0-3"},
                "neural": "webgpu",
            },
            "thermal_truce": {
                "phone": {"thermal_code": 3, "battery_temp_c": 42.5, "battery_pct": 70},
                "weston": False,
                "poll_ms": 15000,
                "fps": 0,
                "skip": 3,
                "scrollback": 1000,
                "cage": {"ram_mb": 48, "cpu_pct": 20, "allowed_cpus": "0-3"},
                "neural": "heuristic_only",
            },
            "standalone_hibernation": {
                "phone": {"offline_apk": True, "battery_pct": 10, "is_charging": False},
                "weston": False,
                "poll_ms": 15000,
                "fps": 0,
                "skip": 3,
                "scrollback": 1000,
                "cage": {"ram_mb": 48, "cpu_pct": 20, "allowed_cpus": "0-3"},
                "neural": "heuristic_only",
            },
        }

        for regime, spec in expected_matrix.items():
            plan = self._plan(spec["phone"], weston=spec["weston"])
            self.assertEqual(plan["regime"], regime)
            p2a = plan["phone_to_app"]
            self.assertEqual(p2a["telemetry_poll_ms"], spec["poll_ms"], regime)
            self.assertEqual(p2a["canvas_fps_cap"], spec["fps"], regime)
            self.assertEqual(p2a["waveform_skip_frames"], spec["skip"], regime)
            self.assertEqual(p2a["xterm_scrollback"], spec["scrollback"], regime)
            self.assertEqual(p2a["suggested_cage"]["ram_mb"], spec["cage"]["ram_mb"], regime)
            self.assertEqual(p2a["suggested_cage"]["cpu_pct"], spec["cage"]["cpu_pct"], regime)
            self.assertEqual(p2a["suggested_cage"]["allowed_cpus"], spec["cage"]["allowed_cpus"], regime)
            self.assertEqual(p2a["neural_backend_policy"], spec["neural"], regime)
            self.assertEqual(p2a["block_metered_model_download"], bool(spec["phone"].get("metered", False)), regime)

            bb = p2a["breadth_budget"]
            self.assertIn(bb["effort"], ("low", "medium", "high"))
            self.assertGreaterEqual(bb["k"], 3)
            self.assertLessEqual(bb["k"], 8)
            self.assertIn(bb["tau"], (0.15, 0.20))

        # Check wasm fallback cases for neural_backend_policy
        wasm_thermal = self._plan({"thermal_code": 1, "battery_pct": 80, "webgpu_supported": True, "ram_avail_mb": 2400.0})
        self.assertEqual(wasm_thermal["phone_to_app"]["neural_backend_policy"], "wasm")

        wasm_nowebgpu = self._plan({"thermal_code": 0, "battery_pct": 80, "webgpu_supported": False, "ram_avail_mb": 2400.0})
        self.assertEqual(wasm_nowebgpu["phone_to_app"]["neural_backend_policy"], "wasm")

        wasm_lowram = self._plan({"thermal_code": 0, "battery_pct": 80, "webgpu_supported": True, "ram_avail_mb": 1500.0})
        self.assertEqual(wasm_lowram["phone_to_app"]["neural_backend_policy"], "wasm")

    def test_app_to_phone_webgpu_kloster_and_narrative(self) -> None:
        phone_raw = {
            "source": "android_webview",
            "model": "Pixel 9 Pro",
            "hardware": "tensor_g4",
            "abi": "arm64-v8a",
            "battery_pct": 54,
            "is_charging": False,
            "battery_temp_c": 35.2,
            "thermal_code": 1,
            "thermal_status": "light",
            "ram_avail_mb": 2150.0,
            "ram_total_mb": 7820.0,
            "metered": True,
            "transport": "cellular",
            "webgpu_supported": True,
            "webgpu_f16": True,
            "webgpu_vendor": "arm",
            "webgpu_arch": "valhall",
            "webgpu_device": "mali-g715",
            "webgpu_description": "ARM Mali-G715 Immortalis",
            "webgpu_max_buffer_mb": 256.0,
        }
        plan_weston_on = self._plan(phone_raw, weston=True)
        plan_weston_off = self._plan(phone_raw, weston=False)

        # 5 non-root actions + dynamic gui_off executable flag
        a2p_on = plan_weston_on["app_to_phone"]
        self.assertEqual(len(a2p_on), 5)
        self.assertEqual({a["id"] for a in a2p_on}, EXPECTED_APP_TO_PHONE_IDS)
        gui_on_item = next(a for a in a2p_on if a["id"] == "gui_off")
        self.assertTrue(gui_on_item["executable"])

        a2p_off = plan_weston_off["app_to_phone"]
        gui_off_item = next(a for a in a2p_off if a["id"] == "gui_off")
        self.assertFalse(gui_off_item["executable"])

        # Kloster A_tau(p) / K_phi(p) with deduplicate=False across 6 fixed moves
        kl = plan_weston_on["optimization_kloster"]
        self.assertIsInstance(kl["a_tau"], int)
        self.assertGreaterEqual(kl["a_tau"], 1)
        kloster_raw = kl["kloster"]
        kloster_val = kloster_raw["value"] if isinstance(kloster_raw, dict) else kloster_raw
        self.assertIsInstance(kloster_val, (int, float))
        self.assertGreaterEqual(kloster_val, 0.0)

        autonomy = kl["autonomy"]
        autonomy_state = autonomy.get("decision") if isinstance(autonomy, dict) else autonomy
        self.assertIn(autonomy_state, ("act", "explore", "recalibrate"))

        moves = kl["moves"]
        self.assertEqual(len(moves), 6)
        self.assertEqual({m["id"] for m in moves}, EXPECTED_KLOSTER_MOVES)
        prob_sum = sum(float(m.get("p", m.get("prob", 0.0))) for m in moves)
        self.assertAlmostEqual(prob_sum, 1.0, places=3)

        # Humorous grounded treaty output + WebGPU metadata propagation
        self.assertTrue(plan_weston_on["treaty_title"].strip())
        self.assertTrue(plan_weston_on["witty_dispatch"].strip())
        md = plan_weston_on["treaty_markdown"]
        self.assertTrue(md.strip())
        combined_text = f"{plan_weston_on['treaty_title']}\n{plan_weston_on['witty_dispatch']}\n{md}"
        self.assertRegex(combined_text, r"(?i)nextos")
        self.assertRegex(combined_text, r"(?i)zram|arm64|a55|a78|x1")
        self.assertRegex(combined_text, r"(?i)arm|valhall|mali-g715")
        self.assertNotRegex(combined_text, r"(?i)\badb shell\b|/sys/class/power_supply")

    def test_v2_4_pixel_hardware_sensors_psi_and_persistent_host_state(self) -> None:
        # 1. Validate & normalize v2.4 Pixel hardware sensor fields and reject out-of-range / NUL inputs
        norm = self.sym.normalize_phone_snapshot(
            {
                "source": "android_webview",
                "model": "Pixel 9 Pro",
                "device": "  caiman  ",
                "soc_manufacturer": "  Google  ",
                "soc_model": "  Tensor G4  ",
                "battery_pct": 76,
                "is_charging": False,
                "voltage_mv": 4150,
                "power_mw": 1650.5,
                "thermal_headroom": 0.75,
                "display_hz": 120.0,
                "storage_free_gb": 88.5,
                "storage_total_gb": 128.0,
            }
        )
        self.assertEqual(norm["device"], "caiman")
        self.assertEqual(norm["soc_manufacturer"], "Google")
        self.assertEqual(norm["soc_model"], "Tensor G4")
        self.assertAlmostEqual(float(norm["voltage_mv"]), 4150.0, places=1)
        self.assertAlmostEqual(float(norm["power_mw"]), 1650.5, places=1)
        self.assertAlmostEqual(float(norm["thermal_headroom"]), 0.75, places=2)
        self.assertAlmostEqual(float(norm["display_hz"]), 120.0, places=1)
        self.assertAlmostEqual(float(norm["storage_free_gb"]), 88.5, places=1)
        self.assertAlmostEqual(float(norm["storage_total_gb"]), 128.0, places=1)

        for bad_payload in (
            {"thermal_headroom": -0.1},
            {"power_mw": -5.0},
            {"soc_model": "Tensor\x00G4"},
        ):
            with self.assertRaises(
                self.core.BadRequestError,
                msg=f"Should reject invalid v2.4 field {bad_payload!r}",
            ):
                self.sym.normalize_phone_snapshot(bad_payload)

        # 2. Verify thermal_headroom -> thermal_truce ("0-3"), VM PSI mem_some -> ram_triage ("0-5"), and zen_overclock ("0-7")
        phone_headroom = self.sym.normalize_phone_snapshot(
            {
                "battery_pct": 80,
                "is_charging": False,
                "thermal_code": 1,
                "thermal_headroom": 0.98,
            }
        )
        plan_th = self.sym.compute_symbiosis_plan(phone_headroom, _make_vm_tel(weston=False, ram_pct=40.0))
        self.assertEqual(plan_th["regime"], "thermal_truce")
        self.assertEqual(plan_th["phone_to_app"]["suggested_cage"]["allowed_cpus"], "0-3")

        phone_nominal = self.sym.normalize_phone_snapshot(
            {
                "battery_pct": 82,
                "is_charging": True,
                "thermal_code": 0,
                "low_memory": False,
            }
        )
        vm_psi = _make_vm_tel(weston=False, ram_pct=48.0)
        vm_psi["psi"] = {"mem_some": 14.5}
        plan_psi = self.sym.compute_symbiosis_plan(phone_nominal, vm_psi)
        self.assertEqual(plan_psi["regime"], "ram_triage")
        self.assertEqual(plan_psi["phone_to_app"]["suggested_cage"]["allowed_cpus"], "0-5")

        phone_zen = self.sym.normalize_phone_snapshot(
            {
                "battery_pct": 88,
                "is_charging": True,
                "thermal_code": 0,
                "thermal_headroom": 0.45,
                "low_memory": False,
                "metered": False,
                "webgpu_supported": True,
                "ram_avail_mb": 3200.0,
            }
        )
        plan_zen = self.sym.compute_symbiosis_plan(phone_zen, _make_vm_tel(weston=False, ram_pct=35.0))
        self.assertEqual(plan_zen["regime"], "zen_overclock")
        self.assertEqual(plan_zen["phone_to_app"]["suggested_cage"]["allowed_cpus"], "0-7")

        # 3. Verify pixel_host_state.json persistence, reload when _last_phone_snapshot is None, and clean removal
        with tempfile.TemporaryDirectory(prefix="aza_pixel_host_state_") as tmp_dir:
            data_dir = Path(tmp_dir)
            state_path = data_dir / "pixel_host_state.json"
            with mock.patch.dict(os.environ, {"AZA_DATA_DIR": str(data_dir)}):
                try:
                    _maybe_await(self.sym.clear_phone_snapshot_cache())
                    _maybe_await(self.sym.update_last_phone_snapshot(norm))
                    self.assertTrue(state_path.is_file(), f"Expected persisted {state_path}")

                    # Reset in-memory snapshot to None and verify reload from pixel_host_state.json
                    self.sym._last_phone_snapshot = None
                    reloaded = _maybe_await(self.sym.get_last_phone_snapshot())
                    self.assertIsNotNone(reloaded, "Expected get_last_phone_snapshot() to reload pixel_host_state.json")
                    self.assertEqual(reloaded["device"], "caiman")
                    self.assertEqual(reloaded["soc_model"], "Tensor G4")
                    self.assertEqual(reloaded["battery_pct"], 76)

                    # clear_phone_snapshot_cache() removes pixel_host_state.json and clears memory cache
                    _maybe_await(self.sym.clear_phone_snapshot_cache())
                    self.assertFalse(state_path.exists(), "clear_phone_snapshot_cache() must delete pixel_host_state.json")
                    self.assertIsNone(_maybe_await(self.sym.get_last_phone_snapshot()))
                finally:
                    _maybe_await(self.sym.clear_phone_snapshot_cache())


class TestSymbiosisHygieneAndHooksUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.sym = importlib.import_module("aza_core.symbiosis")
        self.zoe = importlib.import_module("aza_core.zoe_engine")
        self.tmp = tempfile.TemporaryDirectory(prefix="aza_sym_hygiene_")
        self.root = Path(self.tmp.name)
        self.shared_dir = self.root / "shared"
        self.uploads_dir = self.root / "uploads"
        self.apt_dir = self.root / "apt"
        self.shared_dir.mkdir(parents=True)
        self.uploads_dir.mkdir(parents=True)
        self.apt_dir.mkdir(parents=True)

        # Top-level files in shared_dir (depth-1)
        (self.shared_dir / "window_dump_1.xml").write_bytes(b"<hierarchy/>" * 20)  # 240 B
        (self.shared_dir / "window_dump_2.xml").write_bytes(b"<node/>" * 30)  # 210 B
        # Nested directories that MUST NOT be walked recursively
        nested_dcim = self.shared_dir / "DCIM" / "Camera"
        nested_dcim.mkdir(parents=True)
        (nested_dcim / "nested_secret_dump.xml").write_bytes(b"X" * 90_000)
        nested_dl = self.shared_dir / "Download"
        nested_dl.mkdir(parents=True)
        (nested_dl / "nested_blob.bin").write_bytes(b"Y" * 120_000)

        # Uploads & APT cache test fixtures
        (self.uploads_dir / "shot.png").write_bytes(b"\x89PNG" + b"\x00" * 2044)  # 2048 B
        (self.apt_dir / "sample.deb").write_bytes(b"!<arch>\n" + b"Z" * 4088)  # 4096 B

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_hygiene_scan_depth1_isolation_no_delete_and_ttl_cache(self) -> None:
        self.assertGreaterEqual(self.sym.HYGIENE_TTL_SEC, 60.0)
        env_overrides = {
            "AZA_SHARED_DIR": str(self.shared_dir),
            "AZA_UPLOADS_DIR": str(self.uploads_dir),
            "AZA_APT_CACHE_DIR": str(self.apt_dir),
        }
        with mock.patch.dict(os.environ, env_overrides):
            first = _maybe_await(self.sym.run_hygiene_scan(force=True))
            self.assertIsInstance(first, dict)

            # Depth-1 guarantee: nested 90KB + 120KB files MUST NOT be walked or counted
            serialized = json.dumps(first)
            self.assertNotIn("nested_secret_dump.xml", serialized)
            self.assertNotIn("nested_blob.bin", serialized)
            self.assertNotIn("Camera", serialized)
            nums = _collect_numeric_leaves(first)
            self.assertFalse(
                any(n >= 90_000 for n in nums),
                f"Hygiene scan walked nested subdir bytes! nums={nums}",
            )
            # Reclaimable total must reflect top-level XML (450) + APT (4096) = 4546, and uploads = 2048
            self.assertTrue(
                any(n >= 4546 for n in nums),
                f"Expected top-level reclaimable sum >= 4546 in hygiene summary: {first}",
            )
            self.assertIn(2048.0, nums)

            # Non-destructive guarantee: all files untouched
            self.assertTrue((self.shared_dir / "window_dump_1.xml").is_file())
            self.assertTrue((self.shared_dir / "DCIM" / "Camera" / "nested_secret_dump.xml").is_file())
            self.assertTrue((self.uploads_dir / "shot.png").is_file())
            self.assertTrue((self.apt_dir / "sample.deb").is_file())

            # TTL cache hit: adding a new top-level XML does not change cached result until force=True
            (self.shared_dir / "window_dump_3.xml").write_bytes(b"<new/>" * 500)  # 3000 B
            cached = _maybe_await(self.sym.run_hygiene_scan(force=False))
            self.assertTrue(cached.get("cached", True))
            self.assertEqual(
                {k: v for k, v in cached.items() if k != "cached"},
                {k: v for k, v in first.items() if k != "cached"},
            )

            refreshed = _maybe_await(self.sym.run_hygiene_scan(force=True))
            refreshed_nums = _collect_numeric_leaves(refreshed)
            self.assertTrue(
                any(n >= 4546 + 3000 for n in refreshed_nums),
                f"Expected refreshed hygiene summary to include new 3000B dump: {refreshed}",
            )

    def test_gui_action_mocked_never_touches_live_weston(self) -> None:
        mock_fn = mock.AsyncMock(
            return_value={
                "action": "off",
                "output": "Mock GUI off",
                "telemetry": _make_vm_tel(weston=False),
            }
        )
        # Ensure mock works cleanly if run_gui_action is invoked directly via symbiosis helper
        with mock.patch.dict(os.environ, {"AZA_GUI_MOCK": "0"}), mock.patch.object(self.sym, "run_gui_action", mock_fn):
            res = _maybe_await(self.sym.execute_symbiosis_action("gui_off"))
            self.assertEqual(res["action"], "gui_off")
            mock_fn.assert_awaited_once_with("off", active_sessions=0)

    def test_zoe_prompt_host_telemetry_hook(self) -> None:
        async def _run() -> tuple[str, str]:
            with mock.patch.object(self.zoe, "collect_telemetry", mock.AsyncMock(return_value=_make_vm_tel())):
                # Empty snapshot case -> still builds cleanly without error
                with mock.patch.object(self.zoe, "get_last_phone_snapshot", mock.AsyncMock(return_value=None)):
                    p_no_phone = await self.zoe._build_zoe_prompt("Status?", True, "companion", [])
                # Recent Android 16 snapshot case -> appends concise host telemetry line
                recent_snap = self.sym.normalize_phone_snapshot(
                    {
                        "source": "android_webview",
                        "battery_pct": 68,
                        "thermal_status": "light",
                        "thermal_code": 1,
                        "ram_avail_mb": 2048.0,
                        "ram_total_mb": 7820.0,
                        "transport": "wifi",
                        "webgpu_vendor": "arm",
                        "ts": int(time.time() * 1000),
                    }
                )
                with mock.patch.object(self.zoe, "get_last_phone_snapshot", mock.AsyncMock(return_value=recent_snap)):
                    p_with_phone = await self.zoe._build_zoe_prompt("Status?", True, "companion", [])
                return p_no_phone, p_with_phone

        p_no_phone, p_with_phone = asyncio.run(_run())
        self.assertIn("Live NextOS telemetry:", p_no_phone)
        self.assertNotIn("Android 16 host telemetry:", p_no_phone)
        self.assertIn("Android 16 host telemetry:", p_with_phone)
        self.assertIn("68%", p_with_phone)


class TestSymbiosisApiEndToEnd(unittest.TestCase):
    temp_dir: tempfile.TemporaryDirectory[str]
    port: int
    proc: subprocess.Popen[bytes]
    shared_dir: Path
    uploads_dir: Path
    apt_dir: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="aza_sym_api_")
        root = Path(cls.temp_dir.name)
        workspace_dir = root / "workspace"
        data_dir = root / "data"
        poems_dir = root / "poems"
        pictures_dir = root / "pictures"
        cls.shared_dir = root / "shared"
        cls.uploads_dir = root / "uploads"
        cls.apt_dir = root / "apt"
        for d in (
            workspace_dir,
            data_dir,
            poems_dir,
            pictures_dir,
            cls.shared_dir,
            cls.uploads_dir,
            cls.apt_dir,
        ):
            d.mkdir(parents=True)

        (cls.shared_dir / "ui_dump_init.xml").write_bytes(b"<xml/>" * 40)
        (cls.uploads_dir / "clip.png").write_bytes(b"PNG" * 100)
        (cls.apt_dir / "pkg.deb").write_bytes(b"DEB" * 200)

        mock_agy = root / "mock_agy.py"
        mock_agy.write_text("#!/usr/bin/env python3\nimport sys\nprint('ok')\n", encoding="utf-8")
        mock_agy.chmod(0o755)

        cls.port = find_free_port()
        env = os.environ.copy()
        env.update(
            {
                "AZA_HOST": "127.0.0.1",
                "AZA_PORT": str(cls.port),
                "AZA_WORKSPACE_DIR": str(workspace_dir),
                "AZA_DATA_DIR": str(data_dir),
                "AZA_POEMS_DIR": str(poems_dir),
                "AZA_PICTURES_DIR": str(pictures_dir),
                "AZA_SHARED_DIR": str(cls.shared_dir),
                "AZA_UPLOADS_DIR": str(cls.uploads_dir),
                "AZA_APT_CACHE_DIR": str(cls.apt_dir),
                "AZA_AGY_BIN": str(mock_agy),
                "AZA_GUI_MOCK": "1",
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

    def test_get_symbiosis_initial_and_post_validation_400(self) -> None:
        st, _, data = http_json("127.0.0.1", self.port, "GET", "/api/symbiosis")
        self.assertEqual(st, 200)
        self.assertTrue(data["ok"])
        for key in (
            "phone",
            "vm",
            "hygiene",
            "regime",
            "treaty_title",
            "witty_dispatch",
            "phone_to_app",
            "app_to_phone",
            "optimization_kloster",
            "treaty_markdown",
            "timestamp",
        ):
            self.assertIn(key, data)
        self.assertEqual(data["phone"]["source"], "browser_unknown")
        self.assertIn(data["regime"], ALL_SIX_REGIMES)
        self.assertEqual(len(data["optimization_kloster"]["moves"]), 6)

        bad_payloads: list[Any] = [
            [],
            "not-an-object",
            {"phone": []},
            {"phone": {"battery_pct": True}},
            {"phone": {"thermal_code": False}},
            {"phone": {"ram_avail_mb": True}},
            {"phone": {"battery_pct": -1}},
            {"phone": {"battery_pct": 101}},
            {"phone": {"thermal_code": -1}},
            {"phone": {"thermal_code": 7}},
            {"phone": {"battery_temp_c": -25}},
            {"phone": {"battery_temp_c": 95}},
            {"phone": {"ram_avail_mb": -10}},
            {"phone": {"model": "bad\x00model"}},
            {"phone": {"is_charging": "yes"}},
            {"include_hygiene": "true"},
            {"include_hygiene": 1},
            {"apply_action": "rm_rf"},
            {"apply_action": ""},
            {"apply_action": 99},
        ]
        for payload in bad_payloads:
            bad_st, _, err_json = http_json("127.0.0.1", self.port, "POST", "/api/symbiosis", payload=payload)
            self.assertEqual(bad_st, 400, f"Expected 400 for {payload!r}, got {bad_st} ({err_json})")

        # Raw non-finite JSON body (NaN / Infinity) must also return 400
        for raw_bad in (
            b'{"phone": {"battery_temp_c": NaN}}',
            b'{"phone": {"ram_avail_mb": Infinity}}',
        ):
            nan_st, _, _, _ = raw_http_request(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/symbiosis",
                headers={"Content-Type": "application/json"},
                body=raw_bad,
            )
            self.assertEqual(nan_st, 400, f"Expected 400 for raw {raw_bad!r}")

    def test_post_symbiosis_thermal_mock_gui_and_hygiene_refresh(self) -> None:
        # 1. Valid thermal_truce payload + >80 char truncation + WebGPU adapter propagation
        st, _, post_data = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/symbiosis",
            payload={
                "phone": {
                    "source": "android_webview",
                    "model": "Pixel 9 Pro " + ("Q" * 100),
                    "battery_pct": 64,
                    "is_charging": False,
                    "battery_temp_c": 42.6,
                    "thermal_code": 3,
                    "thermal_status": "severe",
                    "ram_avail_mb": 2200.0,
                    "ram_total_mb": 7820.0,
                    "metered": True,
                    "transport": "cellular",
                    "webgpu_supported": True,
                    "webgpu_vendor": "arm",
                    "webgpu_arch": "valhall",
                    "webgpu_description": "ARM Mali Immortalis " + ("G" * 100),
                },
                "include_hygiene": False,
            },
        )
        self.assertEqual(st, 200)
        self.assertTrue(post_data["ok"])
        self.assertEqual(post_data["regime"], "thermal_truce")
        self.assertLessEqual(len(post_data["phone"]["model"]), 80)
        self.assertLessEqual(len(post_data["phone"]["webgpu_description"]), 80)
        self.assertEqual(post_data["phone_to_app"]["canvas_fps_cap"], 0)
        self.assertEqual(post_data["phone_to_app"]["telemetry_poll_ms"], 15000)
        self.assertEqual(post_data["phone_to_app"]["suggested_cage"]["ram_mb"], 48)
        self.assertEqual(post_data["phone_to_app"]["suggested_cage"]["cpu_pct"], 20)
        self.assertEqual(post_data["phone_to_app"]["suggested_cage"]["allowed_cpus"], "0-3")
        self.assertTrue(post_data["phone_to_app"]["block_metered_model_download"])

        # Subsequent GET reflects stored snapshot
        st_get, _, get_data = http_json("127.0.0.1", self.port, "GET", "/api/symbiosis")
        self.assertEqual(st_get, 200)
        self.assertEqual(get_data["regime"], "thermal_truce")
        self.assertEqual(get_data["phone"]["thermal_code"], 3)

        # 2. Mocked GUI actions (AZA_GUI_MOCK=1) never mutate live weston.service
        for action in ("gui_off", "gui_on"):
            st_gui, _, gui_resp = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/symbiosis",
                payload={"apply_action": action},
            )
            self.assertEqual(st_gui, 200)
            self.assertIn("action_result", gui_resp)
            self.assertTrue(gui_resp["action_result"].get("ok", True))

        # 3. Hygiene scan + TTL cache invalidation via apply_action="hygiene_scan"
        st_h1, _, h1_resp = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/symbiosis",
            payload={"include_hygiene": True},
        )
        self.assertEqual(st_h1, 200)
        self.assertIsNotNone(h1_resp["hygiene"])
        h1_nums = _collect_numeric_leaves(h1_resp["hygiene"])

        # Add a 4000-byte top-level XML dump; cached poll with include_hygiene=True should keep TTL cache
        (self.shared_dir / "ui_dump_extra.xml").write_bytes(b"<dump/>" * 572)  # 4004 B
        st_h2, _, h2_resp = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/symbiosis",
            payload={"include_hygiene": True},
        )
        self.assertEqual(st_h2, 200)
        self.assertTrue(h2_resp["hygiene"].get("cached"))
        self.assertEqual(
            {k: v for k, v in h2_resp["hygiene"].items() if k != "cached"},
            {k: v for k, v in h1_resp["hygiene"].items() if k != "cached"},
        )

        # Explicit apply_action="hygiene_scan" invalidates TTL cache and picks up the new 4004B dump
        st_h3, _, h3_resp = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/symbiosis",
            payload={"apply_action": "hygiene_scan"},
        )
        self.assertEqual(st_h3, 200)
        self.assertIn("action_result", h3_resp)
        h3_nums = _collect_numeric_leaves(h3_resp["hygiene"])
        self.assertGreater(max(h3_nums), max(h1_nums))


class TestSymbiosisFrontendAndAndroidContracts(unittest.TestCase):
    def test_main_activity_bridge_and_zero_new_permissions(self) -> None:
        java_src = MAIN_ACTIVITY_PATH.read_text(encoding="utf-8")
        for token in (
            "@JavascriptInterface",
            "getDeviceTelemetry",
            "BatteryManager",
            "PowerManager",
            "ActivityManager",
            "ConnectivityManager",
            "Integer.MIN_VALUE",
            "getCurrentThermalStatus",
            "isPowerSaveMode",
            "isActiveNetworkMetered",
        ):
            self.assertIn(token, java_src, f"MainActivity.java missing required contract token: {token}")

        # Verify zero new Android permissions in AndroidManifest.xml
        tree = ET.parse(MANIFEST_PATH)
        root = tree.getroot()
        android_ns = "{http://schemas.android.com/apk/res/android}"
        perms = {
            elem.attrib.get(f"{android_ns}name", "")
            for elem in root.findall("uses-permission")
        }
        expected_perms = {
            "android.permission.INTERNET",
            "android.permission.ACCESS_NETWORK_STATE",
            "android.permission.RECORD_AUDIO",
            "android.permission.MODIFY_AUDIO_SETTINGS",
            "android.permission.VIBRATE",
        }
        self.assertEqual(perms, expected_perms, f"Unexpected Android permissions delta: {perms ^ expected_perms}")

    def test_frontend_symbiosis_dom_hooks_and_clean_urls(self) -> None:
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        studio_js = (STATIC_DIR / "creative_studio.js").read_text(encoding="utf-8")
        res_js = (STATIC_DIR / "resonance_studio.js").read_text(encoding="utf-8")
        sw_js = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")

        for dom_id in (
            "symbiosis-card",
            "symbiosis-treaty-modal",
            "btn-symbiosis-truce",
            "btn-symbiosis-cage",
            "btn-symbiosis-treaty",
        ):
            self.assertRegex(
                html_text,
                rf"""id\s*=\s*["']{re.escape(dom_id)}["']""",
                f"index.html missing #{dom_id}",
            )

        for tok in (
            "AzaSymbiosis",
            "aza-symbiosis-update",
            "getDeviceTelemetry",
            "/api/symbiosis",
            "visibilitychange",
            "scrollback",
            "symbiosis-regime-badge",
            "symbiosis-treaty-title",
            "symbiosis-treaty-modal",
            "btn-symbiosis-truce",
            "btn-symbiosis-cage",
        ):
            self.assertIn(tok, app_js, f"app.js missing Symbiosis token: {tok}")

        for tok in ("aza-symbiosis-update", "canvas_fps_cap", "PAUSED"):
            self.assertIn(tok, studio_js, f"creative_studio.js missing adaptive FPS token: {tok}")

        for tok in (
            "waveform_skip_frames",
            "block_metered_model_download",
            "neural_backend_policy",
            "requestAdapterInfo",
        ):
            self.assertIn(tok, res_js, f"resonance_studio.js missing adaptive neural/GPU token: {tok}")

        # Zero http:// or https:// literals (except SVG XML namespaces) in app.js & creative_studio.js
        self.assertNotRegex(
            studio_js + app_js,
            r"""https?://(?!www\.w3\.org/(?:2000/svg|1999/xlink))|//cdn\.""",
            "http:// or https:// literals prohibited in creative_studio.js and app.js",
        )

        # sw.js bumped to v10 for NextOS v2.5.0
        self.assertIn('CACHE_NAME = "aza-terminal-v10"', sw_js)

    def test_app_js_consumes_live_symbiosis_backend_schema(self) -> None:
        """Regression test: app.js must read the actual keys emitted by aza_core/symbiosis.py."""
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

        # 1. Hygiene fields emitted by run_hygiene_scan(): shared.xml_dump_count / xml_dump_bytes,
        #    uploads.file_count / total_mb, apt_cache.total_mb
        self.assertTrue(
            bool(re.search(r"xml_dump_count", app_js)),
            "app.js must read hygiene.shared.xml_dump_count",
        )
        self.assertTrue(
            bool(re.search(r"xml_dump_bytes", app_js)),
            "app.js must read hygiene.shared.xml_dump_bytes",
        )
        self.assertTrue(
            bool(re.search(r"file_count", app_js)),
            "app.js must read hygiene.uploads.file_count",
        )
        self.assertTrue(
            bool(re.search(r"apt_cache", app_js)),
            "app.js must read hygiene.apt_cache.total_mb",
        )

        # 2. Kloster value emitted by _compute_kloster_ranking(): kl.kloster.value (or kl.autonomy.kloster_value)
        self.assertTrue(
            bool(re.search(r"kl\.kloster\??\.value|kl\.autonomy\??\.kloster_value", app_js)),
            "app.js must read optimization_kloster.kloster.value (not only local kloster_value)",
        )

        # 3. app_to_phone & kloster moves use `title` in backend JSON (not `label`)
        self.assertTrue(
            bool(re.search(r"\ba\.title\b", app_js)),
            "app.js must read app_to_phone[].title emitted by backend",
        )
        self.assertTrue(
            bool(re.search(r"\bm\.title\b", app_js)),
            "app.js must read optimization_kloster.moves[].title emitted by backend",
        )

        # 4. action_result uses `output` in execute_symbiosis_action()
        self.assertTrue(
            bool(re.search(r"action_result\??\.output", app_js)),
            "app.js must read action_result.output emitted by backend",
        )


if __name__ == "__main__":
    unittest.main()
