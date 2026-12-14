"""
Bidirectional Phone <-> Zoe · AZA Symbiosis Engine & Silicon Peace Treaty.

Pure Python 3.13 stdlib + local aza_core modules. Zero external dependencies.
Strictly grounded in Android 16 SDK APIs (via MainActivity.java / ZoeAndroid),
Browser/WebGPU surfaces, and the sandboxed Debian ARM64 AVF VM (nextos, zram0,
cgroups v2, bbr, weston, /mnt/shared).
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import shlex
import time
from pathlib import Path
from typing import Any, Optional

from . import BadRequestError, get_data_dir, get_workspace_dir
from .creative_breadth import evaluate_candidates
from .telemetry import collect_telemetry, run_gui_action

HYGIENE_TTL_SEC = 60.0
DEFAULT_SNAPSHOT_MAX_AGE_SEC = 600.0
MAX_META_STR_LEN = 80

THERMAL_CODE_TO_STATUS: dict[int, str] = {
    0: "none",
    1: "light",
    2: "moderate",
    3: "severe",
    4: "critical",
    5: "emergency",
    6: "shutdown",
}

VALID_THERMAL_STATUSES = frozenset(
    {"none", "light", "moderate", "severe", "critical", "emergency", "shutdown", "unknown"}
)
VALID_TRANSPORTS = frozenset({"wifi", "cellular", "ethernet", "vpn", "none", "unknown"})
VALID_BATTERY_STATUSES = frozenset({"charging", "discharging", "full", "not_charging", "unknown"})
VALID_PLUGGED = frozenset({"ac", "usb", "wireless", "dock", "none", "unknown"})
VALID_SYMBIOSIS_ACTIONS = frozenset({"gui_off", "gui_on", "hygiene_scan"})

_META_STRING_FIELDS = (
    "source",
    "model",
    "device",
    "hardware",
    "soc_manufacturer",
    "soc_model",
    "abi",
    "webgpu_vendor",
    "webgpu_arch",
    "webgpu_device",
    "webgpu_description",
)
_ENUM_STRING_FIELDS = (
    "battery_status",
    "plugged",
    "thermal_status",
    "transport",
)
_BOOL_FIELDS = (
    "is_charging",
    "power_save_mode",
    "low_memory",
    "metered",
    "validated",
    "webgpu_supported",
    "webgpu_f16",
    "offline_apk",
)

_phone_lock = asyncio.Lock()
_last_phone_snapshot: Optional[dict[str, Any]] = None
_last_phone_mono: float = 0.0
_last_phone_wall: float = 0.0

_hygiene_lock = asyncio.Lock()
_hygiene_cache: dict[str, Any] = {
    "ts": 0.0,
    "key": None,
    "data": None,
}


def default_phone_snapshot() -> dict[str, Any]:
    """Neutral fallback snapshot when no Android/browser telemetry has arrived yet."""
    return {
        "source": "browser_unknown",
        "sdk_int": None,
        "model": None,
        "device": None,
        "hardware": None,
        "soc_manufacturer": None,
        "soc_model": None,
        "abi": None,
        "battery_pct": None,
        "is_charging": None,
        "battery_status": "unknown",
        "plugged": "none",
        "battery_temp_c": None,
        "current_ua": None,
        "voltage_mv": None,
        "power_mw": None,
        "thermal_status": "unknown",
        "thermal_code": None,
        "thermal_headroom": None,
        "power_save_mode": None,
        "display_hz": None,
        "ram_avail_mb": None,
        "ram_total_mb": None,
        "ram_used_pct": None,
        "low_memory": None,
        "threshold_mb": None,
        "storage_free_gb": None,
        "storage_total_gb": None,
        "metered": None,
        "validated": None,
        "transport": "unknown",
        "webgpu_supported": None,
        "webgpu_f16": None,
        "webgpu_vendor": None,
        "webgpu_arch": None,
        "webgpu_device": None,
        "webgpu_description": None,
        "webgpu_max_buffer_mb": None,
        "offline_apk": False,
        "ts": None,
    }


def _validate_str_field(raw: dict[str, Any], field: str) -> Optional[str]:
    if field not in raw or raw[field] is None:
        return None
    val = raw[field]
    if not isinstance(val, str):
        raise BadRequestError(f"Invalid {field}: expected string")
    if "\x00" in val:
        raise BadRequestError(f"Invalid {field}: null byte not allowed")
    cleaned = val.strip()
    if not cleaned:
        return None
    return cleaned[:MAX_META_STR_LEN]


def _validate_bool_field(raw: dict[str, Any], field: str) -> Optional[bool]:
    if field not in raw or raw[field] is None:
        return None
    val = raw[field]
    if not isinstance(val, bool):
        raise BadRequestError(f"Invalid {field}: expected boolean")
    return val


def _validate_finite_num(raw: dict[str, Any], field: str) -> Optional[float]:
    if field not in raw or raw[field] is None:
        return None
    val = raw[field]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise BadRequestError(f"Invalid {field}: expected finite number")
    f = float(val)
    if not math.isfinite(f):
        raise BadRequestError(f"Invalid {field}: must be finite (no NaN/Inf)")
    return f


def _validate_ranged_num(
    raw: dict[str, Any],
    field: str,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    decimals: int = 1,
) -> Optional[float]:
    f = _validate_finite_num(raw, field)
    if f is None:
        return None
    if min_val is not None and f < min_val:
        raise BadRequestError(f"Invalid {field} {f!r}: must be >= {min_val}")
    if max_val is not None and f > max_val:
        raise BadRequestError(f"Invalid {field} {f!r}: must be <= {max_val}")
    return round(f, decimals)


def _validate_clamped_int(
    raw: dict[str, Any],
    field: str,
    min_val: int,
    max_val: int,
) -> Optional[int]:
    f = _validate_finite_num(raw, field)
    if f is None:
        return None
    iv = int(round(f))
    if iv < min_val:
        return min_val
    if iv > max_val:
        return max_val
    return iv


def normalize_phone_snapshot(raw: Any) -> dict[str, Any]:
    """Validate and normalize an Android/WebView/browser phone telemetry payload."""
    if not isinstance(raw, dict):
        raise BadRequestError("phone snapshot must be a JSON object")

    snap = default_phone_snapshot()

    for field in _META_STRING_FIELDS:
        cleaned = _validate_str_field(raw, field)
        if field == "source":
            snap["source"] = cleaned or "browser_unknown"
        else:
            snap[field] = cleaned

    for field in _ENUM_STRING_FIELDS:
        cleaned = _validate_str_field(raw, field)
        norm = cleaned.lower() if cleaned else None
        if field == "thermal_status":
            snap[field] = norm if norm in VALID_THERMAL_STATUSES else "unknown"
        elif field == "transport":
            snap[field] = norm if norm in VALID_TRANSPORTS else "unknown"
        elif field == "battery_status":
            snap[field] = norm if norm in VALID_BATTERY_STATUSES else "unknown"
        elif field == "plugged":
            snap[field] = norm if norm in VALID_PLUGGED else "unknown"

    for field in _BOOL_FIELDS:
        bval = _validate_bool_field(raw, field)
        if field == "offline_apk":
            snap[field] = bool(bval) if bval is not None else False
        else:
            snap[field] = bval

    # Strict ranged numeric fields
    bat_raw = _validate_finite_num(raw, "battery_pct")
    if bat_raw is not None:
        if bat_raw < 0.0 or bat_raw > 100.0:
            raise BadRequestError(f"Invalid battery_pct {bat_raw!r}: must be in [0, 100]")
        snap["battery_pct"] = int(bat_raw) if float(bat_raw).is_integer() else round(bat_raw, 1)

    tc_raw = _validate_finite_num(raw, "thermal_code")
    if tc_raw is not None:
        if not float(tc_raw).is_integer() or tc_raw < 0 or tc_raw > 6:
            raise BadRequestError(f"Invalid thermal_code {tc_raw!r}: must be an integer in [0, 6]")
        tc_int = int(tc_raw)
        snap["thermal_code"] = tc_int
        if snap["thermal_status"] == "unknown":
            snap["thermal_status"] = THERMAL_CODE_TO_STATUS.get(tc_int, "unknown")

    snap["battery_temp_c"] = _validate_ranged_num(raw, "battery_temp_c", -20.0, 90.0, decimals=1)
    snap["power_mw"] = _validate_ranged_num(raw, "power_mw", 0.0, 250000.0, decimals=1)
    snap["thermal_headroom"] = _validate_ranged_num(raw, "thermal_headroom", 0.0, 10.0, decimals=2)
    snap["display_hz"] = _validate_ranged_num(raw, "display_hz", 1.0, 360.0, decimals=1)
    snap["ram_avail_mb"] = _validate_ranged_num(raw, "ram_avail_mb", 0.0, None, decimals=1)
    snap["ram_total_mb"] = _validate_ranged_num(raw, "ram_total_mb", 0.0, None, decimals=1)
    snap["ram_used_pct"] = _validate_ranged_num(raw, "ram_used_pct", 0.0, 100.0, decimals=1)
    snap["threshold_mb"] = _validate_ranged_num(raw, "threshold_mb", 0.0, None, decimals=1)
    snap["storage_free_gb"] = _validate_ranged_num(raw, "storage_free_gb", 0.0, None, decimals=1)
    snap["storage_total_gb"] = _validate_ranged_num(raw, "storage_total_gb", 0.0, None, decimals=1)
    snap["webgpu_max_buffer_mb"] = _validate_ranged_num(raw, "webgpu_max_buffer_mb", 0.0, None, decimals=1)

    if (
        snap["ram_used_pct"] is None
        and snap["ram_avail_mb"] is not None
        and snap["ram_total_mb"] is not None
        and snap["ram_total_mb"] > 0
    ):
        used_pct = (snap["ram_total_mb"] - snap["ram_avail_mb"]) * 100.0 / snap["ram_total_mb"]
        snap["ram_used_pct"] = round(max(0.0, min(100.0, used_pct)), 1)

    # Safely clamped fields
    snap["current_ua"] = _validate_clamped_int(raw, "current_ua", -20_000_000, 20_000_000)
    snap["voltage_mv"] = _validate_clamped_int(raw, "voltage_mv", 0, 25000)
    snap["sdk_int"] = _validate_clamped_int(raw, "sdk_int", 0, 100)
    snap["ts"] = _validate_clamped_int(raw, "ts", 0, 10_000_000_000_000)

    return snap


def _save_pixel_host_state_sync(saved_at: float, snapshot: dict[str, Any]) -> None:
    try:
        state_path = get_data_dir() / "pixel_host_state.json"
        tmp_path = state_path.parent / f".{state_path.name}.tmp.{os.getpid()}.{time.monotonic_ns()}"
        payload = json.dumps(
            {"saved_at": saved_at, "snapshot": snapshot},
            indent=2,
            ensure_ascii=False,
        )
        tmp_path.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o644)
        except OSError:
            pass
        tmp_path.replace(state_path)
    except OSError:
        pass


async def update_last_phone_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Store normalized phone snapshot in bounded in-memory state and persist real host state."""
    global _last_phone_snapshot, _last_phone_mono, _last_phone_wall
    copy_snap = dict(snapshot)
    async with _phone_lock:
        _last_phone_snapshot = copy_snap
        _last_phone_mono = time.monotonic()
        _last_phone_wall = time.time()
        saved_wall = _last_phone_wall
        if copy_snap.get("source") not in (None, "browser_unknown"):
            await asyncio.to_thread(_save_pixel_host_state_sync, saved_wall, dict(copy_snap))
    return dict(copy_snap)


