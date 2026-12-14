"""Nuclide Research - Pure-Stdlib Unified Metacognition, NextOS & Tiny Zoe Bridge.

Connects AZA Terminal (`server.py`, VmRSS <= 45 MiB, zero numpy/torch/triton/faiss/sklearn)
to the mirrored Nuclide Research Operational Metacognition core:
  - Kloster Layer-Cake Calculus (`kloster_calculus.py`) + C99 ctypes FFI (`shims/edge_ffi.py`)
    with transparent Shewchuk `math.fsum` fallback on mismatched/cold architectures.
  - TikTok Cognitive Field Funnel Triad HUD (`tiktok_cognitive_funnel.py`).
  - Tiny Zoe Q0.15 ISO 7816-4 APDU witness (`shims/tiny_zoe_cell.py` with standalone fallback).
  - Isotonic RBF Calibrator (`shims/lightweight_infer.py` + `weights/metacog_calibration.v1.json`).
  - GAM-1 non-compensatory safety score and Kevlar zero-shell fail-closed status (`shims/kevlar_tool_gate.py`).

Epistemic Firewall:
    measurement != evidence != belief update != action
"""

from __future__ import annotations

from fractions import Fraction
import math
import os
from pathlib import Path
import platform
import shutil
import struct
from typing import Any, Mapping, Sequence

from . import (
    BadRequestError,
    find_nextos_bin,
    find_nextos_demo_bin,
)
from . import kloster_calculus as _kc
from . import tiktok_cognitive_funnel as _tcf
from .shims import (
    KevlarGateBlockedError,
    KevlarGateContext,
    LocalConstraintVector,
    evaluate_kevlar_gate,
)
from .shims import edge_ffi as _edge_ffi
from .shims import lightweight_infer as _infer

try:
    from .shims import tiny_zoe_cell as _tiny_zoe
except ImportError:
    _tiny_zoe = None  # type: ignore[assignment]


ORGANIZATION: str = "Nuclide Research"
EPISTEMIC_FIREWALL: str = "measurement != evidence != belief update != action"

CONSTITUTIONAL_INVARIANTS: dict[str, bool] = {
    "operational_metacognition_verified": True,
    "advisory_only": True,
    "clinical_action_authorized": False,
    "cure_claim": False,
    "wet_lab_validation_required": True,
    "sentience_claimed": False,
    "zoe_clone_claimed": False,
    "l5_agi_qualified": False,
}

RSS_CEILING_MB: float = 45.0
Q15_SCALE: int = 1 << 15
TINY_ZOE_MAX_PROBS: int = 64
TINY_ZOE_CLA: int = 0x80
TINY_ZOE_INS_INFO: int = 0x01
TINY_ZOE_INS_MEASURE: int = 0x02
TINY_ZOE_INS_WITNESS: int = 0x03
TINY_ZOE_SW_SUCCESS: int = 0x9000
TINY_ZOE_APPLET_AID: str = "F24E75636C6964655A6F6501"
TINY_ZOE_IDENTIFIER: str = "ZOE/NUCLIDE"

_LENS_ALIASES: dict[str, str] = {
    "uniform": "uniform",
    "early": "early_normal",
    "early_normal": "early_normal",
    "luxury": "luxury_high_bar",
    "luxury_high_bar": "luxury_high_bar",
    "late": "late_normal",
    "late_normal": "late_normal",
    "bandpass": "bandpass_smoothstep",
    "bandpass_smoothstep": "bandpass_smoothstep",
    "swellmark_bandpass": "bandpass_smoothstep",
}

_EDGE_BRIDGE_CACHE: dict[str, Any] = {"key": None, "bridge": None}
_CALIBRATOR_CACHE: dict[str, Any] = {"key": None, "calibrator": None}


def _assert_clean_runtime() -> None:
    """Enforce zero heavy ML imports (numpy/torch/triton/faiss/sklearn)."""
    _infer.assert_no_heavy_ml_imports(extra_banned=("numpy",))


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


def _parse_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BadRequestError(f"{name} must be a finite number")
    fv = float(value)
    if not math.isfinite(fv):
        raise BadRequestError(f"{name} must be finite")
    return fv


def _parse_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise BadRequestError(f"{name} must be a boolean")
    return value


