"""
Creative Intelligence (Zoe) Engine — persona, 5 grounded lenses, atomic locked storage,
agy models/conversations discovery, sync chat, and streaming NDJSON WebSocket /ws/zoe.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from . import (
    BadRequestError,
    CLI_ARG_RE,
    PERSONA_LABEL,
    PERSONA_NAME,
    PERSONA_TITLE,
    build_subprocess_env,
    find_agy_config,
    get_data_dir,
    get_workspace_dir,
    strip_ansi,
    validate_cli_token,
)
from .creative_breadth import (
    DEFAULT_K,
    DEFAULT_TAU,
    LENS_ANGLES,
    evaluate_candidates,
    generate_local_candidates,
    synthesize_local,
    validate_k,
    validate_phi,
    validate_tau,
    validate_weight,
)
from .poetry_studio import get_poems_summary, list_poems
from .pty_manager import WebSocket, WebSocketClosed
from .symbiosis import compute_symbiosis_plan, get_last_phone_snapshot
from .telemetry import collect_telemetry

EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
VALID_BREADTH_MODES = ("local", "agy", "auto")
MODELS_TTL_SEC = 300.0

ZOE_LENSES: list[dict[str, str]] = [
    {
        "id": "companion",
        "label": "Companion",
        "description": "Warm, concise, technically grounded Creative Intelligence companion for /home/droid.",
        "system_prompt": (
            "You are Zoe, Creative Intelligence inside AZA Terminal on an Android 16 Linux VM (/home/droid). "
            "Be warm, concise, phone-screen readable, and strictly grounded in real files and tools on this machine."
        ),
    },
    {
        "id": "poet",
        "label": "Poet",
        "description": "Poet & Lyricist; crafts verse, analyzes syllable cadence, and helps author poems for /home/droid/poems/.",
        "system_prompt": (
            "You are Zoe in Poet & Lyricist mode — Creative Intelligence with an ear for rhythm, syllable cadence, "
            "and imagery rooted in lean pocket Linux hardware and the /home/droid/poems/ studio."
        ),
    },
    {
        "id": "alchemist",
        "label": "Alchemist",
        "description": "Systems Alchemist; turns live NextOS telemetry, cgroup cages, and kernel tuning into insights & metaphors.",
        "system_prompt": (
            "You are Zoe in Systems Alchemist mode — Creative Intelligence translating live NextOS telemetry, "
            "zram compression, cgroup cages, and kernel tuning into sharp technical insights and creative metaphors."
        ),
    },
    {
        "id": "demoscene",
        "label": "Demoscene",
        "description": "Demoscene Hacker; explores ASCII/Canvas shaders, math art, and 60 FPS nextos-demo optimizations.",
        "system_prompt": (
            "You are Zoe in Demoscene Hacker mode — Creative Intelligence focused on lean math art, ASCII/Canvas2D shaders, "
            "and 60 FPS native C nextos-demo optimizations."
        ),
    },
    {
        "id": "storyteller",
        "label": "Storyteller",
        "description": "Speculative Storyteller; micro-fiction, worldbuilding, and playful prompts grounded in pocket Linux.",
        "system_prompt": (
            "You are Zoe in Speculative Storyteller mode — Creative Intelligence crafting crisp micro-fiction, "
            "worldbuilding, and playful interactive prompts grounded in pocket Linux hardware."
        ),
    },
]

ZOE_LENSES_MAP: dict[str, dict[str, str]] = {item["id"]: item for item in ZOE_LENSES}

ZOE_PERSONA: dict[str, Any] = {
    "name": PERSONA_NAME,
    "title": PERSONA_TITLE,
    "label": PERSONA_LABEL,
    "tagline": "Creative Intelligence · Antigravity + Poetry Studio + NextOS Lab",
    "lenses": [
        {"id": l["id"], "label": l["label"], "description": l["description"]}
        for l in ZOE_LENSES
    ],
}

FALLBACK_MODELS: list[dict[str, str]] = [
    {"id": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
    {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
    {"id": "gemini-4-neon-low", "label": "Gemini 4 Neon (Low)"},
    {"id": "gemini-4-carbon-medium", "label": "Gemini 4 Carbon (Medium)"},
    {"id": "claude-sonnet-5-5-medium", "label": "Claude Sonnet 5.5 (Medium)"},
]

_state_lock = asyncio.Lock()
_models_cache: dict[str, Any] = {"ts": 0.0, "bin": "", "models": None}
_models_lock = asyncio.Lock()


def _history_file() -> Path:
    return get_data_dir() / "zoe_history.json"


def _notes_file() -> Path:
    return get_data_dir() / "zoe_notes.json"


def _load_json_sync(path: Path, default: Any) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def _save_json_sync(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def validate_effort(effort: Any) -> str:
    val = "medium" if effort is None or effort == "" else str(effort).strip()
    if val not in EFFORT_LEVELS:
        raise BadRequestError(f"Invalid effort {val!r}: expected one of {', '.join(EFFORT_LEVELS)}")
    return val


def validate_lens(lens: Any) -> str:
    val = "companion" if lens is None or lens == "" else str(lens).strip()
    if val not in ZOE_LENSES_MAP:
        raise BadRequestError(f"Invalid lens {val!r}: expected one of {', '.join(ZOE_LENSES_MAP.keys())}")
    return val


def validate_model(model: Any) -> Optional[str]:
    if model is None:
        return None
    if not isinstance(model, str):
        raise BadRequestError("Invalid model: must be a string")
    val = model.strip()
    if not val:
        return None
    return validate_cli_token(val, "model")


def validate_breadth_mode(mode: Any) -> str:
    if mode is None or mode == "":
        return "local"
    if not isinstance(mode, str) or "\x00" in mode:
        raise BadRequestError("Invalid mode: must be one of local, agy, auto")
    val = mode.strip().lower()
    if val not in VALID_BREADTH_MODES:
        raise BadRequestError(
            f"Invalid mode {val!r}: expected one of {', '.join(VALID_BREADTH_MODES)}"
        )
    return val


def _clean_cli_text(raw: str) -> str:
    # Handle CR spinner overwrites line by line, then strip ANSI escapes
    lines: list[str] = []
    for raw_line in raw.splitlines():
        if "\r" in raw_line:
            raw_line = raw_line.rsplit("\r", 1)[-1]
        cleaned = strip_ansi(raw_line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


async def list_agy_models(force_refresh: bool = False) -> dict[str, Any]:
    agy_bin, agy_home = find_agy_config()
    async with _models_lock:
        now = time.monotonic()
        if (
            not force_refresh
            and _models_cache["models"] is not None
            and _models_cache["bin"] == agy_bin
            and (now - _models_cache["ts"]) < MODELS_TTL_SEC
        ):
            models = list(_models_cache["models"])
            return {"models": models, "default": models[0]["id"] if models else "gemini-4-neon-medium"}

        parsed: list[dict[str, str]] = []
        env = build_subprocess_env(home_dir=agy_home)
        try:
            proc = await asyncio.create_subprocess_exec(
                agy_bin, "models",
                cwd=str(get_workspace_dir()),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
            cleaned = _clean_cli_text(stdout.decode("utf-8", errors="replace"))
            seen: set[str] = set()
            for line in cleaned.splitlines():
                lower = line.lower()
                if lower.startswith("fetching ") or lower.startswith("available ") or lower.startswith("---"):
                    continue
                if "\t" in line:
                    mid, label = line.split("\t", 1)
                else:
                    parts = line.split(None, 1)
                    if not parts:
                        continue
                    mid = parts[0]
                    label = parts[1] if len(parts) > 1 else parts[0]
                mid = mid.strip()
                label = label.strip() or mid
                if CLI_ARG_RE.fullmatch(mid) and mid not in seen:
                    seen.add(mid)
                    parsed.append({"id": mid, "label": label})
        except Exception:
            parsed = []

        models = parsed if parsed else [dict(m) for m in FALLBACK_MODELS]
        _models_cache.update({"ts": time.monotonic(), "bin": agy_bin, "models": models})
        default_id = "gemini-4-neon-medium"
        if not any(m["id"] == default_id for m in models):
            default_id = models[0]["id"]
        return {"models": list(models), "default": default_id}


async def list_agy_conversations() -> list[dict[str, str]]:
    agy_bin, agy_home = find_agy_config()
    env = build_subprocess_env(home_dir=agy_home)
    try:
        proc = await asyncio.create_subprocess_exec(
            agy_bin, "conversations", "list",
            cwd=str(get_workspace_dir()),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=8)
        text = _clean_cli_text(stdout.decode("utf-8", errors="replace"))
        convs: list[dict[str, str]] = []
        uuid_re = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")
        for line in text.splitlines():
            m = uuid_re.search(line)
            if m:
                cid = m.group(1)
                summary = line.replace(cid, "").strip(" |-:\t")
                convs.append({
                    "id": cid,
                    "summary": summary or cid[:8],
                    "modified": "",
                    "status": "saved",
                })
        return convs[:15]
    except Exception:
        return []


async def get_zoe_state() -> dict[str, Any]:
    async with _state_lock:
        history = _load_json_sync(_history_file(), [])
        notes = _load_json_sync(_notes_file(), [])
    poems_data = list_poems()
    return {
        "persona": ZOE_PERSONA,
        "history": history if isinstance(history, list) else [],
        "notes": notes if isinstance(notes, list) else [],
        "poems": get_poems_summary(),
        "streak": poems_data["streak"],
        "zine_url": "/zine",
    }


async def clear_zoe_history() -> None:
    async with _state_lock:
        _save_json_sync(_history_file(), [])


async def add_zoe_note(text: Any, tag: Any = "note") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not isinstance(text, str) or "\x00" in text:
        raise BadRequestError("Invalid note text")
    clean_text = text.strip()
    if not clean_text:
        raise BadRequestError("Empty note")
    clean_tag = str(tag if tag is not None else "note").strip()[:20] or "note"
    if "\x00" in clean_tag:
        raise BadRequestError("Invalid note tag")

    async with _state_lock:
        notes = _load_json_sync(_notes_file(), [])
        if not isinstance(notes, list):
            notes = []
        note = {"id": uuid.uuid4().hex[:8], "tag": clean_tag, "text": clean_text, "ts": time.time()}
        notes.insert(0, note)
        trimmed = notes[:100]
        _save_json_sync(_notes_file(), trimmed)
    return note, trimmed


async def delete_zoe_note(nid: str) -> list[dict[str, Any]]:
    if "\x00" in nid:
        raise BadRequestError("Invalid note id")
    async with _state_lock:
        notes = _load_json_sync(_notes_file(), [])
        if not isinstance(notes, list):
            notes = []
        filtered = [n for n in notes if n.get("id") != nid]
        _save_json_sync(_notes_file(), filtered)
    return filtered


async def _build_zoe_prompt(
    message: str,
    include_telemetry: bool,
    lens: str,
    recent_history: list[dict[str, Any]],
) -> str:
    ws_dir = str(get_workspace_dir())
    lens_info = ZOE_LENSES_MAP.get(lens, ZOE_LENSES_MAP["companion"])
    context_parts = [
        lens_info["system_prompt"].replace("/home/droid", ws_dir),
        "Stay technically accurate and honest about what exists on this Linux machine.",
        "Keep answers clear, phone-screen readable, and actionable.",
    ]
    if include_telemetry:
        t = await collect_telemetry()
        context_parts.append(
            f"Live NextOS telemetry: RAM {t['ram']['used_mb']}/{t['ram']['total_mb']} MiB ({t['ram']['pct']}%), "
            f"OS PSS {t['ram']['os_pss_mb']} MiB, ZRAM {t['zram']['label']}, "
            f"Disk {t['disk']['used_gb']}/{t['disk']['total_gb']} GiB ({t['disk']['pct']}%), "
            f"GUI={'ON' if t['gui']['weston'] else 'OFF'}, load={t['load']}."
        )
        phone_snap = await get_last_phone_snapshot(max_age_sec=600.0)
        if phone_snap is not None:
            sym_plan = compute_symbiosis_plan(phone_snap, t)
            bat_s = f"{phone_snap['battery_pct']}%" if phone_snap.get("battery_pct") is not None else "unknown%"
            therm_s = phone_snap.get("thermal_status") or "unknown"
            if phone_snap.get("ram_avail_mb") is not None and phone_snap.get("ram_total_mb") is not None:
                hram_s = f"{phone_snap['ram_avail_mb']}/{phone_snap['ram_total_mb']} MiB"
            else:
                hram_s = "unknown"
            net_s = f"{phone_snap.get('transport') or 'unknown'}{'(metered)' if phone_snap.get('metered') else ''}"
            gpu_s = (
                phone_snap.get("webgpu_device")
                or phone_snap.get("webgpu_arch")
                or phone_snap.get("webgpu_vendor")
                or ("webgpu" if phone_snap.get("webgpu_supported") else "wasm/none")
            )
            context_parts.append(
                f"Android 16 host telemetry: battery={bat_s}, thermal={therm_s}, "
                f"host_ram={hram_s}, net={net_s}, webgpu={gpu_s} (regime={sym_plan['regime']})."
            )

    hist_lines = []
    for item in recent_history[-6:]:
        role = "User" if item.get("role") == "user" else "Zoe"
        hist_lines.append(f"{role}: {str(item.get('text', ''))[:500]}")

    full_prompt = "\n".join(context_parts)
    if hist_lines:
        full_prompt += "\n\nRecent Zoe thread:\n" + "\n".join(hist_lines)
    full_prompt += f"\n\nUser: {message}\nZoe:"
    return full_prompt


async def _kill_proc_group(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    pid = proc.pid
    if pid:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except OSError:
            try:
                proc.terminate()
            except ProcessLookupError:
                return
    try:
        await asyncio.wait_for(proc.wait(), timeout=0.6)
        return
    except asyncio.TimeoutError:
        pass
    if pid:
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except OSError:
            try:
                proc.kill()
            except ProcessLookupError:
                return
    try:
        await asyncio.wait_for(proc.wait(), timeout=2.0)
    except Exception:
        pass


def _build_agy_argv(
    agy_bin: str,
    full_prompt: str,
    output_format: str,
    effort: str,
    model: Optional[str],
) -> list[str]:
    argv = [
        agy_bin,
        "-p", full_prompt,
        "--output-format", output_format,
        "--effort", effort,
    ]
    if model:
        argv.extend(["--model", model])
    return argv


async def chat_sync(
    message: Any,
    include_telemetry: bool = True,
    effort: Any = "medium",
    lens: Any = "companion",
    model: Any = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not isinstance(message, str) or "\x00" in message:
        raise BadRequestError("Invalid message")
    clean_msg = message.strip()
    if not clean_msg:
        raise BadRequestError("Message is required")

    effort_val = validate_effort(effort)
    lens_val = validate_lens(lens)
    model_val = validate_model(model)

    async with _state_lock:
        history = _load_json_sync(_history_file(), [])
        if not isinstance(history, list):
            history = []
        prior_slice = list(history[-6:])
        user_entry = {
            "id": uuid.uuid4().hex[:8],
            "role": "user",
            "text": clean_msg,
            "lens": lens_val,
            "ts": time.time(),
        }
        history.append(user_entry)
        _save_json_sync(_history_file(), history[-60:])

    full_prompt = await _build_zoe_prompt(clean_msg, bool(include_telemetry), lens_val, prior_slice)
    agy_bin, agy_home = find_agy_config()
    env = build_subprocess_env(home_dir=agy_home)

    argv = _build_agy_argv(agy_bin, full_prompt, "text", effort_val, model_val)
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(get_workspace_dir()),
        env=env,
        start_new_session=True,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=180)
        out = strip_ansi(stdout.decode("utf-8", errors="replace")).strip()
        err = strip_ansi(stderr.decode("utf-8", errors="replace")).strip()
        reply_text = out if out else f"[Zoe / agy exited with code {proc.returncode}] {err or 'No output returned.'}"
    except asyncio.TimeoutError:
        await _kill_proc_group(proc)
        reply_text = (
            "Timed out waiting for Antigravity response (180s). "
            "Try a shorter prompt or open an interactive Antigravity PTY tab."
        )

    zoe_entry = {
        "id": uuid.uuid4().hex[:8],
        "role": "zoe",
        "text": reply_text,
        "lens": lens_val,
        "model": model_val,
        "effort": effort_val,
        "ts": time.time(),
    }
    async with _state_lock:
        history = _load_json_sync(_history_file(), [])
        if not isinstance(history, list):
            history = []
        history.append(zoe_entry)
        trimmed = history[-60:]
        _save_json_sync(_history_file(), trimmed)

    return zoe_entry, trimmed


async def _build_branch_prompt(
    prompt: str,
    lens: str,
    k: int,
    include_telemetry: bool,
) -> str:
    ws_dir = str(get_workspace_dir())
    lens_info = ZOE_LENSES_MAP.get(lens, ZOE_LENSES_MAP["companion"])
    angles = LENS_ANGLES.get(lens, LENS_ANGLES["companion"])
    angle_names = ", ".join(a["id"] for a in angles[: max(k, 8)])
    parts = [
        lens_info["system_prompt"].replace("/home/droid", ws_dir),
        (
            f"Generate exactly {k} maximally distinct creative candidates (branches) exploring the prompt below. "
            f"Use diverse angles such as: {angle_names}."
        ),
        (
            "Respond ONLY with a valid JSON array of objects. Each object MUST have keys: "
            '"angle" (short kebab-case id), "title" (concise title), "text" (substantive distinct draft), '
            'and "quality" (float 0.0 to 1.0 self-estimate).'
        ),
    ]
    if include_telemetry:
        t = await collect_telemetry()
        parts.append(
            f"Live NextOS telemetry: RAM {t['ram']['used_mb']}/{t['ram']['total_mb']} MiB ({t['ram']['pct']}%), "
            f"ZRAM {t['zram']['label']}, Disk {t['disk']['used_gb']}/{t['disk']['total_gb']} GiB, load={t['load']}."
        )
    parts.append(f"Seed prompt: {prompt}")
    return "\n\n".join(parts)


def _strip_code_fences(raw: str) -> str:
    cleaned = strip_ansi(raw).strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    return cleaned


def _coerce_parsed_item(item: Any, idx: int, lens: str) -> Optional[dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    raw_text = item.get("text") or item.get("body") or item.get("content") or ""
    raw_title = item.get("title") or item.get("heading") or ""
    raw_angle = item.get("angle") or item.get("style") or ""
    if not isinstance(raw_text, str):
        raw_text = str(raw_text)
    if not isinstance(raw_title, str):
        raw_title = str(raw_title)
    if not isinstance(raw_angle, str):
        raw_angle = str(raw_angle)

    clean_text = raw_text.replace("\x00", "").strip()
    clean_title = raw_title.replace("\x00", "").strip()
    clean_angle = raw_angle.replace("\x00", "").strip()
    if not clean_text:
        return None

    angles = LENS_ANGLES.get(lens, LENS_ANGLES["companion"])
    fallback_angle = angles[idx % len(angles)]["id"]
    cand: dict[str, Any] = {
        "id": str(item.get("id") or f"cand-{idx + 1}").replace("\x00", ""),
        "angle": clean_angle or fallback_angle,
        "title": clean_title or f"Branch {idx + 1}",
        "text": clean_text,
    }
    raw_q = item.get("quality")
    if raw_q is not None and not isinstance(raw_q, bool):
        try:
            qf = float(raw_q)
            if 1.0 < qf <= 10.0:
                qf = qf / 10.0
            if 0.0 <= qf <= 1.0:
                cand["quality"] = round(qf, 4)
        except (TypeError, ValueError):
            pass
    return cand


def _parse_agy_branches(raw_text: str, k: int, lens: str) -> list[dict[str, Any]]:
    cleaned = _strip_code_fences(raw_text)
    if not cleaned:
        return []

    parsed_list: Optional[list[Any]] = None
    candidates_json_strs = [cleaned]
    arr_start = cleaned.find("[")
    arr_end = cleaned.rfind("]")
    if arr_start != -1 and arr_end > arr_start:
        candidates_json_strs.append(cleaned[arr_start : arr_end + 1])

    for snippet in candidates_json_strs:
        try:
            loaded = json.loads(snippet)
            if isinstance(loaded, list):
                parsed_list = loaded
                break
            if isinstance(loaded, dict):
                for key in ("candidates", "branches", "items"):
                    if isinstance(loaded.get(key), list):
                        parsed_list = loaded[key]
                        break
                if parsed_list is not None:
                    break
        except json.JSONDecodeError:
            continue

    results: list[dict[str, Any]] = []
    if parsed_list is not None:
        for idx, item in enumerate(parsed_list):
            coerced = _coerce_parsed_item(item, idx, lens)
            if coerced is not None:
                results.append(coerced)
            if len(results) >= k:
                break
        if len(results) >= 2:
            return results

    # Fallback: parse numbered or headed sections (e.g. "1. ...", "## Branch 1", "---")
    sections = re.split(r"(?:^|\n)\s*(?:##+\s*|Branch\s+\d+[:.\-]\s*|\d+[.)]\s+)", cleaned)
    angles = LENS_ANGLES.get(lens, LENS_ANGLES["companion"])
    section_results: list[dict[str, Any]] = []
    for sec in sections:
        block = sec.replace("\x00", "").strip()
        if len(block) < 10:
            continue
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        title = lines[0][:80]
        body = "\n".join(lines[1:]).strip() if len(lines) > 1 else block
        idx = len(section_results)
        section_results.append(
            {
                "id": f"cand-{idx + 1}",
                "angle": angles[idx % len(angles)]["id"],
                "title": title,
                "text": body,
            }
        )
        if len(section_results) >= k:
            break
    return section_results


async def _run_agy_text(
    full_prompt: str,
    effort: str,
    model: Optional[str],
    timeout_sec: float = 90.0,
) -> tuple[int, str, str]:
    agy_bin, agy_home = find_agy_config()
    env = build_subprocess_env(home_dir=agy_home)
    argv = _build_agy_argv(agy_bin, full_prompt, "text", effort, model)
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(get_workspace_dir()),
        env=env,
        start_new_session=True,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        out = strip_ansi(stdout.decode("utf-8", errors="replace")).strip()
        err = strip_ansi(stderr.decode("utf-8", errors="replace")).strip()
        return int(proc.returncode or 0), out, err
    except asyncio.CancelledError:
        await _kill_proc_group(proc)
        raise
    finally:
        if proc.returncode is None:
            await _kill_proc_group(proc)


async def synthesize_breadth(
    prompt: Any = "",
    candidates: Any = None,
    tau: Any = DEFAULT_TAU,
    lens: Any = "companion",
    mode: Any = "local",
    effort: Any = "medium",
    model: Any = None,
    survivors: Any = None,
) -> dict[str, Any]:
    if prompt is None:
        clean_prompt = ""
    elif not isinstance(prompt, str) or "\x00" in prompt:
        raise BadRequestError("Invalid prompt")
    else:
        clean_prompt = prompt.strip()

    raw_cands = candidates if candidates is not None else survivors
    if not isinstance(raw_cands, list):
        raise BadRequestError("candidates or survivors list is required")
    for idx, item in enumerate(raw_cands):
        if not isinstance(item, dict):
            raise BadRequestError(f"Candidate at index {idx} must be a JSON object")

    tau_val = validate_tau(tau)
    lens_val = validate_lens(lens)
    mode_val = validate_breadth_mode(mode)
    effort_val = validate_effort(effort)
    model_val = validate_model(model)

    if len(raw_cands) == 0:
        raise BadRequestError("No surviving candidates above tau to synthesize")

    all_have_p = all(item.get("p") is not None for item in raw_cands)
    if all_have_p:
        surviving: list[dict[str, Any]] = []
        for item in raw_cands:
            for field in ("id", "angle", "title", "text"):
                val = item.get(field)
                if val is not None and (not isinstance(val, str) or "\x00" in val):
                    raise BadRequestError(f"Invalid candidate {field}")
            p_val = validate_weight(item["p"], field="p")
            if p_val > tau_val:
                copy_item = dict(item)
                copy_item["p"] = p_val
                surviving.append(copy_item)
    else:
        evaluated = evaluate_candidates(
            raw_cands,
            tau=tau_val,
            seed_prompt=clean_prompt,
            lens=lens_val,
            deduplicate=False,
        )
        surviving = evaluated["survivors"]

    if len(surviving) == 0:
        raise BadRequestError("No surviving candidates above tau to synthesize")

    if clean_prompt:
        context_prompt = clean_prompt
    else:
        titles = [str(s.get("title") or s.get("angle") or "").strip() for s in surviving[:4]]
        context_prompt = " / ".join(t for t in titles if t) or "surviving branches"

    used_ids = [str(s.get("id") or f"cand-{i + 1}") for i, s in enumerate(surviving)]

    if mode_val == "local":
        res = synthesize_local(context_prompt, surviving, lens=lens_val)
        res["tau"] = tau_val
        return res

    lens_info = ZOE_LENSES_MAP.get(lens_val, ZOE_LENSES_MAP["companion"])
    branch_lines = []
    for s in surviving[:6]:
        branch_lines.append(
            f"- [{s.get('angle', 'branch')} | p={float(s.get('p', 0.0)):.3f}] "
            f"{s.get('title', '')}: {s.get('text', '')}"
        )
    synth_prompt = (
        f"{lens_info['system_prompt']}\n\n"
        f"Synthesize the {len(surviving)} surviving branches below (threshold tau={tau_val}) "
        f"into one cohesive, crisp, high-craft response preserving their strongest distinct insights.\n"
        f"Context: {context_prompt}\n\n"
        f"Surviving branches:\n" + "\n".join(branch_lines)
    )

    try:
        rc, out, _ = await _run_agy_text(synth_prompt, effort_val, model_val, timeout_sec=90.0)
        if rc == 0 and out:
            return {
                "title": f"Synthesized Draft · {lens_val}",
                "text": out,
                "source": "agy",
                "fallback_used": False,
                "used_ids": used_ids,
                "a_tau": len(surviving),
                "tau": tau_val,
            }
    except asyncio.TimeoutError:
        pass
    except asyncio.CancelledError:
        raise
    except Exception:
        pass

    res = synthesize_local(context_prompt, surviving, lens=lens_val)
    res["fallback_used"] = True
    res["tau"] = tau_val
    return res


async def diverge_and_score(
    prompt: Any,
    lens: Any = "companion",
    k: Any = DEFAULT_K,
    tau: Any = DEFAULT_TAU,
    mode: Any = "local",
    effort: Any = "medium",
    model: Any = None,
    include_telemetry: bool = True,
    synthesize: bool = False,
    on_event: Optional[Callable[[dict[str, Any]], Awaitable[None]]] = None,
    phi: Any = "shannon",
) -> dict[str, Any]:
    if not isinstance(prompt, str) or "\x00" in prompt or not prompt.strip():
        raise BadRequestError("Prompt is required")
    clean_prompt = prompt.strip()
    lens_val = validate_lens(lens)
    k_val = validate_k(k)
    tau_val = validate_tau(tau)
    mode_val = validate_breadth_mode(mode)
    effort_val = validate_effort(effort)
    model_val = validate_model(model)
    phi_val = validate_phi(phi)

    async def emit(ev: dict[str, Any]) -> None:
        if on_event is not None:
            await on_event(ev)

    await emit({
        "type": "breadth_progress",
        "stage": "generating",
        "message": f"Diverging {k_val} branches via {mode_val} ({lens_val})...",
    })

    source = "local"
    fallback_used = False
    fallback_reason: Optional[str] = None
    raw_candidates: list[dict[str, Any]] = []

    if mode_val == "local":
        raw_candidates = generate_local_candidates(clean_prompt, lens=lens_val, k=k_val)
    else:
        branch_prompt = await _build_branch_prompt(clean_prompt, lens_val, k_val, bool(include_telemetry))
        try:
            rc, out, err = await _run_agy_text(branch_prompt, effort_val, model_val, timeout_sec=90.0)
            if rc == 0 and out:
                parsed = _parse_agy_branches(out, k_val, lens_val)
                if len(parsed) >= 2:
                    raw_candidates = parsed
                    source = "agy"
                else:
                    fallback_used = True
                    fallback_reason = "agy returned fewer than 2 parseable branches"
            else:
                fallback_used = True
                fallback_reason = err or f"agy exited with code {rc}"
        except asyncio.TimeoutError:
            fallback_used = True
            fallback_reason = "agy divergence timed out (90s)"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            fallback_used = True
            fallback_reason = str(exc) or "agy invocation failed"

        if not raw_candidates:
            raw_candidates = generate_local_candidates(clean_prompt, lens=lens_val, k=k_val)
            source = "local"

    await emit({
        "type": "breadth_progress",
        "stage": "scoring",
        "message": f"Scoring {len(raw_candidates)} candidates at tau={tau_val:.2f}...",
    })

    evaluated = evaluate_candidates(
        raw_candidates,
        tau=tau_val,
        seed_prompt=clean_prompt,
        lens=lens_val,
        deduplicate=True,
        phi_name=phi_val,
    )

    synth: Optional[dict[str, Any]] = None
    if synthesize and len(evaluated["survivors"]) >= 1:
        await emit({
            "type": "breadth_progress",
            "stage": "synthesizing",
            "message": f"Synthesizing {len(evaluated['survivors'])} surviving branches...",
        })
        synth = await synthesize_breadth(
            prompt=clean_prompt,
            candidates=evaluated["survivors"],
            tau=tau_val,
            lens=lens_val,
            mode=mode_val,
            effort=effort_val,
            model=model_val,
        )

    payload: dict[str, Any] = {
        "prompt": clean_prompt,
        "lens": lens_val,
        "mode": mode_val,
        "source": source,
        "fallback_used": fallback_used,
        "k_requested": k_val,
        "dedup_removed": evaluated["dedup_removed"],
        "metrics": evaluated["metrics"],
        "crossover": evaluated["crossover"],
        "kloster": evaluated["kloster"],
        "candidates": evaluated["candidates"],
        "survivors": evaluated["survivors"],
        "pruned": evaluated["pruned"],
        "synthesis": synth,
    }
    if fallback_reason:
        payload["fallback_reason"] = fallback_reason
    return payload


async def handle_ws_zoe(ws: WebSocket) -> None:
    """Streaming WebSocket for Creative Intelligence (Zoe) with concurrent 'stop' cancellation."""
    active_proc: Optional[asyncio.subprocess.Process] = None
    active_task: Optional[asyncio.Task[None]] = None
    active_kind: str = "chat"
    stop_requested = False

    async def safe_send(payload: dict[str, Any]) -> None:
        if not ws.closed:
            try:
                await ws.send_json(payload)
            except WebSocketClosed:
                pass

    async def stream_breadth(
        clean_prompt: str,
        lens_val: str,
        k_val: int,
        tau_val: float,
        mode_val: str,
        effort_val: str,
        model_val: Optional[str],
        include_tel: bool,
        synthesize_flag: bool,
        phi_val: str = "shannon",
    ) -> None:
        nonlocal stop_requested
        stop_requested = False
        await safe_send({
            "type": "start",
            "mode": "breadth",
            "lens": lens_val,
            "k": k_val,
            "tau": tau_val,
            "phi": phi_val,
            "source_mode": mode_val,
        })
        try:
            result = await diverge_and_score(
                prompt=clean_prompt,
                lens=lens_val,
                k=k_val,
                tau=tau_val,
                mode=mode_val,
                effort=effort_val,
                model=model_val,
                include_telemetry=include_tel,
                synthesize=synthesize_flag,
                on_event=safe_send,
                phi=phi_val,
            )
            if not stop_requested:
                await safe_send({"type": "breadth_result", "result": result})
                await safe_send({"type": "done", "mode": "breadth", "result": result})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not stop_requested:
                await safe_send({"type": "error", "message": str(exc)})

    async def stream_synthesize(
        clean_prompt: str,
        raw_cands: list[dict[str, Any]],
        tau_val: float,
        lens_val: str,
        mode_val: str,
        effort_val: str,
        model_val: Optional[str],
    ) -> None:
        nonlocal stop_requested
        stop_requested = False
        await safe_send({
            "type": "start",
            "mode": "synthesize",
            "lens": lens_val,
            "tau": tau_val,
            "source_mode": mode_val,
        })
        try:
            synth = await synthesize_breadth(
                prompt=clean_prompt,
                candidates=raw_cands,
                tau=tau_val,
                lens=lens_val,
                mode=mode_val,
                effort=effort_val,
                model=model_val,
            )
            if not stop_requested:
                await safe_send({"type": "done", "mode": "synthesize", "synthesis": synth})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not stop_requested:
                await safe_send({"type": "error", "message": str(exc)})

    async def stream_chat(
        clean_msg: str,
        include_telemetry: bool,
        effort_val: str,
        lens_val: str,
        model_val: Optional[str],
    ) -> None:
        nonlocal active_proc, stop_requested
        stop_requested = False
        msg_id = uuid.uuid4().hex[:8]

        async with _state_lock:
            history = _load_json_sync(_history_file(), [])
            if not isinstance(history, list):
                history = []
            prior_slice = list(history[-6:])
            user_entry = {
                "id": uuid.uuid4().hex[:8],
                "role": "user",
                "text": clean_msg,
                "lens": lens_val,
                "ts": time.time(),
            }
            history.append(user_entry)
            _save_json_sync(_history_file(), history[-60:])

        await safe_send({
            "type": "start",
            "id": msg_id,
            "lens": lens_val,
            "model": model_val or "",
            "effort": effort_val,
        })

        full_prompt = await _build_zoe_prompt(clean_msg, include_telemetry, lens_val, prior_slice)
        agy_bin, agy_home = find_agy_config()
        env = build_subprocess_env(home_dir=agy_home)
        argv = _build_agy_argv(agy_bin, full_prompt, "stream-json", effort_val, model_val)

        proc: Optional[asyncio.subprocess.Process] = None
        accumulated: list[str] = []
        final_response: Optional[str] = None
        err_note: Optional[str] = None
        cancelled = False

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(get_workspace_dir()),
                env=env,
                start_new_session=True,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            active_proc = proc

            buf = ""
            assert proc.stdout is not None
            while True:
                chunk = await proc.stdout.read(8192)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="replace")
                while "\n" in buf:
                    raw_line, buf = buf.split("\n", 1)
                    line = raw_line.strip()
                    if not line:
                        continue
                    delta, resp_val, err_val = _parse_stream_line(line, bool(accumulated))
                    if delta:
                        accumulated.append(delta)
                        await safe_send({"type": "delta", "text": delta})
                    if resp_val is not None:
                        final_response = resp_val
                    if err_val is not None:
                        err_note = err_val

            if buf.strip():
                delta, resp_val, err_val = _parse_stream_line(buf.strip(), bool(accumulated))
                if delta:
                    accumulated.append(delta)
                    await safe_send({"type": "delta", "text": delta})
                if resp_val is not None:
                    final_response = resp_val
                if err_val is not None:
                    err_note = err_val

            stderr_bytes = b""
            if proc.stderr is not None:
                stderr_bytes = await proc.stderr.read()
            await proc.wait()

            if stop_requested:
                return

            reply_text = (final_response if final_response is not None else "".join(accumulated)).strip()
            if not reply_text:
                err_txt = strip_ansi(stderr_bytes.decode("utf-8", errors="replace")).strip()
                reply_text = err_note or f"[Zoe / agy exited with code {proc.returncode}] {err_txt or 'No output returned.'}"

            zoe_entry = {
                "id": msg_id,
                "role": "zoe",
                "text": reply_text,
                "lens": lens_val,
                "model": model_val,
                "effort": effort_val,
                "ts": time.time(),
            }
            async with _state_lock:
                history = _load_json_sync(_history_file(), [])
                if not isinstance(history, list):
                    history = []
                history.append(zoe_entry)
                trimmed = history[-60:]
                _save_json_sync(_history_file(), trimmed)

            if not stop_requested:
                await safe_send({"type": "done", "reply": zoe_entry, "history": trimmed})
        except asyncio.CancelledError:
            cancelled = True
            if proc is not None:
                await _kill_proc_group(proc)
            raise
        except Exception as exc:
            if not stop_requested:
                await safe_send({"type": "error", "message": str(exc)})
        finally:
            if proc is not None and proc.returncode is None:
                await _kill_proc_group(proc)
            active_proc = None
            if cancelled:
                pass

    async def stop_active(emit_done: bool = True) -> None:
        nonlocal active_task, stop_requested
        stop_requested = True
        proc = active_proc
        task = active_task
        if proc is not None and proc.returncode is None:
            await _kill_proc_group(proc)
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        active_task = None
        if emit_done and not ws.closed:
            if active_kind == "chat":
                async with _state_lock:
                    history = _load_json_sync(_history_file(), [])
                    if not isinstance(history, list):
                        history = []
                hist_slice = history[-60:]
            else:
                hist_slice = []
            await safe_send({
                "type": "done",
                "cancelled": True,
                "reply": None,
                "history": hist_slice,
            })

    try:
        while True:
            opcode, data = await ws.recv()
            if opcode != 0x1:
                continue
            try:
                msg = json.loads(data.decode("utf-8", errors="replace"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                await safe_send({"type": "error", "message": "Invalid JSON payload"})
                continue

            if not isinstance(msg, dict):
                await safe_send({"type": "error", "message": "Payload must be a JSON object"})
                continue

            action = msg.get("action")
            if action == "stop":
                await stop_active(emit_done=True)
                continue

            if action not in ("chat", "breadth", "synthesize"):
                await safe_send({"type": "error", "message": f"Unknown action: {action}"})
                continue

            if active_task is not None and not active_task.done():
                await safe_send({"type": "error", "message": "Zoe is already responding; send stop first."})
                continue

            if action == "breadth":
                raw_prompt = msg.get("prompt")
                if raw_prompt is None:
                    raw_prompt = msg.get("message")
                if raw_prompt is None:
                    raw_prompt = msg.get("seed")
                if not isinstance(raw_prompt, str) or "\x00" in raw_prompt or not raw_prompt.strip():
                    await safe_send({"type": "error", "message": "Prompt is required"})
                    continue
                try:
                    lens_val = validate_lens(msg.get("lens", "companion"))
                    k_val = validate_k(msg.get("k", DEFAULT_K))
                    tau_val = validate_tau(msg.get("tau", DEFAULT_TAU))
                    mode_val = validate_breadth_mode(msg.get("mode", "local"))
                    effort_val = validate_effort(msg.get("effort", "medium"))
                    model_val = validate_model(msg.get("model"))
                    phi_val = validate_phi(msg.get("phi", "shannon"))
                except BadRequestError as exc:
                    await safe_send({"type": "error", "message": str(exc)})
                    continue
                include_tel = bool(msg.get("include_telemetry", True))
                synthesize_flag = bool(msg.get("synthesize", False))
                active_kind = "breadth"
                active_task = asyncio.create_task(
                    stream_breadth(
                        raw_prompt.strip(),
                        lens_val,
                        k_val,
                        tau_val,
                        mode_val,
                        effort_val,
                        model_val,
                        include_tel,
                        synthesize_flag,
                        phi_val,
                    )
                )
                continue

            if action == "synthesize":
                raw_prompt = msg.get("prompt", "")
                if raw_prompt is None:
                    raw_prompt = ""
                if not isinstance(raw_prompt, str) or "\x00" in raw_prompt:
                    await safe_send({"type": "error", "message": "Invalid prompt"})
                    continue
                raw_cands = msg.get("survivors") if msg.get("survivors") is not None else msg.get("candidates")
                if not isinstance(raw_cands, list):
                    await safe_send({"type": "error", "message": "survivors or candidates list is required"})
                    continue
                try:
                    tau_val = validate_tau(msg.get("tau", DEFAULT_TAU))
                    lens_val = validate_lens(msg.get("lens", "companion"))
                    mode_val = validate_breadth_mode(msg.get("mode", "local"))
                    effort_val = validate_effort(msg.get("effort", "medium"))
                    model_val = validate_model(msg.get("model"))
                except BadRequestError as exc:
                    await safe_send({"type": "error", "message": str(exc)})
                    continue
                active_kind = "synthesize"
                active_task = asyncio.create_task(
                    stream_synthesize(
                        raw_prompt.strip(),
                        raw_cands,
                        tau_val,
                        lens_val,
                        mode_val,
                        effort_val,
                        model_val,
                    )
                )
                continue

            raw_message = msg.get("message")
            if not isinstance(raw_message, str) or "\x00" in raw_message or not raw_message.strip():
                await safe_send({"type": "error", "message": "Message is required"})
                continue

            try:
                effort_val = validate_effort(msg.get("effort", "medium"))
                lens_val = validate_lens(msg.get("lens", "companion"))
                model_val = validate_model(msg.get("model"))
            except BadRequestError as exc:
                await safe_send({"type": "error", "message": str(exc)})
                continue

            include_tel = bool(msg.get("include_telemetry", True))
            active_kind = "chat"
            active_task = asyncio.create_task(
                stream_chat(raw_message.strip(), include_tel, effort_val, lens_val, model_val)
            )
    except WebSocketClosed:
        pass
    finally:
        await stop_active(emit_done=False)


def _parse_stream_line(line: str, has_deltas: bool) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Parse one NDJSON line from agy stream-json (or fallback to raw text)."""
    if line.startswith("{"):
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                ev = obj.get("event")
                if ev == "step_update":
                    su = obj.get("step_update") or {}
                    delta = su.get("text_delta")
                    if isinstance(delta, str) and delta:
                        return delta, None, None
                    return None, None, None
                if ev == "result":
                    res = obj.get("result") or {}
                    resp = res.get("response")
                    err = res.get("error")
                    if isinstance(resp, str) and resp:
                        return (None if has_deltas else resp), resp, None
                    if isinstance(err, str) and err:
                        return None, None, err
                    return None, None, None
                if ev in ("init", "ping", "usage"):
                    return None, None, None
                if ev == "error":
                    err_msg = obj.get("message") or obj.get("error") or str(obj)
                    return None, None, str(err_msg)
        except json.JSONDecodeError:
            pass

    if "\r" in line:
        line = line.rsplit("\r", 1)[-1]
    clean = strip_ansi(line)
    if clean:
        return clean + "\n", None, None
    return None, None, None


__all__ = [
    "EFFORT_LEVELS",
    "FALLBACK_MODELS",
    "MODELS_TTL_SEC",
    "VALID_BREADTH_MODES",
    "ZOE_LENSES",
    "ZOE_LENSES_MAP",
    "ZOE_PERSONA",
    "add_zoe_note",
    "chat_sync",
    "clear_zoe_history",
    "delete_zoe_note",
    "diverge_and_score",
    "get_zoe_state",
    "handle_ws_zoe",
    "list_agy_conversations",
    "list_agy_models",
    "synthesize_breadth",
    "validate_breadth_mode",
    "validate_effort",
    "validate_lens",
    "validate_model",
    "validate_phi",
]
