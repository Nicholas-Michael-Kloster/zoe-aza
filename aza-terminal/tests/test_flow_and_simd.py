"""
Full-stack verification suite for NextOS v2.5.0 & Zoe · AZA v2.5.0:
1. ARMv8.2-A + DotProd native C SIMD kernel (`libnextos_simd.so` / `aza_core.simd_accel`)
   exact < 1e-12 numerical parity against pure-Python reference formulas & int8 NEON cosine.
2. NextOS CLI v2.5.0 frontiers: `nextos radar`, `nextos autopilot`, and `nextos simd`.
3. Isolated `server.py` Flow Video Studio REST API (`/api/zoe/flow/*`) & `/ws/ablate`
   streaming WebSocket actions (`radar`, `autopilot`, `simd_bench`).
4. Frontend `static/flow_studio.js`, `index.html`, `creative_studio.js`, and `app.js`
   offline-first & zero-CDN contracts.
"""

from __future__ import annotations

import importlib
import inspect
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional, Sequence

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tests import SimpleWSClient, find_free_port, http_json, raw_http_request  # noqa: E402
from tests.test_api_ws import MOCK_NEXTOS_SCRIPT  # noqa: E402

STATIC_DIR = APP_DIR / "static"
NEXTOS_BIN = Path("/usr/local/bin/nextos")
SIMD_SO_PATH = Path("/usr/local/lib/nextos/libnextos_simd.so")

KLOSTER_KERNELS: tuple[str, ...] = ("shannon", "gini", "sqrt", "sharp")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

MOCK_AGY_MINIMAL = """#!/usr/bin/env python3
import sys
print("Mock Zoe local test stub")
sys.exit(0)
"""


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


# ── Pure-Python Reference Formulas (Independent of simd_accel) ──


def _ref_accessible_volume_logits(
    logits: Sequence[float],
    taus: Sequence[float],
) -> tuple[list[int], float, float]:
    max_logit = max(logits)
    shifted = [float(x) - max_logit for x in logits]
    log_z = math.log(sum(math.exp(z) for z in shifted))
    counts: list[int] = []
    for t in taus:
        cutoff = log_z + math.log(float(t))
        counts.append(sum(1 for z in shifted if z > cutoff))
    return counts, log_z, max_logit


def _ref_kloster_phi(phi_name: str, u: float) -> float:
    if u <= 0.0 or u >= 1.0:
        return 0.0
    if phi_name == "shannon":
        return -u * math.log2(u)
    if phi_name == "gini":
        return u * (1.0 - u)
    if phi_name == "sqrt":
        return math.sqrt(u) - u
    if phi_name == "sharp":
        return u * (1.0 - u * u)
    raise ValueError(f"Unknown kernel: {phi_name}")


def _ref_normalize_probs(weights: Sequence[float]) -> list[float]:
    if not weights:
        return []
    total = sum(float(w) for w in weights)
    if total <= 0.0:
        return [0.0] * len(weights)
    return [float(w) / total for w in weights]


def _ref_kloster_direct(probs: Sequence[float], phi_name: str) -> float:
    norm_p = _ref_normalize_probs(probs)
    if not norm_p or not any(p > 0.0 for p in norm_p):
        return 0.0
    phi_zero = _ref_kloster_phi(phi_name, 0.0)
    total = sum(_ref_kloster_phi(phi_name, p) - phi_zero for p in norm_p)
    return 0.0 if total <= 0.0 else float(total)


def _ref_kloster_layer_cake(probs: Sequence[float], phi_name: str) -> float:
    norm_p = _ref_normalize_probs(probs)
    breakpoints = sorted({p for p in norm_p if p > 0.0})
    if not breakpoints:
        return 0.0
    prev_phi = _ref_kloster_phi(phi_name, 0.0)
    total = 0.0
    for b in breakpoints:
        a_j = sum(1 for p in norm_p if p >= b)
        cur_phi = _ref_kloster_phi(phi_name, b)
        total += a_j * (cur_phi - prev_phi)
        prev_phi = cur_phi
    return 0.0 if total <= 0.0 else float(total)


def _ref_waterfill_capped(q_desc: list[float], cap: float) -> list[float]:
    n = len(q_desc)
    if n == 0:
        return []
    if n == 1:
        return [1.0]
    p = [0.0] * n
    rem = 1.0
    i = 0
    while i < n and rem > 0.0:
        q_val = q_desc[i]
        j = i + 1
        while j < n and q_desc[j] == q_val:
            j += 1
        group_size = j - i
        alloc = min(cap, rem / group_size)
        for idx in range(i, j):
            p[idx] = alloc
        rem -= alloc * group_size
        i = j
    s = sum(p)
    if s > 0.0 and abs(s - 1.0) > 1e-12:
        p = _ref_project_capped_simplex(p, cap, q_desc)
    return p


def _ref_project_capped_simplex(probs: list[float], cap: float, q_desc: list[float]) -> list[float]:
    n = len(probs)
    if n == 0:
        return []
    if n == 1:
        return [1.0]
    p = [0.0 if not math.isfinite(x) else max(0.0, min(cap, x)) for x in probs]
    s = sum(p)
    if s <= 0.0:
        return _ref_waterfill_capped(q_desc, cap)
    if abs(s - 1.0) <= 1e-12 and all(-1e-12 <= x <= cap + 1e-12 for x in p):
        return p
    if all((x / s) <= cap for x in p):
        scaled = [x / s for x in p]
        if abs(sum(scaled) - 1.0) <= 1e-12:
            return scaled
        p = scaled
    lo = min(p) - cap - 1.0
    hi = max(p) + 1.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        tot = 0.0
        for x in p:
            v = x - mid
            if v > 0.0:
                tot += cap if v > cap else v
        if tot > 1.0:
            lo = mid
        else:
            hi = mid
    nu = 0.5 * (lo + hi)
    return [min(cap, max(0.0, x - nu)) for x in p]


