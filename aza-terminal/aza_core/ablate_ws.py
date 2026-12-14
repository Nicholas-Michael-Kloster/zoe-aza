"""
Streaming WebSocket handler for NextOS Ablation, Bench, HUD, Cgroup Cage & Demo Bench.
Runs active command as a concurrent asyncio.Task so 'stop' or disconnect kills the
process group immediately without blocking ws.recv().
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import pty
import re
import shutil
import signal
from pathlib import Path
from typing import Any, Optional

from . import (
    build_subprocess_env,
    find_nextos_bin,
    find_nextos_demo_bin,
    get_workspace_dir,
    strip_ansi,
)
from .pty_manager import PTYSession, WebSocket, WebSocketClosed
from .telemetry import invalidate_telemetry_cache


def _parse_bounded_int(val: Any, default: int, lo: int, hi: int, name: str) -> int:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        raise ValueError(f"{name} must be an integer")
    try:
        n = int(val)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer")
    return max(lo, min(n, hi))


async def _terminate_proc_group(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    pid = proc.pid
    if pid:
        try:
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGTERM)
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
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            try:
                proc.kill()
            except ProcessLookupError:
                return
    try:
        await asyncio.wait_for(proc.wait(), timeout=2.0)
    except Exception:
        pass


async def handle_ws_ablate(ws: WebSocket) -> None:
    """Interactive WebSocket for streaming NextOS Ablation, Bench, Cage & Demo Bench runs."""
    loop = asyncio.get_running_loop()
    active_proc: Optional[asyncio.subprocess.Process] = None
    active_task: Optional[asyncio.Task[None]] = None
    stop_requested = False

    async def safe_send(payload: dict[str, Any]) -> None:
        if not ws.closed:
            try:
                await ws.send_json(payload)
            except WebSocketClosed:
                pass

    async def stream_command(cmd_argv: list[str], label: str) -> None:
        nonlocal active_proc, stop_requested
        stop_requested = False
        await safe_send({"type": "start", "label": label, "cmd": " ".join(cmd_argv)})

        bin_cmd = cmd_argv[0] if cmd_argv else ""
        if not bin_cmd or (not Path(bin_cmd).is_file() and not shutil.which(bin_cmd)):
            await safe_send({
                "type": "error",
                "message": f"Binary not installed on this host: {bin_cmd}",
            })
            await safe_send({
                "type": "done",
                "code": 1,
                "counts": {"pass": 0, "warn": 0, "hole": 0},
            })
            return

        master_fd, slave_fd = pty.openpty()
        PTYSession._set_winsize_fd(slave_fd, 40, 100)
        proc: Optional[asyncio.subprocess.Process] = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd_argv,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                cwd=str(get_workspace_dir()),
                start_new_session=True,
                env=build_subprocess_env(
                    home_dir=os.environ.get("HOME") or str(Path.home()),
                    extra_env={"TERM": "xterm-256color"},
                ),
            )
            active_proc = proc
        except Exception as exc:
            os.close(slave_fd)
            os.close(master_fd)
            await safe_send({"type": "error", "message": f"Failed to launch command: {exc}"})
            await safe_send({"type": "done", "code": 1, "counts": {"pass": 0, "warn": 0, "hole": 0}})
            return
        finally:
            try:
                os.close(slave_fd)
            except OSError:
                pass

        queue: asyncio.Queue[Optional[bytes]] = asyncio.Queue()

        def on_read() -> None:
            try:
                data = os.read(master_fd, 4096)
                queue.put_nowait(data if data else None)
            except OSError:
                queue.put_nowait(None)

        flags = fcntl.fcntl(master_fd, fcntl.F_GETFL)
        fcntl.fcntl(master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
        loop.add_reader(master_fd, on_read)

        buf = ""
        passes = 0
        warns = 0
        holes = 0

        try:
            while True:
                chunk = await queue.get()
                if chunk is None:
                    break
                text = chunk.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
                buf += text
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    clean = strip_ansi(line)
                    kind = "info"
                    if "[PASS]" in clean:
                        kind = "pass"
                        passes += 1
                    elif "[WARN]" in clean:
                        kind = "warn"
                        warns += 1
                    elif "[HOLE]" in clean:
                        kind = "hole"
                        holes += 1
                    elif re.match(r"^\s*\d+\)\s+", clean) or "═══" in clean:
                        kind = "section"
                    await safe_send({
                        "type": "line",
                        "text": clean,
                        "kind": kind,
                        "counts": {"pass": passes, "warn": warns, "hole": holes},
                    })
            if buf.strip():
                await safe_send({
                    "type": "line",
                    "text": strip_ansi(buf),
                    "kind": "info",
                    "counts": {"pass": passes, "warn": warns, "hole": holes},
                })
        except asyncio.CancelledError:
            stop_requested = True
            if proc is not None:
                await _terminate_proc_group(proc)
        finally:
            try:
                loop.remove_reader(master_fd)
            except Exception:
                pass
            try:
                os.close(master_fd)
            except OSError:
                pass
            rc = 1
            if proc is not None:
                if proc.returncode is None:
                    await _terminate_proc_group(proc)
                rc = proc.returncode if proc.returncode is not None else 1
            active_proc = None
            done_payload: dict[str, Any] = {
                "type": "done",
                "code": rc,
                "counts": {"pass": passes, "warn": warns, "hole": holes},
            }
            if stop_requested:
                done_payload["cancelled"] = True
            invalidate_telemetry_cache()
            await safe_send(done_payload)

    async def stop_active() -> None:
        nonlocal active_task, stop_requested
        stop_requested = True
        proc = active_proc
        task = active_task
        if proc is not None and proc.returncode is None:
            await _terminate_proc_group(proc)
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=1.0)
            except asyncio.TimeoutError:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        active_task = None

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
                await stop_active()
                continue

            if active_task is not None and not active_task.done():
                await safe_send({"type": "error", "message": "A command is already running; send stop first."})
                continue

            if action == "ablate":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "ablate"], "Full Ablation & Hole-Finder Suite")
                )
            elif action == "bench":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "bench"], "ARM64 Native Benchmark")
                )
            elif action == "bench_vs":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "bench", "vs"], "Full Power vs 48 MiB Vintage Cage Arena")
                )
            elif action == "hud":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "hud"], "NextOS Hardware Cockpit HUD")
                )
            elif action == "update_check":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "update", "--check"], "NextOS Update & Build Check")
                )
            elif action == "trim":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "trim"], "NextOS Memory & Cache Trim")
                )
            elif action == "ablate_flow":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "ablate", "flow"], "Flow Video Studio Ablation & Hole-Finder")
                )
            elif action == "pixel_bench":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "pixel", "bench"], "Google Pixel Tensor Tri-Cluster Arena")
                )
            elif action == "evolve":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "evolve", "--apply"], "NextOS · Pixel Continuous Self-Improvement")
                )
            elif action == "optimize":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "optimize"], "NextOS · Pixel Hardware Optimizer")
                )
            elif action == "radar":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "radar"], "NextOS eBPF / PSI / BBR Microsecond Radar")
                )
            elif action == "autopilot":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "autopilot"], "Pixel Wattage & Thermal Autopilot")
                )
            elif action == "simd_bench":
                active_task = asyncio.create_task(
                    stream_command([find_nextos_bin(), "simd"], "Tensor ARMv8.2 C/NEON SIMD Math Benchmark")
                )
            elif action == "cage":
                try:
                    ram_mb = _parse_bounded_int(msg.get("ram_mb", 64), 64, 16, 4096, "ram_mb")
                    cpu_pct = _parse_bounded_int(msg.get("cpu_pct", 50), 50, 5, 400, "cpu_pct")
                except ValueError as exc:
                    await safe_send({"type": "error", "message": str(exc)})
                    continue
                raw_cmd = msg.get("command", "")
                if not isinstance(raw_cmd, str) or "\x00" in raw_cmd:
                    await safe_send({"type": "error", "message": "Invalid command string"})
                    continue
                cmd_str = raw_cmd.strip()
                if not cmd_str:
                    await safe_send({
                        "type": "line",
                        "text": "Enter a command to run inside the cgroup cage.",
                        "kind": "warn",
                        "counts": {"pass": 0, "warn": 1, "hole": 0},
                    })
                    await safe_send({"type": "done", "code": 1, "counts": {"pass": 0, "warn": 1, "hole": 0}})
                    continue
                active_task = asyncio.create_task(
                    stream_command(
                        [find_nextos_bin(), "cage", str(ram_mb), str(cpu_pct), "--", "/bin/bash", "-lc", cmd_str],
                        f"Cgroup Cage ({ram_mb} MiB RAM / {cpu_pct}% CPU)",
                    )
                )
            elif action == "demo_bench":
                raw_scene = msg.get("scene", 1)
                if isinstance(raw_scene, (bool, float)):
                    await safe_send({"type": "error", "message": "scene must be an integer between 1 and 5"})
                    continue
                try:
                    scene = int(raw_scene)
                except (TypeError, ValueError):
                    await safe_send({"type": "error", "message": "scene must be an integer between 1 and 5"})
                    continue
                if scene < 1 or scene > 5:
                    await safe_send({"type": "error", "message": "scene must be between 1 and 5"})
                    continue
                try:
                    frames = _parse_bounded_int(msg.get("frames", 300), 300, 10, 600, "frames")
                except ValueError as exc:
                    await safe_send({"type": "error", "message": str(exc)})
                    continue
                active_task = asyncio.create_task(
                    stream_command(
                        [find_nextos_demo_bin(), "--bench", str(scene), str(frames)],
                        f"NextOS Demo Bench (Scene {scene}, {frames} frames)",
                    )
                )
            else:
                await safe_send({"type": "error", "message": f"Unknown action: {action}"})
    except WebSocketClosed:
        pass
    finally:
        await stop_active()


__all__ = ["handle_ws_ablate"]
