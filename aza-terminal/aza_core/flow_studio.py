"""
Flow Video & Storyboard Studio Backend — pure Python 3.13 stdlib.

Unifies:
- Dual Google Flow (`veo-2.0-generate-001`) + Open-Weights (`flux_lora_i2v_wan2.1_liveportrait`)
  multi-shot storyboard choreography (`2..6` shots across `9:16`, `16:9`, `1:1`).
- Optional Gemini `gemini-2.5-flash` REST director with seamless deterministic
  `local_pixel_director` offline fallback.
- Tensor ARMv8.2 NEON INT8 adjacent-shot continuity (`embed_text_int8` + `fast_int8_cosine`).
- Director Style Accessible Volume A_0.15(p) & Shannon Kloster K_shannon(p) (`residual < 1e-12`).
- Rich XML-validated Dark-Cinema Animated Storyboard SVG (`render_flow_animatic_svg`)
  with atomic `/home/droid/poems/flow_previews` and `/mnt/shared/Pictures` export.
"""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import html
import json
import math
import os
import pwd
import re
import shlex
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

from . import BadRequestError, get_data_dir, get_poems_dir, get_workspace_dir
from .creative_breadth import evaluate_candidates
from .poetry_studio import slugify
from .simd_accel import embed_text_int8, fast_int8_cosine, get_simd_status

VALID_FLOW_BACKENDS: tuple[str, ...] = ("hybrid", "google_flow", "open_weights")
VALID_ASPECT_RATIOS: tuple[str, ...] = ("9:16", "16:9", "1:1")
VALID_FLOW_MODES: tuple[str, ...] = ("auto", "gemini", "local")

FLOW_STORYBOARDS_FILE = "flow_storyboards.json"
MAX_FLOW_STORYBOARDS = 25
MAX_NESTING_DEPTH = 48

DEFAULT_CHARACTER_NAME = "Zoe"
DEFAULT_LORA_ID = "zoe-pixel-v2.safetensors"
DEFAULT_KEYFRAME_URI = "local://zoe_pixel_keyframe.png"
HYBRID_AGENT_ENV_PATH = Path("/home/droid/hybrid-video-agent/.env")

ALLOWED_KEYFRAME_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_SAFE_KEYFRAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
_SAFE_LORA_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,119}$")
_STORYBOARD_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_TOKEN_RE = re.compile(r"[a-z0-9']+")
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")

_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is",
        "it", "with", "as", "by", "at", "from", "into", "around", "across",
    }
)

FLOW_PRESETS: list[dict[str, Any]] = [
    {
        "id": "neon_monologue",
        "label": "Neon Monologue",
        "title": "Rain-Slicked Neon Monologue",
        "aspect_ratio": "9:16",
        "shots": 4,
        "backend": "hybrid",
        "description": "Vertical 9:16 rain-lit cyberpunk character monologue with cyan-amber bokeh.",
        "prompt": (
            "Zoe stands beneath indigo rain and warm amber neon outside a midnight pocket lab, "
            "delivering a quiet monologue as reflections ripple across wet glass."
        ),
    },
    {
        "id": "cyber_atelier",
        "label": "Cyber Atelier",
        "title": "Cyber Atelier · Verse & Copper",
        "aspect_ratio": "16:9",
        "shots": 4,
        "backend": "hybrid",
        "description": "Widescreen 16:9 creative studio choreography with glowing oscilloscopes and copper looms.",
        "prompt": (
            "Inside a sunlit cyber atelier lined with glowing SVG oscilloscopes and copper circuit looms, "
            "Zoe sketches living stanzas into suspended light projections."
        ),
    },
    {
        "id": "desert_horizon",
        "label": "Desert Horizon",
        "title": "Twilight Desert Horizon",
        "aspect_ratio": "1:1",
        "shots": 4,
        "backend": "google_flow",
        "description": "Square 1:1 blue-hour obsidian dunes with brass telemetry optics and auroral sky.",
        "prompt": (
            "At blue-hour twilight across wind-carved obsidian dunes, Zoe calibrates a brass field "
            "transceiver as auroral telemetry arcs ignite the horizon."
        ),
    },
]

FLOW_PRESETS_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in FLOW_PRESETS}

_flow_lock = asyncio.Lock()


def _chown_droid_best_effort(target: Path) -> None:
    if os.geteuid() != 0:
        return
    try:
        pw = pwd.getpwnam("droid")
        os.chown(target, pw.pw_uid, pw.pw_gid)
    except (KeyError, OSError):
        pass


def _xml_escape(val: Any) -> str:
    cleaned = _XML_ILLEGAL_RE.sub("", str(val if val is not None else ""))
    return html.escape(cleaned, quote=True)


def _truncate(text: str, max_chars: int) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max(1, max_chars - 1)].rstrip() + "…"


def _reject_null_bytes_and_non_finite(obj: Any, path: str = "payload") -> None:
    stack: list[tuple[Any, str, int]] = [(obj, path, 0)]
    while stack:
        cur, cur_path, depth = stack.pop()
        if depth > MAX_NESTING_DEPTH:
            raise BadRequestError(f"Payload nesting exceeds {MAX_NESTING_DEPTH} levels at {cur_path}")
        if isinstance(cur, str):
            if "\x00" in cur:
                raise BadRequestError(f"Null byte not allowed in {cur_path}")
        elif isinstance(cur, float):
            if not math.isfinite(cur):
                raise BadRequestError(f"Non-finite float not allowed in {cur_path}")
        elif isinstance(cur, dict):
            for k, v in cur.items():
                if not isinstance(k, str) or "\x00" in k:
                    raise BadRequestError(f"Invalid key at {cur_path}")
                stack.append((v, f"{cur_path}.{k}", depth + 1))
        elif isinstance(cur, (list, tuple)):
            for idx, item in enumerate(cur):
                stack.append((item, f"{cur_path}[{idx}]", depth + 1))


def _get_storyboards_path() -> Path:
    return get_data_dir() / FLOW_STORYBOARDS_FILE


def _get_uploads_dir() -> Path:
    return Path(os.environ.get("AZA_UPLOADS_DIR") or (get_workspace_dir() / "uploads"))


def _read_flow_env_secrets() -> dict[str, str]:
    """
    Internal helper reading optional env configuration from `/home/droid/hybrid-video-agent/.env`
    overlaid with `os.environ`. NEVER return values from this dict in API responses!
    """
    merged: dict[str, str] = {}
    env_file = Path(os.environ.get("AZA_HYBRID_ENV_FILE") or HYBRID_AGENT_ENV_PATH)
    try:
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                key = k.strip()
                val = v.strip().strip('"').strip("'")
                if key:
                    merged[key] = val
    except OSError:
        pass

    for key in ("GEMINI_API_KEY", "VIDEO_WORKER_URL", "VIDEO_WORKER_API_KEY"):
        if key in os.environ:
            merged[key] = (os.environ.get(key) or "").strip()

    return merged


def _is_gemini_key_valid(raw_key: Optional[str]) -> bool:
    if not raw_key:
        return False
    cleaned = raw_key.strip()
    return bool(cleaned) and cleaned != "your_gemini_api_key_here"


def _is_worker_url_valid(raw_url: Optional[str]) -> bool:
    if not raw_url:
        return False
    cleaned = raw_url.strip()
    return cleaned.startswith("http://") or cleaned.startswith("https://")


def _list_keyframes_sync(uploads_dir: Path) -> list[dict[str, Any]]:
    items: list[tuple[float, dict[str, Any]]] = []
    if uploads_dir.is_dir():
        try:
            entries = list(uploads_dir.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            name = entry.name
            if name.startswith(".") or entry.is_symlink():
                continue
            if not entry.is_file():
                continue
            if entry.suffix.lower() not in ALLOWED_KEYFRAME_EXTS:
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            path_str = str(entry)
            items.append(
                (
                    st.st_mtime,
                    {
                        "filename": name,
                        "path": path_str,
                        "uri": f"file://{path_str}",
                        "size_bytes": st.st_size,
                        "mtime": st.st_mtime,
                    },
                )
            )
    items.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in items[:30]]


def _load_storyboards_sync(path: Path) -> list[dict[str, Any]]:
    try:
        if not path.is_file():
            return []
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, list):
            return []
        return [item for item in loaded if isinstance(item, dict)][:MAX_FLOW_STORYBOARDS]
    except Exception:
        return []