async def get_last_phone_snapshot(
    max_age_sec: float = DEFAULT_SNAPSHOT_MAX_AGE_SEC,
) -> Optional[dict[str, Any]]:
    """Return the last posted phone snapshot if fresher than max_age_sec, else None."""
    global _last_phone_snapshot, _last_phone_mono, _last_phone_wall
    async with _phone_lock:
        if _last_phone_snapshot is None:
            try:
                state_path = get_data_dir() / "pixel_host_state.json"
                if state_path.is_file():
                    raw_disk = json.loads(state_path.read_text(encoding="utf-8"))
                    if isinstance(raw_disk, dict):
                        saved_at = raw_disk.get("saved_at")
                        disk_snap = raw_disk.get("snapshot")
                        if (
                            not isinstance(saved_at, bool)
                            and isinstance(saved_at, (int, float))
                            and math.isfinite(float(saved_at))
                            and isinstance(disk_snap, dict)
                        ):
                            saved_at_f = float(saved_at)
                            now_wall = time.time()
                            if max_age_sec < 0 or (now_wall - saved_at_f) <= max_age_sec:
                                _last_phone_snapshot = normalize_phone_snapshot(disk_snap)
                                _last_phone_wall = saved_at_f
                                _last_phone_mono = time.monotonic() - max(0.0, now_wall - saved_at_f)
            except (OSError, ValueError, TypeError, BadRequestError):
                pass
        if _last_phone_snapshot is None:
            return None
        if max_age_sec >= 0 and (time.monotonic() - _last_phone_mono) > max_age_sec:
            return None
        snap = dict(_last_phone_snapshot)
        snap["_recorded_at"] = _last_phone_wall
        return snap