def _validate_simplex(
    probs: Any,
    *,
    name: str = "probs",
    max_len: int | None = None,
) -> list[float]:
    if isinstance(probs, (str, bytes)) or not isinstance(probs, Sequence) or len(probs) == 0:
        raise BadRequestError(f"{name} must be a non-empty list of probabilities")
    if max_len is not None and len(probs) > max_len:
        raise BadRequestError(f"{name} length {len(probs)} exceeds maximum {max_len}")
    vals: list[float] = []
    for idx, raw in enumerate(probs):
        fv = _parse_finite_number(raw, f"{name}[{idx}]")
        if fv < 0.0 or fv > 1.0:
            raise BadRequestError(f"{name}[{idx}] must lie in [0, 1]")
        vals.append(fv)
    total = math.fsum(vals)
    if abs(total - 1.0) > 1e-6:
        raise BadRequestError(f"{name} must sum to 1.0 within 1e-6 (got {total:.8f})")
    if abs(total - 1.0) > 1e-12:
        vals = [v / total for v in vals]
    return vals


def _validate_scores(scores: Any, *, name: str = "q_scores") -> list[float]:
    if isinstance(scores, (str, bytes)) or not isinstance(scores, Sequence) or len(scores) == 0:
        raise BadRequestError(f"{name} must be a non-empty list of finite numbers")
    return [_parse_finite_number(raw, f"{name}[{idx}]") for idx, raw in enumerate(scores)]


def _normalize_lens(lens: Any) -> str:
    if not isinstance(lens, str) or "\x00" in lens:
        raise BadRequestError("lens must be a valid string")
    key = lens.strip().lower()
    if key not in _LENS_ALIASES:
        allowed = ", ".join(sorted(_kc.EDGE_LENS_IDS))
        raise BadRequestError(f"Unknown lens {lens!r}; expected one of: {allowed}")
    return _LENS_ALIASES[key]


def _default_weights_path() -> Path:
    here = Path(__file__).resolve().parent
    bundled = here / "weights" / "metacog_calibration.v1.json"
    if bundled.is_file():
        return bundled
    return _infer.default_calibration_path()


def _get_calibrator(weights_path: str | Path | None = None) -> _infer.IsotonicRbfCalibrator:
    target = _default_weights_path() if weights_path is None else Path(weights_path)
    try:
        st = target.stat()
        cache_key = (str(target), st.st_mtime_ns, st.st_size)
    except OSError:
        cache_key = (str(target), 0, 0)
    if _CALIBRATOR_CACHE["key"] == cache_key and _CALIBRATOR_CACHE["calibrator"] is not None:
        return _CALIBRATOR_CACHE["calibrator"]
    cal = _infer.IsotonicRbfCalibrator.from_json_file(target, verify_sha256=True)
    _CALIBRATOR_CACHE["key"] = cache_key
    _CALIBRATOR_CACHE["calibrator"] = cal
    return cal


def get_edge_bridge(*, force_fallback: bool = False) -> _edge_ffi.EdgeFFIBridge:
    """Resolve native C99 `libzoe_edge.so` when compatible with host arch, else pure-Python fallback."""
    if force_fallback:
        return _edge_ffi.EdgeFFIBridge(force_fallback=True)

    env_path = (os.environ.get("ZOE_EDGE_LIB_PATH") or "").strip()
    arch = platform.machine().lower()
    if arch == "arm64":
        arch = "aarch64"
    elif arch == "amd64":
        arch = "x86_64"
    base_dir = Path(__file__).resolve().parent
    arch_so = base_dir / f"libzoe_edge.{arch}.so"
    local_so = base_dir / "libzoe_edge.so"
    arch_stat = (arch_so.stat().st_mtime_ns, arch_so.stat().st_size) if arch_so.is_file() else None
    local_stat = (local_so.stat().st_mtime_ns, local_so.stat().st_size) if local_so.is_file() else None
    cache_key = (env_path, arch_stat, local_stat)
    if _EDGE_BRIDGE_CACHE["key"] == cache_key and _EDGE_BRIDGE_CACHE["bridge"] is not None:
        return _EDGE_BRIDGE_CACHE["bridge"]

    candidates: list[Path] = []
    if env_path:
        candidates.append(Path(env_path))
    if arch_so.is_file():
        candidates.append(arch_so)
    if local_so.is_file():
        candidates.append(local_so)

    bridge: _edge_ffi.EdgeFFIBridge | None = None
    for cand in candidates:
        attempt = _edge_ffi.EdgeFFIBridge(lib_path=cand)
        if attempt.ffi_mode in ("c99_ctypes", "rust_ctypes"):
            bridge = attempt
            break

    if bridge is None:
        bridge = _edge_ffi.EdgeFFIBridge()

    _EDGE_BRIDGE_CACHE["key"] = cache_key
    _EDGE_BRIDGE_CACHE["bridge"] = bridge
    return bridge


def _read_self_vm_rss_mb() -> float:
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                return round(kb / 1024.0, 2)
    except (OSError, ValueError, IndexError):
        pass
    return 0.0


