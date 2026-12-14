"""
Shim 1: Zero-Bloat Multi-Arch C99/Rust-to-Python ctypes FFI Bridge (edge_ffi.py).

Loads architecture-matched `libzoe_edge.<machine>.so` (or `libzoe_edge.so` / Rust
`libzoe_edge_core.<machine>.so`) via Python stdlib `ctypes` (< 1e-12 IEEE-754 parity
with C99 and Rust). If no native shared library matches the host architecture,
transparently falls back to pure-Python Shewchuk `math.fsum` reference kernels
and reports `ffi_mode = "python_fsum_fallback"`.
"""

from __future__ import annotations

import ctypes
import math
import os
from pathlib import Path
import platform
from typing import Any, Sequence

try:
    from .. import kloster_calculus as _kc
except ImportError:
    try:
        from . import kloster_calculus as _kc  # type: ignore[no-redef]
    except ImportError:
        import kloster_calculus as _kc  # type: ignore[no-redef]


def _normalized_machine(machine: str | None = None) -> str:
    raw = (machine or platform.machine() or "").strip().lower()
    if raw in ("arm64", "aarch64"):
        return "aarch64"
    if raw in ("amd64", "x86_64"):
        return "x86_64"
    return raw or "unknown"


class _Gam1InputStruct(ctypes.Structure):
    _fields_ = [
        ("q_knee", ctypes.c_double),
        ("q_ankle", ctypes.c_double),
        ("q_hip", ctypes.c_double),
        ("q_arm", ctypes.c_double),
        ("success", ctypes.c_double),
        ("duration_s", ctypes.c_double),
        ("t_ref_s", ctypes.c_double),
        ("comfort_fatigue_pain", ctypes.c_double),
        ("mtc_m", ctypes.c_double),
        ("joint_violation", ctypes.c_int32),
        ("postural_instability", ctypes.c_int32),
        ("torque_nm", ctypes.c_double),
        ("torque_limit_nm", ctypes.c_double),
        ("p_control", ctypes.c_double),
    ]


class _Gam1OutputStruct(ctypes.Structure):
    _fields_ = [
        ("q_seg", ctypes.c_double),
        ("r_task", ctypes.c_double),
        ("g_safety", ctypes.c_double),
        ("p_rehab", ctypes.c_double),
        ("p_exo_gait", ctypes.c_double),
        ("advisory_only", ctypes.c_int32),
        ("clinical_action_authorized", ctypes.c_int32),
    ]


def _default_lib_candidates(
    *,
    prefer_backend: str = "auto",
    machine: str | None = None,
) -> list[Path]:
    """Return ordered native library candidates prioritizing arch-suffixed binaries."""
    arch = _normalized_machine(machine)
    c99_names = [f"libzoe_edge.{arch}.so", "libzoe_edge.so"]
    rust_names = [f"libzoe_edge_core.{arch}.so", "libzoe_edge_core.so"]

    if prefer_backend == "rust":
        ordered_names = rust_names + c99_names
    elif prefer_backend == "c99":
        ordered_names = c99_names
    else:
        ordered_names = c99_names + rust_names

    candidates: list[Path] = []
    env_path = (os.environ.get("ZOE_EDGE_LIB_PATH") or "").strip()
    if env_path:
        candidates.append(Path(env_path))

    here = Path(__file__).resolve()
    search_dirs: list[Path] = [here.parent, here.parent.parent]
    for parent in list(here.parents)[:6]:
        search_dirs.append(parent / "edge_core" / "c")
        search_dirs.append(parent / "edge_core" / "rust" / "target" / "release")
        search_dirs.append(parent / "lib")
    search_dirs.append(Path.home() / ".cache" / "zoe_edge")
    search_dirs.append(Path.home() / ".local" / "lib")

    seen: set[Path] = set()
    for directory in search_dirs:
        for name in ordered_names:
            cand = directory / name
            if cand not in seen:
                seen.add(cand)
                candidates.append(cand)
    return candidates