async def get_current_or_default_phone_snapshot(
    max_age_sec: float = DEFAULT_SNAPSHOT_MAX_AGE_SEC,
) -> dict[str, Any]:
    """Return fresh cached phone snapshot, or neutral browser_unknown defaults."""
    snap = await get_last_phone_snapshot(max_age_sec=max_age_sec)
    if snap is None:
        return default_phone_snapshot()
    snap.pop("_recorded_at", None)
    return snap


def clear_phone_snapshot_cache() -> None:
    """Reset in-memory and persistent snapshot cache (useful for isolated unit tests)."""
    global _last_phone_snapshot, _last_phone_mono, _last_phone_wall
    _last_phone_snapshot = None
    _last_phone_mono = 0.0
    _last_phone_wall = 0.0
    try:
        (get_data_dir() / "pixel_host_state.json").unlink(missing_ok=True)
    except OSError:
        pass


def _resolve_hygiene_paths() -> tuple[Path, Path, Path]:
    shared_dir = Path(os.environ.get("AZA_SHARED_DIR") or "/mnt/shared")
    uploads_dir = Path(os.environ.get("AZA_UPLOADS_DIR") or (get_workspace_dir() / "uploads"))
    apt_dir = Path(os.environ.get("AZA_APT_CACHE_DIR") or "/var/cache/apt")
    return shared_dir, uploads_dir, apt_dir


def get_cached_hygiene() -> Optional[dict[str, Any]]:
    """Return cached hygiene summary for current paths if fresh, without disk/su I/O."""
    key = tuple(str(p) for p in _resolve_hygiene_paths())
    cached = _hygiene_cache.get("data")
    if (
        cached is not None
        and _hygiene_cache.get("key") == key
        and (time.monotonic() - _hygiene_cache.get("ts", 0.0)) < HYGIENE_TTL_SEC
    ):
        copy_data = dict(cached)
        copy_data["cached"] = True
        return copy_data
    return None


def invalidate_hygiene_cache() -> None:
    _hygiene_cache["ts"] = 0.0
    _hygiene_cache["key"] = None
    _hygiene_cache["data"] = None


def _scan_shared_depth1_sync(shared_dir: Path) -> dict[str, Any]:
    """Shallow depth-1 scan of shared_dir; NEVER recurses into Android/DCIM/Pictures/Download."""
    top_dirs: list[str] = []
    xml_files: list[dict[str, Any]] = []
    xml_count = 0
    xml_bytes = 0
    total_top_files = 0

    if not shared_dir.exists():
        return {
            "path": str(shared_dir),
            "accessible": False,
            "top_dirs": [],
            "top_file_count": 0,
            "xml_dump_count": 0,
            "xml_dump_bytes": 0,
            "xml_files": [],
            "error": "directory not found",
        }

    try:
        entries = sorted(shared_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        return {
            "path": str(shared_dir),
            "accessible": False,
            "top_dirs": [],
            "top_file_count": 0,
            "xml_dump_count": 0,
            "xml_dump_bytes": 0,
            "xml_files": [],
            "error": str(exc),
        }

    for entry in entries:
        name = entry.name
        if name.startswith(".") or entry.is_symlink():
            continue
        try:
            if entry.is_dir():
                top_dirs.append(name)
            elif entry.is_file():
                total_top_files += 1
                if name.lower().endswith(".xml"):
                    size = entry.stat().st_size
                    xml_count += 1
                    xml_bytes += size
                    if len(xml_files) < 20:
                        xml_files.append({"name": name, "bytes": size})
        except OSError:
            continue

    return {
        "path": str(shared_dir),
        "accessible": True,
        "top_dirs": top_dirs[:30],
        "top_file_count": total_top_files,
        "xml_dump_count": xml_count,
        "xml_dump_bytes": xml_bytes,
        "xml_files": xml_files,
        "error": None,
    }


async def _scan_shared_depth1(shared_dir: Path) -> dict[str, Any]:
    """
    Scan shared_dir at depth-1 only.
    When running as root against /mnt/shared (virtiofs owned by droid:users),
    execute shallow listing as droid so virtiofs does not raise Operation not supported.
    """
    if os.geteuid() == 0 and str(shared_dir) == "/mnt/shared":
        q_dir = shlex.quote(str(shared_dir))
        py_inline = (
            "import json, os; "
            f"d = {json.dumps(str(shared_dir))}; "
            "dirs, xmls, xml_cnt, xml_bytes, files = [], [], 0, 0, 0; "
            "entries = sorted(os.scandir(d), key=lambda e: e.name.lower()) if os.path.isdir(d) else []; "
            "\nfor e in entries:\n"
            "  if e.name.startswith('.') or e.is_symlink(): continue\n"
            "  try:\n"
            "    if e.is_dir(follow_symlinks=False): dirs.append(e.name)\n"
            "    elif e.is_file(follow_symlinks=False):\n"
            "      files += 1\n"
            "      if e.name.lower().endswith('.xml'):\n"
            "        sz = e.stat(follow_symlinks=False).st_size\n"
            "        xml_cnt += 1\n"
            "        xml_bytes += sz\n"
            "        if len(xmls) < 20: xmls.append({'name': e.name, 'bytes': sz})\n"
            "  except OSError: pass\n"
            "print(json.dumps({'path': d, 'accessible': os.path.isdir(d), 'top_dirs': dirs[:30], "
            "'top_file_count': files, 'xml_dump_count': xml_cnt, 'xml_dump_bytes': xml_bytes, "
            "'xml_files': xmls, 'error': None}))"
        )
        cmd = f"test -d {q_dir} && python3 -c {shlex.quote(py_inline)}"
        proc: Optional[asyncio.subprocess.Process] = None
        try:
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/setpriv",
                "--reuid=droid",
                "--regid=users",
                "--init-groups",
                "/bin/bash",
                "-c",
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            if proc.returncode == 0 and out:
                parsed = json.loads(out.decode("utf-8", errors="replace").strip())
                if isinstance(parsed, dict):
                    return parsed
        except (asyncio.TimeoutError, OSError, json.JSONDecodeError):
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
        except Exception:
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
    return await asyncio.to_thread(_scan_shared_depth1_sync, shared_dir)


def _scan_uploads_sync(uploads_dir: Path) -> dict[str, Any]:
    count = 0
    total_bytes = 0
    if uploads_dir.is_dir():
        try:
            for entry in uploads_dir.iterdir():
                if entry.name.startswith(".") or entry.is_symlink():
                    continue
                try:
                    if entry.is_file():
                        count += 1
                        total_bytes += entry.stat().st_size
                except OSError:
                    continue
        except OSError:
            pass
    return {
        "path": str(uploads_dir),
        "file_count": count,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / 1048576, 2),
    }