def _ref_solve_bandpass_kkt(
    logits: Sequence[float],
    alpha: float = 2.0,
    lam: float = 0.80,
    tau_max: float = 0.25,
    tau_min_rho: float = 0.08,
) -> dict[str, Any]:
    clean_logits = [float(v) for v in logits]
    n = len(clean_logits)
    sorted_pairs = sorted(enumerate(clean_logits), key=lambda kv: (-kv[1], kv[0]))
    q_desc = [q for _, q in sorted_pairs]

    q_max = q_desc[0]
    exps = [math.exp(q - q_max) for q in q_desc]
    sum_exp = sum(exps)
    p_sm_desc = [e / sum_exp for e in exps]

    if n == 1:
        mu_star = q_desc[0] if alpha == 1.0 else q_desc[0] - (alpha * lam) / (alpha - 1.0)
        tau_min = max(0.015, tau_min_rho * 1.0)
        return {
            "p_star": [1.0],
            "p_softmax": [1.0],
            "mu": float(mu_star),
            "a0": 1,
            "a_tau_min_star": 1,
            "a_tau_min_sm": 1,
            "tail_leak_sm": 0.0,
            "k_band": 0.0,
            "k_band_sm": 0.0,
            "tau_min": float(tau_min),
            "safe_tau_max": 1.0,
        }

    safe_tau_max = min(1.0, max(tau_max, 1.02 / n))

    if lam <= 1e-6:
        p_star_desc = _ref_waterfill_capped(q_desc, safe_tau_max)
        mu_star = float(q_desc[min(n - 1, int(1.0 / safe_tau_max))])
    elif abs(alpha - 1.0) <= 1e-4:
        log_cap = math.log(safe_tau_max)

        def _eval_boltzmann(mu: float) -> float:
            total = 0.0
            for q in q_desc:
                arg = (q - mu) / lam
                if arg >= log_cap:
                    total += safe_tau_max
                elif arg < -745.0:
                    break
                else:
                    total += math.exp(arg)
            return total

        mu_hi = q_desc[0] + lam * math.log(n) + 1.0
        step_hi = 4.0
        while _eval_boltzmann(mu_hi) > 1.0:
            mu_hi += step_hi
            step_hi *= 2.0

        mu_lo = q_desc[-1] - lam * log_cap - 1.0
        step_lo = 4.0
        while _eval_boltzmann(mu_lo) < 1.0:
            mu_lo -= step_lo
            step_lo *= 2.0

        for _ in range(64):
            mid = 0.5 * (mu_lo + mu_hi)
            if _eval_boltzmann(mid) > 1.0:
                mu_lo = mid
            else:
                mu_hi = mid

        mu_star = 0.5 * (mu_lo + mu_hi)
        p_star_desc = [0.0] * n
        for i, q in enumerate(q_desc):
            arg = (q - mu_star) / lam
            if arg >= log_cap:
                p_star_desc[i] = safe_tau_max
            elif arg < -745.0:
                break
            else:
                p_star_desc[i] = math.exp(arg)
        p_star_desc = _ref_project_capped_simplex(p_star_desc, safe_tau_max, q_desc)
    else:
        alpha_m1 = alpha - 1.0
        inv_alpha_m1 = 1.0 / alpha_m1
        scale_denom = alpha * lam
        cap_base = safe_tau_max ** alpha_m1

        def _eval_tsallis(mu: float) -> float:
            total = 0.0
            for q in q_desc:
                diff = q - mu
                if diff <= 0.0:
                    break
                base = (alpha_m1 * diff) / scale_denom
                if base >= cap_base:
                    total += safe_tau_max
                else:
                    total += base ** inv_alpha_m1
            return total

        k_need = min(n - 1, math.ceil(1.0 / safe_tau_max))
        mu_hi = q_desc[0]
        step_hi = 1.0
        while _eval_tsallis(mu_hi) > 1.0:
            mu_hi += step_hi
            step_hi *= 2.0

        mu_lo = q_desc[k_need] - (scale_denom / alpha_m1) * cap_base - 1.0
        step_lo = 4.0
        while _eval_tsallis(mu_lo) < 1.0:
            mu_lo -= step_lo
            step_lo *= 2.0

        for _ in range(64):
            mid = 0.5 * (mu_lo + mu_hi)
            if _eval_tsallis(mid) > 1.0:
                mu_lo = mid
            else:
                mu_hi = mid

        mu_star = 0.5 * (mu_lo + mu_hi)
        p_star_desc = [0.0] * n
        for i, q in enumerate(q_desc):
            diff = q - mu_star
            if diff <= 0.0:
                break
            base = (alpha_m1 * diff) / scale_denom
            p_star_desc[i] = safe_tau_max if base >= cap_base else (base ** inv_alpha_m1)
        p_star_desc = _ref_project_capped_simplex(p_star_desc, safe_tau_max, q_desc)

    p_max_star = max(p_star_desc) if p_star_desc else 0.0
    tau_min = max(0.015, tau_min_rho * p_max_star)
    a0 = 0
    a_tau_min_star = 0
    a_tau_min_sm = 0
    tail_leak_sm = 0.0
    k_band = 0.0
    k_band_sm = 0.0

    is_boltzmann_limit = abs(alpha - 1.0) <= 1e-4
    alpha_m1_k = alpha - 1.0

    for ps, psm in zip(p_star_desc, p_sm_desc):
        if ps > 1e-7:
            a0 += 1
        if ps > tau_min:
            a_tau_min_star += 1
        if psm > tau_min:
            a_tau_min_sm += 1
        if psm <= tau_min:
            tail_leak_sm += psm

        if ps > 0.0:
            u = ps if ps < safe_tau_max else safe_tau_max
            if u > 0.0:
                if is_boltzmann_limit:
                    k_band += -u * math.log(u)
                else:
                    k_band += (u - (u ** alpha)) / alpha_m1_k
        if psm > 0.0:
            u_sm = psm if psm < safe_tau_max else safe_tau_max
            if u_sm > 0.0:
                if is_boltzmann_limit:
                    k_band_sm += -u_sm * math.log(u_sm)
                else:
                    k_band_sm += (u_sm - (u_sm ** alpha)) / alpha_m1_k

    p_star = [0.0] * n
    p_softmax = [0.0] * n
    for sorted_idx, (orig_idx, _) in enumerate(sorted_pairs):
        p_star[orig_idx] = p_star_desc[sorted_idx]
        p_softmax[orig_idx] = p_sm_desc[sorted_idx]

    return {
        "p_star": p_star,
        "p_softmax": p_softmax,
        "mu": float(mu_star),
        "a0": a0,
        "a_tau_min_star": a_tau_min_star,
        "a_tau_min_sm": a_tau_min_sm,
        "tail_leak_sm": float(tail_leak_sm),
        "k_band": float(k_band),
        "k_band_sm": float(k_band_sm),
        "tau_min": float(tau_min),
        "safe_tau_max": float(safe_tau_max),
    }


