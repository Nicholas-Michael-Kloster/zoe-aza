"""
AZA Terminal automated verification test suite (Python 3.13 stdlib only).

Provides reusable, zero-dependency HTTP/1.1 (raw socket) and RFC-6455 WebSocket
test helpers for both isolated test servers and live service verification.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
APP_DIR = Path(__file__).resolve().parent.parent


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def raw_http_request(
    host: str,
    port: int,
    method: str,
    path: str,
    headers: Optional[dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: float = 10.0,
) -> tuple[int, str, dict[str, str], bytes]:
    """Send a raw HTTP/1.1 request without path normalization."""
    req_headers: dict[str, str] = {
        "Host": f"{host}:{port}",
        "Connection": "close",
    }
    if body is not None and "Content-Length" not in (headers or {}):
        req_headers["Content-Length"] = str(len(body))
    if headers:
        req_headers.update(headers)

    lines = [f"{method} {path} HTTP/1.1"]
    for k, v in req_headers.items():
        lines.append(f"{k}: {v}")
    raw_req = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
    if body:
        raw_req += body

    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(raw_req)
        chunks: list[bytes] = []
        while True:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            chunks.append(chunk)

    raw_resp = b"".join(chunks)
    sep = raw_resp.find(b"\r\n\r\n")
    if sep == -1:
        raise AssertionError(f"Malformed HTTP response from {method} {path}: {raw_resp[:200]!r}")

    head_bytes = raw_resp[:sep]
    resp_body = raw_resp[sep + 4 :]
    head_lines = head_bytes.decode("latin-1").split("\r\n")
    status_parts = head_lines[0].split(" ", 2)
    status = int(status_parts[1])
    reason = status_parts[2] if len(status_parts) > 2 else ""

    resp_headers: dict[str, str] = {}
    for line in head_lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            resp_headers[k.strip().lower()] = v.strip()

    if "content-length" in resp_headers:
        try:
            expected_len = int(resp_headers["content-length"])
            resp_body = resp_body[:expected_len]
        except ValueError:
            pass

    return status, reason, resp_headers, resp_body


def http_json(
    host: str,
    port: int,
    method: str,
    path: str,
    payload: Any = None,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, str], Any]:
    hdrs = dict(headers or {})
    body: Optional[bytes] = None
    if payload is not None:
        hdrs.setdefault("Content-Type", "application/json")
        body = json.dumps(payload).encode("utf-8")
    status, _, resp_headers, resp_body = raw_http_request(
        host, port, method, path, headers=hdrs, body=body, timeout=timeout
    )
    parsed = json.loads(resp_body.decode("utf-8")) if resp_body else None
    return status, resp_headers, parsed


class SimpleWSClient:
    """Minimal pure-stdlib RFC-6455 WebSocket client for verification tests."""

    def __init__(self, host: str, port: int, path: str, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.path = path
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None
        self._buf = bytearray()

    def connect(self) -> "SimpleWSClient":
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        sock.sendall(req)

        while b"\r\n\r\n" not in self._buf:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise AssertionError(f"WS handshake closed early on {self.path}")
            self._buf.extend(chunk)

        idx = bytes(self._buf).find(b"\r\n\r\n")
        head = bytes(self._buf[:idx]).decode("latin-1")
        del self._buf[: idx + 4]

        lines = head.split("\r\n")
        if not lines[0].startswith("HTTP/1.1 101"):
            sock.close()
            raise AssertionError(f"Expected 101 Switching Protocols on {self.path}, got: {lines[0]}")

        hdrs: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()

        expected_accept = base64.b64encode(
            hashlib.sha1((key + WS_MAGIC).encode("ascii")).digest()
        ).decode("ascii")
        if hdrs.get("sec-websocket-accept") != expected_accept:
            sock.close()
            raise AssertionError("Invalid Sec-WebSocket-Accept header")

        self.sock = sock
        return self

    def __enter__(self) -> "SimpleWSClient":
        return self.connect()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _read_exact(self, n: int) -> bytes:
        assert self.sock is not None
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise EOFError("WebSocket connection closed")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def send_frame(self, opcode: int, payload: bytes = b"") -> None:
        assert self.sock is not None
        mask_key = os.urandom(4)
        header = bytearray([0x80 | (opcode & 0x0F)])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def send_text(self, text: str) -> None:
        self.send_frame(0x1, text.encode("utf-8"))

    def send_json(self, obj: Any) -> None:
        self.send_text(json.dumps(obj))

    def send_bytes(self, data: bytes) -> None:
        self.send_frame(0x2, data)

    def recv_frame(self, timeout: Optional[float] = None) -> tuple[int, bytes]:
        assert self.sock is not None
        old_timeout = self.sock.gettimeout()
        if timeout is not None:
            self.sock.settimeout(timeout)
        try:
            fragments: list[bytes] = []
            msg_opcode: Optional[int] = None
            while True:
                b1, b2 = self._read_exact(2)
                fin = bool(b1 & 0x80)
                opcode = b1 & 0x0F
                masked = bool(b2 & 0x80)
                length = b2 & 0x7F
                if length == 126:
                    length = struct.unpack("!H", self._read_exact(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", self._read_exact(8))[0]
                mask_key = self._read_exact(4) if masked else None
                payload = self._read_exact(length) if length else b""
                if masked and mask_key and payload:
                    payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

                if opcode == 0x9:  # Ping -> Pong
                    self.send_frame(0xA, payload)
                    continue
                if opcode == 0xA:  # Pong
                    continue
                if opcode == 0x8:  # Close
                    return 0x8, payload

                if opcode != 0x0:
                    msg_opcode = opcode
                fragments.append(payload)
                if fin:
                    return (msg_opcode if msg_opcode is not None else 0x1), b"".join(fragments)
        finally:
            self.sock.settimeout(old_timeout)

    def recv_json(self, timeout: Optional[float] = None) -> Any:
        opcode, payload = self.recv_frame(timeout=timeout)
        if opcode == 0x8:
            raise EOFError("WebSocket closed by server")
        return json.loads(payload.decode("utf-8"))

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.send_frame(0x8, struct.pack("!H", 1000))
            except Exception:
                pass
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None


def read_proc_vm_rss_mb(pid: int) -> float:
    """Read VmRSS in MiB for the given PID from /proc/<pid>/status."""
    status_text = Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="replace")
    for line in status_text.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            return int(parts[1]) / 1024.0
    raise AssertionError(f"VmRSS not found in /proc/{pid}/status")


def find_child_zombies(parent_pid: int) -> list[int]:
    """Return PIDs of any zombie child processes whose PPID equals parent_pid."""
    zombies: list[int] = []
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return zombies
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            rparen = stat.rfind(")")
            if rparen == -1:
                continue
            fields = stat[rparen + 2 :].split()
            if len(fields) < 2:
                continue
            state = fields[0]
            ppid = int(fields[1])
            if ppid == parent_pid and state == "Z":
                zombies.append(int(entry.name))
        except OSError:
            continue
    return zombies


@dataclass
class ResolvedServer:
    host: str
    port: int
    is_ephemeral: bool
    workspace_dir: Optional[Path] = None
    data_dir: Optional[Path] = None
    poems_dir: Optional[Path] = None
    pictures_dir: Optional[Path] = None
    proc: Optional[subprocess.Popen[bytes]] = None
    _temp_dir: Optional[tempfile.TemporaryDirectory[str]] = None

    def close(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self.proc is not None and self.proc.stdout:
            try:
                self.proc.stdout.close()
            except Exception:
                pass
        if self._temp_dir is not None:
            try:
                self._temp_dir.cleanup()
            except Exception:
                pass
            self._temp_dir = None

    def __enter__(self) -> "ResolvedServer":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()


def resolve_live_or_ephemeral_server(
    apk_path: Optional[Path] = None,
    probe_timeout: float = 1.5,
) -> ResolvedServer:
    """
    Check AZA_LIVE_HOST / AZA_LIVE_PORT (default 127.0.0.1:8765) for a live
    AZA Terminal instance (/api/health -> 200 with app == 'AZA Terminal').

    If not present (for example on desktop where port 8765 is unbound or used by
    another tool), spawn an isolated ephemeral 127.0.0.1 server.py instance with
    AZA_APK_PATH pointing to dist/ZoeAZA.apk and clean teardown via .close().
    """
    live_host = (os.environ.get("AZA_LIVE_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    raw_port = (os.environ.get("AZA_LIVE_PORT") or "8765").strip() or "8765"
    try:
        live_port = int(raw_port)
    except ValueError:
        live_port = 8765

    try:
        status, _, data = http_json(live_host, live_port, "GET", "/api/health", timeout=probe_timeout)
        if (
            status == 200
            and isinstance(data, dict)
            and data.get("ok") is True
            and data.get("app") == "AZA Terminal"
        ):
            return ResolvedServer(host=live_host, port=live_port, is_ephemeral=False)
    except Exception:
        pass

    temp_dir = tempfile.TemporaryDirectory(prefix="aza_live_ephemeral_")
    root = Path(temp_dir.name)
    workspace_dir = root / "workspace"
    data_dir = root / "data"
    poems_dir = root / "poems"
    pictures_dir = root / "pictures"
    for d in (workspace_dir, data_dir, poems_dir, pictures_dir):
        d.mkdir(parents=True, exist_ok=True)
    (workspace_dir / "sample-proj").mkdir(exist_ok=True)
    (workspace_dir / "sample-proj" / "README.md").write_text("# Sample\n", encoding="utf-8")

    port = find_free_port()
    resolved_apk = apk_path if apk_path is not None else (APP_DIR / "dist" / "ZoeAZA.apk")
    env = os.environ.copy()
    env.update(
        {
            "AZA_HOST": "127.0.0.1",
            "AZA_PORT": str(port),
            "AZA_WORKSPACE_DIR": str(workspace_dir),
            "AZA_DATA_DIR": str(data_dir),
            "AZA_POEMS_DIR": str(poems_dir),
            "AZA_PICTURES_DIR": str(pictures_dir),
            "AZA_APK_PATH": str(resolved_apk),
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
    target = ResolvedServer(
        host="127.0.0.1",
        port=port,
        is_ephemeral=True,
        workspace_dir=workspace_dir,
        data_dir=data_dir,
        poems_dir=poems_dir,
        pictures_dir=pictures_dir,
        proc=proc,
        _temp_dir=temp_dir,
    )

    deadline = time.monotonic() + 10.0
    last_err: Optional[Exception] = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout else ""
            target.close()
            raise RuntimeError(f"Ephemeral server exited prematurely ({proc.returncode}):\n{out}")
        try:
            st, _, health = http_json("127.0.0.1", port, "GET", "/api/health", timeout=1.0)
            if (
                st == 200
                and isinstance(health, dict)
                and health.get("ok") is True
                and health.get("app") == "AZA Terminal"
            ):
                return target
        except Exception as exc:
            last_err = exc
        time.sleep(0.1)

    target.close()
    raise RuntimeError(f"Timed out waiting for ephemeral server on port {port}: {last_err}")