def _scan_apt_cache_sync(apt_dir: Path) -> dict[str, Any]:
    total_bytes = 0
    deb_count = 0
    if apt_dir.is_dir():
        try:
            for root, _dirs, files in os.walk(apt_dir, followlinks=False):
                for fname in files:
                    fpath = Path(root) / fname
                    try:
                        if not fpath.is_symlink() and fpath.is_file():
                            sz = fpath.stat().st_size
                            total_bytes += sz
                            if fname.endswith(".deb"):
                                deb_count += 1
                    except OSError:
                        continue
        except OSError:
            pass
    total_mb = round(total_bytes / 1048576, 2)
    return {
        "path": str(apt_dir),
        "deb_count": deb_count,
        "total_bytes": total_bytes,
        "total_mb": total_mb,
        "clean": total_mb <= 5.0,
    }


async def run_hygiene_scan(force: bool = False) -> dict[str, Any]:
    """
    Non-destructive hygiene scan of AZA_SHARED_DIR (depth-1 only), AZA_UPLOADS_DIR,
    and AZA_APT_CACHE_DIR with 60s TTL cache.
    """
    shared_dir, uploads_dir, apt_dir = _resolve_hygiene_paths()
    cache_key = (str(shared_dir), str(uploads_dir), str(apt_dir))

    async with _hygiene_lock:
        now = time.monotonic()
        cached = _hygiene_cache.get("data")
        if (
            not force
            and cached is not None
            and _hygiene_cache.get("key") == cache_key
            and (now - _hygiene_cache.get("ts", 0.0)) < HYGIENE_TTL_SEC
        ):
            copy_data = dict(cached)
            copy_data["cached"] = True
            return copy_data

        shared_info, uploads_info, apt_info = await asyncio.gather(
            _scan_shared_depth1(shared_dir),
            asyncio.to_thread(_scan_uploads_sync, uploads_dir),
            asyncio.to_thread(_scan_apt_cache_sync, apt_dir),
        )

        reclaimable_bytes = int(shared_info.get("xml_dump_bytes", 0)) + int(apt_info.get("total_bytes", 0))
        result = {
            "shared": shared_info,
            "uploads": uploads_info,
            "apt_cache": apt_info,
            "total_reclaimable_bytes": reclaimable_bytes,
            "total_reclaimable_mb": round(reclaimable_bytes / 1048576, 2),
            "scanned_at": time.time(),
            "cached": False,
        }
        _hygiene_cache["ts"] = time.monotonic()
        _hygiene_cache["key"] = cache_key
        _hygiene_cache["data"] = result
        return dict(result)


async def execute_symbiosis_action(action: str, active_sessions: int = 0) -> dict[str, Any]:
    """Execute a whitelisted non-root symbiosis action."""
    if not isinstance(action, str) or "\x00" in action or action not in VALID_SYMBIOSIS_ACTIONS:
        raise BadRequestError(
            f"Invalid apply_action {action!r}: expected one of gui_off, gui_on, hygiene_scan"
        )

    if action == "hygiene_scan":
        hygiene = await run_hygiene_scan(force=True)
        return {
            "action": "hygiene_scan",
            "ok": True,
            "mocked": False,
            "hygiene": hygiene,
            "output": (
                f"Scanned depth-1 shared ({hygiene['shared']['xml_dump_count']} XML dumps), "
                f"uploads ({hygiene['uploads']['file_count']} files), "
                f"apt cache ({hygiene['apt_cache']['total_mb']} MiB)."
            ),
        }

    gui_target = "off" if action == "gui_off" else "on"
    if os.environ.get("AZA_GUI_MOCK") == "1":
        tel = await collect_telemetry(active_sessions=active_sessions)
        tel_copy = dict(tel)
        gui_dict = dict(tel_copy.get("gui") or {})
        gui_dict["weston"] = gui_target == "on"
        gui_dict["pulseaudio"] = gui_target == "on"
        tel_copy["gui"] = gui_dict
        return {
            "action": action,
            "ok": True,
            "mocked": True,
            "output": f"[mock] GUI mode: {'ON' if gui_target == 'on' else 'OFF (headless lean)'}",
            "telemetry": tel_copy,
        }

    res = await run_gui_action(gui_target, active_sessions=active_sessions)
    return {
        "action": action,
        "ok": True,
        "mocked": False,
        "output": res.get("output", ""),
        "telemetry": res.get("telemetry"),
    }


def _classify_regime(phone: dict[str, Any], vm_tel: dict[str, Any]) -> str:
    offline_apk = phone.get("offline_apk") is True
    battery_pct = phone.get("battery_pct")
    is_charging = phone.get("is_charging") is True
    thermal_code = phone.get("thermal_code")
    thermal_headroom = phone.get("thermal_headroom")
    battery_temp_c = phone.get("battery_temp_c")
    power_save_mode = phone.get("power_save_mode") is True
    low_memory = phone.get("low_memory") is True
    ram_avail_mb = phone.get("ram_avail_mb")
    metered = phone.get("metered") is True

    vm_gui = vm_tel.get("gui") or {}
    weston_on = bool(vm_gui.get("weston", False))
    vm_ram = vm_tel.get("ram") or {}
    vm_ram_pct = float(vm_ram.get("pct", 0.0) or 0.0)
    psi_mem_some = float((vm_tel.get("psi") or {}).get("mem_some", 0.0) or 0.0)

    if offline_apk or (battery_pct is not None and battery_pct <= 12 and not is_charging):
        return "standalone_hibernation"
    if (
        (thermal_code is not None and thermal_code >= 3)
        or (battery_temp_c is not None and battery_temp_c >= 41.0)
        or (thermal_headroom is not None and thermal_headroom >= 0.95)
    ):
        return "thermal_truce"
    if power_save_mode or (battery_pct is not None and battery_pct <= 22 and not is_charging):
        return "battery_bunker"
    if (
        low_memory
        or vm_ram_pct >= 82.0
        or psi_mem_some >= 10.0
        or (weston_on and ram_avail_mb is not None and ram_avail_mb < 1400)
    ):
        return "ram_triage"
    if (
        (is_charging or (battery_pct is not None and battery_pct >= 65))
        and (thermal_code is None or thermal_code == 0)
        and (not low_memory)
        and (not weston_on)
        and (not metered)
    ):
        return "zen_overclock"
    return "balanced_treaty"