def _unpack_accessible_volume(res: Any) -> tuple[list[int], Optional[float], Optional[float]]:
    if isinstance(res, dict):
        counts = [int(x) for x in res["counts"]]
        log_z = float(res["log_z"]) if res.get("log_z") is not None else None
        max_l = float(res["max_logit"]) if res.get("max_logit") is not None else None
        return counts, log_z, max_l
    if isinstance(res, tuple):
        counts = [int(x) for x in res[0]]
        max_l = float(res[1]) if len(res) >= 2 and res[1] is not None else None
        log_z = float(res[2]) if len(res) >= 3 and res[2] is not None else None
        return counts, log_z, max_l
    if isinstance(res, list):
        return [int(x) for x in res], None, None
    raise AssertionError(f"Unexpected fast_accessible_volume_logits return type: {type(res)!r}")


def _unpack_kloster_kernels(res: Any) -> tuple[dict[str, float], Optional[dict[str, float]]]:
    if isinstance(res, dict):
        if isinstance(res.get("kernels"), dict):
            direct = {k: float(res["kernels"][k]) for k in KLOSTER_KERNELS}
            lc_raw = res.get("layer_cake") or res.get("layer_cake_kernels")
            lc = {k: float(lc_raw[k]) for k in KLOSTER_KERNELS} if isinstance(lc_raw, dict) else None
            return direct, lc
        if isinstance(res.get("values"), dict):
            direct = {k: float(res["values"][k]) for k in KLOSTER_KERNELS}
            lc_raw = res.get("layer_cake_values") or res.get("layer_cake")
            lc = {k: float(lc_raw[k]) for k in KLOSTER_KERNELS} if isinstance(lc_raw, dict) else None
            return direct, lc
        if isinstance(res.get("direct"), dict):
            direct = {k: float(res["direct"][k]) for k in KLOSTER_KERNELS}
            lc_raw = res.get("layer_cake")
            lc = {k: float(lc_raw[k]) for k in KLOSTER_KERNELS} if isinstance(lc_raw, dict) else None
            return direct, lc
        if all(k in res for k in KLOSTER_KERNELS):
            if isinstance(res["shannon"], dict):
                direct = {
                    k: float(res[k].get("value", res[k].get("direct", 0.0)))
                    for k in KLOSTER_KERNELS
                }
                has_lc = all(
                    ("layer_cake_value" in res[k] or "layer_cake" in res[k])
                    for k in KLOSTER_KERNELS
                )
                lc = (
                    {
                        k: float(res[k].get("layer_cake_value", res[k].get("layer_cake", 0.0)))
                        for k in KLOSTER_KERNELS
                    }
                    if has_lc
                    else None
                )
                return direct, lc
            direct = {k: float(res[k]) for k in KLOSTER_KERNELS}
            if isinstance(res.get("layer_cake"), dict):
                lc = {k: float(res["layer_cake"][k]) for k in KLOSTER_KERNELS}
            elif all(f"{k}_layer_cake" in res for k in KLOSTER_KERNELS):
                lc = {k: float(res[f"{k}_layer_cake"]) for k in KLOSTER_KERNELS}
            else:
                lc = None
            return direct, lc
    if isinstance(res, tuple):
        if len(res) == 2 and isinstance(res[0], dict) and isinstance(res[1], dict):
            return (
                {k: float(res[0][k]) for k in KLOSTER_KERNELS},
                {k: float(res[1][k]) for k in KLOSTER_KERNELS},
            )
        if len(res) == 4:
            return dict(zip(KLOSTER_KERNELS, (float(x) for x in res))), None
        if len(res) == 8:
            return (
                dict(zip(KLOSTER_KERNELS, (float(x) for x in res[:4]))),
                dict(zip(KLOSTER_KERNELS, (float(x) for x in res[4:]))),
            )
    raise AssertionError(f"Unexpected fast_kloster_all_kernels return value: {res!r}")