def _save_storyboards_sync(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _chown_droid_best_effort(path.parent)
    tmp = path.parent / f".{path.name}.tmp.{uuid.uuid4().hex[:6]}"
    payload = json.dumps(items[:MAX_FLOW_STORYBOARDS], indent=2, ensure_ascii=False)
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


def _validate_str_field(
    raw: dict[str, Any],
    field: str,
    *,
    default: Optional[str] = None,
    min_len: int = 0,
    max_len: int = 1200,
    allow_empty_fallback: bool = False,
) -> str:
    if field not in raw or raw[field] is None:
        if default is not None:
            return default
        raise BadRequestError(f"{field} is required")
    val = raw[field]
    if isinstance(val, bool) or not isinstance(val, str):
        raise BadRequestError(f"Invalid {field}: expected string")
    if "\x00" in val:
        raise BadRequestError(f"Invalid {field}: null byte not allowed")
    cleaned = val.strip()
    if not cleaned and allow_empty_fallback and default is not None:
        return default
    if len(cleaned) < min_len:
        raise BadRequestError(f"Invalid {field}: must be at least {min_len} character(s)")
    if len(cleaned) > max_len:
        raise BadRequestError(f"Invalid {field}: must be at most {max_len} characters")
    return cleaned


def _validate_shots_count(raw_val: Any, default: int = 4) -> int:
    if raw_val is None:
        return default
    if isinstance(raw_val, bool) or not isinstance(raw_val, int):
        raise BadRequestError("Invalid shots: expected integer in [2, 6]")
    if raw_val < 2 or raw_val > 6:
        raise BadRequestError(f"Invalid shots {raw_val}: must be between 2 and 6")
    return raw_val


def _validate_bool_field(raw: dict[str, Any], field: str, default: bool) -> bool:
    if field not in raw or raw[field] is None:
        return default
    val = raw[field]
    if not isinstance(val, bool):
        raise BadRequestError(f"Invalid {field}: expected boolean")
    return val


def _validate_and_resolve_keyframe(raw_keyframe: Any, uploads_dir: Path) -> tuple[str, str]:
    """
    Validate optional `keyframe` parameter (rejecting booleans, null bytes, `..`,
    slash traversal, and unsupported extensions) and return `(keyframe_label, keyframe_uri)`.
    """
    if raw_keyframe is None:
        keyframes = _list_keyframes_sync(uploads_dir)
        if keyframes:
            top = keyframes[0]
            return str(top["filename"]), str(top["uri"])
        return DEFAULT_KEYFRAME_URI, DEFAULT_KEYFRAME_URI

    if isinstance(raw_keyframe, bool) or not isinstance(raw_keyframe, str):
        raise BadRequestError("Invalid keyframe: expected string")
    if "\x00" in raw_keyframe:
        raise BadRequestError("Invalid keyframe: null byte not allowed")

    cleaned = raw_keyframe.strip()
    if not cleaned:
        keyframes = _list_keyframes_sync(uploads_dir)
        if keyframes:
            top = keyframes[0]
            return str(top["filename"]), str(top["uri"])
        return DEFAULT_KEYFRAME_URI, DEFAULT_KEYFRAME_URI

    if ".." in cleaned or "\\" in cleaned:
        raise BadRequestError("Invalid keyframe: path traversal is not allowed")

    if cleaned.startswith("local://"):
        tail = cleaned[len("local://") :]
        if "/" in tail or ":" in tail or not _SAFE_KEYFRAME_RE.fullmatch(tail):
            raise BadRequestError("Invalid local:// keyframe URI")
        ext = Path(tail).suffix.lower()
        if ext not in ALLOWED_KEYFRAME_EXTS:
            raise BadRequestError("Unsupported keyframe image extension")
        return cleaned, cleaned

    if "/" in cleaned or ":" in cleaned or cleaned.startswith(".") or not _SAFE_KEYFRAME_RE.fullmatch(cleaned):
        raise BadRequestError("Invalid keyframe filename")
    ext = Path(cleaned).suffix.lower()
    if ext not in ALLOWED_KEYFRAME_EXTS:
        raise BadRequestError("Unsupported keyframe extension: expected .png, .jpg, .jpeg, or .webp")

    candidate_path = uploads_dir / cleaned
    if candidate_path.is_symlink():
        raise BadRequestError("Invalid keyframe: symlinks are not allowed")
    try:
        resolved_uploads = uploads_dir.resolve()
        resolved_target = candidate_path.resolve()
        if resolved_target.parent != resolved_uploads:
            raise BadRequestError("Invalid keyframe path")
    except OSError:
        raise BadRequestError("Invalid keyframe path")

    return cleaned, f"file://{candidate_path}"


def _validate_storyboard_id(sb_id: Any) -> str:
    if isinstance(sb_id, bool) or not isinstance(sb_id, str):
        raise BadRequestError("Invalid storyboard id")
    if "\x00" in sb_id:
        raise BadRequestError("Null byte not allowed in storyboard id")
    cleaned = sb_id.strip()
    if (
        not cleaned
        or len(cleaned) > 80
        or ".." in cleaned
        or cleaned in (".", "..")
        or not _STORYBOARD_ID_RE.fullmatch(cleaned)
    ):
        raise BadRequestError(f"Invalid storyboard id: {sb_id!r}")
    return cleaned


def _extract_subject_keywords(prompt: str) -> str:
    words = [w for w in _TOKEN_RE.findall(prompt.lower()) if w not in _STOPWORDS and len(w) > 2]
    if not words:
        return "neon pocket studio"
    seen: list[str] = []
    for w in words:
        if w not in seen:
            seen.append(w)
        if len(seen) >= 5:
            break
    return " ".join(seen)


def _derive_default_title(prompt: str) -> str:
    first_clause = re.split(r"[.!?\n—;]+", prompt.strip())[0].strip()
    if not first_clause:
        return "Untitled Flow Sequence"
    words = first_clause.split()[:7]
    candidate = " ".join(words).strip(" ,:-")
    return (candidate[:76] + "…") if len(candidate) > 78 else (candidate or "Untitled Flow Sequence")


def _attach_render_specs(
    shot: dict[str, Any],
    *,
    shot_number: int,
    character_name: str,
    lora_id: str,
    keyframe_uri: str,
    aspect_ratio: str,
) -> dict[str, Any]:
    beat_title = _truncate(shot.get("beat_title") or f"Beat {shot_number}", 64)
    dialogue = _truncate(shot.get("dialogue") or f"{character_name} holds the frame in focused silence.", 220)
    emotion_raw = str(shot.get("emotion") or "focused").strip().lower()
    emotion = re.sub(r"[^a-z0-9_-]+", "", emotion_raw)[:24] or "focused"
    motion_prompt = _truncate(
        shot.get("motion_prompt")
        or f"{character_name} moves with {emotion} presence, subtle natural breath and eye contact",
        260,
    )
    camera_move = _truncate(
        shot.get("camera_move") or "smooth 35mm dolly push-in, shallow depth of field, 24fps",
        160,
    )
    lighting = _truncate(
        shot.get("lighting") or "cyan-amber cinema key light, soft volumetric rim glow",
        160,
    )
    raw_dur = shot.get("duration_sec")
    duration_sec = int(raw_dur) if (not isinstance(raw_dur, bool) and isinstance(raw_dur, int) and raw_dur in (4, 5)) else (5 if shot_number == 1 else 4)

    veo_spec = {
        "engine": "google_flow_veo",
        "model": "veo-2.0-generate-001",
        "shot_number": shot_number,
        "ingredient_image": keyframe_uri,
        "prompt": f"{character_name}: {motion_prompt}. Lighting: {lighting}. Camera: {camera_move}.",
        "aspect_ratio": aspect_ratio,
        "duration_seconds": duration_sec,
        "synthid_watermark": True,
    }
    worker_payload = {
        "engine": "open_weights_worker",
        "pipeline": "flux_lora_i2v_wan2.1_liveportrait",
        "shot_number": shot_number,
        "character_name": character_name,
        "image_url": keyframe_uri,
        "lora_id": lora_id,
        "motion_prompt": motion_prompt,
        "camera_move": camera_move,
        "lighting": lighting,
        "dialogue": dialogue,
        "emotion": emotion,
        "aspect_ratio": aspect_ratio,
        "duration_sec": duration_sec,
        "num_frames": 49,
        "fps": 16,
    }
    return {
        "shot_number": shot_number,
        "beat_title": beat_title,
        "dialogue": dialogue,
        "emotion": emotion,
        "motion_prompt": motion_prompt,
        "camera_move": camera_move,
        "lighting": lighting,
        "duration_sec": duration_sec,
        "veo_spec": veo_spec,
        "worker_payload": worker_payload,
    }


def _local_pixel_director(
    *,
    prompt: str,
    shots_count: int,
    aspect_ratio: str,
    character_name: str,
    lora_id: str,
    keyframe_uri: str,
) -> list[dict[str, Any]]:
    """Deterministic zero-dependency multi-shot cinema director for offline / local runs."""
    digest = hashlib.sha256(
        f"{character_name}:{aspect_ratio}:{shots_count}:{prompt}".encode("utf-8")
    ).digest()
    subject = _extract_subject_keywords(prompt)
    lower_p = prompt.lower()

    if any(w in lower_p for w in ("desert", "dune", "sun", "horizon", "twilight")):
        palette = "blue-hour cobalt sky with warm tungsten brass rim light and atmospheric dust"
    elif any(w in lower_p for w in ("atelier", "copper", "sunlit", "solar", "studio")):
        palette = "warm copper key light balanced against cyan oscilloscope glow and soft haze"
    else:
        palette = "indigo rain-slicked neon key light with warm amber rim reflections and wet bokeh"

    beat_templates = [
        (
            "Establishing Frame",
            "curious",
            f"{character_name} enters the scene amid {subject}, coat catching ambient light as eyes lock onto the lens",
            f"wide-to-medium 28mm anamorphic establishing glide ({aspect_ratio} framing), gentle parallax",
            f"{palette}, deep shadow contrast",
            f"Every clear signal starts before the noise wakes up — watch how {subject} comes into focus.",
            5,
        ),
        (
            "Kinetic Focus",
            "inspired",
            f"{character_name} leans in beside {subject}, fingers tracing luminous telemetry arcs with expressive precision",
            "smooth orbital 35mm tracking dolly, shallow f/1.8 depth of field",
            f"{palette}, crisp specular highlights across foreground glass",
            f"We keep three live pathways open across {subject} so the scene never collapses onto a flat rail.",
            4,
        ),
        (
            "The Turn (Volta)",
            "playful",
            f"{character_name} pivots toward camera with a knowing half-smile amid {subject}, subtle head tilt and breath",
            "intimate 50mm close-up rack focus from foreground reflection to eyes",
            f"{palette}, luminous rim halo and soft filmic halation",
            "Right at the threshold gate, the quiet third angle turns constraint into cinema.",
            4,
        ),
        (
            "Horizon Synthesis",
            "warm",
            f"{character_name} steps forward as {subject} illuminates the frame, calm confident gaze holding steady",
            "slow crane pull-back revealing full atmospheric geometry, steady 24fps cadence",
            f"{palette}, balanced key-to-fill glow",
            f"Frame locked on Tensor silicon — {subject} carried cleanly from spark to cut.",
            5,
        ),
        (
            "Resonance Echo",
            "calm",
            f"{character_name} pauses beside {subject} as drifting light motes settle across the lens plane",
            "subtle handheld micro-sway, 40mm cinema prime, velvety bokeh",
            f"{palette}, quiet nocturnal afterglow",
            "Hold the cadence one beat longer; let the echo finish the line.",
            4,
        ),
        (
            "Closing Hold",
            "focused",
            f"{character_name} offers a subtle parting nod amid {subject} before stepping into soft silhouette",
            "locked-off portrait composition, slow shutter shimmer fade",
            f"{palette}, gentle vignette falloff to obsidian black",
            "Cut clean — zero wasted frames, story intact.",
            5,
        ),
    ]

    rotation = digest[0] % 2
    built_shots: list[dict[str, Any]] = []
    for i in range(shots_count):
        tpl = beat_templates[i] if i < len(beat_templates) else beat_templates[-1]
        beat_title, emotion, motion_p, cam_m, light_s, dial_s, dur = tpl
        if i == 1 and rotation == 1:
            emotion = "witty"
        built_shots.append(
            _attach_render_specs(
                {
                    "beat_title": beat_title,
                    "dialogue": dial_s,
                    "emotion": emotion,
                    "motion_prompt": motion_p,
                    "camera_move": cam_m,
                    "lighting": light_s,
                    "duration_sec": dur,
                },
                shot_number=i + 1,
                character_name=character_name,
                lora_id=lora_id,
                keyframe_uri=keyframe_uri,
                aspect_ratio=aspect_ratio,
            )
        )
    return built_shots


def _call_gemini_director_sync(
    *,
    api_key: str,
    prompt: str,
    shots_count: int,
    aspect_ratio: str,
    character_name: str,
) -> tuple[Optional[str], list[dict[str, Any]]]:
    """Call Gemini `gemini-2.5-flash` REST endpoint with strict 15s timeout via urllib.request."""
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    sys_prompt = (
        f"You are a cinematic video storyboard director for character '{character_name}' "
        f"framing a {shots_count}-shot sequence in {aspect_ratio} aspect ratio.\n"
        "Return ONLY valid JSON object with keys:\n"
        '- "title": short cinematic title (<= 70 chars)\n'
        f'- "shots": array of exactly {shots_count} objects, each with keys: '
        '"shot_number" (1..N), "beat_title", "dialogue", "emotion", '
        '"motion_prompt" (include character name and visual continuity anchors), '
        '"camera_move", "lighting" (consistent scene palette), "duration_sec" (integer 4 or 5).'
    )
    req_body = json.dumps(
        {
            "systemInstruction": {"parts": [{"text": sys_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.75},
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=req_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    candidates = payload.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        raise ValueError("Empty Gemini candidates")
    parts = ((candidates[0].get("content") or {}).get("parts")) or []
    if not parts or not isinstance(parts[0], dict):
        raise ValueError("Empty Gemini content parts")
    raw_text = str(parts[0].get("text") or "").strip()
    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.IGNORECASE | re.DOTALL).strip()
    parsed = json.loads(raw_text)

    if isinstance(parsed, list):
        raw_shots = parsed
        gem_title: Optional[str] = None
    elif isinstance(parsed, dict):
        raw_shots = parsed.get("shots")
        t_val = parsed.get("title")
        gem_title = t_val.strip()[:80] if isinstance(t_val, str) and t_val.strip() else None
    else:
        raise ValueError("Unexpected Gemini JSON root")

    if not isinstance(raw_shots, list) or not raw_shots:
        raise ValueError("Gemini JSON missing shots array")
    dict_shots = [s for s in raw_shots if isinstance(s, dict)]
    if not dict_shots:
        raise ValueError("No valid shot objects in Gemini response")
    return gem_title, dict_shots


def _compute_shot_continuity_and_breadth(
    *,
    prompt: str,
    character_name: str,
    lora_id: str,
    aspect_ratio: str,
    shots_list: list[dict[str, Any]],
) -> tuple[list[float], float, dict[str, Any]]:
    """
    Compute:
    1. Tensor NEON INT8 Shot Continuity (`continuity_scores` + `mean_continuity` in `[0, 1]`).
    2. Director Style Accessible Volume A_{0.15}(p) & Shannon Kloster K_shannon(p) via `evaluate_candidates`.
    """
    embeddings: list[list[int]] = []
    for shot in shots_list:
        shot_anchor = (
            f"{character_name} {lora_id} "
            f"{shot.get('motion_prompt', '')} "
            f"{shot.get('lighting', '')}"
        )
        embeddings.append(embed_text_int8(shot_anchor, dim=64))

    continuity_scores: list[float] = []
    for i in range(len(embeddings) - 1):
        cos_val = fast_int8_cosine(embeddings[i], embeddings[i + 1])
        continuity_scores.append(round(cos_val, 4))

    if continuity_scores:
        clamped = [max(0.0, min(1.0, (c if c >= 0.0 else 0.5 * (c + 1.0)))) for c in continuity_scores]
        mean_continuity = round(max(0.0, min(1.0, sum(clamped) / len(clamped))), 4)
    else:
        mean_continuity = 1.0

    subject = _extract_subject_keywords(prompt)
    lead_light = str(shots_list[0].get("lighting", "neon key light")) if shots_list else "neon key light"
    lead_cam = str(shots_list[0].get("camera_move", "35mm dolly")) if shots_list else "35mm dolly"

    director_candidates = [
        {
            "id": "style-neon-noir",
            "angle": "anamorphic-noir",
            "title": "Anamorphic Dark Cinema",
            "text": (
                f"Frame {character_name} across {subject} with {lead_light}, wet specular reflections, "
                f"and controlled {aspect_ratio} {lead_cam} pacing."
            ),
            "quality": 0.91,
        },
        {
            "id": "style-kinetic-pulse",
            "angle": "kinetic-dolly",
            "title": "Kinetic Handheld Pulse",
            "text": (
                f"Drive tactile momentum through {subject} using orbital 35mm tracking, intimate eye-line "
                f"cuts, and live vocal lip-sync energy for {character_name}."
            ),
            "quality": 0.84,
        },
        {
            "id": "style-poetic-macro",
            "angle": "poetic-macro",
            "title": "Poetic Macro Chiaroscuro",
            "text": (
                f"Alternate macro Shallow-DOF details of {subject} with quiet contemplative close-ups "
                f"so {character_name}'s dialogue lands on crisp visual turns."
            ),
            "quality": 0.78,
        },
        {
            "id": "style-atelier-glow",
            "angle": "cyber-atelier",
            "title": "Warm Copper & Cyan Atelier",
            "text": (
                f"Balance warm tungsten-copper skin tones on {character_name} against cool cyan telemetry "
                f"overlays across {len(shots_list)} continuous beats."
            ),
            "quality": 0.69,
        },
        {
            "id": "style-static-locked",
            "angle": "minimal-locked",
            "title": "Static Tripod Baseline",
            "text": (
                f"Single locked-off wide camera observing {subject} with minimal lens movement "
                f"and neutral flat studio illumination."
            ),
            "quality": 0.34,
        },
    ]

    eval_res = evaluate_candidates(
        candidates=director_candidates,
        tau=0.15,
        seed_prompt=prompt,
        lens="storyteller",
        deduplicate=True,
        phi_name="shannon",
    )
    director_breadth = {
        "tau": 0.15,
        "a_tau": int(eval_res["metrics"]["a_tau"]),
        "regime": eval_res["metrics"]["regime"],
        "regime_label": eval_res["metrics"]["regime_label"],
        "kloster_shannon": float(eval_res["kloster"]["value"]),
        "layer_cake_value": float(eval_res["kloster"]["layer_cake_value"]),
        "residual": float(eval_res["kloster"]["residual"]),
        "kernels": eval_res["kloster"]["kernels"],
        "autonomy": eval_res["kloster"]["autonomy"],
        "lead_style": (
            eval_res["candidates"][0]["title"] if eval_res.get("candidates") else "Anamorphic Dark Cinema"
        ),
        "candidates": eval_res["candidates"],
    }
    return continuity_scores, mean_continuity, director_breadth


async def get_flow_state() -> dict[str, Any]:
    """Return saved Flow storyboards, uploaded keyframes, non-secret env readiness, SIMD status, and presets."""
    sb_path = _get_storyboards_path()
    uploads_dir = _get_uploads_dir()
    async with _flow_lock:
        storyboards = await asyncio.to_thread(_load_storyboards_sync, sb_path)
    keyframes = await asyncio.to_thread(_list_keyframes_sync, uploads_dir)
    secrets = await asyncio.to_thread(_read_flow_env_secrets)

    gemini_configured = _is_gemini_key_valid(secrets.get("GEMINI_API_KEY"))
    worker_configured = _is_worker_url_valid(secrets.get("VIDEO_WORKER_URL"))
    simd_st = get_simd_status()

    return {
        "ok": True,
        "storyboards": storyboards,
        "count": len(storyboards),
        "keyframes": keyframes,
        "uploads_dir": str(uploads_dir),
        "default_keyframe": DEFAULT_KEYFRAME_URI,
        "gemini_configured": gemini_configured,
        "worker_configured": worker_configured,
        "backends": list(VALID_FLOW_BACKENDS),
        "aspect_ratios": list(VALID_ASPECT_RATIOS),
        "modes": list(VALID_FLOW_MODES),
        "presets": [dict(p) for p in FLOW_PRESETS],
        "simd": simd_st,
    }


async def create_flow_storyboard(raw: Any) -> dict[str, Any]:
    """Validate parameters, synthesize a 2..6 shot Flow storyboard, score NEON INT8 continuity & Kloster breadth, and optionally persist."""
    if not isinstance(raw, dict):
        raise BadRequestError("Storyboard payload must be a JSON object")
    _reject_null_bytes_and_non_finite(raw)

    preset_obj: Optional[dict[str, Any]] = None
    if "preset" in raw and raw["preset"] is not None:
        preset_id = _validate_str_field(raw, "preset", min_len=1, max_len=64)
        if preset_id not in FLOW_PRESETS_MAP:
            raise BadRequestError(
                f"Invalid preset {preset_id!r}: expected one of {', '.join(FLOW_PRESETS_MAP)}"
            )
        preset_obj = FLOW_PRESETS_MAP[preset_id]

    default_prompt = preset_obj["prompt"] if preset_obj is not None else None
    prompt = _validate_str_field(raw, "prompt", default=default_prompt, min_len=1, max_len=1200)

    if "title" in raw and raw["title"] is not None:
        raw_title = _validate_str_field(raw, "title", min_len=0, max_len=80)
        title = raw_title if raw_title else (preset_obj["title"] if preset_obj else _derive_default_title(prompt))
    elif preset_obj is not None and ("prompt" not in raw or raw["prompt"] is None):
        title = str(preset_obj["title"])
    else:
        title = _derive_default_title(prompt)

    default_shots = int(preset_obj["shots"]) if preset_obj is not None else 4
    shots_count = _validate_shots_count(raw.get("shots"), default=default_shots)

    default_backend = str(preset_obj["backend"]) if preset_obj is not None else "hybrid"
    backend = _validate_str_field(
        raw, "backend", default=default_backend, min_len=1, max_len=32, allow_empty_fallback=True
    )
    if backend not in VALID_FLOW_BACKENDS:
        raise BadRequestError(
            f"Invalid backend {backend!r}: expected one of {', '.join(VALID_FLOW_BACKENDS)}"
        )

    default_ar = str(preset_obj["aspect_ratio"]) if preset_obj is not None else "9:16"
    aspect_ratio = _validate_str_field(
        raw, "aspect_ratio", default=default_ar, min_len=1, max_len=16, allow_empty_fallback=True
    )
    if aspect_ratio not in VALID_ASPECT_RATIOS:
        raise BadRequestError(
            f"Invalid aspect_ratio {aspect_ratio!r}: expected one of {', '.join(VALID_ASPECT_RATIOS)}"
        )

    mode = _validate_str_field(
        raw, "mode", default="auto", min_len=1, max_len=16, allow_empty_fallback=True
    )
    if mode not in VALID_FLOW_MODES:
        raise BadRequestError(
            f"Invalid mode {mode!r}: expected one of {', '.join(VALID_FLOW_MODES)}"
        )

    character_name = _validate_str_field(
        raw,
        "character_name",
        default=DEFAULT_CHARACTER_NAME,
        min_len=1,
        max_len=64,
        allow_empty_fallback=True,
    )

    lora_id = _validate_str_field(
        raw,
        "lora_id",
        default=DEFAULT_LORA_ID,
        min_len=1,
        max_len=120,
        allow_empty_fallback=True,
    )
    if ".." in lora_id or "/" in lora_id or "\\" in lora_id or not _SAFE_LORA_RE.fullmatch(lora_id):
        raise BadRequestError("Invalid lora_id: unsafe characters or path traversal")

    save_flag = _validate_bool_field(raw, "save", default=True)

    uploads_dir = _get_uploads_dir()
    keyframe_label, keyframe_uri = await asyncio.to_thread(
        _validate_and_resolve_keyframe, raw.get("keyframe"), uploads_dir
    )

    secrets = await asyncio.to_thread(_read_flow_env_secrets)
    api_key = secrets.get("GEMINI_API_KEY") or ""
    has_gemini = _is_gemini_key_valid(api_key)

    local_shots = _local_pixel_director(
        prompt=prompt,
        shots_count=shots_count,
        aspect_ratio=aspect_ratio,
        character_name=character_name,
        lora_id=lora_id,
        keyframe_uri=keyframe_uri,
    )

    source = "local"
    fallback_used = False
    shots_list = local_shots

    if mode == "gemini" or (mode == "auto" and has_gemini):
        if has_gemini:
            try:
                gem_title, raw_gem_shots = await asyncio.to_thread(
                    _call_gemini_director_sync,
                    api_key=api_key,
                    prompt=prompt,
                    shots_count=shots_count,
                    aspect_ratio=aspect_ratio,
                    character_name=character_name,
                )
                merged_shots: list[dict[str, Any]] = []
                for idx in range(shots_count):
                    base_obj = raw_gem_shots[idx] if idx < len(raw_gem_shots) else local_shots[idx]
                    merged_shots.append(
                        _attach_render_specs(
                            base_obj,
                            shot_number=idx + 1,
                            character_name=character_name,
                            lora_id=lora_id,
                            keyframe_uri=keyframe_uri,
                            aspect_ratio=aspect_ratio,
                        )
                    )
                shots_list = merged_shots
                source = "gemini"
                if gem_title and ("title" not in raw or raw["title"] is None):
                    title = gem_title
            except Exception:
                shots_list = local_shots
                source = "local"
                fallback_used = True
        else:
            fallback_used = mode == "gemini"

    continuity_scores, mean_continuity, director_breadth = _compute_shot_continuity_and_breadth(
        prompt=prompt,
        character_name=character_name,
        lora_id=lora_id,
        aspect_ratio=aspect_ratio,
        shots_list=shots_list,
    )

    simd_st = get_simd_status()
    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    total_duration_sec = sum(int(s["duration_sec"]) for s in shots_list)

    sb: dict[str, Any] = {
        "id": f"sb-{uuid.uuid4().hex[:8]}",
        "created_at": created_at,
        "title": title,
        "prompt": prompt,
        "source": source,
        "director_engine": "gemini-2.5-flash" if source == "gemini" else "local_pixel_director",
        "fallback_used": fallback_used,
        "backend": backend,
        "aspect_ratio": aspect_ratio,
        "mode": mode,
        "character_name": character_name,
        "lora_id": lora_id,
        "keyframe": keyframe_label,
        "keyframe_uri": keyframe_uri,
        "shot_count": len(shots_list),
        "total_duration_sec": total_duration_sec,
        "shots": shots_list,
        "continuity_scores": continuity_scores,
        "mean_continuity": mean_continuity,
        "continuity": {
            "scores": continuity_scores,
            "mean": mean_continuity,
            "dim": 64,
            "simd_accelerated": bool(simd_st["loaded"]),
        },
        "a_tau": director_breadth["a_tau"],
        "kloster_shannon": director_breadth["kloster_shannon"],
        "kloster_residual": director_breadth["residual"],
        "kloster": {
            "phi": "shannon",
            "tau": director_breadth["tau"],
            "a_tau": director_breadth["a_tau"],
            "value": director_breadth["kloster_shannon"],
            "layer_cake_value": director_breadth["layer_cake_value"],
            "residual": director_breadth["residual"],
            "kernels": director_breadth["kernels"],
            "autonomy": director_breadth["autonomy"],
        },
        "director_breadth": director_breadth,
    }

    if save_flag:
        sb_path = _get_storyboards_path()
        async with _flow_lock:
            existing = await asyncio.to_thread(_load_storyboards_sync, sb_path)
            updated = [sb, *[item for item in existing if item.get("id") != sb["id"]]][
                :MAX_FLOW_STORYBOARDS
            ]
            await asyncio.to_thread(_save_storyboards_sync, sb_path, updated)

    return {
        "ok": True,
        "saved": save_flag,
        "storyboard": sb,
        "simd": simd_st,
    }


def _normalize_inline_storyboard(raw_sb: Any) -> dict[str, Any]:
    if not isinstance(raw_sb, dict):
        raise BadRequestError("storyboard must be a JSON object")
    _reject_null_bytes_and_non_finite(raw_sb, path="storyboard")

    raw_shots = raw_sb.get("shots")
    if not isinstance(raw_shots, list) or len(raw_shots) < 2 or len(raw_shots) > 6:
        raise BadRequestError("storyboard.shots must be a list of 2 to 6 shot objects")
    for i, item in enumerate(raw_shots):
        if not isinstance(item, dict):
            raise BadRequestError(f"storyboard.shots[{i}] must be a JSON object")

    title = _validate_str_field(
        raw_sb, "title", default="Inline Flow Storyboard", min_len=1, max_len=80, allow_empty_fallback=True
    )
    prompt = _validate_str_field(
        raw_sb, "prompt", default=title, min_len=1, max_len=1200, allow_empty_fallback=True
    )
    aspect_ratio = _validate_str_field(
        raw_sb, "aspect_ratio", default="9:16", min_len=1, max_len=16, allow_empty_fallback=True
    )
    if aspect_ratio not in VALID_ASPECT_RATIOS:
        raise BadRequestError(
            f"Invalid storyboard.aspect_ratio {aspect_ratio!r}: expected one of {', '.join(VALID_ASPECT_RATIOS)}"
        )
    backend = _validate_str_field(
        raw_sb, "backend", default="hybrid", min_len=1, max_len=32, allow_empty_fallback=True
    )
    if backend not in VALID_FLOW_BACKENDS:
        raise BadRequestError(
            f"Invalid storyboard.backend {backend!r}: expected one of {', '.join(VALID_FLOW_BACKENDS)}"
        )
    character_name = _validate_str_field(
        raw_sb,
        "character_name",
        default=DEFAULT_CHARACTER_NAME,
        min_len=1,
        max_len=64,
        allow_empty_fallback=True,
    )
    lora_id = _validate_str_field(
        raw_sb, "lora_id", default=DEFAULT_LORA_ID, min_len=1, max_len=120, allow_empty_fallback=True
    )
    if ".." in lora_id or "/" in lora_id or "\\" in lora_id or not _SAFE_LORA_RE.fullmatch(lora_id):
        raise BadRequestError("Invalid storyboard.lora_id")

    uploads_dir = _get_uploads_dir()
    keyframe_label, keyframe_uri = _validate_and_resolve_keyframe(raw_sb.get("keyframe"), uploads_dir)

    normalized_shots = [
        _attach_render_specs(
            s,
            shot_number=idx + 1,
            character_name=character_name,
            lora_id=lora_id,
            keyframe_uri=keyframe_uri,
            aspect_ratio=aspect_ratio,
        )
        for idx, s in enumerate(raw_shots)
    ]

    continuity_scores, mean_continuity, director_breadth = _compute_shot_continuity_and_breadth(
        prompt=prompt,
        character_name=character_name,
        lora_id=lora_id,
        aspect_ratio=aspect_ratio,
        shots_list=normalized_shots,
    )
    simd_st = get_simd_status()
    sb_id_raw = raw_sb.get("id")
    sb_id = _validate_storyboard_id(sb_id_raw) if sb_id_raw is not None else f"sb-{uuid.uuid4().hex[:8]}"

    return {
        "id": sb_id,
        "created_at": str(
            raw_sb.get("created_at")
            or datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        ),
        "title": title,
        "prompt": prompt,
        "source": str(raw_sb.get("source") or "local"),
        "backend": backend,
        "aspect_ratio": aspect_ratio,
        "character_name": character_name,
        "lora_id": lora_id,
        "keyframe": keyframe_label,
        "keyframe_uri": keyframe_uri,
        "shot_count": len(normalized_shots),
        "total_duration_sec": sum(int(s["duration_sec"]) for s in normalized_shots),
        "shots": normalized_shots,
        "continuity_scores": continuity_scores,
        "mean_continuity": mean_continuity,
        "continuity": {
            "scores": continuity_scores,
            "mean": mean_continuity,
            "dim": 64,
            "simd_accelerated": bool(simd_st["loaded"]),
        },
        "a_tau": director_breadth["a_tau"],
        "kloster_shannon": director_breadth["kloster_shannon"],
        "kloster_residual": director_breadth["residual"],
        "kloster": {
            "phi": "shannon",
            "tau": director_breadth["tau"],
            "a_tau": director_breadth["a_tau"],
            "value": director_breadth["kloster_shannon"],
            "layer_cake_value": director_breadth["layer_cake_value"],
            "residual": director_breadth["residual"],
            "kernels": director_breadth["kernels"],
            "autonomy": director_breadth["autonomy"],
        },
        "director_breadth": director_breadth,
    }


def render_flow_animatic_svg(sb: dict[str, Any]) -> str:
    """
    Render a rich, XML-validated Dark-Cinema Animated Storyboard SVG in exact
    `9:16` (`540x960`), `16:9` (`960x540`), or `1:1` (`720x720`) geometry.
    All dynamic strings are escaped via `html.escape(..., quote=True)` and verified
    with `xml.etree.ElementTree.fromstring`.
    """
    if not isinstance(sb, dict):
        raise BadRequestError("Storyboard must be a JSON object")

    aspect_ratio = str(sb.get("aspect_ratio") or "9:16")
    if aspect_ratio not in VALID_ASPECT_RATIOS:
        raise BadRequestError(f"Invalid aspect_ratio: {aspect_ratio!r}")

    shots = sb.get("shots")
    if not isinstance(shots, list) or not shots:
        raise BadRequestError("Storyboard must contain a non-empty shots list")

    if aspect_ratio == "9:16":
        width, height = 540, 960
    elif aspect_ratio == "16:9":
        width, height = 960, 540
    else:
        width, height = 720, 720

    n_shots = len(shots)
    title_raw = str(sb.get("title") or "Flow Storyboard")
    char_raw = str(sb.get("character_name") or DEFAULT_CHARACTER_NAME)
    backend_raw = str(sb.get("backend") or "hybrid")
    source_raw = str(sb.get("source") or "local")
    keyframe_raw = str(sb.get("keyframe") or DEFAULT_KEYFRAME_URI)
    total_dur = sum(int(s.get("duration_sec") or 4) for s in shots if isinstance(s, dict))

    cont_scores = sb.get("continuity_scores") if isinstance(sb.get("continuity_scores"), list) else []
    mean_cont = float(sb.get("mean_continuity") if isinstance(sb.get("mean_continuity"), (int, float)) else 0.0)

    db = sb.get("director_breadth") if isinstance(sb.get("director_breadth"), dict) else {}
    a_tau_val = int(sb.get("a_tau") if isinstance(sb.get("a_tau"), int) else db.get("a_tau", 3))
    k_shannon = float(
        sb.get("kloster_shannon")
        if isinstance(sb.get("kloster_shannon"), (int, float))
        else db.get("kloster_shannon", 0.0)
    )
    autonomy = db.get("autonomy") if isinstance(db.get("autonomy"), dict) else {}
    decision_str = str(autonomy.get("decision") or "act").upper()

    simd_st = get_simd_status()
    simd_badge = "NEON DOTPROD" if simd_st["dotprod"] else ("C SIMD" if simd_st["loaded"] else "PY STDLIB")

    title_max = 36 if width == 540 else (58 if width == 960 else 46)
    esc_title = _xml_escape(_truncate(title_raw, title_max))
    esc_char = _xml_escape(_truncate(char_raw, 22))
    esc_backend = _xml_escape(backend_raw.upper())
    esc_ar = _xml_escape(aspect_ratio)
    esc_source = _xml_escape(source_raw.upper())
    esc_keyframe = _xml_escape(_truncate(keyframe_raw, 28))
    esc_decision = _xml_escape(decision_str)
    esc_simd = _xml_escape(simd_badge)

    first_shot = shots[0] if isinstance(shots[0], dict) else {}
    lead_dialogue = _xml_escape(_truncate(str(first_shot.get("dialogue") or ""), 66 if width == 540 else 92))
    lead_cam = _xml_escape(_truncate(str(first_shot.get("camera_move") or "35mm anamorphic dolly"), 54))

    # Geometry per aspect ratio
    pad = 20
    inner_w = width - 2 * pad
    if aspect_ratio == "9:16":
        stage_y, stage_h = 88, 222
        cards_y, cards_h = 322, 542
        footer_y, footer_h = 876, 66
    elif aspect_ratio == "16:9":
        stage_y, stage_h = 78, 162
        cards_y, cards_h = 250, 214
        footer_y, footer_h = 474, 50
    else:  # 1:1
        stage_y, stage_h = 82, 186
        cards_y, cards_h = 280, 358
        footer_y, footer_h = 648, 54

    # Cinema stage camera path & reticles
    sx0 = float(pad)
    sy0 = float(stage_y)
    sw = float(inner_w)
    sh = float(stage_h)
    cx_mid = sx0 + sw * 0.5
    cy_mid = sy0 + sh * 0.5

    cam_pts: list[tuple[float, float]] = []
    for idx in range(n_shots):
        frac = (idx + 0.5) / max(1, n_shots)
        px = sx0 + sw * (0.14 + 0.72 * frac)
        wave = math.sin(idx * 1.45 + 0.4) * (sh * 0.18)
        py = cy_mid - wave
        cam_pts.append((px, py))

    path_cmds = [f"M {cam_pts[0][0]:.1f} {cam_pts[0][1]:.1f}"]
    for idx in range(1, len(cam_pts)):
        prev_x, prev_y = cam_pts[idx - 1]
        cur_x, cur_y = cam_pts[idx]
        mid_x = 0.5 * (prev_x + cur_x)
        path_cmds.append(f"C {mid_x:.1f} {prev_y:.1f}, {mid_x:.1f} {cur_y:.1f}, {cur_x:.1f} {cur_y:.1f}")
    cam_path_d = " ".join(path_cmds)

    pan_dx = round(sw * 0.035, 1)
    reticle_len = 16.0
    r_left = sx0 + 16.0
    r_right = sx0 + sw - 16.0
    r_top = sy0 + 26.0
    r_bot = sy0 + sh - 34.0

    stage_nodes: list[str] = []
    for idx, (px, py) in enumerate(cam_pts):
        color = "#38bdf8" if idx == 0 else ("#fbbf24" if idx == n_shots - 1 else "#c084fc")
        stage_nodes.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5.2" fill="#060a14" stroke="{color}" stroke-width="1.8"/>'
            f'<text x="{px:.1f}" y="{py - 9.0:.1f}" text-anchor="middle" fill="{color}" font-size="9" '
            f'font-weight="700" font-family="ui-monospace, Menlo, monospace">S{idx + 1}</text>'
        )

    # Shot strip cards
    shot_elems: list[str] = []
    accent_palette = ("#38bdf8", "#c084fc", "#fbbf24", "#34d399", "#f472b6", "#60a5fa")

    if aspect_ratio == "9:16":
        gap_y = 8.0
        card_h = (cards_h - gap_y * (n_shots - 1)) / n_shots
        for idx, s_raw in enumerate(shots):
            s = s_raw if isinstance(s_raw, dict) else {}
            cy = cards_y + idx * (card_h + gap_y)
            accent = accent_palette[idx % len(accent_palette)]
            s_num = int(s.get("shot_number") or (idx + 1))
            beat = _xml_escape(_truncate(str(s.get("beat_title") or f"Beat {s_num}"), 26))
            emo = _xml_escape(_truncate(str(s.get("emotion") or "focused"), 12))
            dur = int(s.get("duration_sec") or 4)
            mot = _xml_escape(_truncate(str(s.get("motion_prompt") or ""), 66))
            cam_lgt = _xml_escape(
                _truncate(f"{s.get('camera_move', '')} · {s.get('lighting', '')}", 68)
            )
            cont_badge = ""
            if idx < len(cont_scores):
                c_val = float(cont_scores[idx])
                cont_badge = (
                    f'<text x="{pad + inner_w - 12:.1f}" y="{cy + 18:.1f}" text-anchor="end" '
                    f'fill="#34d399" font-size="9.5" font-family="ui-monospace, Menlo, monospace">'
                    f'INT8 cos→S{s_num + 1}: {c_val:.2f}</text>'
                )

            shot_elems.append(
                f'<rect x="{pad}" y="{cy:.1f}" width="{inner_w}" height="{card_h:.1f}" rx="10" '
                f'fill="#0b1222" stroke="#1e293b" stroke-width="1.2"/>'
                f'<rect x="{pad}" y="{cy:.1f}" width="4" height="{card_h:.1f}" rx="2" fill="{accent}"/>'
                f'<text x="{pad + 14}" y="{cy + 18:.1f}" fill="{accent}" font-size="11" font-weight="700" '
                f'font-family="ui-monospace, Menlo, monospace">Shot {s_num} · {beat}</text>'
                f'<text x="{pad + 236}" y="{cy + 18:.1f}" fill="#94a3b8" font-size="9.5" '
                f'font-family="ui-monospace, Menlo, monospace">[{emo} · {dur}s]</text>'
                f'{cont_badge}'
                f'<text x="{pad + 14}" y="{cy + min(card_h - 20.0, 38.0):.1f}" fill="#e2e8f0" font-size="10.5" '
                f'font-family="ui-sans-serif, system-ui, sans-serif">{mot}</text>'
                f'<text x="{pad + 14}" y="{cy + min(card_h - 6.0, 56.0):.1f}" fill="#64748b" font-size="9.5" '
                f'font-family="ui-monospace, Menlo, monospace">{cam_lgt}</text>'
            )
    elif aspect_ratio == "16:9":
        gap_x = 8.0
        col_w = (inner_w - gap_x * (n_shots - 1)) / n_shots
        max_chars_col = max(16, int(col_w / 6.3))
        for idx, s_raw in enumerate(shots):
            s = s_raw if isinstance(s_raw, dict) else {}
            cx = pad + idx * (col_w + gap_x)
            accent = accent_palette[idx % len(accent_palette)]
            s_num = int(s.get("shot_number") or (idx + 1))
            beat = _xml_escape(_truncate(str(s.get("beat_title") or f"Beat {s_num}"), max_chars_col - 2))
            emo = _xml_escape(_truncate(str(s.get("emotion") or "focused"), 12))
            dur = int(s.get("duration_sec") or 4)
            mot_raw = " ".join(str(s.get("motion_prompt") or "").split())
            mot1 = _xml_escape(mot_raw[:max_chars_col])
            mot2 = _xml_escape(_truncate(mot_raw[max_chars_col:], max_chars_col))
            cam_s = _xml_escape(_truncate(str(s.get("camera_move") or ""), max_chars_col))
            lgt_s = _xml_escape(_truncate(str(s.get("lighting") or ""), max_chars_col))
            cont_line = (
                f"cos→S{s_num + 1}: {float(cont_scores[idx]):.2f}"
                if idx < len(cont_scores)
                else "Sequence Cut"
            )
            shot_elems.append(
                f'<rect x="{cx:.1f}" y="{cards_y}" width="{col_w:.1f}" height="{cards_h}" rx="10" '
                f'fill="#0b1222" stroke="#1e293b" stroke-width="1.2"/>'
                f'<rect x="{cx:.1f}" y="{cards_y}" width="{col_w:.1f}" height="4" rx="2" fill="{accent}"/>'
                f'<text x="{cx + 10:.1f}" y="{cards_y + 22}" fill="{accent}" font-size="11" font-weight="700" '
                f'font-family="ui-monospace, Menlo, monospace">Shot {s_num}</text>'
                f'<text x="{cx + col_w - 10:.1f}" y="{cards_y + 22}" text-anchor="end" fill="#94a3b8" '
                f'font-size="9.5" font-family="ui-monospace, Menlo, monospace">{dur}s · {emo}</text>'
                f'<text x="{cx + 10:.1f}" y="{cards_y + 42}" fill="#f8fafc" font-size="10.5" font-weight="600" '
                f'font-family="ui-sans-serif, system-ui, sans-serif">{beat}</text>'
                f'<text x="{cx + 10:.1f}" y="{cards_y + 66}" fill="#cbd5e1" font-size="9.8" '
                f'font-family="ui-sans-serif, system-ui, sans-serif">{mot1}</text>'
                f'<text x="{cx + 10:.1f}" y="{cards_y + 82}" fill="#cbd5e1" font-size="9.8" '
                f'font-family="ui-sans-serif, system-ui, sans-serif">{mot2}</text>'
                f'<text x="{cx + 10:.1f}" y="{cards_y + 116}" fill="#38bdf8" font-size="9" '
                f'font-family="ui-monospace, Menlo, monospace">CAM: {cam_s}</text>'
                f'<text x="{cx + 10:.1f}" y="{cards_y + 134}" fill="#fbbf24" font-size="9" '
                f'font-family="ui-monospace, Menlo, monospace">LGT: {lgt_s}</text>'
                f'<text x="{cx + 10:.1f}" y="{cards_y + cards_h - 14}" fill="#34d399" font-size="9.2" '
                f'font-family="ui-monospace, Menlo, monospace">{_xml_escape(cont_line)}</text>'
            )
    else:  # 1:1 2-column grid
        cols = 2
        rows = math.ceil(n_shots / 2)
        gap_x = 10.0
        gap_y = 10.0
        col_w = (inner_w - gap_x) / 2.0
        row_h = (cards_h - gap_y * max(0, rows - 1)) / max(1, rows)
        for idx, s_raw in enumerate(shots):
            s = s_raw if isinstance(s_raw, dict) else {}
            r_idx = idx // cols
            c_idx = idx % cols
            cx = pad + c_idx * (col_w + gap_x)
            cy = cards_y + r_idx * (row_h + gap_y)
            accent = accent_palette[idx % len(accent_palette)]
            s_num = int(s.get("shot_number") or (idx + 1))
            beat = _xml_escape(_truncate(str(s.get("beat_title") or f"Beat {s_num}"), 24))
            emo = _xml_escape(_truncate(str(s.get("emotion") or "focused"), 12))
            dur = int(s.get("duration_sec") or 4)
            mot = _xml_escape(_truncate(str(s.get("motion_prompt") or ""), 48))
            cam_s = _xml_escape(_truncate(str(s.get("camera_move") or ""), 46))
            lgt_s = _xml_escape(_truncate(str(s.get("lighting") or ""), 28))
            cont_txt = (
                f"cos→S{s_num + 1} {float(cont_scores[idx]):.2f}"
                if idx < len(cont_scores)
                else "Final Cut"
            )
            shot_elems.append(
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{col_w:.1f}" height="{row_h:.1f}" rx="10" '
                f'fill="#0b1222" stroke="#1e293b" stroke-width="1.2"/>'
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="4" height="{row_h:.1f}" rx="2" fill="{accent}"/>'
                f'<text x="{cx + 12:.1f}" y="{cy + 20:.1f}" fill="{accent}" font-size="11" font-weight="700" '
                f'font-family="ui-monospace, Menlo, monospace">Shot {s_num} · {beat}</text>'
                f'<text x="{cx + col_w - 10:.1f}" y="{cy + 20:.1f}" text-anchor="end" fill="#94a3b8" '
                f'font-size="9.2" font-family="ui-monospace, Menlo, monospace">{dur}s · {emo}</text>'
                f'<text x="{cx + 12:.1f}" y="{cy + 42:.1f}" fill="#e2e8f0" font-size="10" '
                f'font-family="ui-sans-serif, system-ui, sans-serif">{mot}</text>'
                f'<text x="{cx + 12:.1f}" y="{cy + min(row_h - 26.0, 62.0):.1f}" fill="#38bdf8" font-size="9" '
                f'font-family="ui-monospace, Menlo, monospace">CAM: {cam_s}</text>'
                f'<text x="{cx + 12:.1f}" y="{cy + min(row_h - 10.0, 78.0):.1f}" fill="#34d399" font-size="9" '
                f'font-family="ui-monospace, Menlo, monospace">{_xml_escape(cont_txt)} · {lgt_s}</text>'
            )

    footer_text_main = (
        f"A_τ(p)={a_tau_val} (τ=0.15)  ·  𝒦_shannon={k_shannon:.3f} [{esc_decision}]  ·  "
        f"NEON INT8 Continuity={mean_cont:.3f} ({esc_simd})"
    )
    footer_sub = (
        f"Veo 2.0 + Wan 2.1 LivePortrait (49f @ 16fps) · Keyframe: {esc_keyframe} · Source: {esc_source}"
    )

    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="Flow Animatic: {esc_title}">',
        "<defs>",
        '<linearGradient id="cinemaBg" x1="0" y1="0" x2="1" y2="1">',
        '<stop offset="0%" stop-color="#05070e"/>',
        '<stop offset="55%" stop-color="#0a1120"/>',
        '<stop offset="100%" stop-color="#060913"/>',
        "</linearGradient>",
        '<linearGradient id="stageGlow" x1="0" y1="0" x2="1" y2="1">',
        '<stop offset="0%" stop-color="#0f172a"/>',
        '<stop offset="50%" stop-color="#111c38"/>',
        '<stop offset="100%" stop-color="#1e1b4b"/>',
        "</linearGradient>",
        "</defs>",
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#04060c"/>',
        f'<rect x="8" y="8" width="{width - 16}" height="{height - 16}" rx="16" '
        f'fill="url(#cinemaBg)" stroke="#1e293b" stroke-width="1.5"/>',
        # Header
        f'<text x="{pad}" y="31" fill="#38bdf8" font-size="10" font-weight="700" letter-spacing="1.8" '
        f'font-family="ui-monospace, Menlo, monospace">FLOW STUDIO · DARK-CINEMA ANIMATIC</text>',
        f'<text x="{pad}" y="54" fill="#f8fafc" font-size="17" font-weight="700" '
        f'font-family="ui-sans-serif, system-ui, -apple-system, sans-serif">{esc_title}</text>',
        f'<text x="{pad}" y="71" fill="#94a3b8" font-size="10" '
        f'font-family="ui-monospace, Menlo, monospace">'
        f'{esc_char} · {esc_ar} · {esc_backend} · {n_shots} Shots · {total_dur}s</text>',
        f'<rect x="{width - pad - 118}" y="20" width="118" height="32" rx="8" '
        f'fill="#0f172a" stroke="#38bdf8" stroke-opacity="0.5" stroke-width="1.1"/>',
        f'<circle cx="{width - pad - 102}" cy="36" r="4" fill="#ef4444">'
        f'<animate attributeName="opacity" values="1;0.25;1" dur="1.8s" repeatCount="indefinite"/>'
        f"</circle>",
        f'<text x="{width - pad - 91}" y="40" fill="#e2e8f0" font-size="10" font-weight="700" '
        f'font-family="ui-monospace, Menlo, monospace">REC · {esc_ar}</text>',
        # Cinema Stage Viewport + Letterbox + Reticle + Animated Camera Motion
        f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sw:.1f}" height="{sh:.1f}" rx="12" '
        f'fill="url(#stageGlow)" stroke="#334155" stroke-width="1.3"/>',
        f'<rect x="{sx0 + 2:.1f}" y="{sy0 + 2:.1f}" width="{sw - 4:.1f}" height="18" rx="6" fill="#03050a" fill-opacity="0.82"/>',
        f'<rect x="{sx0 + 2:.1f}" y="{sy0 + sh - 24:.1f}" width="{sw - 4:.1f}" height="22" rx="6" fill="#03050a" fill-opacity="0.86"/>',
        # Rule-of-thirds subtle hairlines
        f'<line x1="{sx0 + sw / 3.0:.1f}" y1="{sy0 + 20:.1f}" x2="{sx0 + sw / 3.0:.1f}" y2="{sy0 + sh - 24:.1f}" stroke="#334155" stroke-opacity="0.35" stroke-dasharray="3 4"/>',
        f'<line x1="{sx0 + 2.0 * sw / 3.0:.1f}" y1="{sy0 + 20:.1f}" x2="{sx0 + 2.0 * sw / 3.0:.1f}" y2="{sy0 + sh - 24:.1f}" stroke="#334155" stroke-opacity="0.35" stroke-dasharray="3 4"/>',
        # Corner focus reticles
        f'<path d="M {r_left:.1f} {r_top + reticle_len:.1f} L {r_left:.1f} {r_top:.1f} L {r_left + reticle_len:.1f} {r_top:.1f}" fill="none" stroke="#38bdf8" stroke-width="1.6"/>',
        f'<path d="M {r_right - reticle_len:.1f} {r_top:.1f} L {r_right:.1f} {r_top:.1f} L {r_right:.1f} {r_top + reticle_len:.1f}" fill="none" stroke="#38bdf8" stroke-width="1.6"/>',
        f'<path d="M {r_left:.1f} {r_bot - reticle_len:.1f} L {r_left:.1f} {r_bot:.1f} L {r_left + reticle_len:.1f} {r_bot:.1f}" fill="none" stroke="#38bdf8" stroke-width="1.6"/>',
        f'<path d="M {r_right - reticle_len:.1f} {r_bot:.1f} L {r_right:.1f} {r_bot:.1f} L {r_right:.1f} {r_bot - reticle_len:.1f}" fill="none" stroke="#38bdf8" stroke-width="1.6"/>',
        # Animated panning camera trajectory group
        "<g>",
        f'<animateTransform attributeName="transform" type="translate" '
        f'values="0 0; {pan_dx} -3; 0 0; -{pan_dx} 3; 0 0" dur="7s" repeatCount="indefinite"/>',
        f'<path d="{cam_path_d}" fill="none" stroke="#38bdf8" stroke-width="2.2" stroke-dasharray="6 4">'
        f'<animate attributeName="stroke-dashoffset" from="40" to="0" dur="3.5s" repeatCount="indefinite"/>'
        f"</path>",
        *stage_nodes,
        f'<circle cx="{cx_mid:.1f}" cy="{cy_mid:.1f}" r="14" fill="none" stroke="#fbbf24" stroke-opacity="0.65" stroke-width="1.3">'
        f'<animate attributeName="r" values="11;17;11" dur="3.2s" repeatCount="indefinite"/>'
        f"</circle>",
        "</g>",
        f'<text x="{sx0 + 12:.1f}" y="{sy0 + 14:.1f}" fill="#38bdf8" font-size="9" '
        f'font-family="ui-monospace, Menlo, monospace">TC 00:00:00:00 · CAM: {lead_cam}</text>',
        f'<text x="{sx0 + 12:.1f}" y="{sy0 + sh - 9:.1f}" fill="#fde68a" font-size="9.5" '
        f'font-family="ui-sans-serif, system-ui, sans-serif">“{lead_dialogue}”</text>',
        # Shot strip cards
        *shot_elems,
        # Telemetry footer
        f'<rect x="{pad}" y="{footer_y}" width="{inner_w}" height="{footer_h}" rx="10" '
        f'fill="#090f1d" stroke="#1e293b" stroke-width="1.2"/>',
        f'<text x="{pad + 12}" y="{footer_y + 21}" fill="#38bdf8" font-size="10" font-weight="700" '
        f'font-family="ui-monospace, Menlo, monospace">{footer_text_main}</text>',
        f'<text x="{pad + 12}" y="{footer_y + (41 if footer_h >= 54 else 39)}" fill="#94a3b8" font-size="9" '
        f'font-family="ui-monospace, Menlo, monospace">{footer_sub}</text>',
        "</svg>",
    ]
    svg_str = "".join(svg_parts)
    # Authoritative XML parse check guaranteeing well-formedness under any user text
    ET.fromstring(svg_str)
    return svg_str


async def _save_animatic_files(
    svg: str,
    filename: str,
) -> tuple[str, Optional[str]]:
    preview_dir = get_poems_dir() / "flow_previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(preview_dir, 0o755)
    except OSError:
        pass
    _chown_droid_best_effort(preview_dir)

    preview_target = preview_dir / filename
    preview_tmp = preview_dir / f".{filename}.tmp.{uuid.uuid4().hex[:6]}"
    await asyncio.to_thread(preview_tmp.write_text, svg, "utf-8")
    try:
        os.chmod(preview_tmp, 0o644)
    except OSError:
        pass
    _chown_droid_best_effort(preview_tmp)
    preview_tmp.replace(preview_target)
    try:
        os.chmod(preview_target, 0o644)
    except OSError:
        pass
    _chown_droid_best_effort(preview_target)
    saved_path = str(preview_target)

    saved_pictures_path: Optional[str] = None
    pic_dir = Path(os.environ.get("AZA_PICTURES_DIR") or "/mnt/shared/Pictures")
    pic_target = pic_dir / filename
    direct_ok = False
    try:
        if pic_dir.is_dir():
            pic_tmp = pic_dir / f".{filename}.tmp.{uuid.uuid4().hex[:6]}"
            await asyncio.to_thread(pic_tmp.write_text, svg, "utf-8")
            try:
                os.chmod(pic_tmp, 0o644)
            except OSError:
                pass
            pic_tmp.replace(pic_target)
            try:
                os.chmod(pic_target, 0o644)
            except OSError:
                pass
            saved_pictures_path = str(pic_target)
            direct_ok = True
    except OSError:
        direct_ok = False

    if not direct_ok and os.geteuid() == 0:
        q_dir = shlex.quote(str(pic_dir))
        q_tmp = shlex.quote(str(pic_dir / f".{filename}.tmp.{uuid.uuid4().hex[:6]}"))
        q_dst = shlex.quote(str(pic_target))
        cmd = f"test -d {q_dir} && cat > {q_tmp} && chmod 0644 {q_tmp} && mv -f {q_tmp} {q_dst}"
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/setpriv",
                "--reuid=droid",
                "--regid=users",
                "--init-groups",
                "/bin/bash",
                "-c",
                cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(proc.communicate(input=svg.encode("utf-8")), timeout=5.0)
            if proc.returncode == 0:
                saved_pictures_path = str(pic_target)
        except (asyncio.TimeoutError, OSError):
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
        except Exception:
            pass

    return saved_path, saved_pictures_path


def _dispatch_worker_batch_sync(
    worker_url: str,
    worker_api_key: str,
    payload: dict[str, Any],
) -> Any:
    headers = {"Content-Type": "application/json"}
    if worker_api_key:
        headers["Authorization"] = f"Bearer {worker_api_key}"
    raw_body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(worker_url, data=raw_body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        body_text = resp.read().decode("utf-8", errors="replace")
    try:
        return json.loads(body_text)
    except json.JSONDecodeError:
        return {"raw": body_text[:512]}


async def render_flow_storyboard(raw: Any) -> dict[str, Any]:
    """
    Render a Dark-Cinema Animated Storyboard SVG from `storyboard_id`, inline `storyboard`,
    or `prompt` + `shots`, optionally saving to `/home/droid/poems/flow_previews` + Pictures
    and optionally dispatching to `VIDEO_WORKER_URL`.
    """
    if not isinstance(raw, dict):
        raise BadRequestError("Render payload must be a JSON object")
    _reject_null_bytes_and_non_finite(raw)

    save_to_pictures = _validate_bool_field(raw, "save_to_pictures", default=False)
    dispatch_worker = _validate_bool_field(raw, "dispatch_worker", default=False)

    sb: Optional[dict[str, Any]] = None
    if raw.get("storyboard_id") is not None:
        sb_id = _validate_storyboard_id(raw["storyboard_id"])
        sb_path = _get_storyboards_path()
        async with _flow_lock:
            existing = await asyncio.to_thread(_load_storyboards_sync, sb_path)
        sb = next((item for item in existing if item.get("id") == sb_id), None)
        if sb is None:
            raise BadRequestError(f"Storyboard not found: {sb_id}")
    elif raw.get("storyboard") is not None:
        sb = await asyncio.to_thread(_normalize_inline_storyboard, raw["storyboard"])
    elif raw.get("prompt") is not None or raw.get("preset") is not None:
        inline_req = dict(raw)
        inline_req["save"] = _validate_bool_field(raw, "save", default=False)
        created = await create_flow_storyboard(inline_req)
        sb = created["storyboard"]
    else:
        raise BadRequestError("storyboard_id, storyboard, or prompt is required")

    if raw.get("title") is not None:
        override_title = _validate_str_field(raw, "title", min_len=0, max_len=80)
        if override_title:
            sb = {**sb, "title": override_title}

    svg = render_flow_animatic_svg(sb)

    ts_prefix = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = slugify(str(sb.get("title") or "flow-storyboard"))[:40].strip("-") or "flow-storyboard"
    filename = f"{ts_prefix}-{slug}-animatic.svg"
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.svg", filename):
        filename = f"{ts_prefix}-flow-animatic.svg"

    saved_path: Optional[str] = None
    saved_pictures_path: Optional[str] = None
    if save_to_pictures:
        saved_path, saved_pictures_path = await _save_animatic_files(svg, filename)

    shots_list = sb.get("shots") if isinstance(sb.get("shots"), list) else []
    veo_batch = [s["veo_spec"] for s in shots_list if isinstance(s, dict) and "veo_spec" in s]
    worker_batch = [
        s["worker_payload"] for s in shots_list if isinstance(s, dict) and "worker_payload" in s
    ]

    secrets = await asyncio.to_thread(_read_flow_env_secrets)
    worker_url = secrets.get("VIDEO_WORKER_URL") or ""
    worker_api_key = secrets.get("VIDEO_WORKER_API_KEY") or ""

    dispatch_status = "dry_run_animatic"
    worker_response: Optional[Any] = None
    if dispatch_worker and _is_worker_url_valid(worker_url):
        batch_payload = {
            "storyboard_id": sb.get("id"),
            "title": sb.get("title"),
            "backend": sb.get("backend"),
            "aspect_ratio": sb.get("aspect_ratio"),
            "veo_batch": veo_batch,
            "worker_batch": worker_batch,
        }
        try:
            worker_response = await asyncio.to_thread(
                _dispatch_worker_batch_sync, worker_url, worker_api_key, batch_payload
            )
            dispatch_status = "dispatched"
        except Exception as exc:
            dispatch_status = "dispatch_error_animatic_ready"
            worker_response = {"error": str(exc)[:240]}

    out: dict[str, Any] = {
        "ok": True,
        "storyboard_id": sb.get("id"),
        "filename": filename,
        "svg": svg,
        "saved_path": saved_path,
        "saved_pictures_path": saved_pictures_path,
        "dispatch_status": dispatch_status,
        "veo_batch": veo_batch,
        "worker_batch": worker_batch,
        "storyboard": sb,
        "simd": get_simd_status(),
    }
    if worker_response is not None:
        out["worker_response"] = worker_response
    return out


async def delete_flow_storyboard(sb_id: str) -> bool:
    """Validate `sb_id` (`^[A-Za-z0-9._-]+$`) and atomically delete from `flow_storyboards.json`."""
    clean_id = _validate_storyboard_id(sb_id)
    sb_path = _get_storyboards_path()
    async with _flow_lock:
        existing = await asyncio.to_thread(_load_storyboards_sync, sb_path)
        remaining = [item for item in existing if item.get("id") != clean_id]
        if len(remaining) == len(existing):
            return False
        await asyncio.to_thread(_save_storyboards_sync, sb_path, remaining)
    return True


__all__ = [
    "FLOW_PRESETS",
    "FLOW_STORYBOARDS_FILE",
    "MAX_FLOW_STORYBOARDS",
    "VALID_ASPECT_RATIOS",
    "VALID_FLOW_BACKENDS",
    "VALID_FLOW_MODES",
    "create_flow_storyboard",
    "delete_flow_storyboard",
    "get_flow_state",
    "render_flow_animatic_svg",
    "render_flow_storyboard",
]