def _build_phone_to_app(regime: str, phone: dict[str, Any]) -> dict[str, Any]:
    thermal_code = phone.get("thermal_code")
    thermal_headroom = phone.get("thermal_headroom")
    power_save_mode = phone.get("power_save_mode") is True
    battery_pct = phone.get("battery_pct")
    is_charging = phone.get("is_charging") is True
    low_memory = phone.get("low_memory") is True
    webgpu_supported = phone.get("webgpu_supported") is True
    ram_avail_mb = phone.get("ram_avail_mb")
    metered = phone.get("metered") is True

    poll_map = {
        "zen_overclock": 4000,
        "balanced_treaty": 4000,
        "ram_triage": 8000,
        "battery_bunker": 10000,
        "thermal_truce": 15000,
        "standalone_hibernation": 15000,
    }
    fps_map = {
        "zen_overclock": 60,
        "balanced_treaty": 30,
        "ram_triage": 30,
        "battery_bunker": 15,
        "thermal_truce": 0,
        "standalone_hibernation": 0,
    }
    scrollback_map = {
        "zen_overclock": 5000,
        "balanced_treaty": 5000,
        "ram_triage": 2000,
        "battery_bunker": 2000,
        "thermal_truce": 1000,
        "standalone_hibernation": 1000,
    }
    breadth_map = {
        "zen_overclock": {"k": 8, "effort": "high", "tau": 0.15},
        "balanced_treaty": {"k": 5, "effort": "medium", "tau": 0.15},
        "ram_triage": {"k": 4, "effort": "low", "tau": 0.20},
        "battery_bunker": {"k": 3, "effort": "low", "tau": 0.20},
        "thermal_truce": {"k": 3, "effort": "low", "tau": 0.20},
        "standalone_hibernation": {"k": 3, "effort": "low", "tau": 0.20},
    }
    cage_map = {
        "zen_overclock": {"ram_mb": 256, "cpu_pct": 100, "allowed_cpus": "0-7"},
        "balanced_treaty": {"ram_mb": 128, "cpu_pct": 65, "allowed_cpus": "0-5"},
        "ram_triage": {"ram_mb": 48, "cpu_pct": 50, "allowed_cpus": "0-5"},
        "battery_bunker": {"ram_mb": 64, "cpu_pct": 35, "allowed_cpus": "0-3"},
        "thermal_truce": {"ram_mb": 48, "cpu_pct": 20, "allowed_cpus": "0-3"},
        "standalone_hibernation": {"ram_mb": 48, "cpu_pct": 20, "allowed_cpus": "0-3"},
    }

    canvas_fps = fps_map[regime]
    if canvas_fps >= 60:
        skip_frames = 0
    elif canvas_fps >= 30:
        skip_frames = 1
    else:
        skip_frames = 3

    if (
        (thermal_code is not None and thermal_code >= 3)
        or (thermal_headroom is not None and thermal_headroom >= 0.95)
        or power_save_mode
        or (battery_pct is not None and battery_pct <= 15 and not is_charging)
        or low_memory
    ):
        neural_policy = "heuristic_only"
    elif (
        (thermal_code is not None and thermal_code >= 1)
        or (not webgpu_supported)
        or (ram_avail_mb is not None and ram_avail_mb < 1600)
    ):
        neural_policy = "wasm"
    else:
        neural_policy = "webgpu"

    return {
        "telemetry_poll_ms": poll_map[regime],
        "canvas_fps_cap": canvas_fps,
        "waveform_skip_frames": skip_frames,
        "xterm_scrollback": scrollback_map[regime],
        "neural_backend_policy": neural_policy,
        "block_metered_model_download": bool(metered),
        "breadth_budget": dict(breadth_map[regime]),
        "suggested_cage": dict(cage_map[regime]),
    }