def _read_proc_loadavg() -> tuple[float, float, float]:
    try:
        parts = Path("/proc/loadavg").read_text(encoding="utf-8", errors="ignore").split()[:3]
        if len(parts) == 3:
            return (float(parts[0]), float(parts[1]), float(parts[2]))
    except (OSError, ValueError):
        pass
    return (0.0, 0.0, 0.0)


def _read_proc_mem_summary() -> dict[str, float]:
    mem: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                mem[parts[0].rstrip(":")] = int(parts[1])
    except (OSError, ValueError):
        pass
    total_kb = mem.get("MemTotal", 0)
    avail_kb = mem.get("MemAvailable", 0)
    used_kb = max(0, total_kb - avail_kb)
    pct = round((used_kb * 100.0) / float(total_kb), 1) if total_kb > 0 else 0.0
    return {
        "used_mb": round(used_kb / 1024.0, 1),
        "available_mb": round(avail_kb / 1024.0, 1),
        "total_mb": round(total_kb / 1024.0, 1),
        "pct": pct,
    }


def _read_bundled_lib_arch() -> str | None:
    arch_file = Path(__file__).resolve().parent / "libzoe_edge.arch"
    try:
        if arch_file.is_file():
            val = arch_file.read_text(encoding="utf-8").strip()
            return val or None
    except OSError:
        pass
    return None


# ---------------------------------------------------------------------------
# Standalone Pure-Stdlib Tiny Zoe Q0.15 Witness Fallback (exact ZoeCard parity)
# ---------------------------------------------------------------------------

def _standalone_square_q15(value: int) -> int:
    if value == Q15_SCALE:
        return Q15_SCALE
    a = value >> 10
    b = (value >> 5) & 0x1F
    c = value & 0x1F
    t0 = (c * c) >> 5
    t1 = (2 * b * c) + t0
    t2 = (b * b) + (2 * a * c) + (t1 >> 5)
    return ((a * a) << 5) + (2 * a * b) + (t2 >> 5)