def _call_fast_kkt(
    fn: Any,
    vec: list[float],
    alpha: float,
    lam: float,
    tau_max: float,
    tau_min_rho: float,
) -> dict[str, Any]:
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())
    pos_args: list[Any] = [vec]
    kwargs: dict[str, Any] = {}
    named_vals: dict[str, Any] = {
        "alpha": alpha,
        "lam": lam,
        "tau_max": tau_max,
        "tau_min_rho": tau_min_rho,
        "phi_name": "shannon",
        "phi": "shannon",
    }
    for p in params[1:]:
        if p.name in named_vals:
            if p.kind == inspect.Parameter.POSITIONAL_ONLY:
                pos_args.append(named_vals[p.name])
            else:
                kwargs[p.name] = named_vals[p.name]
    raw = fn(*pos_args, **kwargs)
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, tuple) and len(raw) == 4:
        p_star, p_softmax, safe_tau_max, mu_star = raw
        p_max_star = max(p_star) if p_star else 0.0
        tau_min = max(0.015, tau_min_rho * p_max_star)
        a0 = 0
        a_tau_min_star = 0
        a_tau_min_sm = 0
        tail_leak_sm = 0.0
        k_band = 0.0
        k_band_sm = 0.0
        is_boltzmann_limit = abs(alpha - 1.0) <= 1e-4
        alpha_m1_k = alpha - 1.0
        for ps, psm in zip(p_star, p_softmax):
            if ps > 1e-7:
                a0 += 1
            if ps > tau_min:
                a_tau_min_star += 1
            if psm > tau_min:
                a_tau_min_sm += 1
            if psm <= tau_min:
                tail_leak_sm += psm
            if ps > 0.0:
                u = ps if ps < safe_tau_max else safe_tau_max
                if u > 0.0:
                    k_band += (-u * math.log(u)) if is_boltzmann_limit else ((u - (u ** alpha)) / alpha_m1_k)
            if psm > 0.0:
                u_sm = psm if psm < safe_tau_max else safe_tau_max
                if u_sm > 0.0:
                    k_band_sm += (
                        (-u_sm * math.log(u_sm))
                        if is_boltzmann_limit
                        else ((u_sm - (u_sm ** alpha)) / alpha_m1_k)
                    )
        return {
            "p_star": list(p_star),
            "p_softmax": list(p_softmax),
            "mu": float(mu_star),
            "a0": a0,
            "a_tau_min_star": a_tau_min_star,
            "a_tau_min_sm": a_tau_min_sm,
            "tail_leak_sm": float(tail_leak_sm),
            "k_band": float(k_band),
            "k_band_sm": float(k_band_sm),
            "tau_min": float(tau_min),
            "safe_tau_max": float(safe_tau_max),
        }
    raise AssertionError(f"Unexpected fast_solve_bandpass_kkt return value: {raw!r}")


