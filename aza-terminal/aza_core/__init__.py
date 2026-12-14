"""
AZA Core - Modular backend for AZA Terminal (Creative Intelligence · Zoe + Antigravity + NextOS).
"""

from __future__ import annotations

import os
import pwd
import re
import shutil
from pathlib import Path
from typing import Optional

VERSION = "2.0"
PERSONA_NAME = "Zoe"
PERSONA_TITLE = "Creative Intelligence"
PERSONA_LABEL = "Creative Intelligence (Zoe)"

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
CLI_ARG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


class BadRequestError(Exception):
    """Raised when client input fails validation and should return HTTP 400."""


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def validate_cli_token(val: str, field_name: str = "value") -> str:
    if not isinstance(val, str) or "\x00" in val or not CLI_ARG_RE.fullmatch(val):
        raise BadRequestError(f"Invalid {field_name}: must match {CLI_ARG_RE.pattern}")
    return val


def get_app_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def get_static_dir() -> Path:
    return get_app_dir() / "static"


def get_workspace_dir() -> Path:
    env_ws = (os.environ.get("AZA_WORKSPACE_DIR") or "").strip()
    if env_ws:
        return Path(env_ws)
    droid_dir = Path("/home/droid")
    if droid_dir.is_dir():
        return droid_dir
    repo_root = get_app_dir().parent
    if (repo_root / "poems").is_dir() or (repo_root / "AGENTS.md").is_file():
        return repo_root
    return Path.home()