def _build_app_to_phone(
    regime: str,
    phone: dict[str, Any],
    vm_tel: dict[str, Any],
    phone_to_app: dict[str, Any],
    hygiene: Optional[dict[str, Any]],
) -> list[dict[str, Any]]:
    weston_on = bool((vm_tel.get("gui") or {}).get("weston", False))
    tcp_cc = str((vm_tel.get("tuning") or {}).get("tcp_cc", "bbr"))
    zram_label = str((vm_tel.get("zram") or {}).get("label", "zstd"))
    cage = phone_to_app["suggested_cage"]
    metered = phone.get("metered") is True
    offline_apk = phone.get("offline_apk") is True

    if hygiene is not None:
        xml_cnt = int((hygiene.get("shared") or {}).get("xml_dump_count", 0))
        xml_kb = round(int((hygiene.get("shared") or {}).get("xml_dump_bytes", 0)) / 1024, 1)
        up_cnt = int((hygiene.get("uploads") or {}).get("file_count", 0))
        apt_mb = float((hygiene.get("apt_cache") or {}).get("total_mb", 0.0))
        hygiene_impact = (
            f"Found {xml_cnt} top-level /mnt/shared/*.xml dump(s) ({xml_kb} KiB), "
            f"{up_cnt} upload(s) in /home/droid/uploads, apt cache {apt_mb} MiB"
        )
    else:
        hygiene_impact = (
            "Shallow depth-1 scan of /mnt/shared (*.xml UI dumps), /home/droid/uploads, "
            "and /var/cache/apt without touching DCIM/Pictures/Download"
        )

    return [
        {
            "id": "gui_off",
            "title": "GUI Headless Reclaim",
            "command": "nextos gui off",
            "api_action": "gui_off",
            "executable": weston_on,
            "active": not weston_on,
            "impact": "~140–165 MiB VM RAM freed (stops weston, sommelier, pulseaudio)",
            "detail": (
                "Weston is currently awake inside the AVF VM; sending it to bed cuts OS PSS "
                "dramatically so Android keeps more WebView/app RAM."
                if weston_on
                else "Headless lean already active — zero Weston/PulseAudio RAM tax on the Android host."
            ),
        },
        {
            "id": "cage_offload",
            "title": "Cgroup v2 + ZRAM Cage Offload",
            "command": f"nextos cage {cage['ram_mb']} {cage['cpu_pct']} -- python3 -c '...'",
            "api_action": None,
            "executable": True,
            "active": regime in ("ram_triage", "battery_bunker", "thermal_truce"),
            "impact": (
                f"Bounds burst compute to {cage['ram_mb']} MiB + {cage['cpu_pct']}% CPU "
                f"via cgroups v2 & zram0 ({zram_label})"
            ),
            "detail": (
                "Runs heavy analysis inside systemd-run MemoryMax/CPUQuota instead of letting "
                "WebView JS/WebGPU thrash the shared 4x A55 + 2x A78 + 2x X1 SoC."
            ),
        },
        {
            "id": "bbr_gzip_etags",
            "title": "BBR + Gzip + ETag + Metered Radio Diet",
            "command": "GET /vendor/* (ETag/304 + gzip-6) · tcp=" + tcp_cc,
            "api_action": None,
            "executable": False,
            "active": (tcp_cc == "bbr") or metered,
            "impact": (
                "Blocks ~118 MiB ONNX neural model download on metered cellular + keeps loopback/radio lean"
                if metered
                else "tcp=bbr pacing + gzip level 6 + ETag/304 + sw.js aza-terminal-v6 precache active"
            ),
            "detail": (
                "Pre-compressed static cache and service worker precache minimize radio wakeups; "
                "metered flag guards HuggingFace ONNX pulls."
            ),
        },
        {
            "id": "hygiene_scan",
            "title": "Shared Storage & Upload Hygiene",
            "command": "POST /api/symbiosis {\"apply_action\": \"hygiene_scan\"}",
            "api_action": "hygiene_scan",
            "executable": True,
            "active": hygiene is not None,
            "impact": hygiene_impact,
            "detail": (
                "Non-destructive depth-1 inventory (runs /mnt/shared listing as droid when root) "
                "to spot stale UI XML dumps and cache bloat with zero auto-deletion."
            ),
        },
        {
            "id": "standalone_hibernation",
            "title": "Standalone Offline Hibernation",
            "command": "zoe.local/?offline_apk=1 (SharedPreferences sync)",
            "api_action": None,
            "executable": True,
            "active": offline_apk or regime == "standalone_hibernation",
            "impact": "Allows shutting down the Debian AVF VM completely on low battery / Airplane Mode",
            "detail": (
                "Bundles static UI inside ZoeAZA.apk and buffers poems/notes in SharedPreferences "
                "(aza_offline_poems_v1, aza_offline_notes_v1) for automatic sync when VM returns."
            ),
        },
    ]


def _compute_kloster_ranking(
    regime: str,
    phone: dict[str, Any],
    vm_tel: dict[str, Any],
) -> dict[str, Any]:
    thermal_code = phone.get("thermal_code")
    battery_temp_c = phone.get("battery_temp_c")
    battery_pct = phone.get("battery_pct")
    is_charging = phone.get("is_charging") is True
    power_save = phone.get("power_save_mode") is True
    low_memory = phone.get("low_memory") is True
    ram_avail_mb = phone.get("ram_avail_mb")
    metered = phone.get("metered") is True
    offline_apk = phone.get("offline_apk") is True
    weston_on = bool((vm_tel.get("gui") or {}).get("weston", False))
    vm_ram_pct = float((vm_tel.get("ram") or {}).get("pct", 0.0) or 0.0)

    thermal_p = 0.0
    if thermal_code is not None:
        thermal_p = max(thermal_p, thermal_code / 6.0)
    if battery_temp_c is not None:
        thermal_p = max(thermal_p, min(1.0, max(0.0, (battery_temp_c - 32.0) / 14.0)))

    battery_p = 0.0
    if not is_charging and battery_pct is not None:
        battery_p = min(1.0, max(0.0, (35.0 - battery_pct) / 35.0))
    if power_save:
        battery_p = max(battery_p, 0.55)
    if battery_pct is not None and battery_pct <= 12 and not is_charging:
        battery_p = 1.0

    host_ram_p = 0.75 if low_memory else (
        min(1.0, max(0.0, (1800.0 - ram_avail_mb) / 1800.0)) if ram_avail_mb is not None else 0.15
    )
    vm_ram_p = min(1.0, max(0.0, (vm_ram_pct - 45.0) / 55.0))
    weston_p = 1.0 if weston_on else 0.05
    metered_p = 0.85 if metered else 0.05

    max_pressure = max(thermal_p, battery_p, host_ram_p, vm_ram_p, 0.75 if weston_on else 0.0, 0.85 if offline_apk else 0.0)
    calm_p = max(0.05, 1.0 - max_pressure)

    raw_moves = [
        {
            "id": "gui_off",
            "angle": "gui-reclaim",
            "title": "GUI Off (nextos gui off)",
            "text": "Stop weston, sommelier, and pulseaudio inside the VM to reclaim ~140-165 MiB RAM.",
            "raw_weight": round(
                (0.05 + 0.95 * weston_p + 0.55 * host_ram_p + 0.45 * vm_ram_p)
                if weston_on
                else (0.04 + 0.10 * vm_ram_p),
                6,
            ),
        },
        {
            "id": "cage_throttle",
            "angle": "cgroup-cage",
            "title": "Cgroup Cage Throttle (nextos cage)",
            "text": "Bound VM compute bursts with cgroups v2 MemoryMax + CPUQuota across 4x A55 + 2x A78 + 2x X1.",
            "raw_weight": round(0.14 + 0.85 * thermal_p + 0.55 * vm_ram_p + 0.25 * battery_p, 6),
        },
        {
            "id": "wasm_or_heuristic",
            "angle": "neural-stepdown",
            "title": "Neural Step-Down (WASM / Heuristic)",
            "text": "Switch Resonance model execution from WebGPU to WASM/heuristic and guard metered ONNX pulls.",
            "raw_weight": round(0.12 + 0.80 * thermal_p + 0.50 * metered_p + 0.35 * host_ram_p + 0.25 * battery_p, 6),
        },
        {
            "id": "poll_backoff",
            "angle": "poll-pacing",
            "title": "Telemetry & Canvas Backoff",
            "text": "Stretch telemetry polling to 8-15s and cap/pause Lab Canvas FPS to cool OLED & WebView threads.",
            "raw_weight": round(0.12 + 0.72 * battery_p + 0.60 * thermal_p + 0.25 * metered_p, 6),
        },
        {
            "id": "offline_hibernate",
            "angle": "standalone-zoe",
            "title": "Standalone Offline Hibernation (zoe.local)",
            "text": "Retire to bundled APK assets + SharedPreferences so the Debian AVF VM can sleep cleanly.",
            "raw_weight": round(
                0.03 + (1.25 if offline_apk else 0.0) + 0.95 * (battery_p ** 1.3) + 0.30 * thermal_p,
                6,
            ),
        },
        {
            "id": "steady_cruise",
            "angle": "zen-cruise",
            "title": "Steady Cruise (60 FPS + Full Breadth)",
            "text": "Keep 4s telemetry cadence, 60 FPS Lab Canvas, and full k=8 breadth when thermals & power allow.",
            "raw_weight": round(0.10 + 1.45 * calm_p + (0.45 if regime == "zen_overclock" else 0.0), 6),
        },
    ]

    evaluated = evaluate_candidates(
        raw_moves,
        tau=0.15,
        seed_prompt=f"symbiosis {regime}",
        lens="alchemist",
        deduplicate=False,
        phi_name="shannon",
    )

    kloster = evaluated["kloster"]
    autonomy = kloster["autonomy"]
    moves = [
        {
            "id": c["id"],
            "title": c["title"],
            "text": c["text"],
            "p": round(float(c["p"]), 4),
            "survived": bool(c["survived"]),
            "status": c["status"],
            "poetic_leap": int(c["poetic_leap"]),
        }
        for c in evaluated["candidates"]
    ]

    return {
        "tau": 0.15,
        "phi": "shannon",
        "a_tau": int(evaluated["metrics"]["a_tau"]),
        "kloster": {
            "value": round(float(kloster["value"]), 6),
            "normalized": round(float(autonomy["kloster_normalized"]), 6),
            "kernels": {k: round(float(v), 6) for k, v in kloster["kernels"].items()},
        },
        "autonomy": autonomy,
        "top_move": moves[0] if moves else None,
        "moves": moves,
    }