class TestArmv82SimdAcceleration(unittest.TestCase):
    def setUp(self) -> None:
        self.simd = importlib.import_module("aza_core.simd_accel")
        self.cb = importlib.import_module("aza_core.creative_breadth")

    def test_libnextos_simd_loaded_and_dotprod_enabled(self) -> None:
        status = self.simd.get_simd_status()
        self.assertIsInstance(status, dict)
        if not SIMD_SO_PATH.is_file():
            self.assertIs(status.get("loaded"), False)
            self.skipTest(f"ARMv8.2 SIMD library not installed on this host: {SIMD_SO_PATH}")
        self.assertGreater(SIMD_SO_PATH.stat().st_size, 0, f"Empty shared library: {SIMD_SO_PATH}")
        self.assertIs(status.get("loaded"), True, f"Expected SIMD loaded=True, got: {status}")
        self.assertIs(status.get("dotprod"), True, f"Expected ARMv8.2 DotProd dotprod=True, got: {status}")

    def test_accessible_volume_kloster_and_kkt_exact_numerical_parity(self) -> None:
        simd_present = SIMD_SO_PATH.is_file()
        logit_cases: dict[str, list[float]] = {
            "descending": [4.8, 3.9, 3.1, 2.4, 1.7, 0.9, 0.1, -0.6],
            "unsorted": [1.2, 4.5, -0.8, 3.1, 2.4, 0.2],
            "single_item": [3.7],
            "uniform": [2.0, 2.0, 2.0, 2.0, 2.0],
        }
        taus = [0.05, 0.10, 0.15, 0.20, 0.25, 0.35, 0.50]

        base_regimes = (
            (2.0, 0.80, 0.25, 0.08),
            (1.5, 0.50, 0.30, 0.08),
            (1.0, 0.65, 0.30, 0.08),
        )

        for case_name, vec in logit_cases.items():
            # 1. Exact Accessible Volume from logits parity (< 1e-12)
            ref_counts, ref_log_z, ref_max_l = _ref_accessible_volume_logits(vec, taus)
            c_av_raw = self.simd.fast_accessible_volume_logits(vec, taus)
            if simd_present:
                c_counts, c_log_z, c_max_l = _unpack_accessible_volume(c_av_raw)
                self.assertEqual(c_counts, ref_counts, f"A_tau counts mismatch on {case_name}")
                if c_log_z is not None:
                    self.assertLess(abs(c_log_z - ref_log_z), 1e-12, f"log_z mismatch on {case_name}")
                if c_max_l is not None:
                    self.assertLess(abs(c_max_l - ref_max_l), 1e-12, f"max_logit mismatch on {case_name}")
            else:
                self.assertIsNone(c_av_raw)

            cb_av = self.cb.accessible_volume_from_logits(vec, taus)
            self.assertEqual(cb_av["counts"], ref_counts)
            self.assertLess(abs(cb_av["log_z"] - ref_log_z), 1e-12)
            self.assertLess(abs(cb_av["max_logit"] - ref_max_l), 1e-12)

            # 2. Bandpass KKT & 4-kernel Kloster parity across regimes
            regimes = (
                base_regimes + ((2.0, 0.0, 0.30, 0.08),)
                if case_name != "uniform"
                else base_regimes
            )
            for alpha, lam, tau_max, tau_min_rho in regimes:
                ref_kkt = _ref_solve_bandpass_kkt(
                    vec, alpha=alpha, lam=lam, tau_max=tau_max, tau_min_rho=tau_min_rho
                )

                # High-level creative_breadth.solve_bandpass_kkt parity & Kloster residual < 1e-12
                cb_kkt = self.cb.solve_bandpass_kkt(
                    vec, alpha=alpha, lam=lam, tau_max=tau_max, tau_min_rho=tau_min_rho, phi_name="shannon"
                )
                self.assertLess(cb_kkt["kloster"]["residual"], 1e-12)
                for pc, pref in zip(cb_kkt["p_star"], ref_kkt["p_star"]):
                    self.assertLess(abs(pc - pref), 1e-12)

                if simd_present:
                    c_kkt = _call_fast_kkt(
                        self.simd.fast_solve_bandpass_kkt, vec, alpha, lam, tau_max, tau_min_rho
                    )
                    self.assertIsInstance(c_kkt, dict, f"fast_solve_bandpass_kkt returned {type(c_kkt)!r}")

                    p_star = c_kkt["p_star"]
                    p_sm = c_kkt["p_softmax"]
                    safe_cap = float(c_kkt["safe_tau_max"])

                    self.assertEqual(len(p_star), len(vec))
                    self.assertEqual(len(p_sm), len(vec))
                    self.assertLess(abs(sum(p_star) - 1.0), 1e-12, f"Simplex sum != 1 on {case_name}")
                    self.assertLess(abs(sum(p_sm) - 1.0), 1e-12, f"Softmax sum != 1 on {case_name}")
                    for p_i in p_star:
                        self.assertGreaterEqual(p_i, -1e-12)
                        self.assertLessEqual(p_i, safe_cap + 1e-12, f"Cap violated ({p_i} > {safe_cap}) on {case_name}")

                    if case_name == "unsorted":
                        self.assertEqual(p_star[1], max(p_star))
                        self.assertEqual(p_star[2], min(p_star))

                    for idx, (pc, pref) in enumerate(zip(p_star, ref_kkt["p_star"])):
                        self.assertLess(
                            abs(pc - pref),
                            1e-12,
                            f"p_star[{idx}] mismatch on {case_name} (alpha={alpha}, lam={lam}): {pc} vs {pref}",
                        )
                    for idx, (sc, sref) in enumerate(zip(p_sm, ref_kkt["p_softmax"])):
                        self.assertLess(
                            abs(sc - sref),
                            1e-12,
                            f"p_softmax[{idx}] mismatch on {case_name}: {sc} vs {sref}",
                        )

                    for scalar_key in ("k_band", "k_band_sm", "tail_leak_sm", "tau_min", "safe_tau_max"):
                        self.assertLess(
                            abs(float(c_kkt[scalar_key]) - float(ref_kkt[scalar_key])),
                            1e-12,
                            f"{scalar_key} mismatch on {case_name} (alpha={alpha}, lam={lam})",
                        )
                    for int_key in ("a0", "a_tau_min_star", "a_tau_min_sm"):
                        self.assertEqual(int(c_kkt[int_key]), int(ref_kkt[int_key]))
                else:
                    p_star = cb_kkt["p_star"]
                    p_sm = cb_kkt["p_softmax"]

                # 3. Direct C fast_kloster_all_kernels vs pure-Python direct & layer-cake (< 1e-12)
                for dist_label, probs in (("p_star", p_star), ("p_softmax", p_sm)):
                    c_kl_raw = self.simd.fast_kloster_all_kernels(probs)
                    if simd_present:
                        direct_map, lc_map = _unpack_kloster_kernels(c_kl_raw)
                    else:
                        self.assertIsNone(c_kl_raw)
                        direct_map, lc_map = None, None
                    for kern in KLOSTER_KERNELS:
                        ref_d = _ref_kloster_direct(probs, kern)
                        ref_lc = _ref_kloster_layer_cake(probs, kern)
                        self.assertLess(
                            abs(ref_d - ref_lc),
                            1e-12,
                            f"Reference direct vs layer-cake > 1e-12 for {kern} ({case_name}/{dist_label})",
                        )
                        if direct_map is not None:
                            self.assertLess(
                                abs(direct_map[kern] - ref_d),
                                1e-12,
                                f"C Kloster {kern} mismatch vs direct reference on {case_name}/{dist_label}",
                            )
                            self.assertLess(
                                abs(direct_map[kern] - ref_lc),
                                1e-12,
                                f"C Kloster {kern} mismatch vs layer-cake reference on {case_name}/{dist_label}",
                            )
                            if lc_map is not None:
                                self.assertLess(abs(lc_map[kern] - ref_lc), 1e-12)
                                self.assertLess(abs(direct_map[kern] - lc_map[kern]), 1e-12)

                        cb_d = self.cb.kloster_functional(probs, phi_name=kern)
                        cb_lc = self.cb.kloster_layer_cake_integral(probs, phi_name=kern)
                        self.assertLess(abs(cb_d - ref_d), 1e-12)
                        self.assertLess(abs(cb_lc - ref_lc), 1e-12)
                        self.assertLess(abs(cb_d - cb_lc), 1e-12)

    def test_embed_text_int8_and_fast_int8_cosine(self) -> None:
        text_a = "Handheld tracking shot of Zoe smiling on a neon rainy rooftop at midnight"
        text_a_dup = "Handheld tracking shot of Zoe smiling on a neon rainy rooftop at midnight"
        text_similar = "Camera pans smoothly across a rainy neon rooftop as Zoe smiles into frame"
        text_unrelated = "PostgreSQL vacuum freeze btree index page compaction and WAL checkpointing"

        emb_a = self.simd.embed_text_int8(text_a)
        emb_a_dup = self.simd.embed_text_int8(text_a_dup)
        emb_sim = self.simd.embed_text_int8(text_similar)
        emb_unrel = self.simd.embed_text_int8(text_unrelated)

        cos_self = float(self.simd.fast_int8_cosine(emb_a, emb_a_dup))
        cos_sim = float(self.simd.fast_int8_cosine(emb_a, emb_sim))
        cos_unrel = float(self.simd.fast_int8_cosine(emb_a, emb_unrel))
        cos_sym = float(self.simd.fast_int8_cosine(emb_sim, emb_a))

        self.assertAlmostEqual(cos_self, 1.0, places=6)
        self.assertGreater(
            cos_sim,
            cos_unrel,
            f"Expected similar motion text cosine ({cos_sim}) > unrelated text ({cos_unrel})",
        )
        self.assertLess(abs(cos_sim - cos_sym), 1e-12)

        for val in (cos_self, cos_sim, cos_unrel):
            self.assertTrue(math.isfinite(val))
            self.assertGreaterEqual(val, -1.0)
            self.assertLessEqual(val, 1.0)


