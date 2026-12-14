"""
On-Device Hardware Gauntlet & Self-Test Report Store — pure Python 3.13 stdlib.

Validates structured hardware gauntlet reports, computes authoritative summary
counts server-side, and persists the rolling last 20 reports atomically to
`<AZA_DATA_DIR>/selftest_reports.json` with asyncio locking.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import math
import os
import pwd
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from . import BadRequestError, get_data_dir
from .symbiosis import normalize_phone_snapshot

MAX_SELFTEST_BODY_BYTES = 64 * 1024  # 65536 bytes
MAX_SELFTEST_CHECKS = 32
MAX_SELFTEST_REPORTS = 20
MAX_SELFTEST_NESTING_DEPTH = 64
ALLOWED_SELFTEST_STATUSES = frozenset({"pass", "warn", "fail", "skip"})
SELFTEST_FILENAME = "selftest_reports.json"

_selftest_lock = asyncio.Lock()


def get_selftest_path() -> Path:
    return get_data_dir() / SELFTEST_FILENAME


def _chown_droid_best_effort(target: Path) -> None:
    if os.geteuid() != 0:
        return
    try:
        pw = pwd.getpwnam("droid")
        os.chown(target, pw.pw_uid, pw.pw_gid)
    except (KeyError, OSError):
        pass


def _reject_null_bytes_and_non_finite(obj: Any, path: str = "payload") -> None:
    stack: list[tuple[Any, str, int]] = [(obj, path, 0)]
    while stack:
        cur, cur_path, depth = stack.pop()
        if depth > MAX_SELFTEST_NESTING_DEPTH:
            raise BadRequestError(f"Invalid payload: nesting exceeds {MAX_SELFTEST_NESTING_DEPTH} levels at {cur_path}")
        if isinstance(cur, str):
            if "\x00" in cur:
                raise BadRequestError(f"Null byte not allowed in {cur_path}")
        elif isinstance(cur, float):
            if not math.isfinite(cur):
                raise BadRequestError(f"Non-finite float not allowed in {cur_path}")
        elif isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(k, str) and "\x00" in k:
                    raise BadRequestError(f"Null byte not allowed in key at {cur_path}")
                stack.append((v, f"{cur_path}.{k}", depth + 1))
        elif isinstance(cur, (list, tuple)):
            for idx, item in enumerate(cur):
                stack.append((item, f"{cur_path}[{idx}]", depth + 1))


def _validate_optional_str(
    raw: dict[str, Any],
    field: str,
    *,
    default: str,
    max_len: int,
    fallback_on_empty: bool = False,
) -> str:
    if field not in raw or raw[field] is None:
        return default
    val = raw[field]
    if not isinstance(val, str):
        raise BadRequestError(f"Invalid {field}: expected string")
    if "\x00" in val:
        raise BadRequestError(f"Invalid {field}: null byte not allowed")
    cleaned = val.strip()[:max_len]
    if not cleaned and fallback_on_empty:
        return default
    return cleaned


def _validate_non_negative_num(val: Any, field: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise BadRequestError(f"Invalid {field}: expected finite non-negative number")
    f = float(val)
    if not math.isfinite(f) or f < 0.0:
        raise BadRequestError(f"Invalid {field}: must be finite and >= 0")
    rounded = round(f, 2)
    if rounded == 0.0:
        return 0.0
    return rounded


def validate_selftest_report(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise BadRequestError("Selftest report must be a JSON object")

    _reject_null_bytes_and_non_finite(raw)

    mode = _validate_optional_str(
        raw, "mode", default="interactive", max_len=40, fallback_on_empty=True
    )
    app_version = _validate_optional_str(
        raw, "app_version", default="2.5.0", max_len=32, fallback_on_empty=True
    )
    user_agent = _validate_optional_str(
        raw, "user_agent", default="", max_len=256, fallback_on_empty=False
    )

    raw_phone = raw.get("phone_telemetry")
    if raw_phone is None:
        phone_telemetry: Optional[dict[str, Any]] = None
    else:
        if not isinstance(raw_phone, dict):
            raise BadRequestError("Invalid phone_telemetry: expected JSON object or null")
        phone_telemetry = normalize_phone_snapshot(raw_phone)

    raw_results = raw.get("results")
    if not isinstance(raw_results, list) or not raw_results:
        raise BadRequestError("results must be a non-empty list")
    if len(raw_results) > MAX_SELFTEST_CHECKS:
        raise BadRequestError(f"results exceeds maximum of {MAX_SELFTEST_CHECKS} checks")

    validated_results: list[dict[str, Any]] = []
    counts = {"pass": 0, "warn": 0, "fail": 0, "skip": 0}

    for idx, item in enumerate(raw_results):
        if not isinstance(item, dict):
            raise BadRequestError(f"results[{idx}] must be a JSON object")

        raw_id = item.get("id")
        if not isinstance(raw_id, str):
            raise BadRequestError(f"results[{idx}].id must be a non-empty string")
        check_id = raw_id.strip()[:64]
        if not check_id:
            raise BadRequestError(f"results[{idx}].id must not be empty")

        check_name = _validate_optional_str(
            item, "name", default=check_id, max_len=120, fallback_on_empty=True
        )

        raw_status = item.get("status")
        if not isinstance(raw_status, str):
            raise BadRequestError(f"results[{idx}].status must be a string")
        status = raw_status.strip().lower()
        if status not in ALLOWED_SELFTEST_STATUSES:
            raise BadRequestError(
                f"Invalid results[{idx}].status {status!r}: expected one of pass, warn, fail, skip"
            )

        detail = _validate_optional_str(
            item, "detail", default="", max_len=512, fallback_on_empty=False
        )

        raw_ms = item.get("ms")
        ms = 0.0 if raw_ms is None else _validate_non_negative_num(raw_ms, f"results[{idx}].ms")

        counts[status] += 1
        validated_results.append(
            {
                "id": check_id,
                "name": check_name,
                "status": status,
                "detail": detail,
                "ms": ms,
            }
        )

    raw_duration = raw.get("duration_ms")
    if raw_duration is None:
        duration_ms = round(sum(r["ms"] for r in validated_results), 2)
    else:
        duration_ms = _validate_non_negative_num(raw_duration, "duration_ms")

    raw_summary = raw.get("summary")
    if raw_summary is not None:
        if not isinstance(raw_summary, dict):
            raise BadRequestError("summary must be a JSON object or null")
        for key in ("pass", "warn", "fail", "skip"):
            if key in raw_summary and raw_summary[key] is not None:
                val = raw_summary[key]
                if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                    raise BadRequestError(
                        f"Invalid summary.{key}: expected non-negative integer"
                    )

    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "id": uuid.uuid4().hex[:12],
        "ts": round(time.time(), 3),
        "created_at": created_at,
        "mode": mode,
        "app_version": app_version,
        "user_agent": user_agent,
        "phone_telemetry": phone_telemetry,
        "results": validated_results,
        "summary": counts,
        "duration_ms": duration_ms,
    }


def _load_reports_sync(path: Path) -> list[dict[str, Any]]:
    try:
        if not path.is_file():
            return []
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, list):
            return []
        return [item for item in loaded if isinstance(item, dict)][:MAX_SELFTEST_REPORTS]
    except Exception:
        return []


def _save_reports_sync(path: Path, reports: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _chown_droid_best_effort(path.parent)
    tmp = path.parent / f".{path.name}.tmp.{uuid.uuid4().hex[:6]}"
    payload = json.dumps(reports[:MAX_SELFTEST_REPORTS], indent=2, ensure_ascii=False)
    tmp.write_text(payload, encoding="utf-8")
    try:
        os.chmod(tmp, 0o644)
    except OSError:
        pass
    _chown_droid_best_effort(tmp)
    tmp.replace(path)
    try:
        os.chmod(path, 0o644)
    except OSError:
        pass
    _chown_droid_best_effort(path)


def _clear_reports_sync(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    if path.parent.is_dir():
        prefix = f".{path.name}.tmp."
        try:
            for entry in path.parent.iterdir():
                if entry.name.startswith(prefix):
                    try:
                        entry.unlink(missing_ok=True)
                    except OSError:
                        pass
        except OSError:
            pass


async def record_selftest_report(raw: dict[str, Any]) -> dict[str, Any]:
    report = validate_selftest_report(raw)
    path = get_selftest_path()
    async with _selftest_lock:
        existing = await asyncio.to_thread(_load_reports_sync, path)
        reports = [report, *existing][:MAX_SELFTEST_REPORTS]
        await asyncio.to_thread(_save_reports_sync, path, reports)
    return {
        "ok": True,
        "report": report,
        "total_reports": len(reports),
    }


async def get_selftest_reports() -> dict[str, Any]:
    path = get_selftest_path()
    async with _selftest_lock:
        reports = await asyncio.to_thread(_load_reports_sync, path)
    return {
        "ok": True,
        "latest": reports[0] if reports else None,
        "history": reports,
        "count": len(reports),
    }


async def clear_selftest_reports() -> dict[str, Any]:
    path = get_selftest_path()
    async with _selftest_lock:
        await asyncio.to_thread(_clear_reports_sync, path)
    return {
        "ok": True,
        "cleared": True,
    }