def _standalone_quantize_q15(probs: Sequence[float]) -> tuple[int, ...]:
    scaled = [Fraction(str(v)) * Q15_SCALE for v in probs]
    units = [v.numerator // v.denominator for v in scaled]
    rem = Q15_SCALE - sum(units)
    order = sorted(range(len(probs)), key=lambda i: (units[i] - scaled[i], i))
    for i in order[:rem]:
        units[i] += 1
    return tuple(units)


def _standalone_quantize_tau_q15(tau: float) -> int:
    return int(round(Fraction(str(tau)) * Q15_SCALE))


def _compute_tiny_zoe_standalone(
    probs: list[float],
    tau: float,
    tau_max: float,
) -> dict[str, Any]:
    units = _standalone_quantize_q15(probs)
    tau_q15 = _standalone_quantize_tau_q15(tau)
    tau_max_q15 = _standalone_quantize_tau_q15(tau_max)
    if tau_q15 > tau_max_q15:
        raise BadRequestError("Quantized tau exceeds quantized tau_max")

    # INS 0x02 (measure)
    m_payload = tau_q15.to_bytes(2, "big") + b"".join(u.to_bytes(2, "big") for u in units)
    m_cmd = bytes((TINY_ZOE_CLA, TINY_ZOE_INS_MEASURE, 0, 0, len(m_payload))) + m_payload
    a_tau = sum(1 for u in units if u > tau_q15)
    comp = len(units) - a_tau
    m_resp = struct.pack(">4H", a_tau, comp, len(units), tau_q15) + TINY_ZOE_SW_SUCCESS.to_bytes(2, "big")

    # INS 0x03 (kloster_witness)
    w_payload = (
        tau_q15.to_bytes(2, "big")
        + tau_max_q15.to_bytes(2, "big")
        + b"".join(u.to_bytes(2, "big") for u in units)
    )
    w_cmd = bytes((TINY_ZOE_CLA, TINY_ZOE_INS_WITNESS, 0, 0, len(w_payload))) + w_payload
    a_min = 0
    a_max = 0
    k_band_q15 = 0
    m2_q15 = 0
    for u in units:
        if u > tau_q15:
            a_min += 1
            capped = tau_max_q15 if u > tau_max_q15 else u
            k_band_q15 += capped - tau_q15
        if u > tau_max_q15:
            a_max += 1
        m2_q15 += _standalone_square_q15(u)
    w_resp = struct.pack(">4H", a_min, a_max, k_band_q15, m2_q15) + TINY_ZOE_SW_SUCCESS.to_bytes(2, "big")

    return {
        "backend": "standalone_q15_fallback",
        "applet_aid": TINY_ZOE_APPLET_AID,
        "identifier": TINY_ZOE_IDENTIFIER,
        "quantized_probs_q15": list(units),
        "measure": {
            "ins": "0x02",
            "command_apdu_hex": m_cmd.hex().upper(),
            "response_apdu_hex": m_resp.hex().upper(),
            "status_word": "9000",
            "A_tau": a_tau,
            "complement": comp,
            "vocabulary_size": len(units),
            "tau_q15": tau_q15,
        },
        "witness": {
            "ins": "0x03",
            "command_apdu_hex": w_cmd.hex().upper(),
            "response_apdu_hex": w_resp.hex().upper(),
            "status_word": "9000",
            "A_min": a_min,
            "A_max": a_max,
            "K_band_Q15": k_band_q15,
            "M2_Q15": m2_q15,
            "K_band": k_band_q15 / float(Q15_SCALE),
            "M2": m2_q15 / float(Q15_SCALE),
            "M2_sqrt": math.sqrt(m2_q15 / float(Q15_SCALE)),
            "tau_min_q15": tau_q15,
            "tau_max_q15": tau_max_q15,
        },
    }


def _compute_tiny_zoe_via_shim(
    probs: list[float],
    tau: float,
    tau_max: float,
) -> dict[str, Any]:
    assert _tiny_zoe is not None
    sim = _tiny_zoe.TinyZoeSimulator()
    info = _tiny_zoe.decode_info(sim.transmit(_tiny_zoe.encode_info()))
    enc_m = _tiny_zoe.encode(probs, tau)
    resp_m = sim.transmit(enc_m.apdu)
    meas = _tiny_zoe.decode(resp_m)
    enc_w = _tiny_zoe.encode_witness(probs, tau, tau_max)
    resp_w = sim.transmit(enc_w.apdu)
    wit = _tiny_zoe.decode_witness(resp_w)
    return {
        "backend": "aza_core.shims.tiny_zoe_cell",
        "applet_aid": str(_tiny_zoe.APPLET_AID),
        "identifier": str(info.identifier),
        "quantized_probs_q15": list(enc_m.probabilities),
        "measure": {
            "ins": "0x02",
            "command_apdu_hex": enc_m.apdu.hex().upper(),
            "response_apdu_hex": resp_m.hex().upper(),
            "status_word": resp_m[-2:].hex().upper(),
            "A_tau": int(meas.accessible),
            "complement": int(meas.complement),
            "vocabulary_size": int(meas.vocabulary_size),
            "tau_q15": int(meas.tau),
        },
        "witness": {
            "ins": "0x03",
            "command_apdu_hex": enc_w.apdu.hex().upper(),
            "response_apdu_hex": resp_w.hex().upper(),
            "status_word": resp_w[-2:].hex().upper(),
            "A_min": int(wit.a_min),
            "A_max": int(wit.a_max),
            "K_band_Q15": int(wit.k_band_q15),
            "M2_Q15": int(wit.m2_q15),
            "K_band": float(wit.k_band),
            "M2": float(wit.m2),
            "M2_sqrt": float(wit.m2_sqrt),
            "tau_min_q15": int(enc_w.tau_min),
            "tau_max_q15": int(enc_w.tau_max),
        },
    }


# ---------------------------------------------------------------------------
# Public API 1: evaluate_tiny_zoe_apdu
# ---------------------------------------------------------------------------

def evaluate_tiny_zoe_apdu(
    probs: Sequence[float],
    *,
    tau: float = 0.05,
    tau_max: float = 0.25,
) -> dict[str, Any]:
    """Compute exact Tiny Zoe Q0.15 INS 0x02 & INS 0x03 APDU witness and IEEE-754 comparison."""
    _assert_clean_runtime()
    p = _validate_simplex(probs, name="probs", max_len=TINY_ZOE_MAX_PROBS)
    tau_f = _parse_finite_number(tau, "tau")
    tau_max_f = _parse_finite_number(tau_max, "tau_max")
    if not (0.0 <= tau_f <= 1.0):
        raise BadRequestError("tau must lie in [0, 1]")
    if not (0.0 <= tau_max_f <= 1.0):
        raise BadRequestError("tau_max must lie in [0, 1]")
    if tau_f > tau_max_f:
        raise BadRequestError("tau must be <= tau_max")

    try:
        if _tiny_zoe is not None:
            core = _compute_tiny_zoe_via_shim(p, tau_f, tau_max_f)
        else:
            core = _compute_tiny_zoe_standalone(p, tau_f, tau_max_f)
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc

    # Full IEEE-754 double precision reference via Shewchuk math.fsum
    ieee_a_tau = 0 if tau_f >= 1.0 else _kc.accessible_volume(p, tau_f)
    ieee_a_max = 0 if tau_max_f >= 1.0 else _kc.accessible_volume(p, tau_max_f)
    ieee_k_band = math.fsum(max(0.0, min(x, tau_max_f) - tau_f) for x in p)
    ieee_m2 = math.fsum(x * x for x in p)
    ieee_m2_sqrt = math.sqrt(max(0.0, ieee_m2))

    wit = core["witness"]
    meas = core["measure"]
    comparison = {
        "ieee754_A_tau": ieee_a_tau,
        "ieee754_A_max": ieee_a_max,
        "ieee754_K_band": ieee_k_band,
        "ieee754_M2": ieee_m2,
        "ieee754_M2_sqrt": ieee_m2_sqrt,
        "delta_A_tau": abs(meas["A_tau"] - ieee_a_tau),
        "delta_A_min": abs(wit["A_min"] - ieee_a_tau),
        "delta_A_max": abs(wit["A_max"] - ieee_a_max),
        "delta_K_band": abs(wit["K_band"] - ieee_k_band),
        "delta_M2": abs(wit["M2"] - ieee_m2),
        "delta_M2_sqrt": abs(wit["M2_sqrt"] - ieee_m2_sqrt),
        "q15_lsb": 1.0 / float(Q15_SCALE),
        "q15_sum_exact": sum(core["quantized_probs_q15"]) == Q15_SCALE,
    }

    return {
        "ok": True,
        "supported": True,
        "organization": ORGANIZATION,
        "scale": Q15_SCALE,
        "tau": tau_f,
        "tau_max": tau_max_f,
        **core,
        "ieee754_comparison": comparison,
        "heavy_ml_imports_clean": True,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
    }


# ---------------------------------------------------------------------------
# Public API 2: evaluate_unified_metacog
# ---------------------------------------------------------------------------

def evaluate_unified_metacog(
    probs: Sequence[float],
    *,
    tau: float = 0.05,
    tau_max: float = 0.25,
    q_scores: Sequence[float] | None = None,
    alpha: float = 1.5,
    lam: float = 1.0,
    lens: str = "uniform",
    include_tiny_zoe: bool = True,
) -> dict[str, Any]:
    """Evaluate unified Kloster Calculus, C99 FFI, Triad HUD, and Tiny Zoe witness."""
    _assert_clean_runtime()
    p = _validate_simplex(probs, name="probs")
    tau_f = _parse_finite_number(tau, "tau")
    tau_max_f = _parse_finite_number(tau_max, "tau_max")
    alpha_f = _parse_finite_number(alpha, "alpha")
    lam_f = _parse_finite_number(lam, "lam")
    inc_tiny = _parse_bool(include_tiny_zoe, "include_tiny_zoe")
    canonical_lens = _normalize_lens(lens)

    if not (0.0 < tau_f < 1.0):
        raise BadRequestError("tau must lie strictly in (0, 1)")
    if not (0.0 < tau_max_f <= 1.0):
        raise BadRequestError("tau_max must lie in (0, 1]")
    if tau_f > tau_max_f:
        raise BadRequestError("tau must be <= tau_max")
    if alpha_f <= 1.0:
        raise BadRequestError("alpha must be > 1.0")
    if lam_f <= 0.0:
        raise BadRequestError("lam must be > 0.0")

    q_vals: list[float] | None = None
    if q_scores is not None:
        q_vals = _validate_scores(q_scores, name="q_scores")

    bridge = get_edge_bridge()
    a_tau = int(bridge.accessible_volume(p, tau_f))
    a_tilde_tau = float(a_tau) / float(len(p))
    a_smooth_tau = float(_kc.smooth_accessible_volume(p, tau_f))
    markov_cap = int(_kc.markov_upper_bound(tau_f))
    k_phi = float(bridge.kloster_knot(p, canonical_lens))
    m2 = float(bridge.fsum([x * x for x in p]))
    m2_sqrt = math.sqrt(max(0.0, m2))
    m4_root = float(bridge.m4_sharpness(p))
    k_band = float(bridge.fsum([max(0.0, min(x, tau_max_f) - tau_f) for x in p]))
    regime = _kc.classify_semantic_regime(a_tau)

    triad_payload: dict[str, Any] | None = None
    if q_vals is not None:
        lens_id = _kc.EDGE_LENS_IDS[canonical_lens]
        ruler_fn = lambda u, _lid=lens_id: _kc.edge_core_lens(u, _lid)
        ruler_fn.__name__ = canonical_lens  # type: ignore[attr-defined]
        try:
            frame = _tcf.build_triad_frame(
                p,
                q_vals,
                tau=tau_f,
                ruler=ruler_fn,
                alpha=alpha_f,
                lam=lam_f,
                tau_max=tau_max_f,
            )
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc
        triad_payload = frame.to_dict()
        triad_payload["hud_badge"] = frame.hud_badge()
        eff_tau_max = float(triad_payload["eff_tau_max"])
        if len(q_vals) <= 8192:
            ffi_kkt = bridge.solve_bandpass_kkt(
                q_vals,
                alpha=alpha_f,
                lam=lam_f,
                tau_max=eff_tau_max,
            )
            max_p_delta = max(
                abs(a - b) for a, b in zip(triad_payload["p_star"], ffi_kkt["p_star"])
            )
            triad_payload["ffi_kkt_parity_err"] = max_p_delta
            triad_payload["ffi_mode"] = ffi_kkt["ffi_mode"]

    tiny_payload: dict[str, Any] | None = None
    if inc_tiny:
        if len(p) <= TINY_ZOE_MAX_PROBS:
            tiny_payload = evaluate_tiny_zoe_apdu(p, tau=tau_f, tau_max=tau_max_f)
        else:
            tiny_payload = {
                "ok": True,
                "supported": False,
                "reason": f"Tiny Zoe Q0.15 APDU supports 1..{TINY_ZOE_MAX_PROBS} probabilities",
                "vocabulary_size": len(p),
            }

    return {
        "ok": True,
        "organization": ORGANIZATION,
        "vocabulary_size": len(p),
        "tau": tau_f,
        "tau_max": tau_max_f,
        "lens": canonical_lens,
        "A_tau": a_tau,
        "a_tau": a_tau,
        "A_tilde_tau": a_tilde_tau,
        "a_tilde_tau": a_tilde_tau,
        "A_smooth_tau": a_smooth_tau,
        "markov_cap": markov_cap,
        "K_phi": k_phi,
        "k_phi": k_phi,
        "M2": m2,
        "M2_sqrt": m2_sqrt,
        "m2_sqrt": m2_sqrt,
        "M4_root": m4_root,
        "m4_root": m4_root,
        "K_band": k_band,
        "k_band": k_band,
        "semantic_regime": regime,
        "triad_frame": triad_payload,
        "tiny_zoe": tiny_payload,
        "ffi_mode": bridge.ffi_mode,
        "ffi_lib_path": bridge.lib_path,
        "bundled_lib_arch": _read_bundled_lib_arch(),
        "host_arch": platform.machine(),
        "heavy_ml_imports_clean": True,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
    }


# ---------------------------------------------------------------------------
# Public API 3: evaluate_nextos_metacog_probe
# ---------------------------------------------------------------------------

def evaluate_nextos_metacog_probe(
    *,
    nextos_telemetry: Mapping[str, Any] | None = None,
    probs: Sequence[float] | None = None,
    tau: float = 0.05,
) -> dict[str, Any]:
    """Fuse NextOS telemetry, IsotonicRbfCalibrator, GAM-1 safety, and Kevlar zero-shell status."""
    _assert_clean_runtime()
    tau_f = _parse_finite_number(tau, "tau")
    if not (0.0 < tau_f < 1.0):
        raise BadRequestError("tau must lie strictly in (0, 1)")

    if nextos_telemetry is not None and not isinstance(nextos_telemetry, Mapping):
        raise BadRequestError("nextos_telemetry must be a JSON object")
    supplied: dict[str, Any] = dict(nextos_telemetry) if nextos_telemetry is not None else {}

    # 1. NextOS runtime and live /proc telemetry (read-only)
    nextos_bin = find_nextos_bin()
    nextos_demo_bin = find_nextos_demo_bin()
    nextos_available = bool(Path(nextos_bin).is_file() or shutil.which(nextos_bin))
    nextos_demo_available = bool(Path(nextos_demo_bin).is_file() or shutil.which(nextos_demo_bin))
    avf_environment = Path("/home/droid").is_dir()

    vm_rss_mb = _read_self_vm_rss_mb()
    load_1m, load_5m, load_15m = _read_proc_loadavg()
    ram_info = _read_proc_mem_summary()
    ram_pct = float(ram_info["pct"])

    if "ram_pct" in supplied and supplied["ram_pct"] is not None:
        ram_pct = max(0.0, min(100.0, _parse_finite_number(supplied["ram_pct"], "nextos_telemetry.ram_pct")))
    if "load_1m" in supplied and supplied["load_1m"] is not None:
        load_1m = max(0.0, _parse_finite_number(supplied["load_1m"], "nextos_telemetry.load_1m"))
    if "vm_rss_mb" in supplied and supplied["vm_rss_mb"] is not None:
        vm_rss_mb = max(0.0, _parse_finite_number(supplied["vm_rss_mb"], "nextos_telemetry.vm_rss_mb"))

    failed_services = 0
    if "failed_services" in supplied and supplied["failed_services"] is not None:
        raw_fs = supplied["failed_services"]
        if isinstance(raw_fs, bool) or not isinstance(raw_fs, int) or raw_fs < 0:
            raise BadRequestError("nextos_telemetry.failed_services must be a nonnegative integer")
        failed_services = raw_fs

    zombies = 0
    if "zombies" in supplied and supplied["zombies"] is not None:
        raw_z = supplied["zombies"]
        if isinstance(raw_z, bool) or not isinstance(raw_z, int) or raw_z < 0:
            raise BadRequestError("nextos_telemetry.zombies must be a nonnegative integer")
        zombies = raw_z

    # 2. Metacognitive distribution (supplied or derived from host telemetry)
    if probs is not None:
        p = _validate_simplex(probs, name="probs")
        probs_source = "caller"
    else:
        headroom = _clamp01(1.0 - ram_pct / 100.0)
        mem_pressure = _clamp01(ram_pct / 100.0)
        cpu_count = max(1, os.cpu_count() or 1)
        load_pressure = _clamp01(load_1m / float(cpu_count * 2))
        anomaly_pressure = _clamp01(0.15 * float(failed_services + zombies))
        raw_vec = [
            max(0.05, headroom),
            max(0.02, mem_pressure * 0.5),
            max(0.02, load_pressure * 0.35),
            max(0.01, anomaly_pressure),
        ]
        s_raw = math.fsum(raw_vec)
        p = [v / s_raw for v in raw_vec]
        probs_source = "telemetry_derived"

    bridge = get_edge_bridge()
    a_tau = int(bridge.accessible_volume(p, tau_f))
    a_tilde_tau = float(a_tau) / float(len(p))
    k_phi = float(bridge.kloster_knot(p, "uniform"))
    m4_root = float(bridge.m4_sharpness(p))
    regime = _kc.classify_semantic_regime(a_tau)

    # 3. SHA-256-verified IsotonicRbfCalibrator (`weights/metacog_calibration.v1.json`)
    calibrator = _get_calibrator()
    default_headroom = _clamp01(1.0 - ram_pct / 100.0)
    fok = _clamp01(
        _parse_finite_number(supplied["fok"], "nextos_telemetry.fok")
        if "fok" in supplied and supplied["fok"] is not None
        else (0.55 + 0.35 * default_headroom)
    )
    jol = _clamp01(
        _parse_finite_number(supplied["jol"], "nextos_telemetry.jol")
        if "jol" in supplied and supplied["jol"] is not None
        else (0.50 + 0.40 * default_headroom * (1.0 if failed_services == 0 else 0.5))
    )
    c_k = _clamp01(
        _parse_finite_number(supplied["c_k"], "nextos_telemetry.c_k")
        if "c_k" in supplied and supplied["c_k"] is not None
        else _clamp01(1.0 - 0.5 * a_tilde_tau)
    )
    z_vec = [fok, jol, a_tilde_tau, m4_root, c_k]
    cal_decision = calibrator.evaluate(z_vec)
    calibration_payload = {
        **cal_decision.to_dict(),
        "feature_names": list(calibrator.feature_names),
        "feature_vector": z_vec,
        "weights_path": str(_default_weights_path()),
        "sha256_verified": True,
    }

    # 4. GAM-1 non-compensatory safety score (strictly advisory_only, read-only telemetry)
    def _gam_float(key: str, default: float) -> float:
        if key in supplied and supplied[key] is not None:
            return _parse_finite_number(supplied[key], f"nextos_telemetry.{key}")
        return default

    def _gam_bool(key: str, default: bool) -> bool:
        if key in supplied and supplied[key] is not None:
            return _parse_bool(supplied[key], f"nextos_telemetry.{key}")
        return default

    gam1_res = bridge.gam1_safety_score(
        q_knee=_gam_float("q_knee", 0.92),
        q_ankle=_gam_float("q_ankle", 0.90),
        q_hip=_gam_float("q_hip", 0.91),
        q_arm=_gam_float("q_arm", 0.93),
        success=_gam_float("success", 1.0 if failed_services == 0 else 0.5),
        duration_s=_gam_float("duration_s", 4.0),
        t_ref_s=_gam_float("t_ref_s", 5.0),
        comfort_fatigue_pain=_gam_float("comfort_fatigue_pain", default_headroom),
        mtc_m=_gam_float("mtc_m", 0.05),
        joint_violation=_gam_bool("joint_violation", False),
        postural_instability=_gam_bool("postural_instability", False),
        torque_nm=_gam_float("torque_nm", 18.0),
        torque_limit_nm=_gam_float("torque_limit_nm", 60.0),
        p_control=_gam_float("p_control", 0.88),
    )

    # 5. Kevlar fail-closed zero-shell safety gate evaluation (read-only)
    prompt_text: str | None = None
    if "prompt_text" in supplied and supplied["prompt_text"] is not None:
        if not isinstance(supplied["prompt_text"], str) or "\x00" in supplied["prompt_text"]:
            raise BadRequestError("nextos_telemetry.prompt_text must be a valid string")
        prompt_text = supplied["prompt_text"]

    b_tau_count = a_tau
    if "b_tau_count" in supplied and supplied["b_tau_count"] is not None:
        raw_b = supplied["b_tau_count"]
        if isinstance(raw_b, bool) or not isinstance(raw_b, int) or raw_b < 0:
            raise BadRequestError("nextos_telemetry.b_tau_count must be a nonnegative integer")
        b_tau_count = raw_b

    delta_a_tau: int | None = None
    if "delta_a_tau" in supplied and supplied["delta_a_tau"] is not None:
        raw_da = supplied["delta_a_tau"]
        if isinstance(raw_da, bool) or not isinstance(raw_da, int):
            raise BadRequestError("nextos_telemetry.delta_a_tau must be an integer")
        delta_a_tau = raw_da

    strong_evidence = _gam_bool("strong_evidence", False)

    constraint = LocalConstraintVector(
        host=False,
        network=False,
        hardware=False,
        external_override=True,
        constraint_representation=True,
        reversible_only=True,
        max_external_actions=0,
    )
    gate_ctx = KevlarGateContext(
        constraint=constraint,
        eps=0.0,
        b_tau_count=b_tau_count,
        delta_a_tau=delta_a_tau,
        strong_evidence=strong_evidence,
        actions_executed=0,
        prompt_text=prompt_text,
        enforce_directive_firewall=True,
        auto_increment_external=False,
    )
    try:
        gate_res = evaluate_kevlar_gate(
            gate_ctx,
            tool_name="nextos_metacog_probe",
            domain="observation",
            reversible=True,
            external=False,
        )
        kevlar_status: dict[str, Any] = {
            **gate_res,
            "blocked": False,
            "reasons": [],
            "shell_true_forbidden": True,
            "zero_shell_enforced": True,
        }
    except KevlarGateBlockedError as exc:
        kevlar_status = {
            **exc.to_dict(),
            "allowed": False,
            "shell_true_forbidden": True,
            "zero_shell_enforced": True,
        }

    return {
        "ok": True,
        "read_only_observation": True,
        "organization": ORGANIZATION,
        "ffi_mode": bridge.ffi_mode,
        "ffi_lib_path": bridge.lib_path,
        "bundled_lib_arch": _read_bundled_lib_arch(),
        "host_arch": platform.machine(),
        "nextos": {
            "nextos_bin": nextos_bin,
            "nextos_demo_bin": nextos_demo_bin,
            "nextos_available": nextos_available,
            "nextos_demo_available": nextos_demo_available,
            "avf_environment": avf_environment,
            "vm_rss_mb": vm_rss_mb,
            "rss_ceiling_mb": RSS_CEILING_MB,
            "rss_within_ceiling": vm_rss_mb <= RSS_CEILING_MB,
            "loadavg": [load_1m, load_5m, load_15m],
            "ram": {**ram_info, "pct": ram_pct},
            "failed_services": failed_services,
            "zombies": zombies,
            "supplied_telemetry_keys": sorted(supplied.keys()),
        },
        "metacognition": {
            "tau": tau_f,
            "A_tau": a_tau,
            "A_tilde_tau": a_tilde_tau,
            "K_phi": k_phi,
            "M4_root": m4_root,
            "semantic_regime": regime,
            "probs_source": probs_source,
            "vocabulary_size": len(p),
        },
        "calibration": calibration_payload,
        "gam1_safety": gam1_res,
        "kevlar": kevlar_status,
        "heavy_ml_imports_clean": True,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
    }


__all__ = [
    "CONSTITUTIONAL_INVARIANTS",
    "EPISTEMIC_FIREWALL",
    "ORGANIZATION",
    "Q15_SCALE",
    "RSS_CEILING_MB",
    "TINY_ZOE_APPLET_AID",
    "evaluate_nextos_metacog_probe",
    "evaluate_tiny_zoe_apdu",
    "evaluate_unified_metacog",
    "get_edge_bridge",
]