class TestNextosRadarAutopilotAndSimdCli(unittest.TestCase):
    def test_nextos_radar_cli(self) -> None:
        if not NEXTOS_BIN.is_file():
            self.skipTest(f"NextOS CLI not installed on this host: {NEXTOS_BIN}")
        res = subprocess.run(
            [str(NEXTOS_BIN), "radar", "0.2"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = _strip_ansi(res.stdout)
        self.assertEqual(
            res.returncode,
            0,
            f"nextos radar 0.2 failed ({res.returncode}):\n{res.stdout}\n{res.stderr}",
        )
        self.assertIn("RADAR SUMMARY", out)
        self.assertIn("0 HOLE", out)
        self.assertNotIn("[HOLE]", out)

    def test_nextos_autopilot_cli(self) -> None:
        if not NEXTOS_BIN.is_file():
            self.skipTest(f"NextOS CLI not installed on this host: {NEXTOS_BIN}")
        res = subprocess.run(
            [str(NEXTOS_BIN), "autopilot"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = _strip_ansi(res.stdout)
        self.assertEqual(
            res.returncode,
            0,
            f"nextos autopilot failed ({res.returncode}):\n{res.stdout}\n{res.stderr}",
        )
        self.assertIn("AUTOPILOT SUMMARY", out)
        self.assertIn("0 HOLE", out)
        self.assertNotIn("[HOLE]", out)

    def test_nextos_simd_cli(self) -> None:
        if not NEXTOS_BIN.is_file():
            self.skipTest(f"NextOS CLI not installed on this host: {NEXTOS_BIN}")
        res = subprocess.run(
            [str(NEXTOS_BIN), "simd"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = _strip_ansi(res.stdout)
        self.assertEqual(
            res.returncode,
            0,
            f"nextos simd failed ({res.returncode}):\n{res.stdout}\n{res.stderr}",
        )
        self.assertIn("SIMD BENCH SUMMARY", out)
        self.assertIn("0 HOLE", out)
        self.assertNotIn("[HOLE]", out)


class TestFlowStudioApiAndWebSocket(unittest.TestCase):
    temp_dir: tempfile.TemporaryDirectory[str]
    port: int
    proc: subprocess.Popen[bytes]
    workspace_dir: Path
    data_dir: Path
    poems_dir: Path
    pictures_dir: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="aza_flow_simd_")
        root = Path(cls.temp_dir.name)
        cls.workspace_dir = root / "workspace"
        cls.data_dir = root / "data"
        cls.poems_dir = root / "poems"
        cls.pictures_dir = root / "pictures"
        for d in (cls.workspace_dir, cls.data_dir, cls.poems_dir, cls.pictures_dir):
            d.mkdir(parents=True)

        mock_agy = root / "mock_agy.py"
        mock_agy.write_text(MOCK_AGY_MINIMAL, encoding="utf-8")
        mock_agy.chmod(0o755)

        cls.port = find_free_port()
        env = os.environ.copy()
        env.update(
            {
                "AZA_HOST": "127.0.0.1",
                "AZA_PORT": str(cls.port),
                "AZA_WORKSPACE_DIR": str(cls.workspace_dir),
                "AZA_DATA_DIR": str(cls.data_dir),
                "AZA_POEMS_DIR": str(cls.poems_dir),
                "AZA_PICTURES_DIR": str(cls.pictures_dir),
                "AZA_AGY_BIN": str(mock_agy),
                "PYTHONUNBUFFERED": "1",
            }
        )
        if not NEXTOS_BIN.is_file() and shutil.which("nextos") is None:
            mock_nextos = root / "mock_nextos.py"
            mock_nextos.write_text(MOCK_NEXTOS_SCRIPT, encoding="utf-8")
            mock_nextos.chmod(0o755)
            env["AZA_NEXTOS_BIN"] = str(mock_nextos)

        cls.proc = subprocess.Popen(
            [sys.executable, str(APP_DIR / "server.py")],
            cwd=str(APP_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

        deadline = time.monotonic() + 10.0
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            if cls.proc.poll() is not None:
                out = cls.proc.stdout.read().decode("utf-8", errors="replace") if cls.proc.stdout else ""
                raise RuntimeError(f"Test server exited prematurely ({cls.proc.returncode}):\n{out}")
            try:
                status, _, data = http_json("127.0.0.1", cls.port, "GET", "/api/health", timeout=1.0)
                if status == 200 and data and data.get("ok"):
                    return
            except Exception as exc:
                last_err = exc
            time.sleep(0.1)

        cls.tearDownClass()
        raise RuntimeError(f"Timed out waiting for isolated server on port {cls.port}: {last_err}")

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "proc", None) is not None and cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait(timeout=5)
        if getattr(cls, "proc", None) is not None and cls.proc.stdout:
            try:
                cls.proc.stdout.close()
            except Exception:
                pass
        if getattr(cls, "temp_dir", None) is not None:
            cls.temp_dir.cleanup()

    def test_flow_state_storyboard_render_xss_delete_and_validation(self) -> None:
        # 1. GET /api/zoe/flow/state -> 200 with storyboards, simd, presets
        st_state, _, state_data = http_json("127.0.0.1", self.port, "GET", "/api/zoe/flow/state")
        self.assertEqual(st_state, 200)
        self.assertIsInstance(state_data, dict)
        for key in ("storyboards", "simd", "presets"):
            self.assertIn(key, state_data, f"GET /api/zoe/flow/state missing {key!r}")
        self.assertIsInstance(state_data["storyboards"], list)
        self.assertIsInstance(state_data["simd"], dict)
        self.assertIs(state_data["simd"].get("loaded"), SIMD_SO_PATH.is_file())
        self.assertTrue(state_data["presets"])

        # 2. POST /api/zoe/flow/storyboard -> 201
        st_sb, _, sb_resp = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/flow/storyboard",
            {
                "prompt": "Zoe frames a neon rainy rooftop smile",
                "shots": 4,
                "backend": "hybrid",
                "aspect_ratio": "9:16",
                "mode": "local",
            },
        )
        self.assertEqual(st_sb, 201, f"Expected 201 from POST /api/zoe/flow/storyboard, got {st_sb}: {sb_resp}")
        storyboard = sb_resp["storyboard"] if isinstance(sb_resp.get("storyboard"), dict) else sb_resp
        sb_id = storyboard.get("id") or storyboard.get("storyboard_id")
        self.assertIsInstance(sb_id, str)
        self.assertTrue(sb_id)

        shots = storyboard.get("shots", [])
        self.assertEqual(len(shots), 4)
        for idx, shot in enumerate(shots):
            self.assertIsInstance(shot, dict, f"Shot {idx} must be a dict")
            self.assertIn("veo_spec", shot, f"Shot {idx} missing veo_spec")
            self.assertIn("worker_payload", shot, f"Shot {idx} missing worker_payload")
            self.assertIsInstance(shot["veo_spec"], dict)
            self.assertIsInstance(shot["worker_payload"], dict)

        if "mean_continuity" in storyboard:
            mean_cont = storyboard["mean_continuity"]
        elif isinstance(storyboard.get("summary"), dict) and "mean_continuity" in storyboard["summary"]:
            mean_cont = storyboard["summary"]["mean_continuity"]
        elif isinstance(storyboard.get("continuity"), dict) and "mean_continuity" in storyboard["continuity"]:
            mean_cont = storyboard["continuity"]["mean_continuity"]
        else:
            mean_cont = sb_resp.get("mean_continuity")
        self.assertNotIsInstance(mean_cont, bool)
        self.assertIsInstance(mean_cont, (int, float))
        self.assertGreaterEqual(float(mean_cont), -1.0)
        self.assertLessEqual(float(mean_cont), 1.0)

        kloster = (
            storyboard.get("kloster")
            or (storyboard.get("summary", {}) if isinstance(storyboard.get("summary"), dict) else {}).get("kloster")
            or sb_resp.get("kloster")
        )
        self.assertIsInstance(kloster, dict, f"Expected kloster dict in storyboard response: {sb_resp}")
        self.assertLess(float(kloster["residual"]), 1e-12)

        # 3. POST /api/zoe/flow/render with save_to_pictures=True -> 200 + valid XML + saved paths on disk
        st_ren, _, ren_resp = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/flow/render",
            {"storyboard_id": sb_id, "save_to_pictures": True},
        )
        self.assertEqual(st_ren, 200, f"Expected 200 from POST /api/zoe/flow/render, got {st_ren}: {ren_resp}")
        svg_text = ren_resp.get("svg", "")
        self.assertIsInstance(svg_text, str)
        self.assertTrue(svg_text.strip())
        svg_root = ET.fromstring(svg_text)
        self.assertTrue(svg_root.tag.endswith("svg"), f"Expected <svg> root element, got {svg_root.tag}")

        saved_path = ren_resp.get("saved_path")
        saved_pic_path = ren_resp.get("saved_pictures_path")
        self.assertIsInstance(saved_path, str)
        self.assertIsInstance(saved_pic_path, str)
        self.assertTrue(Path(saved_path).is_file(), f"saved_path missing on disk: {saved_path}")
        self.assertTrue(Path(saved_pic_path).is_file(), f"saved_pictures_path missing on disk: {saved_pic_path}")
        self.assertEqual(Path(saved_pic_path).parent, self.pictures_dir)

        # 4. XSS prompt/title escaping check -> valid XML with <script> escaped
        xss_str = 'Scene <script>alert(1)</script> & "quote"'
        st_xss_sb, _, xss_sb_resp = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/flow/storyboard",
            {
                "prompt": xss_str,
                "title": xss_str,
                "shots": 3,
                "backend": "hybrid",
                "aspect_ratio": "16:9",
                "mode": "local",
            },
        )
        self.assertEqual(st_xss_sb, 201)
        xss_sb = xss_sb_resp["storyboard"] if isinstance(xss_sb_resp.get("storyboard"), dict) else xss_sb_resp
        xss_sb_id = xss_sb.get("id") or xss_sb.get("storyboard_id")

        st_xss_ren, _, xss_ren_resp = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/flow/render",
            {"storyboard_id": xss_sb_id, "title": xss_str, "save_to_pictures": False},
        )
        self.assertEqual(st_xss_ren, 200)
        xss_svg = xss_ren_resp["svg"]
        ET.fromstring(xss_svg)
        self.assertNotIn("<script>", xss_svg.lower())
        self.assertIn("&lt;script&gt;", xss_svg)

        # 5. Invalid payloads -> 400 JSON error (never 500)
        invalid_storyboard_payloads: list[dict[str, Any]] = [
            {"prompt": "Zoe frames a neon rainy rooftop smile", "shots": 1},
            {"prompt": "Zoe frames a neon rainy rooftop smile", "shots": 9},
            {"prompt": "Zoe frames a neon rainy rooftop smile", "shots": True},
            {"prompt": "Zoe frames a neon rainy rooftop smile", "shots": 4, "backend": "invalid"},
            {"prompt": "   ", "shots": 4},
            {"prompt": "Zoe\x00null", "shots": 4},
        ]
        for bad_payload in invalid_storyboard_payloads:
            b_status, _, b_err = http_json(
                "127.0.0.1",
                self.port,
                "POST",
                "/api/zoe/flow/storyboard",
                bad_payload,
            )
            self.assertEqual(b_status, 400, f"Expected 400 for {bad_payload!r}, got {b_status}: {b_err}")
            self.assertIsInstance(b_err, dict)
            self.assertIn("error", b_err)

        # Raw NUL byte in HTTP body -> 400 JSON error
        nul_status, _, _, nul_body = raw_http_request(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/flow/storyboard",
            headers={"Content-Type": "application/json"},
            body=b'{"prompt": "bad\x00byte", "shots": 4}',
        )
        self.assertEqual(nul_status, 400)
        self.assertIn("error", json.loads(nul_body.decode("utf-8")))

        # Invalid save_to_pictures="yes" on render -> 400 JSON error
        bad_ren_st, _, bad_ren_err = http_json(
            "127.0.0.1",
            self.port,
            "POST",
            "/api/zoe/flow/render",
            {"storyboard_id": sb_id, "save_to_pictures": "yes"},
        )
        self.assertEqual(bad_ren_st, 400, f"Expected 400 for save_to_pictures='yes', got {bad_ren_st}: {bad_ren_err}")
        self.assertIsInstance(bad_ren_err, dict)
        self.assertIn("error", bad_ren_err)

        # 6. DELETE /api/zoe/flow/storyboards/<sb_id> -> 200 (deleted: True), second DELETE -> 404
        del_st1, _, del_res1 = http_json(
            "127.0.0.1",
            self.port,
            "DELETE",
            f"/api/zoe/flow/storyboards/{sb_id}",
        )
        self.assertEqual(del_st1, 200)
        self.assertIs(del_res1.get("deleted"), True)

        del_st2, _, del_res2 = http_json(
            "127.0.0.1",
            self.port,
            "DELETE",
            f"/api/zoe/flow/storyboards/{sb_id}",
        )
        self.assertEqual(del_st2, 404)
        self.assertIsNot(del_res2.get("deleted"), True)

        # Clean up XSS storyboard as well
        if xss_sb_id:
            del_xss_st, _, _ = http_json(
                "127.0.0.1",
                self.port,
                "DELETE",
                f"/api/zoe/flow/storyboards/{xss_sb_id}",
            )
            self.assertEqual(del_xss_st, 200)

    def test_ws_ablate_radar_autopilot_and_simd_bench_streaming(self) -> None:
        with SimpleWSClient("127.0.0.1", self.port, "/ws/ablate", timeout=30.0) as ws:
            for action in ("radar", "autopilot", "simd_bench"):
                ws.send_json({"action": action})
                events: list[dict[str, Any]] = []
                while True:
                    msg = ws.recv_json(timeout=30.0)
                    events.append(msg)
                    if msg.get("type") in ("done", "error"):
                        break

                types = [e.get("type") for e in events]
                self.assertGreaterEqual(
                    len(types),
                    3,
                    f"Expected start -> line -> done for action={action!r}, got: {events}",
                )
                self.assertEqual(types[0], "start", f"First WS event must be 'start' for {action!r}: {events}")
                self.assertIn("line", types, f"Expected streamed 'line' events for {action!r}: {events}")
                self.assertEqual(types[-1], "done", f"Final WS event must be 'done' for {action!r}: {events}")
                self.assertEqual(
                    events[-1].get("code"),
                    0,
                    f"Expected exit code 0 for {action!r}, got: {events[-1]}",
                )


class TestFlowStudioFrontendContracts(unittest.TestCase):
    def test_flow_studio_js_and_offline_zero_cdn_contracts(self) -> None:
        flow_path = STATIC_DIR / "flow_studio.js"
        html_path = STATIC_DIR / "index.html"
        studio_path = STATIC_DIR / "creative_studio.js"
        app_path = STATIC_DIR / "app.js"

        for p in (flow_path, html_path, studio_path, app_path):
            self.assertTrue(p.is_file(), f"Missing frontend file: {p}")
            self.assertGreater(p.stat().st_size, 0, f"Empty frontend file: {p}")

        flow_js = flow_path.read_text(encoding="utf-8")
        html_text = html_path.read_text(encoding="utf-8")
        studio_js = studio_path.read_text(encoding="utf-8")
        app_js = app_path.read_text(encoding="utf-8")

        # 1. Zero external http:// or https:// URLs (except http://www.w3.org/2000/svg or 1999/xlink)
        ext_url_re = re.compile(r"""https?://(?!www\.w3\.org/(?:2000/svg|1999/xlink))""")
        for label, content in (
            ("flow_studio.js", flow_js),
            ("index.html", html_text),
            ("creative_studio.js", studio_js),
            ("app.js", app_js),
        ):
            m = ext_url_re.search(content)
            self.assertIsNone(
                m,
                f"Prohibited external http(s) URL in {label}: {m.group(0) if m else ''}",
            )

        # 2. Required FlowStudio globals, lifecycle teardown, DOM IDs, and offline APK fallback
        for required_token in (
            "window.FlowStudio",
            "cancelAnimationFrame",
            "document.hidden",
            "flow-viewfinder-canvas",
            "flow-btn-generate",
            "flow-btn-export",
            "isOfflineApk",
        ):
            self.assertIn(
                required_token,
                flow_js,
                f"static/flow_studio.js missing required contract token: {required_token}",
            )

        # 3. Cross-file wiring in index.html, creative_studio.js, and app.js
        self.assertIn('data-subtab="flow"', html_text)
        self.assertIn("flow_studio.js", html_text)
        self.assertIn("FlowStudio", studio_js)
        self.assertIn('"flow"', app_js)


if __name__ == "__main__":
    unittest.main()