def get_data_dir() -> Path:
    d = Path(os.environ.get("AZA_DATA_DIR") or (get_app_dir() / "data"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_poems_dir() -> Path:
    env_poems = (os.environ.get("AZA_POEMS_DIR") or "").strip()
    if env_poems:
        d = Path(env_poems)
    elif Path("/home/droid/poems").is_dir() or Path("/home/droid").is_dir():
        d = Path("/home/droid/poems")
    else:
        d = get_workspace_dir() / "poems"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_host() -> str:
    return os.environ.get("AZA_HOST") or "0.0.0.0"


def get_port() -> int:
    raw = os.environ.get("AZA_PORT") or "8765"
    try:
        return int(raw)
    except ValueError:
        return 8765


def _resolve_user_home() -> str:
    env_home = (os.environ.get("HOME") or "").strip()
    if env_home:
        return env_home
    try:
        pw_dir = (pwd.getpwuid(os.getuid()).pw_dir or "").strip()
        if pw_dir:
            return pw_dir
    except KeyError:
        pass
    return "/root" if os.geteuid() == 0 else "/"


def find_agy_config() -> tuple[str, str]:
    """Return (agy_binary, home_dir_with_auth), honoring AZA_AGY_BIN override."""
    default_home = _resolve_user_home()
    override = (os.environ.get("AZA_AGY_BIN") or "").strip()
    if override:
        return override, default_home

    candidates = [
        (str(Path(default_home) / ".local/bin/agy"), default_home),
        (shutil.which("agy") or "", default_home),
        ("/root/.local/bin/agy", "/root"),
        ("/home/droid/.local/bin/agy", "/home/droid"),
    ]
    for bin_path, home_dir in candidates:
        token = Path(home_dir) / ".gemini/antigravity-cli/antigravity-oauth-token"
        if bin_path and Path(bin_path).is_file() and token.is_file():
            return bin_path, home_dir
    for bin_path, home_dir in candidates:
        if bin_path and Path(bin_path).is_file():
            return bin_path, home_dir
    return "agy", default_home


def find_nextos_bin() -> str:
    """Return the nextos CLI binary path, honoring AZA_NEXTOS_BIN override."""
    override = (os.environ.get("AZA_NEXTOS_BIN") or "").strip()
    if override:
        return override
    if Path("/usr/local/bin/nextos").is_file():
        return "/usr/local/bin/nextos"
    found = shutil.which("nextos")
    if found:
        return found
    return "/usr/local/bin/nextos"


def find_nextos_demo_bin() -> str:
    """Return the nextos-demo binary path, honoring AZA_NEXTOS_DEMO_BIN override."""
    override = (os.environ.get("AZA_NEXTOS_DEMO_BIN") or "").strip()
    if override:
        return override
    if Path("/usr/local/lib/nextos/nextos-demo").is_file():
        return "/usr/local/lib/nextos/nextos-demo"
    found = shutil.which("nextos-demo")
    if found:
        return found
    return "/usr/local/lib/nextos/nextos-demo"


def build_subprocess_env(
    home_dir: Optional[str] = None,
    extra_env: Optional[dict[str, str]] = None,
) -> dict[str, str]:
    """Build a subprocess environment preserving desktop and phone-VM PATH entries."""
    env = os.environ.copy()
    clean_home = home_dir.strip() if isinstance(home_dir, str) else ""
    resolved_home = clean_home or _resolve_user_home()
    env["HOME"] = resolved_home

    user_home = _resolve_user_home()
    raw_parts: list[str] = [
        str(Path(user_home) / ".local/bin"),
        str(Path(user_home) / "bin"),
        "/root/.local/bin",
        "/home/droid/.local/bin",
    ]
    existing_path = os.environ.get("PATH", "")
    if existing_path:
        raw_parts.extend(existing_path.split(os.pathsep))
    raw_parts.extend([
        "/usr/local/sbin",
        "/usr/local/bin",
        "/usr/sbin",
        "/usr/bin",
        "/sbin",
        "/bin",
    ])

    deduped: list[str] = []
    seen: set[str] = set()
    for part in raw_parts:
        if part and part not in seen:
            seen.add(part)
            deduped.append(part)
    env["PATH"] = os.pathsep.join(deduped)

    if extra_env:
        env.update(extra_env)
    return env


from importlib import import_module

from .creative_breadth import solve_bandpass_kkt
from .nextos_metacog_bridge import (
    evaluate_nextos_metacog_probe,
    evaluate_tiny_zoe_apdu,
    evaluate_unified_metacog,
    get_edge_bridge,
)
from .resonance import RESONANCE_PRESETS, analyze_poem_resonance

_LAZY_SUBMODULES: dict[str, tuple[str, ...]] = {
    "multimodal_live": ("MultimodalLiveController", "EmaHazardFpsController"),
    "metacognitive_harness": ("NelsonNarensMetacognitiveHarness", "CalibratedRetryGate"),
    "fok_jol_harness": ("HarnessResult", "RetryContext"),
    "kloster_calculus": ("solve_bandpass_kkt_tuple", "thm15_brier_consensus_tuple"),
}

_LAZY_SYMBOL_MAP: dict[str, str] = {
    sym: mod
    for mod, syms in _LAZY_SUBMODULES.items()
    for sym in syms
}


def __getattr__(name: str):
    if name in _LAZY_SUBMODULES:
        return import_module(f".{name}", __name__)
    mod_name = _LAZY_SYMBOL_MAP.get(name)
    if mod_name is not None:
        return getattr(import_module(f".{mod_name}", __name__), name)
    raise AttributeError(name)


__all__ = [
    "ANSI_RE",
    "BadRequestError",
    "CLI_ARG_RE",
    "CalibratedRetryGate",
    "EmaHazardFpsController",
    "MultimodalLiveController",
    "NelsonNarensMetacognitiveHarness",
    "PERSONA_LABEL",
    "PERSONA_NAME",
    "PERSONA_TITLE",
    "RESONANCE_PRESETS",
    "VERSION",
    "analyze_poem_resonance",
    "build_subprocess_env",
    "evaluate_nextos_metacog_probe",
    "evaluate_tiny_zoe_apdu",
    "evaluate_unified_metacog",
    "find_agy_config",
    "find_nextos_bin",
    "find_nextos_demo_bin",
    "fok_jol_harness",
    "get_app_dir",
    "get_data_dir",
    "get_edge_bridge",
    "get_host",
    "get_poems_dir",
    "get_port",
    "get_static_dir",
    "get_workspace_dir",
    "metacognitive_harness",
    "multimodal_live",
    "solve_bandpass_kkt",
    "strip_ansi",
    "validate_cli_token",
]