def _build_narrative(
    regime: str,
    phone: dict[str, Any],
    vm_tel: dict[str, Any],
    phone_to_app: dict[str, Any],
    kloster_res: dict[str, Any],
    hygiene: Optional[dict[str, Any]],
) -> tuple[str, str, str]:
    vm_ram = vm_tel.get("ram") or {}
    vm_used = vm_ram.get("used_mb", "?")
    vm_total = vm_ram.get("total_mb", "?")
    vm_pct = vm_ram.get("pct", "?")
    os_pss = vm_ram.get("os_pss_mb", "?")
    zram_label = (vm_tel.get("zram") or {}).get("label", "zram0 zstd")
    tcp_cc = (vm_tel.get("tuning") or {}).get("tcp_cc", "bbr")
    weston_on = bool((vm_tel.get("gui") or {}).get("weston", False))

    bat_str = f"{phone['battery_pct']}%" if phone.get("battery_pct") is not None else "unknown%"
    temp_str = f"{phone['battery_temp_c']}°C" if phone.get("battery_temp_c") is not None else "unknown °C"
    therm_str = phone.get("thermal_status") or "unknown"
    net_str = (
        f"{phone.get('transport') or 'unknown'} "
        f"({'metered' if phone.get('metered') else ('unmetered' if phone.get('metered') is False else 'unknown')})"
    )
    host_ram_str = (
        f"{phone['ram_avail_mb']}/{phone['ram_total_mb']} MiB free"
        if phone.get("ram_avail_mb") is not None and phone.get("ram_total_mb") is not None
        else "host RAM unreported"
    )

    gpu_bits = [
        str(phone[k])
        for k in ("webgpu_vendor", "webgpu_arch", "webgpu_device", "webgpu_description")
        if phone.get(k)
    ]
    if gpu_bits:
        gpu_str = " / ".join(dict.fromkeys(gpu_bits))
        if phone.get("webgpu_f16"):
            gpu_str += " (shader-f16)"
    elif phone.get("webgpu_supported"):
        gpu_str = "WebGPU adapter active"
    else:
        gpu_str = "WebGPU unavailable (WASM/heuristic)"

    cage = phone_to_app["suggested_cage"]
    top_move = kloster_res.get("top_move") or {}
    top_title = top_move.get("title", "Steady Cruise")
    top_p = top_move.get("p", 0.0)

    titles = {
        "zen_overclock": "The Zen Overclock Accord (Full Sail, Zero Friction)",
        "balanced_treaty": "The Silicon Peace Treaty (Pocket Equilibrium)",
        "ram_triage": "The Weston Eviction & RAM Triage Armistice",
        "battery_bunker": "The 22% Battery Bunker Rationing Pact",
        "thermal_truce": "The Thermal Truce (41°C Pocket Ceasefire)",
        "standalone_hibernation": "The Standalone Zoe Hibernation Protocol",
    }
    treaty_title = titles.get(regime, "The Silicon Peace Treaty")

    if regime == "thermal_truce":
        witty_dispatch = (
            f"Pocket radiator alert ({temp_str}, thermal={therm_str}, battery={bat_str}): "
            f"Lab Canvas paused (0 FPS), polling backed off to {phone_to_app['telemetry_poll_ms']}ms, "
            f"and heavy Python/C bursts caged to {cage['ram_mb']} MiB / {cage['cpu_pct']}% CPU."
        )
    elif regime == "standalone_hibernation":
        witty_dispatch = (
            f"Emergency bunker mode (battery={bat_str}, offline_apk={phone.get('offline_apk')}): "
            "Zoe retreats to bundled zoe.local SharedPreferences so you can close the Debian AVF VM cleanly."
        )
    elif regime == "ram_triage":
        weston_note = (
            "Weston is currently squatting in VM RAM — run `nextos gui off` to reclaim ~140-165 MiB! "
            if weston_on
            else ""
        )
        witty_dispatch = (
            f"Memory diplomat dispatched ({host_ram_str}; VM RAM {vm_pct}%, OS PSS {os_pss} MiB). "
            f"{weston_note}Caging bursts to {cage['ram_mb']} MiB via zram0 ({zram_label})."
        )
    elif regime == "battery_bunker":
        witty_dispatch = (
            f"Rationing joules at {bat_str} (power_save={phone.get('power_save_mode')}): "
            f"Lab Canvas throttled to 15 FPS, scrollback trimmed to {phone_to_app['xterm_scrollback']} lines, "
            f"and neural inference locked to {phone_to_app['neural_backend_policy']}."
        )
    elif regime == "zen_overclock":
        witty_dispatch = (
            f"Abundance treaty signed ({bat_str}, {temp_str}, headless VM at {os_pss} MiB OS PSS): "
            f"60 FPS Lab shaders unlocked, 4000ms heartbeat, and {gpu_str} ready for WebGPU."
        )
    else:
        weston_hint = (
            "Tip: Weston GUI is running; `nextos gui off` reclaims ~140-165 MiB immediately. "
            if weston_on
            else "Headless VM lean is active; "
        )
        witty_dispatch = (
            f"Two roommates, one 8-core ARM64 SoC (4x A55 + 2x A78 + 2x X1). "
            f"{weston_hint}Kloster K_shannon favors {top_title} (p={top_p:.2f})."
        )

    hygiene_line = "- **Hygiene Scan**: not run yet (`POST /api/symbiosis {\"apply_action\":\"hygiene_scan\"}` for depth-1 `/mnt/shared`, uploads, and apt cache check)."
    if hygiene is not None:
        sh = hygiene.get("shared") or {}
        up = hygiene.get("uploads") or {}
        ap = hygiene.get("apt_cache") or {}
        hygiene_line = (
            f"- **Hygiene Scan**: `/mnt/shared` depth-1 has {sh.get('xml_dump_count', 0)} XML dump(s) "
            f"({round(int(sh.get('xml_dump_bytes', 0)) / 1024, 1)} KiB), "
            f"`uploads` has {up.get('file_count', 0)} file(s) ({up.get('total_mb', 0)} MiB), "
            f"`/var/cache/apt` is {ap.get('total_mb', 0)} MiB."
        )

    treaty_markdown = "\n".join(
        [
            f"# {treaty_title}",
            "",
            f"**Active Regime**: `{regime}` · **Autonomy Gate**: `{kloster_res['autonomy']['decision'].upper()}` "
            f"(A_tau={kloster_res['a_tau']}, K_shannon={kloster_res['kloster']['value']:.3f})",
            "",
            "## Signatories & Real Telemetry",
            f"- **Party A (Android 16 Host)**: battery `{bat_str}` ({phone.get('battery_status')}, {temp_str}), "
            f"thermal `{therm_str}`, RAM `{host_ram_str}`, net `{net_str}`, WebGPU `{gpu_str}`.",
            f"- **Party B (Debian ARM64 AVF VM)**: SoC `4x A55 + 2x A78 + 2x X1`, RAM `{vm_used}/{vm_total} MiB ({vm_pct}%)`, "
            f"OS PSS `{os_pss} MiB`, `zram0` `{zram_label}`, `tcp={tcp_cc}`, Weston `{'ON' if weston_on else 'OFF'}`.",
            "",
            "## Article I — Phone -> Zoe · AZA Directives",
            f"- Telemetry heartbeat: `{phone_to_app['telemetry_poll_ms']} ms` | xterm scrollback: `{phone_to_app['xterm_scrollback']}` lines",
            f"- Lab Canvas cap: `{phone_to_app['canvas_fps_cap']} FPS` | Resonance waveform skip: `{phone_to_app['waveform_skip_frames']}` frame(s)",
            f"- Neural backend: `{phone_to_app['neural_backend_policy']}` | Metered ONNX guard: `{phone_to_app['block_metered_model_download']}`",
            f"- Breadth budget: `k={phone_to_app['breadth_budget']['k']}`, `effort={phone_to_app['breadth_budget']['effort']}`, `tau={phone_to_app['breadth_budget']['tau']}`",
            "",
            "## Article II — Zoe · AZA -> Android 16 Host Obligations (Non-Root)",
            f"- **Headless RAM Reclaim**: `nextos gui off` (~140-165 MiB freed when Weston is active)",
            f"- **Cgroup Cage Offload**: `nextos cage {cage['ram_mb']} {cage['cpu_pct']} -- <command>` (MemoryMax + CPUQuota)",
            f"- **Radio & Cache Diet**: `tcp={tcp_cc}` + gzip level 6 + `ETag`/`304` + `sw.js` `aza-terminal-v6`",
            hygiene_line,
            "- **Offline Hibernation**: `zoe.local` bundled WebView + `SharedPreferences` (`aza_offline_poems_v1`, `aza_offline_notes_v1`)",
            "",
            "## Article III — Kloster Action Ranking",
            *[
                f"- `{m['id']}` — p=`{m['p']:.3f}` ({'SURVIVES' if m['survived'] else 'pruned'}): {m['title']}"
                for m in kloster_res["moves"]
            ],
        ]
    )

    return treaty_title, witty_dispatch, treaty_markdown


