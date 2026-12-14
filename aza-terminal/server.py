#!/usr/bin/env python3
"""
AZA Terminal Server - Creative Intelligence (Zoe) + Antigravity + Poetry Studio + NextOS Ablation.
Zero-dependency Python 3.13 asyncio HTTP + RFC-6455 WebSocket + Linux PTY server.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import datetime
import email.parser
import json
import os
import pwd
import re
import shlex
import signal
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

from aza_core import (
    BadRequestError,
    PERSONA_LABEL,
    VERSION,
    get_app_dir,
    get_data_dir,
    get_host,
    get_poems_dir,
    get_port,
    get_workspace_dir,
)
from aza_core.ablate_ws import handle_ws_ablate
from aza_core.creative_breadth import (
    DEFAULT_DEDUP_THRESHOLD,
    DEFAULT_K,
    DEFAULT_TAU,
    _parse_finite_float,
    evaluate_candidates,
    solve_bandpass_kkt,
    validate_phi,
)
from aza_core.flow_studio import (
    create_flow_storyboard,
    delete_flow_storyboard,
    get_flow_state,
    render_flow_storyboard,
)
from aza_core.http_cache import get_default_cache
from aza_core.nextos_metacog_bridge import (
    evaluate_nextos_metacog_probe,
    evaluate_tiny_zoe_apdu,
    evaluate_unified_metacog,
)
from aza_core.poetry_studio import (
    delete_poem,
    get_zine_html,
    list_poems,
    publish_zine,
    read_poem,
    save_poem,
    slugify,
)
from aza_core.pty_manager import (
    SessionManager,
    handle_ws_pty,
    upgrade_websocket,
)
from aza_core.resonance import (
    RESONANCE_PRESETS,
    analyze_poem_resonance,
    render_fingerprint_svg,
)
from aza_core.selftest import (
    MAX_SELFTEST_BODY_BYTES,
    clear_selftest_reports,
    get_selftest_reports,
    record_selftest_report,
)
from aza_core.symbiosis import (
    VALID_SYMBIOSIS_ACTIONS,
    compute_symbiosis_plan,
    execute_symbiosis_action,
    get_cached_hygiene,
    get_current_or_default_phone_snapshot,
    normalize_phone_snapshot,
    run_hygiene_scan,
    update_last_phone_snapshot,
)
from aza_core.telemetry import (
    collect_telemetry,
    collect_workspace_inventory,
    run_gui_action,
)
from aza_core.zoe_engine import (
    add_zoe_note,
    chat_sync,
    clear_zoe_history,
    delete_zoe_note,
    diverge_and_score,
    get_zoe_state,
    handle_ws_zoe,
    list_agy_conversations,
    list_agy_models,
    synthesize_breadth,
    validate_lens,
)

sessions = SessionManager()

DEFAULT_MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_BODY_BYTES = 15 * 1024 * 1024
ALLOWED_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
ALLOWED_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp"})
_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
_notes_sync_lock = asyncio.Lock()

KEEPALIVE_IDLE_TIMEOUT = max(0.5, float(os.environ.get("AZA_KEEPALIVE_TIMEOUT", "60")))
KEEPALIVE_MAX_REQUESTS = max(1, int(os.environ.get("AZA_KEEPALIVE_MAX_REQUESTS", "1000")))
REQUEST_HEADER_TIMEOUT = 10.0
MAX_HEADER_COUNT = 128
_active_writers: set[asyncio.StreamWriter] = set()


def _should_keep_alive(http_version: str, headers: dict[str, str], req_count: int) -> bool:
    if req_count >= KEEPALIVE_MAX_REQUESTS:
        return False
    if "transfer-encoding" in headers:
        return False
    conn_tokens = {
        tok.strip().lower()
        for tok in headers.get("connection", "").split(",")
        if tok.strip()
    }
    if "close" in conn_tokens:
        return False
    ver = http_version.upper()
    if ver == "HTTP/1.1":
        return True
    if ver == "HTTP/1.0":
        return "keep-alive" in conn_tokens
    return False


def get_uploads_dir() -> Path:
    return Path(os.environ.get("AZA_UPLOADS_DIR") or (get_workspace_dir() / "uploads"))


def _chown_droid_best_effort(target: Path) -> None:
    if os.geteuid() != 0:
        return
    try:
        pw = pwd.getpwnam("droid")
        os.chown(target, pw.pw_uid, pw.pw_gid)
    except (KeyError, OSError):
        pass


def _parse_content_length(raw_val: Optional[str], max_bytes: int = DEFAULT_MAX_BODY_BYTES) -> int:
    if raw_val is None or raw_val.strip() == "":
        return 0
    try:
        n = int(raw_val.strip())
    except ValueError:
        raise BadRequestError("Invalid Content-Length header")
    if n < 0:
        raise BadRequestError("Negative Content-Length header")
    if n > max_bytes:
        raise BadRequestError("Payload too large")
    return n


async def send_http_response(
    writer: asyncio.StreamWriter,
    status: int,
    reason: str,
    body: bytes,
    content_type: str = "application/json; charset=utf-8",
    extra_headers: Optional[dict[str, str]] = None,
    keep_alive: bool = False,
) -> None:
    headers = {
        "Content-Type": content_type,
        "Content-Length": str(len(body)),
        "Cache-Control": "no-cache",
        "Connection": "keep-alive" if keep_alive else "close",
    }
    if keep_alive:
        headers["Keep-Alive"] = f"timeout={int(max(1, KEEPALIVE_IDLE_TIMEOUT))}, max={KEEPALIVE_MAX_REQUESTS}"
    if extra_headers:
        headers.update(extra_headers)
    head = f"HTTP/1.1 {status} {reason}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n"
    writer.write(head.encode("ascii") + body)
    await writer.drain()


async def send_json_response(
    writer: asyncio.StreamWriter,
    status: int,
    data: Any,
    keep_alive: bool = False,
) -> None:
    reason = {
        200: "OK",
        201: "Created",
        400: "Bad Request",
        404: "Not Found",
        500: "Internal Server Error",
    }.get(status, "OK")
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    await send_http_response(writer, status, reason, body, keep_alive=keep_alive)


def _detect_image_magic(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp", "image/webp"
    raise BadRequestError("Unsupported image format; only PNG, JPEG, and WebP are allowed")


def _normalize_and_check_mime(raw_mime: Optional[str], detected_mime: str) -> None:
    if raw_mime is None:
        return
    if not isinstance(raw_mime, str) or "\x00" in raw_mime:
        raise BadRequestError("Invalid mime_type")
    clean = raw_mime.split(";", 1)[0].strip().lower()
    if clean in ("", "application/octet-stream", "image/*"):
        return
    if clean == "image/jpg":
        clean = "image/jpeg"
    if clean not in ALLOWED_IMAGE_MIMES:
        raise BadRequestError(f"Unsupported MIME type: {clean}")
    if clean != detected_mime:
        raise BadRequestError(f"MIME type {clean} does not match image content ({detected_mime})")


def _validate_and_sanitize_image_filename(raw_filename: Optional[str], magic_ext: str) -> str:
    stem_raw = ""
    if raw_filename is not None:
        if not isinstance(raw_filename, str):
            raise BadRequestError("Invalid filename")
        if "\x00" in raw_filename or ".." in raw_filename or "/" in raw_filename or "\\" in raw_filename:
            raise BadRequestError("Invalid filename")
        trimmed = raw_filename.strip()
        if trimmed:
            if "." in trimmed:
                base_part, dot_ext = trimmed.rsplit(".", 1)
                if dot_ext:
                    if f".{dot_ext.lower()}" not in ALLOWED_IMAGE_EXTS:
                        raise BadRequestError("Unsupported filename extension")
                stem_raw = base_part
            else:
                stem_raw = trimmed

    stem = stem_raw.lstrip(".")
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip(".-")
    stem = stem[:48].strip(".-") or "image"
    return f"{stem}{magic_ext}"


def _parse_multipart_image(content_type_header: str, body_bytes: bytes) -> tuple[bytes, Optional[str], Optional[str]]:
    msg_hdr = email.parser.BytesParser().parsebytes(
        f"Content-Type: {content_type_header}\r\n\r\n".encode("latin-1")
    )
    boundary = msg_hdr.get_param("boundary")
    if not boundary or not isinstance(boundary, str):
        raise BadRequestError("Missing multipart boundary")

    delim = ("--" + boundary).encode("latin-1")
    chunks = body_bytes.split(delim)
    if len(chunks) < 3:
        raise BadRequestError("Malformed multipart body")

    best_part: Optional[tuple[bytes, Optional[str], Optional[str]]] = None
    for chunk in chunks[1:]:
        if chunk.startswith(b"--"):
            break
        part_bytes = chunk
        if part_bytes.startswith(b"\r\n"):
            part_bytes = part_bytes[2:]
        elif part_bytes.startswith(b"\n"):
            part_bytes = part_bytes[1:]
        if part_bytes.endswith(b"\r\n"):
            part_bytes = part_bytes[:-2]
        elif part_bytes.endswith(b"\n"):
            part_bytes = part_bytes[:-1]

        sep_idx = part_bytes.find(b"\r\n\r\n")
        sep_len = 4
        if sep_idx == -1:
            sep_idx = part_bytes.find(b"\n\n")
            sep_len = 2
        if sep_idx == -1:
            continue

        hdr_bytes = part_bytes[:sep_idx]
        payload = part_bytes[sep_idx + sep_len :]
        part_msg = email.parser.BytesParser().parsebytes(hdr_bytes + b"\r\n\r\n")
        field_name = part_msg.get_param("name", header="content-disposition")
        part_filename = part_msg.get_filename()
        part_ctype = part_msg.get_content_type() if part_msg.get("Content-Type") else None

        if field_name in ("file", "image"):
            return payload, part_filename, part_ctype
        if best_part is None and part_filename is not None:
            best_part = (payload, part_filename, part_ctype)

    if best_part is not None:
        return best_part
    raise BadRequestError("No image file found in multipart payload")


def _extract_image_upload(
    headers: dict[str, str], body_bytes: bytes
) -> tuple[bytes, Optional[str], Optional[str]]:
    ctype_raw = headers.get("content-type", "")
    ctype = ctype_raw.split(";", 1)[0].strip().lower()

    if ctype == "application/json" or (ctype == "" and body_bytes.lstrip().startswith(b"{")):
        data = _parse_json_body(body_bytes)
        b64_val = data.get("data_base64") if "data_base64" in data else data.get("base64")
        if not isinstance(b64_val, str) or "\x00" in b64_val or not b64_val.strip():
            raise BadRequestError("data_base64 is required")
        raw_b64 = b64_val.strip()
        data_uri_mime: Optional[str] = None
        if raw_b64.startswith("data:"):
            if "," not in raw_b64:
                raise BadRequestError("Invalid data URI")
            meta, raw_b64 = raw_b64.split(",", 1)
            meta_body = meta[5:]
            if ";" not in meta_body:
                raise BadRequestError("Data URI must be base64-encoded")
            meta_parts = meta_body.split(";")
            if "base64" not in [p.strip().lower() for p in meta_parts[1:]]:
                raise BadRequestError("Data URI must be base64-encoded")
            data_uri_mime = meta_parts[0].strip() or None

        clean_b64 = "".join(raw_b64.split())
        if not clean_b64:
            raise BadRequestError("Empty image payload")
        if len(clean_b64) > 14 * 1024 * 1024:
            raise BadRequestError("Image exceeds 10 MiB limit")
        try:
            raw_bytes = base64.b64decode(clean_b64, validate=True)
        except (binascii.Error, ValueError):
            raise BadRequestError("Invalid base64 image data")

        fname = data.get("filename")
        if fname is not None and not isinstance(fname, str):
            raise BadRequestError("Invalid filename")
        mime_val = data.get("mime_type")
        if mime_val is not None and not isinstance(mime_val, str):
            raise BadRequestError("Invalid mime_type")
        if mime_val is None and data_uri_mime is not None:
            mime_val = data_uri_mime
        return raw_bytes, fname, mime_val

    if ctype == "multipart/form-data":
        return _parse_multipart_image(ctype_raw, body_bytes)

    if ctype in ("image/png", "image/jpeg", "image/jpg", "image/webp", "application/octet-stream", ""):
        fname = headers.get("x-filename")
        mime_val = ctype if ctype else None
        return body_bytes, fname, mime_val

    raise BadRequestError(f"Unsupported Content-Type: {ctype}")


def _save_uploaded_image(
    raw_bytes: bytes, raw_filename: Optional[str], raw_mime: Optional[str]
) -> dict[str, Any]:
    if not raw_bytes:
        raise BadRequestError("Empty image payload")
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise BadRequestError("Image exceeds 10 MiB limit")

    magic_ext, detected_mime = _detect_image_magic(raw_bytes)
    _normalize_and_check_mime(raw_mime, detected_mime)
    safe_tail = _validate_and_sanitize_image_filename(raw_filename, magic_ext)

    uploads_dir = get_uploads_dir()
    uploads_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(uploads_dir, 0o755)
    except OSError:
        pass
    _chown_droid_best_effort(uploads_dir)

    ts_prefix = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    final_name = f"{ts_prefix}-{safe_tail}"
    target = uploads_dir / final_name
    if target.exists():
        stem_part, ext_part = final_name.rsplit(".", 1)
        final_name = f"{stem_part}-{uuid.uuid4().hex[:4]}.{ext_part}"
        target = uploads_dir / final_name

    tmp = uploads_dir / f".{final_name}.tmp.{uuid.uuid4().hex[:6]}"
    tmp.write_bytes(raw_bytes)
    try:
        os.chmod(tmp, 0o644)
    except OSError:
        pass
    _chown_droid_best_effort(tmp)
    tmp.replace(target)
    try:
        os.chmod(target, 0o644)
    except OSError:
        pass
    _chown_droid_best_effort(target)

    path_str = str(target)
    return {
        "ok": True,
        "filename": final_name,
        "path": path_str,
        "mime_type": detected_mime,
        "size_bytes": len(raw_bytes),
        "ref": f"@{path_str}",
    }


def _list_uploaded_images() -> dict[str, Any]:
    uploads_dir = get_uploads_dir()
    items: list[tuple[float, dict[str, Any]]] = []
    if uploads_dir.is_dir():
        for entry in uploads_dir.iterdir():
            name = entry.name
            if name.startswith(".") or entry.is_symlink():
                continue
            if not entry.is_file():
                continue
            if entry.suffix.lower() not in ALLOWED_IMAGE_EXTS:
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            path_str = str(entry)
            items.append((
                st.st_mtime,
                {
                    "filename": name,
                    "path": path_str,
                    "ref": f"@{path_str}",
                    "size_bytes": st.st_size,
                    "mtime": st.st_mtime,
                },
            ))
    items.sort(key=lambda pair: pair[0], reverse=True)
    return {
        "ok": True,
        "uploads_dir": str(uploads_dir),
        "uploads": [item for _, item in items[:30]],
    }


def _analyze_resonance_from_payload(data: dict[str, Any]) -> tuple[dict[str, Any], str]:
    preset_obj: Optional[dict[str, Any]] = None
    if "preset" in data and data["preset"] is not None:
        preset_raw = data["preset"]
        if not isinstance(preset_raw, str) or "\x00" in preset_raw or preset_raw not in RESONANCE_PRESETS:
            raise BadRequestError("Invalid preset: expected one of coined, lyric, nocturne, prose")
        preset_obj = RESONANCE_PRESETS[preset_raw]

    has_custom_text = False
    if "text" in data and data["text"] is not None:
        if not isinstance(data["text"], str) or "\x00" in data["text"]:
            raise BadRequestError("text must be a valid string")
        if data["text"].strip():
            text_val = data["text"]
            has_custom_text = True
        elif preset_obj is not None:
            text_val = preset_obj["text"]
        else:
            raise BadRequestError("Poem text must not be empty")
    elif preset_obj is not None:
        text_val = preset_obj["text"]
    else:
        raise BadRequestError("Either non-empty text or valid preset is required")

    if "title" in data and data["title"] is not None:
        title_val = data["title"]
    elif preset_obj is not None and not has_custom_text:
        title_val = preset_obj["title"]
    else:
        title_val = "Untitled Poem"

    subtitle_val = preset_obj["subtitle"] if (preset_obj is not None and not has_custom_text) else None

    if "is_metered" in data and data["is_metered"] is not None:
        if not isinstance(data["is_metered"], bool):
            raise BadRequestError("is_metered must be a boolean")
        is_metered_val: Optional[bool] = data["is_metered"]
    elif preset_obj is not None and not has_custom_text:
        is_metered_val = bool(preset_obj["is_metered"])
    else:
        is_metered_val = None

    if "closed_loop" in data:
        if not isinstance(data["closed_loop"], bool):
            raise BadRequestError("closed_loop must be a boolean")
        closed_loop_val = data["closed_loop"]
    else:
        closed_loop_val = True

    lam_raw = data["lam"] if "lam" in data else (data["lambda"] if "lambda" in data else 0.80)
    res = analyze_poem_resonance(
        text_val,
        title=title_val,
        subtitle=subtitle_val,
        is_metered=is_metered_val,
        sweet_spot=data.get("sweet_spot", 6.8),
        voice_gain=data.get("voice_gain", 0.50),
        alpha=data.get("alpha", 2.0),
        lam=lam_raw,
        tau_max=data.get("tau_max", 0.25),
        tau_min_rho=data.get("tau_min_rho", 0.08),
        closed_loop=closed_loop_val,
        phi_name=data.get("phi", "shannon"),
        live_meter_multiplier=data.get("live_meter_multiplier", 1.0),
    )
    return res, res["title"]


def _load_note_sync_map(path: Path) -> dict[str, str]:
    try:
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return {str(k): str(v) for k, v in loaded.items() if isinstance(k, str) and isinstance(v, str)}
    except Exception:
        pass
    return {}


def _save_note_sync_map(path: Path, mapping: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(mapping, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _parse_json_body(body_bytes: bytes) -> dict[str, Any]:
    if not body_bytes:
        return {}
    if b"\x00" in body_bytes:
        raise BadRequestError("Null byte not allowed in request body")
    try:
        decoded = body_bytes.decode("utf-8")
        obj = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BadRequestError("Malformed JSON body")
    except RecursionError:
        raise BadRequestError("Invalid JSON payload: nesting too deep")
    if not isinstance(obj, dict):
        raise BadRequestError("JSON body must be an object")
    return obj


async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    loop = asyncio.get_running_loop()
    _active_writers.add(writer)
    req_count = 0
    try:
        while True:
            read_timeout = REQUEST_HEADER_TIMEOUT if req_count == 0 else KEEPALIVE_IDLE_TIMEOUT
            try:
                req_line_raw = await asyncio.wait_for(reader.readline(), timeout=read_timeout)
            except (asyncio.TimeoutError, ConnectionError, OSError):
                break
            if not req_line_raw:
                break

            req_count += 1
            keep_alive = False
            body_consumed = False
            try:
                req_line = req_line_raw.decode("latin-1").strip()
                parts = req_line.split(" ")
                if len(parts) < 3:
                    await send_json_response(writer, 400, {"error": "Malformed HTTP request line"}, keep_alive=False)
                    break
                method, raw_target, http_version = parts[0], parts[1], parts[2]
                if "\x00" in raw_target:
                    await send_json_response(writer, 400, {"error": "Null byte in URL"}, keep_alive=False)
                    break

                headers: dict[str, str] = {}
                header_count = 0
                while True:
                    line = await asyncio.wait_for(reader.readline(), timeout=REQUEST_HEADER_TIMEOUT)
                    if line in (b"\r\n", b"\n", b""):
                        break
                    header_count += 1
                    if header_count > MAX_HEADER_COUNT:
                        raise BadRequestError("Too many HTTP headers")
                    if b":" in line:
                        k, v = line.decode("latin-1").split(":", 1)
                        headers[k.strip().lower()] = v.strip()

                parsed = urlparse(raw_target)
                path = parsed.path
                if "\x00" in unquote(path):
                    await send_json_response(writer, 400, {"error": "Null byte in path"}, keep_alive=False)
                    break

                # WebSocket upgrades take over the connection permanently
                if headers.get("upgrade", "").lower() == "websocket":
                    ws = await upgrade_websocket(reader, writer, headers)
                    if not ws:
                        break
                    if path.startswith("/ws/pty/"):
                        sid = unquote(path[len("/ws/pty/"):])
                        await handle_ws_pty(ws, sid, sessions)
                    elif path == "/ws/ablate":
                        await handle_ws_ablate(ws)
                    elif path == "/ws/zoe":
                        await handle_ws_zoe(ws)
                    else:
                        await ws.close(1008)
                    break

                keep_alive = _should_keep_alive(http_version, headers, req_count)

                if method == "POST" and path == "/api/uploads/image":
                    max_body = MAX_UPLOAD_BODY_BYTES
                elif method == "POST" and path == "/api/selftest":
                    max_body = MAX_SELFTEST_BODY_BYTES
                else:
                    max_body = DEFAULT_MAX_BODY_BYTES
                content_len = _parse_content_length(headers.get("content-length"), max_bytes=max_body)
                body_bytes = b""
                if content_len > 0:
                    try:
                        body_bytes = await asyncio.wait_for(reader.readexactly(content_len), timeout=30)
                    except asyncio.IncompleteReadError:
                        raise BadRequestError("Incomplete request body")
                body_consumed = True

                await _dispatch_http_request(
                    loop=loop,
                    writer=writer,
                    method=method,
                    path=path,
                    query=parsed.query,
                    headers=headers,
                    body_bytes=body_bytes,
                    keep_alive=keep_alive,
                )
            except BadRequestError as exc:
                if not body_consumed:
                    keep_alive = False
                try:
                    await send_json_response(writer, 400, {"error": str(exc)}, keep_alive=keep_alive)
                except Exception:
                    break
            except (asyncio.TimeoutError, ConnectionError, OSError):
                break
            except Exception as exc:
                keep_alive = False
                try:
                    await send_json_response(writer, 500, {"error": str(exc)}, keep_alive=False)
                except Exception:
                    pass
                break

            if not keep_alive or writer.is_closing():
                break
    finally:
        _active_writers.discard(writer)
        try:
            writer.close()
        except Exception:
            pass


async def _dispatch_http_request(
    loop: asyncio.AbstractEventLoop,
    writer: asyncio.StreamWriter,
    method: str,
    path: str,
    query: str,
    headers: dict[str, str],
    body_bytes: bytes,
    keep_alive: bool,
) -> None:
    async def reply_json(status: int, data: Any) -> None:
        await send_json_response(writer, status, data, keep_alive=keep_alive)

    async def reply_http(
        status: int,
        reason: str,
        body: bytes,
        content_type: str = "application/json; charset=utf-8",
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        await send_http_response(
            writer,
            status,
            reason,
            body,
            content_type=content_type,
            extra_headers=extra_headers,
            keep_alive=keep_alive,
        )

    # ── API Routes ──
    if method == "GET" and path == "/api/health":
        poems_data = list_poems()
        await reply_json(200, {
            "ok": True,
            "app": "AZA Terminal",
            "persona": PERSONA_LABEL,
            "version": VERSION,
            "sessions": len(sessions.sessions),
            "poems_count": len(poems_data["poems"]),
        })

    elif method == "GET" and path == "/api/telemetry":
        await reply_json(200, await collect_telemetry(active_sessions=len(sessions.sessions)))

    elif method == "GET" and path == "/api/selftest":
        await reply_json(200, await get_selftest_reports())

    elif method == "POST" and path == "/api/selftest":
        if len(body_bytes) > MAX_SELFTEST_BODY_BYTES:
            raise BadRequestError("Payload too large")
        data = _parse_json_body(body_bytes)
        await reply_json(201, await record_selftest_report(data))

    elif method == "DELETE" and path == "/api/selftest":
        await reply_json(200, await clear_selftest_reports())

    elif method == "GET" and path == "/api/symbiosis":
        phone_snap = await get_current_or_default_phone_snapshot()
        vm_tel = await collect_telemetry(active_sessions=len(sessions.sessions))
        hygiene = get_cached_hygiene()
        plan = compute_symbiosis_plan(phone_snap, vm_tel, hygiene=hygiene)
        await reply_json(200, {"ok": True, **plan})

    elif method == "POST" and path == "/api/symbiosis":
        data = _parse_json_body(body_bytes)
        if "include_hygiene" in data and data["include_hygiene"] is not None:
            if not isinstance(data["include_hygiene"], bool):
                raise BadRequestError("include_hygiene must be a boolean")
            include_hygiene = data["include_hygiene"]
        else:
            include_hygiene = False

        apply_action = data.get("apply_action")
        if apply_action is not None:
            if (
                not isinstance(apply_action, str)
                or "\x00" in apply_action
                or apply_action not in VALID_SYMBIOSIS_ACTIONS
            ):
                raise BadRequestError(
                    f"Invalid apply_action {apply_action!r}: expected one of gui_off, gui_on, hygiene_scan"
                )

        raw_phone = data.get("phone")
        if raw_phone is not None:
            phone_norm = normalize_phone_snapshot(raw_phone)
            phone_snap = await update_last_phone_snapshot(phone_norm)
        else:
            phone_snap = await get_current_or_default_phone_snapshot()

        action_result: Optional[dict[str, Any]] = None
        hygiene: Optional[dict[str, Any]] = None
        vm_tel: Optional[dict[str, Any]] = None

        if apply_action is not None:
            action_result = await execute_symbiosis_action(
                apply_action, active_sessions=len(sessions.sessions)
            )
            if apply_action in ("gui_off", "gui_on") and isinstance(action_result.get("telemetry"), dict):
                vm_tel = action_result["telemetry"]
            elif apply_action == "hygiene_scan":
                hygiene = action_result.get("hygiene")

        if vm_tel is None:
            vm_tel = await collect_telemetry(active_sessions=len(sessions.sessions))

        if hygiene is None:
            if include_hygiene:
                hygiene = await run_hygiene_scan(force=False)
            else:
                hygiene = get_cached_hygiene()

        plan = compute_symbiosis_plan(phone_snap, vm_tel, hygiene=hygiene)
        await reply_json(
            200,
            {"ok": True, **plan, "action_result": action_result},
        )

    elif method == "GET" and path == "/api/workspace":
        await reply_json(200, await collect_workspace_inventory())

    elif method == "GET" and path == "/api/sessions":
        if not sessions.sessions:
            sessions.create(loop, preset="shell", title="Shell #1")
        await reply_json(200, {"sessions": sessions.list_all()})

    elif method == "POST" and path == "/api/sessions":
        data = _parse_json_body(body_bytes)
        sess = sessions.create(
            loop,
            preset=str(data.get("preset", "shell")),
            title=data.get("title"),
            command=data.get("command"),
            resume_id=data.get("resume_id"),
            continue_last=bool(data.get("continue_last", False)),
            cols=data.get("cols", 80),
            rows=data.get("rows", 24),
        )
        await reply_json(201, {"session": sess.to_dict()})

    elif method == "DELETE" and path.startswith("/api/sessions/"):
        sid = unquote(path[len("/api/sessions/"):])
        ok = sessions.delete(sid)
        await reply_json(200 if ok else 404, {"deleted": ok, "id": sid})

    elif method == "POST" and path == "/api/gui":
        data = _parse_json_body(body_bytes)
        action = str(data.get("action", "status"))
        res = await run_gui_action(action, active_sessions=len(sessions.sessions))
        await reply_json(200, res)

    elif method == "GET" and path == "/api/agy/conversations":
        convs = await list_agy_conversations()
        await reply_json(200, {"conversations": convs})

    elif method == "GET" and path == "/api/agy/models":
        models_payload = await list_agy_models()
        await reply_json(200, models_payload)

    elif method == "GET" and path == "/api/uploads":
        await reply_json(200, _list_uploaded_images())

    elif method == "POST" and path == "/api/uploads/image":
        raw_bytes, raw_fname, raw_mime = _extract_image_upload(headers, body_bytes)
        saved = _save_uploaded_image(raw_bytes, raw_fname, raw_mime)
        await reply_json(201, saved)

    elif method == "GET" and path == "/api/zoe/state":
        await reply_json(200, await get_zoe_state())

    elif method == "POST" and path == "/api/zoe/chat":
        data = _parse_json_body(body_bytes)
        zoe_entry, history = await chat_sync(
            message=data.get("message"),
            include_telemetry=bool(data.get("include_telemetry", True)),
            effort=data.get("effort", "medium"),
            lens=data.get("lens", "companion"),
            model=data.get("model"),
        )
        await reply_json(200, {"reply": zoe_entry, "history": history})

    elif method == "DELETE" and path == "/api/zoe/history":
        await clear_zoe_history()
        await reply_json(200, {"cleared": True})

    elif method == "POST" and path == "/api/zoe/notes":
        data = _parse_json_body(body_bytes)
        client_id_raw = data.get("client_id")
        if client_id_raw is not None:
            if (
                not isinstance(client_id_raw, str)
                or "\x00" in client_id_raw
                or not _CLIENT_ID_RE.fullmatch(client_id_raw)
            ):
                raise BadRequestError("Invalid client_id")
            async with _notes_sync_lock:
                sync_map_path = get_data_dir() / "zoe_note_sync_map.json"
                sync_map = _load_note_sync_map(sync_map_path)
                if client_id_raw in sync_map:
                    mapped_id = sync_map[client_id_raw]
                    zstate = await get_zoe_state()
                    notes_list = zstate.get("notes", [])
                    existing = next(
                        (n for n in notes_list if isinstance(n, dict) and n.get("id") == mapped_id),
                        None,
                    )
                    if existing is not None:
                        await reply_json(
                            200,
                            {"note": existing, "notes": notes_list, "deduplicated": True},
                        )
                        return
                note, notes = await add_zoe_note(data.get("text"), data.get("tag", "note"))
                if client_id_raw in sync_map:
                    del sync_map[client_id_raw]
                sync_map[client_id_raw] = str(note["id"])
                while len(sync_map) > 500:
                    sync_map.pop(next(iter(sync_map)))
                _save_note_sync_map(sync_map_path, sync_map)
            await reply_json(
                201,
                {"note": note, "notes": notes, "deduplicated": False},
            )
        else:
            note, notes = await add_zoe_note(data.get("text"), data.get("tag", "note"))
            await reply_json(201, {"note": note, "notes": notes})

    elif method == "DELETE" and path.startswith("/api/zoe/notes/"):
        nid = unquote(path[len("/api/zoe/notes/"):])
        notes = await delete_zoe_note(nid)
        await reply_json(200, {"deleted": True, "notes": notes})

    elif method == "POST" and path == "/api/zoe/breadth":
        data = _parse_json_body(body_bytes)
        prompt = data.get("prompt") if "prompt" in data else data.get("seed")
        result = await diverge_and_score(
            prompt=prompt,
            lens=data.get("lens", "companion"),
            k=data.get("k", DEFAULT_K),
            tau=data.get("tau", DEFAULT_TAU),
            mode=data.get("mode", "local"),
            effort=data.get("effort", "medium"),
            model=data.get("model"),
            include_telemetry=bool(data.get("include_telemetry", True)),
            synthesize=bool(data.get("synthesize", False)),
            phi=data.get("phi", "shannon"),
        )
        await reply_json(200, result)

    elif method == "POST" and path == "/api/zoe/breadth/evaluate":
        data = _parse_json_body(body_bytes)
        lens_val = validate_lens(data.get("lens", "companion"))
        raw_prompt = data.get("prompt", "")
        if raw_prompt is None:
            raw_prompt = ""
        if not isinstance(raw_prompt, str) or "\x00" in raw_prompt:
            raise BadRequestError("Invalid prompt")

        cands: Optional[list[dict[str, Any]]] = None
        logits_arg: Optional[list[Any]] = None
        if data.get("candidates") is not None:
            if not isinstance(data["candidates"], list):
                raise BadRequestError("candidates must be a list")
            cands = data["candidates"]
            dedup_flag = bool(data.get("deduplicate", False))
        elif data.get("weights") is not None:
            weights_raw = data["weights"]
            if not isinstance(weights_raw, list):
                raise BadRequestError("weights must be a list")
            cands = [
                {"id": f"item-{idx + 1}", "raw_weight": w, "text": ""}
                for idx, w in enumerate(weights_raw)
            ]
            dedup_flag = False
        elif data.get("logits") is not None:
            logits_raw = data["logits"]
            if not isinstance(logits_raw, list):
                raise BadRequestError("logits must be a list")
            logits_arg = logits_raw
            dedup_flag = False
        else:
            raise BadRequestError("candidates, weights, or logits list is required")

        before_weights = data.get("before_weights")
        if before_weights is not None and not isinstance(before_weights, list):
            raise BadRequestError("before_weights must be a list")

        eval_res = evaluate_candidates(
            candidates=cands,
            tau=data.get("tau", DEFAULT_TAU),
            seed_prompt=raw_prompt,
            lens=lens_val,
            deduplicate=dedup_flag,
            dedup_threshold=data.get("dedup_threshold", DEFAULT_DEDUP_THRESHOLD),
            before_weights=before_weights,
            chosen_id=data.get("chosen_id"),
            chosen_index=data.get("chosen_index"),
            logits=logits_arg,
            phi_name=data.get("phi", "shannon"),
        )
        await reply_json(200, eval_res)

    elif method == "POST" and path == "/api/zoe/breadth/synthesize":
        data = _parse_json_body(body_bytes)
        raw_cands = data.get("candidates") if data.get("candidates") is not None else data.get("survivors")
        if not isinstance(raw_cands, list):
            raise BadRequestError("candidates or survivors list is required")
        synth = await synthesize_breadth(
            prompt=data.get("prompt", ""),
            candidates=raw_cands,
            tau=data.get("tau", DEFAULT_TAU),
            lens=data.get("lens", "companion"),
            mode=data.get("mode", "local"),
            effort=data.get("effort", "medium"),
            model=data.get("model"),
        )
        await reply_json(200, {"synthesis": synth})

    elif method == "POST" and path == "/api/zoe/resonance/bandpass":
        data = _parse_json_body(body_bytes)
        if "logits" in data:
            logits_raw = data["logits"]
        elif "logits_desc" in data:
            logits_raw = data["logits_desc"]
        elif "scores" in data:
            logits_raw = data["scores"]
        else:
            raise BadRequestError("logits list is required")
        if not isinstance(logits_raw, list):
            raise BadRequestError("logits must be a list")

        alpha_raw = data.get("alpha", 2.0)
        lam_raw = data["lam"] if "lam" in data else (data["lambda"] if "lambda" in data else 0.80)
        tau_max_raw = data.get("tau_max", 0.25)
        tau_min_rho_raw = data.get("tau_min_rho", 0.08)
        phi_raw = data.get("phi", "shannon")

        bp_res = solve_bandpass_kkt(
            logits_raw,
            alpha=alpha_raw,
            lam=lam_raw,
            tau_max=tau_max_raw,
            tau_min_rho=tau_min_rho_raw,
            phi_name=phi_raw,
        )
        bp_res["params"] = {
            "alpha": _parse_finite_float(alpha_raw, field="alpha"),
            "lam": _parse_finite_float(lam_raw, field="lam"),
            "tau_max": _parse_finite_float(tau_max_raw, field="tau_max"),
            "tau_min_rho": _parse_finite_float(tau_min_rho_raw, field="tau_min_rho"),
            "phi": validate_phi(phi_raw),
        }
        await reply_json(200, bp_res)

    elif method == "POST" and path == "/api/zoe/resonance/analyze":
        data = _parse_json_body(body_bytes)
        res, _ = _analyze_resonance_from_payload(data)
        await reply_json(200, res)

    elif method == "POST" and path == "/api/zoe/resonance/fingerprint":
        data = _parse_json_body(body_bytes)
        save_raw = data.get("save_to_pictures", False)
        if save_raw is None:
            save_to_pictures = False
        elif isinstance(save_raw, bool):
            save_to_pictures = save_raw
        else:
            raise BadRequestError("save_to_pictures must be a boolean")

        res, resolved_title = _analyze_resonance_from_payload(data)
        svg = render_fingerprint_svg(res, title=resolved_title)

        ts_prefix = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        slug = slugify(resolved_title)[:48].strip("-") or "poem"
        filename = f"{ts_prefix}-{slug}-fingerprint.svg"
        if not re.fullmatch(r"[A-Za-z0-9._-]+\.svg", filename):
            filename = f"{ts_prefix}-fingerprint.svg"

        saved_path: Optional[str] = None
        saved_pictures_path: Optional[str] = None

        if save_to_pictures:
            fp_dir = get_poems_dir() / "fingerprints"
            fp_dir.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(fp_dir, 0o755)
            except OSError:
                pass
            _chown_droid_best_effort(fp_dir)

            fp_target = fp_dir / filename
            fp_tmp = fp_dir / f".{filename}.tmp.{uuid.uuid4().hex[:6]}"
            fp_tmp.write_text(svg, encoding="utf-8")
            try:
                os.chmod(fp_tmp, 0o644)
            except OSError:
                pass
            _chown_droid_best_effort(fp_tmp)
            fp_tmp.replace(fp_target)
            try:
                os.chmod(fp_target, 0o644)
            except OSError:
                pass
            _chown_droid_best_effort(fp_target)
            saved_path = str(fp_target)

            pic_dir = Path(os.environ.get("AZA_PICTURES_DIR") or "/mnt/shared/Pictures")
            pic_target = pic_dir / filename
            direct_ok = False
            try:
                if pic_dir.is_dir():
                    pic_tmp = pic_dir / f".{filename}.tmp.{uuid.uuid4().hex[:6]}"
                    pic_tmp.write_text(svg, encoding="utf-8")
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
                        "/usr/bin/setpriv", "--reuid=droid", "--regid=users", "--init-groups",
                        "/bin/bash", "-c", cmd,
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

        await reply_json(
            200,
            {
                "ok": True,
                "filename": filename,
                "svg": svg,
                "saved_path": saved_path,
                "saved_pictures_path": saved_pictures_path,
            },
        )

    elif method == "GET" and path == "/api/zoe/flow/state":
        await reply_json(200, await get_flow_state())

    elif method == "POST" and path == "/api/zoe/flow/storyboard":
        data = _parse_json_body(body_bytes)
        res = await create_flow_storyboard(data)
        await reply_json(201 if res.get("saved", True) else 200, res)

    elif method == "POST" and path == "/api/zoe/flow/render":
        data = _parse_json_body(body_bytes)
        res = await render_flow_storyboard(data)
        await reply_json(200, res)

    elif method == "DELETE" and path.startswith("/api/zoe/flow/storyboards/"):
        sb_id = unquote(path[len("/api/zoe/flow/storyboards/"):])
        deleted = await delete_flow_storyboard(sb_id)
        if not deleted:
            await reply_json(404, {"deleted": False, "error": "Storyboard not found"})
        else:
            await reply_json(200, {"ok": True, "deleted": True, "id": sb_id})

    elif method == "POST" and path == "/api/zoe/metacog/unified":
        data = _parse_json_body(body_bytes)
        if "probs" not in data or data["probs"] is None:
            raise BadRequestError("probs list is required")
        lam_raw = data["lam"] if "lam" in data else (data["lambda"] if "lambda" in data else 1.0)
        res = evaluate_unified_metacog(
            data["probs"],
            tau=data.get("tau", 0.05),
            tau_max=data.get("tau_max", 0.25),
            q_scores=data.get("q_scores"),
            alpha=data.get("alpha", 1.5),
            lam=lam_raw,
            lens=data.get("lens", "uniform"),
            include_tiny_zoe=data.get("include_tiny_zoe", True),
        )
        await reply_json(200, res)

    elif method == "POST" and path == "/api/zoe/tiny-cell":
        data = _parse_json_body(body_bytes)
        if "probs" not in data or data["probs"] is None:
            raise BadRequestError("probs list is required")
        tau_raw = data["tau"] if "tau" in data else (data["tau_min"] if "tau_min" in data else 0.05)
        res = evaluate_tiny_zoe_apdu(
            data["probs"],
            tau=tau_raw,
            tau_max=data.get("tau_max", 0.25),
        )
        await reply_json(200, res)

    elif method in ("GET", "POST") and path == "/api/nextos/metacog-probe":
        if method == "POST":
            data = _parse_json_body(body_bytes)
            res = evaluate_nextos_metacog_probe(
                nextos_telemetry=data.get("nextos_telemetry"),
                probs=data.get("probs"),
                tau=data.get("tau", 0.05),
            )
        else:
            qs = parse_qs(query)
            tau_val: Any = 0.05
            if "tau" in qs and qs["tau"]:
                try:
                    tau_val = float(qs["tau"][0])
                except ValueError as exc:
                    raise BadRequestError("Invalid tau query parameter") from exc
            res = evaluate_nextos_metacog_probe(tau=tau_val)
        await reply_json(200, res)

    elif method == "GET" and path == "/api/poems":
        await reply_json(200, list_poems())

    elif method == "POST" and path == "/api/poems/publish":
        await reply_json(200, publish_zine())

    elif method == "POST" and path == "/api/poems":
        data = _parse_json_body(body_bytes)
        created, detail, published = save_poem(
            title=data.get("title", ""),
            body=data.get("body", ""),
            file=data.get("file"),
            date=data.get("date"),
            publish=bool(data.get("publish", False)),
        )
        await reply_json(201 if created else 200, {
            "poem": detail,
            "published": published,
        })

    elif method == "GET" and path.startswith("/api/poems/"):
        raw_file = path[len("/api/poems/"):]
        detail = read_poem(raw_file)
        if detail is None:
            await reply_json(404, {"error": "Poem not found"})
        else:
            await reply_json(200, detail)

    elif method == "DELETE" and path.startswith("/api/poems/"):
        raw_file = path[len("/api/poems/"):]
        deleted, fname, published = delete_poem(raw_file)
        if not deleted:
            await reply_json(404, {"deleted": False, "file": fname, "error": "Poem not found"})
        else:
            await reply_json(200, {"deleted": True, "file": fname, "published": published})

    elif method == "GET" and path in ("/zine", "/zine/", "/poems/zine", "/poems/zine/"):
        html_bytes = get_zine_html()
        await reply_http(200, "OK", html_bytes, "text/html; charset=utf-8")

    elif method == "GET" and path == "/download/ZoeAZA.apk":
        apk_path = Path(os.environ.get("AZA_APK_PATH") or (get_app_dir() / "dist" / "ZoeAZA.apk"))
        if not apk_path.is_file():
            await reply_json(404, {"error": "ZoeAZA.apk not found"})
        else:
            apk_bytes = apk_path.read_bytes()
            await reply_http(
                200,
                "OK",
                apk_bytes,
                "application/vnd.android.package-archive",
                extra_headers={"Content-Disposition": 'attachment; filename="ZoeAZA.apk"'},
            )

    elif method == "GET":
        served = get_default_cache().serve(path, headers)
        if served is None:
            await reply_http(404, "Not Found", b"Not Found", "text/plain")
        else:
            status, reason, body, ctype, extra = served
            await reply_http(status, reason, body, ctype, extra)

    else:
        await reply_json(404, {"error": "Route not found"})



async def main() -> None:
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _handle_signal() -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_signal)
        except NotImplementedError:
            pass

    # Pre-spawn default Shell session so phone connects instantaneously
    sessions.create(loop, preset="shell", title="Shell #1")

    host = get_host()
    port = get_port()
    server = await asyncio.start_server(handle_client, host, port, reuse_address=True)
    addrs = ", ".join(str(sock.getsockname()) for sock in (server.sockets or []))
    print(f"[AZA Terminal] {PERSONA_LABEL} + Antigravity + Ablation listening on http://{addrs}", flush=True)

    try:
        await stop_event.wait()
    finally:
        print("[AZA Terminal] Shutting down cleanly...", flush=True)
        server.close()
        for w in list(_active_writers):
            try:
                w.close()
            except Exception:
                pass
        try:
            await asyncio.wait_for(server.wait_closed(), timeout=2.0)
        except Exception:
            pass
        sessions.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
