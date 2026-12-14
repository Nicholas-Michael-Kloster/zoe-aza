"""
RFC-6455 WebSocket and Linux PTY Session Manager (zero zombie leak).
"""

from __future__ import annotations

import asyncio
import base64
import fcntl
import hashlib
import json
import os
import pty
import pwd
import shlex
import signal
import struct
import termios
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from . import (
    BadRequestError,
    PERSONA_LABEL,
    build_subprocess_env,
    find_agy_config,
    find_nextos_bin,
    get_workspace_dir,
    validate_cli_token,
)

WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WebSocketClosed(Exception):
    pass


class WebSocket:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.closed = False
        self._send_lock = asyncio.Lock()

    async def send_frame(self, opcode: int, payload: bytes) -> None:
        if self.closed:
            return
        header = bytearray([0x80 | (opcode & 0x0F)])
        length = len(payload)
        if length < 126:
            header.append(length)
        elif length < 65536:
            header.append(126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", length))
        async with self._send_lock:
            if self.closed:
                return
            try:
                self.writer.write(bytes(header) + payload)
                await self.writer.drain()
            except Exception:
                self.closed = True
                raise WebSocketClosed()

    async def send_text(self, text: str) -> None:
        await self.send_frame(0x1, text.encode("utf-8", errors="replace"))

    async def send_json(self, obj: Any) -> None:
        await self.send_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))

    async def send_bytes(self, data: bytes) -> None:
        await self.send_frame(0x2, data)

    async def close(self, code: int = 1000) -> None:
        if not self.closed:
            try:
                await self.send_frame(0x8, struct.pack("!H", code))
            except Exception:
                pass
            self.closed = True
        try:
            self.writer.close()
        except Exception:
            pass

    async def recv(self) -> tuple[int, bytes]:
        """Receive a complete (possibly fragmented) WebSocket message."""
        fragments: list[bytes] = []
        msg_opcode: Optional[int] = None

        while True:
            try:
                head = await self.reader.readexactly(2)
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                self.closed = True
                raise WebSocketClosed()

            b1, b2 = head[0], head[1]
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F

            try:
                if length == 126:
                    length = struct.unpack("!H", await self.reader.readexactly(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", await self.reader.readexactly(8))[0]

                if length > 16 * 1024 * 1024:
                    await self.close(1009)
                    raise WebSocketClosed()

                mask_key = await self.reader.readexactly(4) if masked else None
                payload = await self.reader.readexactly(length) if length else b""
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                self.closed = True
                raise WebSocketClosed()

            if masked and mask_key and payload:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            if opcode == 0x8:  # Close
                await self.close(1000)
                raise WebSocketClosed()
            if opcode == 0x9:  # Ping -> Pong
                await self.send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # Pong
                continue

            if opcode != 0x0:
                msg_opcode = opcode
            fragments.append(payload)

            if fin:
                return (msg_opcode or 0x1, b"".join(fragments))


async def upgrade_websocket(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, headers: dict[str, str]
) -> Optional[WebSocket]:
    key = headers.get("sec-websocket-key")
    if not key:
        body = b"Missing Sec-WebSocket-Key"
        resp_hdr = (
            "HTTP/1.1 400 Bad Request\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        )
        writer.write(resp_hdr.encode("ascii") + body)
        await writer.drain()
        return None
    accept = base64.b64encode(hashlib.sha1((key.strip() + WS_MAGIC).encode("ascii")).digest()).decode("ascii")
    resp = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
    )
    writer.write(resp.encode("ascii"))
    await writer.drain()
    return WebSocket(reader, writer)


class PTYSession:
    MAX_SCROLLBACK = 65536

    def __init__(
        self,
        session_id: str,
        title: str,
        preset: str,
        argv: list[str],
        cwd: Optional[str] = None,
        as_user: Optional[str] = None,
        extra_env: Optional[dict[str, str]] = None,
        cols: int = 80,
        rows: int = 24,
    ) -> None:
        self.id = session_id
        self.title = title
        self.preset = preset
        self.argv = argv
        self.cwd = cwd or str(get_workspace_dir())
        self.as_user = as_user
        self.extra_env = extra_env or {}
        self.cols = max(16, min(cols, 500))
        self.rows = max(4, min(rows, 500))
        self.created_at = time.time()
        self.alive = False
        self.exit_code: Optional[int] = None
        self.pid: Optional[int] = None
        self.master_fd: Optional[int] = None
        self.scrollback = bytearray()
        self.clients: set[WebSocket] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        pty_path = build_subprocess_env()["PATH"]
        fallback_home = self.extra_env.get("HOME") or os.environ.get("HOME") or str(Path.home())
        fallback_shell = os.environ.get("SHELL") or "/bin/bash"
        master_fd, slave_fd = pty.openpty()
        self._set_winsize_fd(slave_fd, self.rows, self.cols)

        pid = os.fork()
        if pid == 0:
            try:
                os.close(master_fd)
                os.setsid()
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
                os.dup2(slave_fd, 0)
                os.dup2(slave_fd, 1)
                os.dup2(slave_fd, 2)
                if slave_fd > 2:
                    os.close(slave_fd)
                os.closerange(3, 1024)

                env = {
                    "TERM": "xterm-256color",
                    "COLORTERM": "truecolor",
                    "LANG": "C.UTF-8",
                    "LC_ALL": "C.UTF-8",
                    "PATH": pty_path,
                }

                pw = None
                if self.as_user and os.geteuid() == 0:
                    try:
                        pw = pwd.getpwnam(self.as_user)
                    except KeyError:
                        pw = None

                if pw is not None:
                    os.initgroups(pw.pw_name, pw.pw_gid)
                    os.setgid(pw.pw_gid)
                    os.setuid(pw.pw_uid)
                    env["HOME"] = pw.pw_dir
                    env["USER"] = pw.pw_name
                    env["LOGNAME"] = pw.pw_name
                    env["SHELL"] = pw.pw_shell or "/bin/bash"
                    env["XDG_RUNTIME_DIR"] = f"/run/user/{pw.pw_uid}"
                else:
                    user_name = os.environ.get("USER")
                    if not user_name:
                        try:
                            user_name = pwd.getpwuid(os.geteuid()).pw_name
                        except KeyError:
                            user_name = "root" if os.geteuid() == 0 else "user"
                    env["HOME"] = fallback_home
                    env["USER"] = user_name
                    env["LOGNAME"] = user_name
                    env["SHELL"] = fallback_shell

                env.update(self.extra_env)

                try:
                    os.chdir(self.cwd)
                except Exception:
                    os.chdir("/")

                os.execvpe(self.argv[0], self.argv, env)
            except BaseException as exc:
                try:
                    os.write(2, f"\r\n[AZA PTY exec failed: {exc}]\r\n".encode())
                except Exception:
                    pass
                os._exit(127)
        else:
            os.close(slave_fd)
            flags = fcntl.fcntl(master_fd, fcntl.F_GETFL)
            fcntl.fcntl(master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
            self.pid = pid
            self.master_fd = master_fd
            self.alive = True
            loop.add_reader(master_fd, self._on_readable)

    @staticmethod
    def _set_winsize_fd(fd: int, rows: int, cols: int) -> None:
        rows = max(4, min(rows, 500))
        cols = max(16, min(cols, 500))
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)
        except OSError:
            pass

    def resize(self, cols: int, rows: int) -> None:
        self.cols = max(16, min(cols, 500))
        self.rows = max(4, min(rows, 500))
        if self.master_fd is not None and self.alive:
            self._set_winsize_fd(self.master_fd, self.rows, self.cols)
            if self.pid:
                try:
                    os.killpg(os.getpgid(self.pid), signal.SIGWINCH)
                except OSError:
                    pass

    def write(self, data: bytes) -> None:
        if self.master_fd is not None and self.alive:
            try:
                os.write(self.master_fd, data)
            except OSError:
                pass

    def _on_readable(self) -> None:
        if self.master_fd is None:
            return
        try:
            chunk = os.read(self.master_fd, 16384)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""

        if not chunk:
            self._handle_eof()
            return

        self.scrollback.extend(chunk)
        if len(self.scrollback) > self.MAX_SCROLLBACK:
            del self.scrollback[: len(self.scrollback) - self.MAX_SCROLLBACK]

        if self._loop:
            self._loop.create_task(self._broadcast_output(chunk))

    async def _broadcast_output(self, chunk: bytes) -> None:
        dead: list[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_bytes(chunk)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    def _handle_eof(self) -> None:
        if self._loop and self.master_fd is not None:
            try:
                self._loop.remove_reader(self.master_fd)
            except Exception:
                pass
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None

        code = 0
        pid = self.pid
        if pid:
            try:
                wpid, status = os.waitpid(pid, os.WNOHANG)
                if wpid == 0:
                    for _ in range(10):
                        time.sleep(0.005)
                        wpid, status = os.waitpid(pid, os.WNOHANG)
                        if wpid != 0:
                            break
                    if wpid == 0:
                        wpid, status = os.waitpid(pid, 0)
                if wpid != 0:
                    if os.WIFEXITED(status):
                        code = os.WEXITSTATUS(status)
                    elif os.WIFSIGNALED(status):
                        code = 128 + os.WTERMSIG(status)
            except ChildProcessError:
                pass
            self.pid = None

        self.alive = False
        self.exit_code = code
        if self._loop:
            self._loop.create_task(self._broadcast_exit(code))

    async def _broadcast_exit(self, code: int) -> None:
        msg = json.dumps({"type": "exit", "code": code})
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                pass

    def kill(self) -> None:
        pid = self.pid
        if pid:
            try:
                pgid = os.getpgid(pid)
                os.killpg(pgid, signal.SIGHUP)
                os.killpg(pgid, signal.SIGTERM)
            except OSError:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass

        if self._loop and self.master_fd is not None:
            try:
                self._loop.remove_reader(self.master_fd)
            except Exception:
                pass
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None

        if pid:
            reaped = False
            try:
                for _ in range(25):
                    wpid, status = os.waitpid(pid, os.WNOHANG)
                    if wpid != 0:
                        reaped = True
                        if self.exit_code is None:
                            if os.WIFEXITED(status):
                                self.exit_code = os.WEXITSTATUS(status)
                            elif os.WIFSIGNALED(status):
                                self.exit_code = 128 + os.WTERMSIG(status)
                        break
                    time.sleep(0.005)
                if not reaped:
                    try:
                        os.killpg(os.getpgid(pid), signal.SIGKILL)
                    except OSError:
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except OSError:
                            pass
                    _, status = os.waitpid(pid, 0)
                    if self.exit_code is None:
                        if os.WIFEXITED(status):
                            self.exit_code = os.WEXITSTATUS(status)
                        elif os.WIFSIGNALED(status):
                            self.exit_code = 128 + os.WTERMSIG(status)
            except ChildProcessError:
                pass
            self.pid = None
        self.alive = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "preset": self.preset,
            "alive": self.alive,
            "exit_code": self.exit_code,
            "cols": self.cols,
            "rows": self.rows,
            "clients": len(self.clients),
            "created_at": self.created_at,
        }


def _resolve_droid_as_user() -> Optional[str]:
    if os.geteuid() != 0:
        return None
    try:
        pwd.getpwnam("droid")
        return "droid"
    except KeyError:
        return None


def _parse_dim(val: Any, default: int, name: str) -> int:
    if val is None:
        return default
    if isinstance(val, bool):
        raise BadRequestError(f"Invalid {name}: expected integer")
    try:
        return int(val)
    except (TypeError, ValueError):
        raise BadRequestError(f"Invalid {name}: expected integer")


class SessionManager:
    def __init__(self) -> None:
        self.sessions: dict[str, PTYSession] = {}
        self._counter = 0

    def create(
        self,
        loop: asyncio.AbstractEventLoop,
        preset: str = "shell",
        title: Optional[str] = None,
        command: Optional[str] = None,
        resume_id: Optional[str] = None,
        continue_last: bool = False,
        cols: Any = 80,
        rows: Any = 24,
    ) -> PTYSession:
        cols_int = _parse_dim(cols, 80, "cols")
        rows_int = _parse_dim(rows, 24, "rows")

        if title is not None:
            if not isinstance(title, str) or "\x00" in title:
                raise BadRequestError("Invalid title")
        if command is not None:
            if not isinstance(command, str) or "\x00" in command:
                raise BadRequestError("Invalid command")
        if resume_id is not None and resume_id != "":
            validate_cli_token(str(resume_id), "resume_id")
        else:
            resume_id = None

        self._counter += 1
        sid = f"{preset[:4]}-{uuid.uuid4().hex[:6]}"
        agy_bin, agy_home = find_agy_config()
        ws_dir = str(get_workspace_dir())
        nextos_bin = find_nextos_bin()
        droid_user = _resolve_droid_as_user()

        as_user: Optional[str] = droid_user
        extra_env: dict[str, str] = {}

        if preset in ("antigravity", "agy", "agy-resume", "agy-continue"):
            argv = [agy_bin]
            if preset == "agy-resume" and not resume_id:
                raise BadRequestError("resume_id is required for agy-resume preset")
            if resume_id:
                argv += ["-r", resume_id]
                default_title = f"Antigravity ({resume_id[:8]})"
            elif continue_last or preset == "agy-continue":
                argv += ["-c"]
                default_title = "Antigravity (Continue)"
            else:
                default_title = f"Antigravity #{self._counter}"
            as_user = None if agy_home == "/root" else droid_user
            extra_env = {"HOME": agy_home}
        elif preset == "zoe-pty":
            zoe_prompt = (
                f"Hello! Enter {PERSONA_LABEL} mode for this workspace ({ws_dir}): "
                "be warm, concise, technically grounded, and ready to help with code, "
                "NextOS ablation checks, or the poetry studio. Greet me briefly."
            )
            argv = [agy_bin, "-i", zoe_prompt]
            default_title = f"Zoe Live #{self._counter}"
            as_user = None if agy_home == "/root" else droid_user
            extra_env = {"HOME": agy_home}
        elif preset in ("ablation", "nextos"):
            argv = ["/bin/bash", "-lc", f"{shlex.quote(nextos_bin)} ablate; exec bash -l"]
            default_title = f"Ablation #{self._counter}"
            as_user = None
            extra_env = {
                "HOME": os.environ.get("HOME") or ("/root" if os.geteuid() == 0 else str(Path.home())),
            }
        elif preset == "demo":
            argv = [nextos_bin, "demo"]
            default_title = "NextOS Demo"
            as_user = droid_user
        elif preset == "custom" and command:
            argv = ["/bin/bash", "-lc", command]
            default_title = title or command[:24]
            as_user = droid_user
        else:
            argv = ["/bin/bash", "-l"]
            default_title = f"Shell #{self._counter}"
            as_user = droid_user

        sess = PTYSession(
            session_id=sid,
            title=title or default_title,
            preset=preset,
            argv=argv,
            cwd=ws_dir,
            as_user=as_user,
            extra_env=extra_env,
            cols=cols_int,
            rows=rows_int,
        )
        sess.start(loop)
        self.sessions[sid] = sess
        return sess

    def get(self, sid: str) -> Optional[PTYSession]:
        return self.sessions.get(sid)

    def delete(self, sid: str) -> bool:
        sess = self.sessions.pop(sid, None)
        if sess:
            sess.kill()
            return True
        return False

    def list_all(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self.sessions.values()]

    def shutdown(self) -> None:
        for sid in list(self.sessions.keys()):
            self.delete(sid)


async def handle_ws_pty(ws: WebSocket, sid: str, manager: SessionManager) -> None:
    sess = manager.get(sid)
    if not sess:
        await ws.send_json({"type": "error", "message": f"Session {sid} not found"})
        await ws.close(1008)
        return

    sess.clients.add(ws)
    try:
        if sess.scrollback:
            await ws.send_bytes(bytes(sess.scrollback))
        if not sess.alive:
            await ws.send_json({"type": "exit", "code": sess.exit_code or 0})

        async def keepalive() -> None:
            while not ws.closed:
                await asyncio.sleep(25)
                try:
                    await ws.send_frame(0x9, b"aza")
                except Exception:
                    break

        ping_task = asyncio.create_task(keepalive())
        try:
            while True:
                opcode, payload = await ws.recv()
                if opcode == 0x2:
                    sess.write(payload)
                elif opcode == 0x1:
                    text = payload.decode("utf-8", errors="replace")
                    if text.startswith("{"):
                        try:
                            msg = json.loads(text)
                            mtype = msg.get("type")
                            if mtype == "resize":
                                cols = _parse_dim(msg.get("cols", 80), 80, "cols")
                                rows = _parse_dim(msg.get("rows", 24), 24, "rows")
                                sess.resize(cols, rows)
                                continue
                            if mtype == "input":
                                sess.write(str(msg.get("data", "")).encode("utf-8"))
                                continue
                        except Exception:
                            pass
                    sess.write(text.encode("utf-8"))
        finally:
            ping_task.cancel()
    except WebSocketClosed:
        pass
    finally:
        sess.clients.discard(ws)


__all__ = [
    "PTYSession",
    "SessionManager",
    "WS_MAGIC",
    "WebSocket",
    "WebSocketClosed",
    "handle_ws_pty",
    "upgrade_websocket",
]