def compute_symbiosis_plan(
    phone: Optional[dict[str, Any]],
    vm_tel: Optional[dict[str, Any]],
    hygiene: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Compute the full bidirectional symbiosis plan from phone + VM + optional hygiene telemetry."""
    phone_norm = dict(phone) if isinstance(phone, dict) else default_phone_snapshot()
    vm_dict = dict(vm_tel) if isinstance(vm_tel, dict) else {}

    regime = _classify_regime(phone_norm, vm_dict)
    phone_to_app = _build_phone_to_app(regime, phone_norm)
    app_to_phone = _build_app_to_phone(regime, phone_norm, vm_dict, phone_to_app, hygiene)
    kloster_res = _compute_kloster_ranking(regime, phone_norm, vm_dict)
    treaty_title, witty_dispatch, treaty_markdown = _build_narrative(
        regime, phone_norm, vm_dict, phone_to_app, kloster_res, hygiene
    )

    return {
        "phone": phone_norm,
        "vm": vm_dict,
        "hygiene": hygiene,
        "regime": regime,
        "treaty_title": treaty_title,
        "witty_dispatch": witty_dispatch,
        "phone_to_app": phone_to_app,
        "app_to_phone": app_to_phone,
        "optimization_kloster": kloster_res,
        "treaty_markdown": treaty_markdown,
        "timestamp": time.time(),
    }


__all__ = [
    "DEFAULT_SNAPSHOT_MAX_AGE_SEC",
    "HYGIENE_TTL_SEC",
    "VALID_SYMBIOSIS_ACTIONS",
    "clear_phone_snapshot_cache",
    "compute_symbiosis_plan",
    "default_phone_snapshot",
    "execute_symbiosis_action",
    "get_cached_hygiene",
    "get_current_or_default_phone_snapshot",
    "get_last_phone_snapshot",
    "invalidate_hygiene_cache",
    "normalize_phone_snapshot",
    "run_hygiene_scan",
    "update_last_phone_snapshot",
]