class EdgeFFIBridge:
    """Zero-dependency ctypes bridge to C99/Rust `libzoe_edge` with transparent Python fallback."""

    def __init__(
        self,
        lib_path: str | Path | None = None,
        *,
        force_fallback: bool = False,
        prefer_backend: str = "auto",
    ) -> None:
        self._lib: ctypes.CDLL | None = None
        self.lib_path: str | None = None
        self.host_arch: str = _normalized_machine()
        self.ffi_mode: str = "python_fsum_fallback"

        if force_fallback:
            return

        if prefer_backend not in ("auto", "c99", "rust"):
            raise ValueError(f"unsupported prefer_backend={prefer_backend!r}; expected auto, c99, or rust")

        search_paths = (
            [Path(lib_path)]
            if lib_path is not None
            else _default_lib_candidates(prefer_backend=prefer_backend, machine=self.host_arch)
        )
        for cand in search_paths:
            if cand.is_file():
                try:
                    lib = ctypes.CDLL(str(cand))
                    self._configure_signatures(lib)
                    self._lib = lib
                    self.lib_path = str(cand)
                    has_rust_sym = hasattr(lib, "zoe_rust_token_resonance")
                    self.ffi_mode = "rust_ctypes" if has_rust_sym else "c99_ctypes"
                    return
                except (OSError, AttributeError):
                    continue

    @staticmethod
    def _configure_signatures(lib: ctypes.CDLL) -> None:
        c_dbl_p = ctypes.POINTER(ctypes.c_double)
        c_i8_p = ctypes.POINTER(ctypes.c_int8)

        lib.zoe_fsum_f64.argtypes = [c_dbl_p, ctypes.c_size_t]
        lib.zoe_fsum_f64.restype = ctypes.c_double

        lib.zoe_erf_f64.argtypes = [ctypes.c_double]
        lib.zoe_erf_f64.restype = ctypes.c_double

        lib.zoe_accessible_volume_f64.argtypes = [c_dbl_p, ctypes.c_size_t, ctypes.c_double]
        lib.zoe_accessible_volume_f64.restype = ctypes.c_int32

        lib.zoe_edge_lens_f64.argtypes = [ctypes.c_double, ctypes.c_int32]
        lib.zoe_edge_lens_f64.restype = ctypes.c_double

        lib.zoe_kloster_knot_f64.argtypes = [c_dbl_p, ctypes.c_size_t, ctypes.c_int32]
        lib.zoe_kloster_knot_f64.restype = ctypes.c_double

        lib.zoe_m4_sharpness_f64.argtypes = [c_dbl_p, ctypes.c_size_t]
        lib.zoe_m4_sharpness_f64.restype = ctypes.c_double

        lib.zoe_solve_bandpass_kkt_f64.argtypes = [
            c_dbl_p,
            ctypes.c_size_t,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            c_dbl_p,
            c_dbl_p,
        ]
        lib.zoe_solve_bandpass_kkt_f64.restype = ctypes.c_int32

        lib.zoe_gam1_safety_score_f64.argtypes = [
            ctypes.POINTER(_Gam1InputStruct),
            ctypes.POINTER(_Gam1OutputStruct),
        ]
        lib.zoe_gam1_safety_score_f64.restype = ctypes.c_double

        lib.zoe_int8_dot_i32.argtypes = [c_i8_p, c_i8_p, ctypes.c_size_t]
        lib.zoe_int8_dot_i32.restype = ctypes.c_int32

    def fsum(self, values: Sequence[float]) -> float:
        vals = [float(v) for v in values]
        if self._lib is not None and vals:
            arr = (ctypes.c_double * len(vals))(*vals)
            return float(self._lib.zoe_fsum_f64(arr, len(vals)))
        return math.fsum(vals)

    def erf_f64(self, x: float) -> float:
        if self._lib is not None:
            return float(self._lib.zoe_erf_f64(float(x)))
        return _kc.cody_erf_f64(float(x))

    def accessible_volume(self, probs: Sequence[float], tau: float) -> int:
        vals = [float(v) for v in probs]
        if self._lib is not None and vals:
            arr = (ctypes.c_double * len(vals))(*vals)
            rc = int(self._lib.zoe_accessible_volume_f64(arr, len(vals), float(tau)))
            if rc < 0:
                raise ValueError("invalid probs or tau passed to native accessible_volume")
            return rc
        return _kc.accessible_volume(vals, tau)

    def edge_lens(self, t: float, lens: str | int = "uniform") -> float:
        lens_id = _kc.EDGE_LENS_IDS[lens] if isinstance(lens, str) else int(lens)
        if self._lib is not None:
            return float(self._lib.zoe_edge_lens_f64(float(t), lens_id))
        return _kc.edge_core_lens(float(t), lens_id)

    def kloster_knot(self, probs: Sequence[float], lens: str | int = "uniform") -> float:
        vals = [float(v) for v in probs]
        lens_id = _kc.EDGE_LENS_IDS[lens] if isinstance(lens, str) else int(lens)
        if self._lib is not None and 0 < len(vals) <= 8192:
            arr = (ctypes.c_double * len(vals))(*vals)
            res = float(self._lib.zoe_kloster_knot_f64(arr, len(vals), lens_id))
            if not math.isfinite(res):
                raise ValueError("invalid probs passed to native kloster_knot")
            return res
        return _kc.kloster_functional_knot(vals, lens_id, family="edge")

    def m4_sharpness(self, probs: Sequence[float]) -> float:
        vals = [float(v) for v in probs]
        if self._lib is not None and 0 < len(vals) <= 8192:
            arr = (ctypes.c_double * len(vals))(*vals)
            return float(self._lib.zoe_m4_sharpness_f64(arr, len(vals)))
        return _kc.m4_lipschitz_norm(vals)

    def solve_bandpass_kkt(
        self,
        q_scores: Sequence[float],
        alpha: float = 2.0,
        lam: float = 0.8,
        tau_max: float = 0.35,
    ) -> dict[str, Any]:
        vals = [float(v) for v in q_scores]
        n = len(vals)
        if self._lib is not None and 0 < n <= 8192:
            q_arr = (ctypes.c_double * n)(*vals)
            p_arr = (ctypes.c_double * n)()
            mu_c = ctypes.c_double(0.0)
            rc = int(
                self._lib.zoe_solve_bandpass_kkt_f64(
                    q_arr, n, float(alpha), float(lam), float(tau_max), p_arr, ctypes.byref(mu_c)
                )
            )
            if rc != 0:
                raise ValueError(f"native solve_bandpass_kkt failed with rc={rc}")
            p_star = [float(p_arr[i]) for i in range(n)]
            mu_star = float(mu_c.value)
            sat_gap = (alpha * lam / (alpha - 1.0)) * (tau_max ** (alpha - 1.0))
            kkt_res = 0.0
            for qv, pv in zip(vals, p_star):
                if pv <= 0.0:
                    res = max(0.0, qv - mu_star)
                elif pv >= tau_max - 1e-14:
                    res = max(0.0, -(qv - mu_star - sat_gap))
                else:
                    res = abs(qv - mu_star - (alpha * lam / (alpha - 1.0)) * (pv ** (alpha - 1.0)))
                if res > kkt_res:
                    kkt_res = res
            return {
                "p_star": p_star,
                "mu_star": mu_star,
                "kkt_residual": kkt_res,
                "sum_error": abs(math.fsum(p_star) - 1.0),
                "support_size": sum(1 for v in p_star if v > 0.0),
                "capped_count": sum(1 for v in p_star if abs(v - tau_max) <= 1e-12),
                "tail_leak": math.fsum(pi for qi, pi in zip(vals, p_star) if qi <= mu_star),
                "ffi_mode": self.ffi_mode,
            }
        res = _kc.solve_bandpass_kkt(vals, alpha=alpha, lam=lam, tau_max=tau_max)
        res["ffi_mode"] = self.ffi_mode
        return res

    def gam1_safety_score(self, **kwargs: Any) -> dict[str, Any]:
        if self._lib is not None:
            inp = _Gam1InputStruct(
                q_knee=float(kwargs["q_knee"]),
                q_ankle=float(kwargs["q_ankle"]),
                q_hip=float(kwargs["q_hip"]),
                q_arm=float(kwargs["q_arm"]),
                success=float(kwargs["success"]),
                duration_s=float(kwargs["duration_s"]),
                t_ref_s=float(kwargs["t_ref_s"]),
                comfort_fatigue_pain=float(kwargs["comfort_fatigue_pain"]),
                mtc_m=float(kwargs["mtc_m"]),
                joint_violation=1 if kwargs.get("joint_violation", False) else 0,
                postural_instability=1 if kwargs.get("postural_instability", False) else 0,
                torque_nm=float(kwargs.get("torque_nm", 0.0)),
                torque_limit_nm=float(kwargs.get("torque_limit_nm", 60.0)),
                p_control=float(kwargs.get("p_control", 0.5)),
            )
            out = _Gam1OutputStruct()
            self._lib.zoe_gam1_safety_score_f64(ctypes.byref(inp), ctypes.byref(out))
            return {
                "q_seg": float(out.q_seg),
                "r_task": float(out.r_task),
                "g_safety": float(out.g_safety),
                "p_rehab": float(out.p_rehab),
                "p_exo_gait": float(out.p_exo_gait),
                "trip_hazard_hard_zero": float(kwargs["mtc_m"]) <= 0.0,
                "ffi_mode": self.ffi_mode,
                "constitutional": dict(_kc.CONSTITUTIONAL_INVARIANTS),
            }
        res = _kc.gam1_safety_score(**kwargs)
        res["ffi_mode"] = self.ffi_mode
        return res

    def int8_dot(self, a: Sequence[int], b: Sequence[int]) -> int:
        if len(a) != len(b):
            raise ValueError("vectors must share dimension")
        n = len(a)
        if self._lib is not None and n > 0:
            ca = (ctypes.c_int8 * n)(*a)
            cb = (ctypes.c_int8 * n)(*b)
            return int(self._lib.zoe_int8_dot_i32(ca, cb, n))
        return sum(int(x) * int(y) for x, y in zip(a, b))


def load_edge_bridge(
    lib_path: str | Path | None = None,
    *,
    force_fallback: bool = False,
    prefer_backend: str = "auto",
) -> EdgeFFIBridge:
    return EdgeFFIBridge(
        lib_path=lib_path,
        force_fallback=force_fallback,
        prefer_backend=prefer_backend,
    )
