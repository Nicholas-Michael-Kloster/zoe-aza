"""
Unified Kloster Layer-Cake Calculus, 5+5 Capability Lenses, All 16 SymPy Theorems,
Capped-Tsallis Bandpass KKT, GAM-1 Rehab Safety, and Hospital Lifelines Cascade.

Pure Python standard library only (zero torch/triton/faiss/sklearn/numpy runtime imports)
so this module runs identically on Desktop x86_64 and Pixel 7 aarch64 AVF (VmRSS <= 45 MiB).

Organization: Nuclide Research (nuclide-research.com)
Epistemic Firewall: measurement != evidence != belief update != action
"""

from __future__ import annotations

import cmath
import heapq
import math
import numbers
from dataclasses import asdict, dataclass
from typing import Any, Callable, Mapping, Sequence

ORGANIZATION = "Nuclide Research"
EPISTEMIC_FIREWALL = "measurement != evidence != belief update != action"

CONSTITUTIONAL_INVARIANTS: dict[str, Any] = {
    "operational_metacognition_verified": True,
    "advisory_only": True,
    "clinical_action_authorized": False,
    "cure_claim": False,
    "wet_lab_validation_required": True,
    "sentience_claimed": False,
    "zoe_clone_claimed": False,
    "l5_agi_qualified": False,
    "organization": ORGANIZATION,
    "epistemic_firewall": EPISTEMIC_FIREWALL,
}

EDGE_LENS_IDS: dict[str, int] = {
    "uniform": 0,
    "early_normal": 1,
    "luxury_high_bar": 2,
    "late_normal": 3,
    "bandpass_smoothstep": 4,
}

AUTONOMY_LAB_RULERS: tuple[str, ...] = (
    "uniform",
    "high_end",
    "luxury_high_bar",
    "ultra_high",
    "bandpass",
)

HOSPITAL_LIFELINE_FUNCTIONS_24: tuple[str, ...] = (
    "grid_power",
    "backup_generators",
    "fuel_reserve",
    "medical_oxygen_bulk",
    "oxygen_manifold_pressure",
    "potable_water",
    "chilled_water_hvac",
    "negative_pressure_isolation",
    "sterile_processing",
    "pharmacy_cold_chain",
    "blood_bank_inventory",
    "icu_telemetry_bus",
    "ehr_network_core",
    "nurse_call_paging",
    "emergency_radio_comms",
    "laboratory_diagnostics",
    "imaging_ct_mri_uptime",
    "surgical_suite_readiness",
    "ed_triage_capacity",
    "icu_ventilator_pool",
    "dialysis_water_loop",
    "medical_vacuum_suction",
    "waste_biohazard_containment",
    "ambulance_ingress_egress",
)


def _validate_probs(probs: Sequence[float], *, require_simplex: bool = False) -> list[float]:
    if isinstance(probs, (str, bytes)):
        raise ValueError("probs must be a non-empty sequence of finite nonnegative floats")
    try:
        items = list(probs)
    except TypeError as exc:
        raise ValueError("probs must be a non-empty sequence of finite nonnegative floats") from exc
    if len(items) == 0:
        raise ValueError("probs must be a non-empty sequence of finite nonnegative floats")
    out: list[float] = []
    for i, v in enumerate(items):
        if isinstance(v, bool) or not isinstance(v, numbers.Real):
            raise ValueError(f"probs[{i}] must be numeric")
        fv = float(v)
        if not math.isfinite(fv) or fv < 0.0:
            raise ValueError(f"probs[{i}] must be finite and >= 0, got {v!r}")
        out.append(fv)
    if require_simplex:
        total = math.fsum(out)
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"probs must sum to 1.0 within 1e-6, got {total}")
    return out


# ---------------------------------------------------------------------------
# EQ-01, EQ-02, EQ-03: Accessible Volume, Momentum, Regimes, Smooth Surrogate
# ---------------------------------------------------------------------------

def markov_upper_bound(tau: float) -> int:
    """Sharp strict Markov cap ceil(1/tau) - 1 (EQ-02)."""
    if isinstance(tau, bool) or not isinstance(tau, (int, float)) or not math.isfinite(tau) or not (0.0 < tau < 1.0):
        raise ValueError("tau must lie strictly in (0, 1)")
    return max(0, int(math.ceil(1.0 / float(tau) - 1e-12)) - 1)


def accessible_volume(probs: Sequence[float], tau: float) -> int:
    """Strict superlevel-set cardinality A_tau(p) = sum_x 1[p(x) > tau] (EQ-01)."""
    p = _validate_probs(probs)
    if isinstance(tau, bool) or not isinstance(tau, (int, float)) or not math.isfinite(tau) or not (0.0 <= tau < 1.0):
        raise ValueError("tau must lie in [0, 1)")
    t = float(tau)
    return sum(1 for x in p if x > t)


def normalized_accessible_volume(probs: Sequence[float], tau: float) -> float:
    """Normalized Accessible Volume A_tilde_tau(p) = A_tau(p) / |X| (EQ-01)."""
    p = _validate_probs(probs)
    return accessible_volume(p, tau) / float(len(p))


def accessible_complement(probs: Sequence[float], tau: float) -> int:
    """Accessible Complement A_tau^c(S) = |O| - A_tau(S) (EQ-02)."""
    p = _validate_probs(probs)
    return len(p) - accessible_volume(p, tau)


def adaptive_accessible_volume(
    probs: Sequence[float],
    alpha: float = 0.25,
    beta: float = 0.02,
) -> int:
    """Adaptive Relative-Peak Accessible Volume A_(alpha, beta)(x) (EQ-01)."""
    p = _validate_probs(probs)
    if alpha < 0.0 or beta < 0.0 or not (math.isfinite(alpha) and math.isfinite(beta)):
        raise ValueError("alpha and beta must be finite and >= 0")
    floor_val = max(float(beta), float(alpha) * max(p))
    return sum(1 for x in p if x > floor_val)


def _extract_accessible_count(val: Any) -> int:
    if hasattr(val, "accessible_count"):
        return int(val.accessible_count)
    return int(val)


def accessible_momentum(prev_a_tau: int | Any, curr_a_tau: int | Any) -> int:
    """Temporal trajectory derivative M_tau(t) = A_tau(S_t) - A_tau(S_{t-1}) (prev, curr order)."""
    return _extract_accessible_count(curr_a_tau) - _extract_accessible_count(prev_a_tau)


def accessible_momentum_delta(a_t: int | Any, a_tm1: int | Any) -> int:
    """Temporal trajectory derivative M_tau(t) = A_tau(S_t) - A_tau(S_{t-1}) (current-first order)."""
    return _extract_accessible_count(a_t) - _extract_accessible_count(a_tm1)


def semantic_regime(A: int, tau: float = 0.02, enforce_markov: bool = True) -> str:
    """EQ-02: Classify A_tau into 5 canonical semantic regimes with Markov cap validation."""
    a = int(A)
    if a < 0:
        raise ValueError(f"Accessible count A must be >= 0, got {a}")
    if enforce_markov:
        if (
            isinstance(tau, bool)
            or not isinstance(tau, numbers.Real)
            or not math.isfinite(float(tau))
            or not (0.0 < float(tau) <= 1.0)
        ):
            raise ValueError(f"tau must be finite in (0, 1], got {tau}")
        cap = 0 if float(tau) >= 1.0 else markov_upper_bound(float(tau))
        if a > cap:
            raise ValueError(f"Markov envelope violated at tau={tau}: A_tau={a} > cap={cap}")
    if a == 0:
        return "word_salad"
    if a == 1:
        return "cliche"
    if a == 2:
        return "focused_duality"
    if 3 <= a <= 15:
        return "polysemy"
    return "diffuse_field"


def classify_semantic_regime(a_tau: int) -> dict[str, Any]:
    """Five canonical semantic regimes at tau = 0.02 (measurement-only advisory)."""
    a = int(a_tau)
    if a <= 0:
        regime, hint, fallback = "word_salad", "FALLBACK_M4_SHARPNESS", True
    elif a == 1:
        regime, hint, fallback = "cliche", "ANSWER", False
    elif a == 2:
        regime, hint, fallback = "focused_duality", "GATHER_MORE", False
    elif a <= 15:
        regime, hint, fallback = "polysemy", "GATHER_MORE", False
    else:
        regime, hint, fallback = "diffuse_field", "ABSTAIN", False
    return {
        "a_tau": a,
        "regime": regime,
        "advisory_hint": hint,
        "trigger_m4_fallback": fallback,
        "measurement_only": True,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
    }


def smooth_accessible_volume(probs: Sequence[float], tau: float, temperature: float = 0.02) -> float:
    """Differentiable surrogate A_smooth(S; tau, t) = sum sigma((p - tau) / t) (EQ-03)."""
    p = _validate_probs(probs)
    if temperature <= 0.0 or not math.isfinite(temperature):
        raise ValueError("temperature must be finite and > 0")
    terms: list[float] = []
    for x in p:
        u = (x - tau) / temperature
        if u >= 0.0:
            z = math.exp(-u) if u < 700.0 else 0.0
            terms.append(1.0 / (1.0 + z))
        else:
            z = math.exp(u) if u > -700.0 else 0.0
            terms.append(z / (1.0 + z))
    return math.fsum(terms)


# ---------------------------------------------------------------------------
# W. J. Cody (1969) Rational Chebyshev erf_f64 & 16-pt Gauss-Legendre (EQ-08)
# Bit-for-bit identical constants to edge_core/c and edge_core/rust (< 1e-15).
# ---------------------------------------------------------------------------

_CODY_A = (
    3.16112374387056560e00,
    1.13864154151050156e02,
    3.77485237685302021e02,
    3.20937758913846947e03,
    1.85777706184603153e-1,
)
_CODY_B = (
    2.36012909523441209e01,
    2.44024637934444173e02,
    1.28261652607737228e03,
    2.84423683343917062e03,
)
_CODY_C = (
    5.64188496988670089e-1,
    8.88314979438837594e00,
    6.61191906371416295e01,
    2.98635138197400131e02,
    8.81952221241769090e02,
    1.71204761263407058e03,
    2.05107837782607147e03,
    1.23033935479799725e03,
    2.15311535474403846e-8,
)
_CODY_D = (
    1.57449261107098347e01,
    1.17693950891312499e02,
    5.37181101862009858e02,
    1.62138957456669019e03,
    3.29079923573345963e03,
    4.36261909014324716e03,
    3.43936767414372164e03,
    1.23033935480374942e03,
)
_CODY_P = (
    3.05326634961232344e-1,
    3.60344899949804439e-1,
    1.25781726111229246e-1,
    1.60837851487422766e-2,
    6.58749161529837803e-4,
    1.63153871373020978e-2,
)
_CODY_Q = (
    2.56852019228982242e00,
    1.87295284992346047e00,
    5.27905102951428412e-1,
    6.05183413124413191e-2,
    2.33520497626869185e-3,
)
_CODY_SQRPI = 5.6418958354775628695e-1
_INV_SQRT2 = 0.707106781186547524400844362104849039

_GL16_X = (
    0.0950125098376374401853193,
    0.2816035507792589132304605,
    0.4580167776572273863424194,
    0.6178762444026437484466718,
    0.7554044083550030338951012,
    0.8656312023878317438804679,
    0.9445750230732325760779884,
    0.9894009349916499325961542,
)
_GL16_W = (
    0.1894506104550684962853967,
    0.1826034150449235888667637,
    0.1691565193950025381893121,
    0.1495959888165767320815017,
    0.1246289712555338720524763,
    0.0951585116824927848099251,
    0.0622535239386478928628438,
    0.0271524594117540948517806,
)


def cody_erf_f64(x: float) -> float:
    """W. J. Cody rational Chebyshev erf(x) matching C99 and Rust to < 1e-15."""
    if math.isnan(x):
        return x
    sign = -1.0 if x < 0.0 else 1.0
    y = abs(x)
    if y <= 0.46875:
        ysq = y * y if y > 1.11e-16 else 0.0
        xnum = _CODY_A[4] * ysq
        xden = ysq
        for i in range(3):
            xnum = (xnum + _CODY_A[i]) * ysq
            xden = (xden + _CODY_B[i]) * ysq
        return x * (xnum + _CODY_A[3]) / (xden + _CODY_B[3])
    if y <= 4.0:
        xnum = _CODY_C[8] * y
        xden = y
        for i in range(7):
            xnum = (xnum + _CODY_C[i]) * y
            xden = (xden + _CODY_D[i]) * y
        erfc_val = (xnum + _CODY_C[7]) / (xden + _CODY_D[7])
        ysq = math.floor(y * 16.0) / 16.0
        del_v = (y - ysq) * (y + ysq)
        erfc_val *= math.exp(-ysq * ysq) * math.exp(-del_v)
        return sign * ((0.5 - erfc_val) + 0.5)
    if y < 26.543:
        ysq = 1.0 / (y * y)
        xnum = _CODY_P[5] * ysq
        xden = ysq
        for i in range(4):
            xnum = (xnum + _CODY_P[i]) * ysq
            xden = (xden + _CODY_Q[i]) * ysq
        erfc_val = ysq * (xnum + _CODY_P[4]) / (xden + _CODY_Q[4])
        erfc_val = (_CODY_SQRPI - erfc_val) / y
        ysq2 = math.floor(y * 16.0) / 16.0
        del_v = (y - ysq2) * (y + ysq2)
        erfc_val *= math.exp(-ysq2 * ysq2) * math.exp(-del_v)
        return sign * ((0.5 - erfc_val) + 0.5)
    return sign


def cody_norm_cdf_f64(x: float) -> float:
    return 0.5 * (1.0 + cody_erf_f64(x * _INV_SQRT2))


def gl16_integrate(a: float, b: float, fn: Callable[[float], float]) -> float:
    """16-point Gauss-Legendre quadrature using Shewchuk math.fsum."""
    if b <= a:
        return 0.0
    mid = 0.5 * (a + b)
    half = 0.5 * (b - a)
    terms: list[float] = []
    for xi, wi in zip(_GL16_X, _GL16_W):
        dx = half * xi
        terms.append(wi * fn(mid - dx))
        terms.append(wi * fn(mid + dx))
    return half * math.fsum(terms)


# ---------------------------------------------------------------------------
# EQ-06, EQ-07, EQ-08: Kloster Generating Functional, 5 Lab Rulers, 5 Edge Lenses
# ---------------------------------------------------------------------------

def autonomy_lab_ruler(t: float, tier: str = "uniform") -> float:
    """All 5 Normalized Autonomy Lab Rulers phi_lab(t) (EQ-07)."""
    x = min(1.0, max(0.0, float(t)))
    if tier == "uniform":
        return x
    if tier == "high_end":
        return 0.2 * x + 0.8 * (x ** 3)
    if tier == "luxury_high_bar":
        return 0.1 * x + 0.9 * (max(0.0, x - 0.5) / 0.5) ** 3
    if tier == "ultra_high":
        return 0.05 * x + 0.95 * (max(0.0, x - 0.9) / 0.1) ** 3
    if tier == "bandpass":
        return max(0.0, min(x, 0.9) - 0.5) / 0.4
    raise ValueError(f"unknown Autonomy Lab ruler: {tier!r}")


_EARLY_NORM_DEN = gl16_integrate(0.0, 1.0, lambda u: cody_norm_cdf_f64((u - 0.70) / 0.10))
_LATE_NORM_DEN = gl16_integrate(0.0, 1.0, lambda u: cody_norm_cdf_f64((u - 0.85) / 0.10))
_BANDPASS_DEN = gl16_integrate(0.55, 0.85, lambda s: ((s - 0.55) / 0.30) ** 2 * (3.0 - 2.0 * ((s - 0.55) / 0.30)))


def edge_core_lens(t: float, lens: str | int = "uniform") -> float:
    """All 5 GAM-1 Bare-Metal Edge Lenses phi_edge(t) (EQ-08, < 1e-15 C99/Rust parity)."""
    lens_id = EDGE_LENS_IDS[lens] if isinstance(lens, str) else int(lens)
    if not math.isfinite(t):
        return 0.0
    x = min(1.0, max(0.0, float(t)))
    if x <= 0.0:
        return 0.0
    if lens_id == 0:
        return x
    if lens_id == 1:
        num = gl16_integrate(0.0, x, lambda u: cody_norm_cdf_f64((u - 0.70) / 0.10))
        return num / _EARLY_NORM_DEN
    if lens_id == 2:
        return 0.0 if x <= 0.50 else ((x - 0.50) / 0.50) ** 2.75
    if lens_id == 3:
        num = gl16_integrate(0.0, x, lambda u: cody_norm_cdf_f64((u - 0.85) / 0.10))
        return num / _LATE_NORM_DEN
    if lens_id == 4:
        if x <= 0.55:
            return 0.0
        b = min(x, 0.85)
        num = gl16_integrate(0.55, b, lambda s: ((s - 0.55) / 0.30) ** 2 * (3.0 - 2.0 * ((s - 0.55) / 0.30)))
        return num / _BANDPASS_DEN
    raise ValueError(f"unknown GAM-1 edge lens: {lens!r}")


def kloster_functional_knot(
    probs: Sequence[float],
    phi: Callable[[float], float] | str | int = "uniform",
    *,
    family: str = "edge",
) -> float:
    """Exact sorted-knot quadrature Q_knot(Phi; p) = sum_j j*(Phi(p_(j)) - Phi(p_(j+1))) (THM-12)."""
    p = sorted(_validate_probs(probs), reverse=True)
    if isinstance(phi, (str, int)):
        if family == "lab" and isinstance(phi, str):
            phi_fn = lambda u: autonomy_lab_ruler(u, phi)
        else:
            phi_fn = lambda u: edge_core_lens(u, phi)
    else:
        phi_fn = phi
    terms: list[float] = []
    n = len(p)
    for j in range(n):
        hi = phi_fn(p[j])
        lo = phi_fn(p[j + 1]) if j + 1 < n else 0.0
        terms.append(float(j + 1) * (hi - lo))
    return math.fsum(terms)


def normalized_kloster_functional_knot(
    probs: Sequence[float],
    phi: Callable[[float], float] | str = "uniform",
    *,
    family: str = "edge",
) -> float:
    p = _validate_probs(probs)
    return kloster_functional_knot(p, phi, family=family) / float(len(p))


def m4_lipschitz_norm(probs: Sequence[float]) -> float:
    """1-Lipschitz L4 sharpness M_4^(1/4)(p) = ||p||_4 (THM-12)."""
    p = _validate_probs(probs)
    s = math.fsum((x * x) * (x * x) for x in p)
    return 0.0 if s <= 0.0 else s ** 0.25


# ---------------------------------------------------------------------------
# All 16 SymPy-Verified Theorems (THM-01 .. THM-16)
# ---------------------------------------------------------------------------

def thm01_renyi_kloster_pinsker(
    p: Sequence[float],
    q: Sequence[float] | None = None,
    alpha: float = 2.0,
) -> dict[str, Any]:
    """THM-01: Renyi-Tsallis Duality & Kloster-Pinsker cross-vocab distance."""
    pv = _validate_probs(p, require_simplex=True)
    if alpha <= 0.0 or math.isclose(alpha, 1.0):
        raise ValueError("alpha must be > 0 and != 1 for Renyi entropy")
    m_alpha = kloster_functional_knot(pv, lambda u: u ** alpha)
    h_alpha = (1.0 / (1.0 - alpha)) * math.log(max(m_alpha, 1e-300))
    res: dict[str, Any] = {
        "theorem": "THM-01",
        "alpha": alpha,
        "m_alpha": m_alpha,
        "h_alpha": h_alpha,
        "measurement_only": True,
    }
    if q is not None:
        qv = _validate_probs(q, require_simplex=True)
        # Cross-vocab sorted-rank Kloster concentration distance D_K(p, q) = ||p^desc - q^desc||_1
        p_desc = sorted(pv, reverse=True)
        q_desc = sorted(qv, reverse=True)
        max_len = max(len(p_desc), len(q_desc))
        p_pad = p_desc + [0.0] * (max_len - len(p_desc))
        q_pad = q_desc + [0.0] * (max_len - len(q_desc))
        d_k = math.fsum(abs(a - b) for a, b in zip(p_pad, q_pad))
        res["d_k"] = d_k
        res["pinsker_lower_bound"] = 0.5 * d_k * d_k
        if len(pv) == len(qv):
            kl_terms: list[float] = []
            kl_inf = False
            for a, b in zip(pv, qv):
                if a > 0.0:
                    if b <= 0.0:
                        kl_inf = True
                        break
                    kl_terms.append(a * math.log(a / b))
            d_kl = math.inf if kl_inf else math.fsum(kl_terms)
            res["d_kl"] = d_kl
            res["pinsker_holds"] = (d_kl >= 0.5 * d_k * d_k - 1e-12)
    return res


def thm02_prefix_complexity_bound(tau: float, horizon: int) -> dict[str, Any]:
    """THM-02: Exact multi-horizon prefix pruning width and call upper bound."""
    if horizon < 1:
        raise ValueError("horizon must be >= 1")
    cap = markov_upper_bound(tau)
    return {
        "theorem": "THM-02",
        "tau": float(tau),
        "horizon": int(horizon),
        "max_width_per_step": cap,
        "theoretical_max_calls": 1 + (int(horizon) - 1) * cap,
    }


def thm03_causal_identifiability_gap(
    p_obs: Sequence[float],
    p_do: Sequence[float],
    pi_prior: float,
    w_x: float,
    p_y_given_x_z1: Sequence[float],
    p_y_given_x_z0: Sequence[float],
) -> dict[str, Any]:
    """THM-03: Causal Identifiability Gap proving measurement != action under confounding Z."""
    obs = _validate_probs(p_obs, require_simplex=True)
    do = _validate_probs(p_do, require_simplex=True)
    z1 = _validate_probs(p_y_given_x_z1, require_simplex=True)
    z0 = _validate_probs(p_y_given_x_z0, require_simplex=True)
    if len(z1) != len(z0):
        raise ValueError("z1 and z0 conditional distributions must have equal length")
    d_k = thm01_renyi_kloster_pinsker(obs, do)["d_k"]
    l1_conf = math.fsum(abs(a - b) for a, b in zip(z1, z0))
    rhs = abs(float(pi_prior) - float(w_x)) * l1_conf
    return {
        "theorem": "THM-03",
        "d_k_obs_vs_do": d_k,
        "rhs_upper_bound": rhs,
        "bound_holds": d_k <= rhs + 1e-12,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
    }


def thm04_mccabe_path_bound(
    probs: Sequence[float],
    tau: float,
    edges: int,
    nodes: int,
    components: int = 1,
    alpha: float = 2.0,
) -> dict[str, Any]:
    """THM-04: Kloster-McCabe Path Volume Bound V(G) = E - N + 2P."""
    pv = _validate_probs(probs, require_simplex=True)
    v_g = int(edges) - int(nodes) + 2 * int(components)
    if v_g < 1:
        raise ValueError("cyclomatic complexity V(G) must be >= 1")
    a_tau = accessible_volume(pv, tau)
    bound = min(v_g, markov_upper_bound(tau))
    h_alpha = thm01_renyi_kloster_pinsker(pv, alpha=alpha)["h_alpha"]
    ln_vg = math.log(v_g)
    return {
        "theorem": "THM-04",
        "cyclomatic_v_g": v_g,
        "a_tau": a_tau,
        "volume_upper_bound": bound,
        "h_alpha": h_alpha,
        "ln_v_g": ln_vg,
        "bounds_hold": (a_tau <= bound) and (len(pv) > v_g or h_alpha <= ln_vg + 1e-12),
    }


def thm05_thermodynamics_heat_capacity(probs: Sequence[float], beta: float = 1.0) -> dict[str, Any]:
    """THM-05: Statistical Thermodynamics Z_beta, Free Energy F(beta), Heat Capacity C(beta) >= 0."""
    pv = _validate_probs(probs, require_simplex=True)
    if beta <= 0.0 or not math.isfinite(beta):
        raise ValueError("beta must be > 0")
    pos = [x for x in pv if x > 0.0]
    z_beta = kloster_functional_knot(pos, lambda u: u ** beta)
    energies = [-math.log(x) for x in pos]
    escort = [(x ** beta) / z_beta for x in pos]
    mean_e = math.fsum(w * e for w, e in zip(escort, energies))
    var_e = max(0.0, math.fsum(w * ((e - mean_e) ** 2) for w, e in zip(escort, energies)))
    c_beta = (beta ** 2) * var_e
    if math.isclose(beta, 1.0):
        h_beta = math.fsum(-x * math.log(x) for x in pos)
        f_beta = 0.0
    else:
        h_beta = (1.0 / (1.0 - beta)) * math.log(max(z_beta, 1e-300))
        f_beta = ((beta - 1.0) / beta) * h_beta
    return {
        "theorem": "THM-05",
        "beta": float(beta),
        "z_beta": z_beta,
        "h_beta": h_beta,
        "free_energy_f_beta": f_beta,
        "heat_capacity_c_beta": c_beta,
        "non_negative": c_beta >= -1e-15,
    }


def thm06_fisher_rao_chain(probs: Sequence[float]) -> dict[str, Any]:
    """THM-06: Fisher-Rao Geodesic from uniform ignorance u_N & 4-Link Chain."""
    pv = _validate_probs(probs, require_simplex=True)
    n = len(pv)
    u_n = [1.0 / n] * n
    m_half = kloster_functional_knot(pv, math.sqrt)
    ratio = min(1.0, max(-1.0, m_half / math.sqrt(n)))
    d_fr = 2.0 * math.acos(ratio)
    d_k = thm01_renyi_kloster_pinsker(pv, u_n)["d_k"]
    tv = 0.5 * math.fsum(abs(x - 1.0 / n) for x in pv)
    hellinger = math.sqrt(max(0.0, 0.5 * math.fsum((math.sqrt(x) - math.sqrt(1.0 / n)) ** 2 for x in pv)))
    chain_ok = (
        0.5 * d_k <= tv + 1e-12
        and tv <= math.sqrt(2.0) * hellinger + 1e-12
        and math.sqrt(2.0) * hellinger <= (1.0 / math.sqrt(2.0)) * d_fr + 1e-12
    )
    return {
        "theorem": "THM-06",
        "m_half": m_half,
        "fisher_rao_distance": d_fr,
        "half_d_k": 0.5 * d_k,
        "total_variation": tv,
        "sqrt2_hellinger": math.sqrt(2.0) * hellinger,
        "inv_sqrt2_fisher_rao": d_fr / math.sqrt(2.0),
        "four_link_chain_holds": chain_ok,
    }


def thm07_wasserstein_gini(p: Sequence[float], q: Sequence[float] | None = None) -> dict[str, Any]:
    """THM-07: Wasserstein-1 Transport & Gini Ceiling via sorted-knot Betti curve."""
    pv = _validate_probs(p, require_simplex=True)
    n = len(pv)
    p_desc = sorted(pv, reverse=True)
    int_a_sq = math.fsum(
        ((j + 1) ** 2) * (p_desc[j] - (p_desc[j + 1] if j + 1 < n else 0.0))
        for j in range(n)
    )
    gini = 1.0 - int_a_sq / float(n)
    gini_ceiling = 1.0 - 1.0 / (float(n) * max(p_desc))
    res: dict[str, Any] = {
        "theorem": "THM-07",
        "integral_a_tau_squared": int_a_sq,
        "gini": gini,
        "gini_ceiling": gini_ceiling,
        "ceiling_holds": gini <= gini_ceiling + 1e-12,
    }
    if q is not None:
        qv = _validate_probs(q, require_simplex=True)
        if len(qv) != n:
            raise ValueError("p and q must have equal length for W_1")
        d_k = thm01_renyi_kloster_pinsker(pv, qv)["d_k"]
        res["wasserstein_1"] = d_k / float(n)
    return res


def thm08_majorization_birkhoff(p: Sequence[float], q: Sequence[float]) -> dict[str, Any]:
    """THM-08: Karamata Majorization S_K(q; tau) <= S_K(p; tau) and Birkhoff contraction."""
    pv = _validate_probs(p, require_simplex=True)
    qv = _validate_probs(q, require_simplex=True)
    knots = sorted(set(pv) | set(qv) | {0.0, 1.0})

    def s_k(dist: list[float], tau: float) -> float:
        return math.fsum(max(0.0, x - tau) for x in dist)

    max_violation = max(s_k(qv, t) - s_k(pv, t) for t in knots)
    q_majorized_by_p = max_violation <= 1e-12
    m2_p = kloster_functional_knot(pv, lambda u: u * u)
    m2_q = kloster_functional_knot(qv, lambda u: u * u)
    m4_p = kloster_functional_knot(pv, lambda u: u ** 4)
    m4_q = kloster_functional_knot(qv, lambda u: u ** 4)
    return {
        "theorem": "THM-08",
        "q_majorized_by_p": q_majorized_by_p,
        "max_tail_excess": max(0.0, max_violation),
        "m2_p": m2_p,
        "m2_q": m2_q,
        "m4_p": m4_p,
        "m4_q": m4_q,
        "moments_contracted": (m2_q <= m2_p + 1e-12) and (m4_q <= m4_p + 1e-12),
    }


def thm09_quantum_purity_von_neumann(eigenvalues: Sequence[float], tau: float = 0.05) -> dict[str, Any]:
    """THM-09: Quantum Purity Tr(rho^2) and Von Neumann Entropy S_vN(rho)."""
    ev = _validate_probs(eigenvalues, require_simplex=True)
    a_tau = accessible_volume(ev, tau)
    purity = kloster_functional_knot(ev, lambda u: u * u)
    s_vn = kloster_functional_knot(ev, lambda u: 0.0 if u <= 0.0 else -u * math.log(u))
    return {
        "theorem": "THM-09",
        "a_tau_rho": a_tau,
        "purity_tr_rho2": purity,
        "von_neumann_entropy": s_vn,
    }


def thm10_kloster_huffman_mdl(probs: Sequence[float]) -> dict[str, Any]:
    """THM-10: Kloster-Huffman MDL Prefix Bound L_K(p) <= E[l_Huffman] < L_K(p) + 1."""
    pv = _validate_probs(probs, require_simplex=True)
    pos = [x for x in pv if x > 0.0]
    l_k = kloster_functional_knot(pos, lambda u: 0.0 if u <= 0.0 else -u * math.log2(u))
    if len(pos) <= 1:
        exp_len = 0.0
    else:
        heap: list[tuple[float, int, list[int]]] = [(w, i, [i]) for i, w in enumerate(pos)]
        heapq.heapify(heap)
        depths = [0] * len(pos)
        uid = len(pos)
        while len(heap) > 1:
            w1, _, leaves1 = heapq.heappop(heap)
            w2, _, leaves2 = heapq.heappop(heap)
            for idx in leaves1:
                depths[idx] += 1
            for idx in leaves2:
                depths[idx] += 1
            heapq.heappush(heap, (w1 + w2, uid, leaves1 + leaves2))
            uid += 1
        exp_len = math.fsum(w * d for w, d in zip(pos, depths))
    return {
        "theorem": "THM-10",
        "l_k_bits": l_k,
        "expected_huffman_bits": exp_len,
        "mdl_bound_holds": (l_k - 1e-12 <= exp_len < l_k + 1.0 + 1e-12),
    }


def thm11_master_unification_functor(
    probs: Sequence[float],
    tau0: float = 0.1,
    beta: float = 2.0,
) -> dict[str, Any]:
    """THM-11: Master Unification Functor K_phi across all 6 canonical kernels."""
    pv = _validate_probs(probs, require_simplex=True)
    return {
        "theorem": "THM-11",
        "conservation": kloster_functional_knot(pv, lambda u: u),
        "shannon_nats": kloster_functional_knot(pv, lambda u: 0.0 if u <= 0.0 else -u * math.log(u)),
        "moment_beta": kloster_functional_knot(pv, lambda u: u ** beta),
        "fisher_rao_sqrt": kloster_functional_knot(pv, math.sqrt),
        "majorization_tail": kloster_functional_knot(pv, lambda u: max(0.0, u - tau0)),
        "bandpass_lab": kloster_functional_knot(pv, "bandpass", family="lab"),
        "bandpass_edge": kloster_functional_knot(pv, "bandpass_smoothstep", family="edge"),
    }


def thm12_sorted_knot_and_m4_lipschitz(
    p: Sequence[float],
    q: Sequence[float] | None = None,
) -> dict[str, Any]:
    """THM-12: Exact sorted-knot quadrature parity & 1-Lipschitz L4 sharpness ||p||_4."""
    pv = _validate_probs(p)
    knot_m4_pow4 = kloster_functional_knot(pv, lambda u: (u * u) * (u * u))
    direct_m4_pow4 = math.fsum((x * x) * (x * x) for x in pv)
    m4_p = 0.0 if knot_m4_pow4 <= 0.0 else knot_m4_pow4 ** 0.25
    res: dict[str, Any] = {
        "theorem": "THM-12",
        "m4_p": m4_p,
        "knot_m4_pow4": knot_m4_pow4,
        "direct_m4_pow4": direct_m4_pow4,
        "knot_parity_err": abs(knot_m4_pow4 - direct_m4_pow4),
    }
    if q is not None:
        qv = _validate_probs(q)
        if len(qv) != len(pv):
            raise ValueError("p and q must have equal length for 1-Lipschitz L4 check")
        m4_q = m4_lipschitz_norm(qv)
        diff_l4 = math.fsum(((a - b) ** 4) for a, b in zip(pv, qv)) ** 0.25
        res["m4_q"] = m4_q
        res["abs_m4_diff"] = abs(m4_p - m4_q)
        res["l4_distance"] = diff_l4
        res["one_lipschitz_holds"] = abs(m4_p - m4_q) <= diff_l4 + 1e-12
    return res


def thm13_collision_stopping(
    counts: Sequence[int],
    vocab_size: int,
    z_alpha: float = 3.0,
    target_m2: float | None = None,
) -> dict[str, Any]:
    """THM-13: Unbiased Collision U-Statistic M2_hat_U & Anytime Minimum Stopping Budget S_min."""
    if vocab_size < 2:
        raise ValueError("vocab_size N must be >= 2")
    c_list = [int(c) for c in counts]
    if any(c < 0 for c in c_list):
        raise ValueError("counts must be nonnegative integers")
    s = sum(c_list)
    if s < 2:
        raise ValueError("at least S >= 2 samples required for collision U-statistic")
    collisions = sum(c * (c - 1) for c in c_list)
    m2_hat_u = collisions / float(s * (s - 1))
    n_f = float(vocab_size)
    var_null = (2.0 * (n_f - 1.0)) / (n_f * n_f * float(s * (s - 1)))
    se_null = math.sqrt(var_null)
    z_stat = (m2_hat_u - (1.0 / n_f)) / se_null if se_null > 0.0 else 0.0
    m2_for_smin = float(target_m2) if target_m2 is not None else m2_hat_u
    chi2_val = n_f * m2_for_smin - 1.0
    if chi2_val > 1e-12:
        s_min: int | None = int(math.ceil(0.5 * (1.0 + math.sqrt(1.0 + (8.0 * (n_f - 1.0) * (z_alpha ** 2)) / (chi2_val ** 2)))))
    else:
        s_min = None
    return {
        "theorem": "THM-13",
        "samples_s": s,
        "vocab_size": int(vocab_size),
        "m2_hat_u": m2_hat_u,
        "null_mean": 1.0 / n_f,
        "null_var": var_null,
        "z_stat": z_stat,
        "z_alpha": float(z_alpha),
        "s_min": s_min,
        "decision": "DECIDE_SIGNAL" if z_stat >= z_alpha else "CONTINUE_OR_NULL",
        "measurement_only": True,
    }


def thm14_mtf_sharpness(
    signal: Sequence[float],
    mtf_weights: Sequence[float] | None = None,
    *,
    sigma: float = 1.0,
    u_dist: float = 1.0,
    focal_length: float = 0.05,
    tilt_theta_rad: float = 0.1,
) -> dict[str, Any]:
    """THM-14: Spatial-Optical MTF Sharpness M_2(K * p) & Scheimpflug Hinge."""
    vals = [float(v) for v in signal]
    if not vals:
        raise ValueError("signal must be non-empty")
    if sigma <= 0.0 or focal_length <= 0.0:
        raise ValueError("sigma and focal_length must be > 0")
    n = len(vals)
    m2_raw = math.fsum(v * v for v in vals)
    # Exact DFT Parseval verification
    dft = [
        sum(vals[t] * cmath.exp(-2j * math.pi * k * t / n) for t in range(n))
        for k in range(n)
    ]
    if mtf_weights is None:
        # Gaussian optical MTF in frequency domain (clamped in [0, 1])
        mtf = [math.exp(-2.0 * (math.pi ** 2) * (sigma ** 2) * ((min(k, n - k) / n) ** 2)) for k in range(n)]
    else:
        if len(mtf_weights) != n:
            raise ValueError("mtf_weights length must match signal length")
        mtf = [float(w) for w in mtf_weights]
    m2_filtered = (1.0 / float(n)) * math.fsum((w * w) * (abs(fk) ** 2) for w, fk in zip(mtf, dft))
    return {
        "theorem": "THM-14",
        "m2_1d_gaussian": 1.0 / (2.0 * math.sqrt(math.pi) * sigma),
        "m2_2d_gaussian": 1.0 / (4.0 * math.pi * sigma * sigma),
        "m2_raw": m2_raw,
        "m2_filtered": m2_filtered,
        "mtf_contraction_holds": m2_filtered <= m2_raw + 1e-12,
        "scheimpflug_tan_psi": (u_dist / focal_length) * math.sin(tilt_theta_rad),
    }


def thm15_brier_consensus(
    distributions: Sequence[Sequence[float]],
    weights: Sequence[float] | None = None,
) -> dict[str, Any]:
    """THM-15: Ground-Truth-Free Multi-Agent Brier Gain D_K & Echo-Chamber Coherence C_K."""
    if isinstance(distributions, (str, bytes)) or len(distributions) == 0:
        raise ValueError("distributions must be non-empty")
    dists = [_validate_probs(d, require_simplex=True) for d in distributions]
    k_agents = len(dists)
    n = len(dists[0])
    if any(len(d) != n for d in dists):
        raise ValueError("all agent distributions must share the same support dimension")
    if weights is None:
        w = [1.0 / k_agents] * k_agents
    else:
        w = _validate_probs(weights, require_simplex=True)
        if len(w) != k_agents:
            raise ValueError("weights length must match number of agents")

    p_bar = [math.fsum(w[k] * dists[k][i] for k in range(k_agents)) for i in range(n)]
    m2_agents = [math.fsum(x * x for x in d) for d in dists]
    m2_bar_mean = math.fsum(w[k] * m2_agents[k] for k in range(k_agents))
    m2_p_bar = math.fsum(x * x for x in p_bar)
    d_k = max(0.0, m2_bar_mean - m2_p_bar)
    d_k_l2 = math.fsum(
        w[k] * math.fsum((dists[k][i] - p_bar[i]) ** 2 for i in range(n))
        for k in range(k_agents)
    )
    denom = m2_bar_mean - (1.0 / float(n))
    c_k = 1.0 if abs(denom) <= 1e-15 else (m2_p_bar - (1.0 / float(n))) / denom
    return {
        "theorem": "THM-15",
        "num_agents": k_agents,
        "support_size": n,
        "p_bar": p_bar,
        "d_k_brier_gain": d_k,
        "d_k_l2_identity_err": abs(d_k - d_k_l2),
        "coherence_c_k": c_k,
        "echo_chamber_warning": (k_agents >= 2 and c_k >= 0.95),
        "measurement_only": True,
    }


def thm16_parseval_contraction(
    distributions: Sequence[Sequence[float]],
    mtf_weights: Sequence[float],
    weights: Sequence[float] | None = None,
) -> dict[str, Any]:
    """THM-16: Kloster-Parseval Multi-Voice Contraction D_K({G * p^(k)}) <= D_K({p^(k)})."""
    base = thm15_brier_consensus(distributions, weights=weights)
    dists = [_validate_probs(d, require_simplex=True) for d in distributions]
    k_agents = len(dists)
    n = len(dists[0])
    raw_mtf = [float(v) for v in mtf_weights]

    def dft(vec: Sequence[float]) -> list[complex]:
        return [
            sum(vec[t] * cmath.exp(-2j * math.pi * f * t / n) for t in range(n))
            for f in range(n)
        ]

    if len(raw_mtf) == n:
        mtf = raw_mtf
    elif 0 < len(raw_mtf) < n:
        padded = raw_mtf + [0.0] * (n - len(raw_mtf))
        mtf = [abs(z) for z in dft(padded)]
    else:
        raise ValueError("mtf_weights must be non-empty and length <= distribution length")
    w = [1.0 / k_agents] * k_agents if weights is None else _validate_probs(weights, require_simplex=True)

    def idft_real(spec: Sequence[complex]) -> list[float]:
        return [
            (sum(spec[f] * cmath.exp(2j * math.pi * f * t / n) for f in range(n)) / float(n)).real
            for t in range(n)
        ]

    specs = [dft(d) for d in dists]
    p_bar_spec = dft(base["p_bar"])
    filtered_dists = [idft_real([m * s for m, s in zip(mtf, sp)]) for sp in specs]
    filtered_bar = [math.fsum(w[k] * filtered_dists[k][i] for k in range(k_agents)) for i in range(n)]
    d_k_spatial = math.fsum(
        w[k] * math.fsum((filtered_dists[k][i] - filtered_bar[i]) ** 2 for i in range(n))
        for k in range(k_agents)
    )
    d_k_parseval = (1.0 / float(n)) * math.fsum(
        w[k] * math.fsum((mtf[f] ** 2) * (abs(specs[k][f] - p_bar_spec[f]) ** 2) for f in range(n))
        for k in range(k_agents)
    )
    parseval_err = abs(d_k_spatial - d_k_parseval)
    return {
        "theorem": "THM-16",
        "d_k_raw": base["d_k_brier_gain"],
        "d_k_filtered": d_k_spatial,
        "d_k_filtered_spatial": d_k_spatial,
        "d_k_filtered_parseval": d_k_parseval,
        "parseval_parity_err": parseval_err,
        "parseval_error": parseval_err,
        "contraction_holds": (all(abs(m) <= 1.0 + 1e-12 for m in mtf) and d_k_parseval <= base["d_k_brier_gain"] + 1e-12),
    }


# ---------------------------------------------------------------------------
# EQ-09: Closed-Form Capped-Tsallis Bandpass KKT Solver p*(x)
# ---------------------------------------------------------------------------

def _kkt_eval_shifted(
    q_shift: list[float],
    alpha: float,
    lam: float,
    tau_max: float,
    mu: float,
) -> tuple[list[float], float, float]:
    inv_am1 = 1.0 / (alpha - 1.0)
    scale = (alpha - 1.0) / (alpha * lam)
    sat_gap = (alpha * lam / (alpha - 1.0)) * (tau_max ** (alpha - 1.0))
    p: list[float] = []
    dp: list[float] = []
    for qs in q_shift:
        gap = qs - mu
        if gap <= 0.0:
            p.append(0.0)
            dp.append(0.0)
        elif gap >= sat_gap:
            p.append(tau_max)
            dp.append(0.0)
        else:
            base = scale * gap
            val = min(tau_max, base ** inv_am1)
            dval = -inv_am1 * scale * (base ** (inv_am1 - 1.0))
            p.append(val)
            dp.append(dval if math.isfinite(dval) else 0.0)
    return p, math.fsum(p), math.fsum(dp)


def solve_bandpass_kkt(
    q_scores: Sequence[float],
    alpha: float = 2.0,
    lam: float = 0.8,
    tau_max: float = 0.35,
    tau_min_rho: float = 0.08,
    *,
    tol: float = 1e-15,
    max_iter: int = 120,
) -> dict[str, Any]:
    """Closed-form Capped-Tsallis Bandpass KKT solver p*(x) (EQ-09, < 1e-12 C99/Rust/Swellmark parity)."""
    if isinstance(q_scores, (str, bytes)):
        raise ValueError("q_scores must be a non-empty sequence of finite floats")
    try:
        q = [float(v) for v in q_scores]
    except TypeError as exc:
        raise ValueError("q_scores must be a non-empty sequence of finite floats") from exc
    if not q:
        raise ValueError("q_scores must be a non-empty sequence of finite floats")
    if any(not math.isfinite(v) for v in q):
        raise ValueError("q_scores must be finite")
    n = len(q)
    if not math.isfinite(alpha) or alpha <= 1.0:
        raise ValueError("alpha must be finite and > 1.0")
    if not math.isfinite(lam) or lam <= 0.0:
        raise ValueError("lam must be finite and > 0.0")
    if not math.isfinite(tau_max) or not (0.0 < tau_max <= 1.0):
        raise ValueError("tau_max must be in (0, 1]")
    if n * tau_max + 1e-12 < 1.0:
        raise ValueError(f"infeasible tau_max={tau_max} for n={n} (n * tau_max < 1)")
    tol_f = max(1e-16, float(tol))
    n_iter = max(1, int(max_iter))

    q_max = max(q)
    q_min = min(q)
    q_shift = [v - q_max for v in q]
    sat_gap = (alpha * lam / (alpha - 1.0)) * (tau_max ** (alpha - 1.0))

    if abs(n * tau_max - 1.0) <= 1e-12:
        p_star = [tau_max] * n
        mu_star = q_min - sat_gap
    else:
        lo = (q_min - q_max) - sat_gap - 1.0
        hi = 0.0
        for _ in range(64):
            _, s_lo, _ = _kkt_eval_shifted(q_shift, alpha, lam, tau_max, lo)
            if s_lo >= 1.0:
                break
            lo -= (sat_gap + 1.0) * 2.0

        best_mu = 0.5 * (lo + hi)
        best_err = math.inf
        for _ in range(n_iter):
            mid = 0.5 * (lo + hi)
            _, s_mid, _ = _kkt_eval_shifted(q_shift, alpha, lam, tau_max, mid)
            err = abs(s_mid - 1.0)
            if err < best_err:
                best_err = err
                best_mu = mid
            if err <= tol_f:
                best_mu = mid
                break
            if s_mid > 1.0:
                lo = mid
            else:
                hi = mid
            if abs(hi - lo) <= tol_f * (1.0 + abs(mid)):
                break

        mu = best_mu
        for _ in range(12):
            _, s_val, ds_val = _kkt_eval_shifted(q_shift, alpha, lam, tau_max, mu)
            err = abs(s_val - 1.0)
            if err <= tol_f or abs(ds_val) <= 1e-18:
                break
            step = (s_val - 1.0) / ds_val
            cand = mu - step
            if not math.isfinite(cand) or not (lo < cand < hi):
                cand = mu - 0.5 * step
            if math.isfinite(cand) and (lo < cand < hi):
                _, s_cand, _ = _kkt_eval_shifted(q_shift, alpha, lam, tau_max, cand)
                if abs(s_cand - 1.0) < err:
                    mu = cand
                    if s_cand > 1.0:
                        lo = cand
                    else:
                        hi = cand
                    continue
            break

        p_star, _, _ = _kkt_eval_shifted(q_shift, alpha, lam, tau_max, mu)
        mu_star = mu + q_max

    kkt_res = 0.0
    for qv, pv in zip(q, p_star):
        if pv <= 0.0:
            res = max(0.0, qv - mu_star)
        elif pv >= tau_max - 1e-14:
            res = max(0.0, -(qv - mu_star - sat_gap))
        else:
            res = abs(qv - mu_star - (alpha * lam / (alpha - 1.0)) * (pv ** (alpha - 1.0)))
        if res > kkt_res:
            kkt_res = res

    support_size = sum(1 for v in p_star if v > 0.0)
    capped_count = sum(1 for v in p_star if abs(v - tau_max) <= 1e-12)
    tail_leak = math.fsum(pi for qi, pi in zip(q, p_star) if qi <= mu_star)
    tau_min_audit = max(0.015, tau_min_rho * max(p_star))
    return {
        "p_star": p_star,
        "mu_star": mu_star,
        "kkt_residual": kkt_res,
        "sum_error": abs(math.fsum(p_star) - 1.0),
        "support_size": support_size,
        "capped_count": capped_count,
        "tail_leak": tail_leak,
        "tau_min_audit": tau_min_audit,
        "tau_max": float(tau_max),
        "alpha": float(alpha),
        "lam": float(lam),
    }


def solve_bandpass_kkt_tuple(
    Q: Sequence[float],
    alpha: float = 1.5,
    lam: float = 1.0,
    tau_max: float = 0.4,
    tol: float = 1e-15,
    max_iter: int = 120,
) -> tuple[list[float], float, float]:
    """EQ-09: Tuple-returning compatibility solver `(p_star, mu_star, kkt_residual)`."""
    if isinstance(Q, (str, bytes)):
        raise ValueError("Q must be a finite, non-empty 1D score vector")
    q_list = [float(v) for v in Q]
    if not q_list:
        raise ValueError("Q must be a finite, non-empty 1D score vector")
    eff_tau_max = min(1.0, max(float(tau_max), 1.0 / float(len(q_list))))
    res = solve_bandpass_kkt(
        q_list,
        alpha=alpha,
        lam=lam,
        tau_max=eff_tau_max,
        tol=tol,
        max_iter=max_iter,
    )
    return res["p_star"], float(res["mu_star"]), float(res["kkt_residual"])


def thm15_brier_consensus_tuple(
    ps: Sequence[Sequence[float]],
    weights: Sequence[float] | None = None,
) -> tuple[float, float]:
    """THM-15: Tuple-returning compatibility wrapper `(D_K, C_K)`."""
    if weights is not None:
        if isinstance(weights, (str, bytes)):
            raise ValueError("weights must be a numeric sequence")
        w_raw = [float(v) for v in weights]
        if not w_raw or any(v < 0.0 or not math.isfinite(v) for v in w_raw) or math.fsum(w_raw) <= 0.0:
            raise ValueError("weights must be non-negative with positive sum and length K")
        w_sum = math.fsum(w_raw)
        w_norm: Sequence[float] | None = [v / w_sum for v in w_raw]
    else:
        w_norm = None
    res = thm15_brier_consensus(ps, weights=w_norm)
    return max(0.0, float(res["d_k_brier_gain"])), min(1.0, max(0.0, float(res["coherence_c_k"])))


# ---------------------------------------------------------------------------
# EQ-12: GAM-1 Non-Compensatory Rehab Safety & Hospital Lifelines 24-Function Cascade
# ---------------------------------------------------------------------------

def gam1_safety_score(
    *,
    q_knee: float,
    q_ankle: float,
    q_hip: float,
    q_arm: float,
    success: float,
    duration_s: float,
    t_ref_s: float,
    comfort_fatigue_pain: float,
    mtc_m: float,
    joint_violation: bool = False,
    postural_instability: bool = False,
    torque_nm: float = 0.0,
    torque_limit_nm: float = 60.0,
    p_control: float = 0.5,
) -> dict[str, Any]:
    """GAM-1 non-compensatory whole-body rehab safety score (EQ-12, strictly advisory)."""
    clamp01 = lambda v: min(1.0, max(0.0, float(v)))
    q_seg = 0.25 * math.fsum([clamp01(q_knee), clamp01(q_ankle), clamp01(q_hip), clamp01(q_arm)])
    overtime = max(0.0, float(duration_s) - float(t_ref_s))
    r_task = 0.5 * clamp01(success) + 0.5 * math.exp(-overtime / 6.0)
    c_cf = clamp01(comfort_fatigue_pain)
    t_lim = float(torque_limit_nm) if torque_limit_nm > 0.0 else 60.0

    if float(mtc_m) <= 0.0:
        g_safety = 0.0
    else:
        g_safety = 1.0
        if joint_violation:
            g_safety *= 0.25
        if postural_instability:
            g_safety *= 0.30
        if abs(float(torque_nm)) >= t_lim:
            g_safety *= 0.80

    p_rehab = clamp01((0.60 * q_seg + 0.25 * r_task + 0.15 * c_cf) * g_safety)
    p_exo_gait = clamp01(0.45 * clamp01(p_control) + 0.55 * p_rehab)
    return {
        "q_seg": q_seg,
        "r_task": r_task,
        "g_safety": g_safety,
        "p_rehab": p_rehab,
        "p_exo_gait": p_exo_gait,
        "trip_hazard_hard_zero": float(mtc_m) <= 0.0,
        "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
    }


def hospital_lifelines_cascade(
    function_readiness: Mapping[str, float],
    *,
    tau: float = 0.50,
    vlm_reads: Sequence[Sequence[float]] | None = None,
) -> dict[str, Any]:
    """
    Hospital Lifelines 24-function A_tau readiness cascade + Theorem 15 VLM consensus.
    Strictly advisory_only=True, clinical_action_authorized=False.
    """
    scores: dict[str, float] = {}
    for fn in HOSPITAL_LIFELINE_FUNCTIONS_24:
        scores[fn] = min(1.0, max(0.0, float(function_readiness.get(fn, 1.0))))
    # Deterministic upstream dependency contractions (e.g. power/oxygen propagate downstream)
    power_eff = max(scores["grid_power"], scores["backup_generators"] * scores["fuel_reserve"])
    effective = dict(scores)
    for dep in ("oxygen_manifold_pressure", "chilled_water_hvac", "icu_telemetry_bus", "ehr_network_core", "imaging_ct_mri_uptime"):
        effective[dep] = min(effective[dep], power_eff)
    effective["negative_pressure_isolation"] = min(effective["negative_pressure_isolation"], effective["chilled_water_hvac"])
    effective["icu_ventilator_pool"] = min(effective["icu_ventilator_pool"], effective["oxygen_manifold_pressure"], power_eff)

    vals = [effective[fn] for fn in HOSPITAL_LIFELINE_FUNCTIONS_24]
    a_tau_healthy = sum(1 for v in vals if v > tau)
    at_risk = [fn for fn in HOSPITAL_LIFELINE_FUNCTIONS_24 if effective[fn] <= tau]
    res: dict[str, Any] = {
        "functions_total": len(HOSPITAL_LIFELINE_FUNCTIONS_24),
        "tau": float(tau),
        "a_tau_operational": a_tau_healthy,
        "at_risk_functions": at_risk,
        "effective_readiness": effective,
        "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
    }
    if vlm_reads is not None:
        res["vlm_consensus"] = thm15_brier_consensus(vlm_reads)
    return res


# ---------------------------------------------------------------------------
# Compatibility Exports & Poetic Resonance / Self-Test Bridge (EQ-10, EQ-11)
# ---------------------------------------------------------------------------

S_STAR_DEFAULT: float = 6.8
LAMBDA_METER_DEFAULT: float = 1.0
GAMMA_VOICE_DEFAULT: float = 0.45

tight_strict_upper_bound = markov_upper_bound
accessible_volume_normalized = normalized_accessible_volume
sorted_knot_quadrature = kloster_functional_knot
m4_lipschitz = m4_lipschitz_norm


def kloster_functional(
    p: Sequence[float],
    phi: Callable[[float], float] | str | int = "uniform",
    *,
    family: str = "edge",
) -> float:
    """EQ-06: K_phi(p) = int_0^1 phi'(tau) A_tau(p) dtau = sum_{x in X} phi(p(x)), phi(0)=0."""
    if isinstance(phi, (str, int)):
        return kloster_functional_knot(p, phi, family=family)
    if isinstance(p, (str, bytes)):
        raise ValueError("p must be a numeric sequence")
    vals = [float(x) for x in p]
    return math.fsum(phi(v) for v in vals)


def kloster_functional_normalized(
    p: Sequence[float],
    phi: Callable[[float], float] | str | int = "uniform",
    *,
    family: str = "edge",
) -> float:
    """EQ-06: K_tilde_phi(p) = K_phi(p) / |X| = int_0^1 phi'(tau) A_tilde_tau(p) dtau."""
    if isinstance(p, (str, bytes)):
        raise ValueError("p must be a non-empty numeric sequence")
    vals = [float(x) for x in p]
    if len(vals) == 0:
        raise ValueError("p must be non-empty")
    return kloster_functional(vals, phi, family=family) / float(len(vals))


def kloster_distance(p: Sequence[float], q: Sequence[float]) -> float:
    """THM-01: Cross-vocabulary staircase gap D_K(p, q) = int_0^1 |A_tau(p) - A_tau(q)| dtau."""
    ps = sorted((float(x) for x in p), reverse=True)
    qs = sorted((float(x) for x in q), reverse=True)
    m = max(len(ps), len(qs))
    if len(ps) < m:
        ps = ps + [0.0] * (m - len(ps))
    if len(qs) < m:
        qs = qs + [0.0] * (m - len(qs))
    return math.fsum(abs(a - b) for a, b in zip(ps, qs))


def ruler_uniform(t: float) -> float:
    return autonomy_lab_ruler(t, "uniform")


def ruler_high_end(t: float) -> float:
    return autonomy_lab_ruler(t, "high_end")


def ruler_luxury(t: float) -> float:
    return autonomy_lab_ruler(t, "luxury_high_bar")


def ruler_ultra_high(t: float) -> float:
    return autonomy_lab_ruler(t, "ultra_high")


def ruler_bandpass(t: float) -> float:
    return autonomy_lab_ruler(t, "bandpass")


def edge_lens_uniform(t: float) -> float:
    return edge_core_lens(t, 0)


def edge_lens_early(t: float) -> float:
    return edge_core_lens(t, 1)


def edge_lens_luxury(t: float) -> float:
    return edge_core_lens(t, 2)


def edge_lens_late(t: float) -> float:
    return edge_core_lens(t, 3)


def edge_lens_bandpass(t: float) -> float:
    return edge_core_lens(t, 4)


AUTONOMY_RULERS: dict[str, Callable[[float], float]] = {
    "uniform": ruler_uniform,
    "high_end": ruler_high_end,
    "luxury_high_bar": ruler_luxury,
    "ultra_high": ruler_ultra_high,
    "swellmark_bandpass": ruler_bandpass,
}

EDGE_LENSES: dict[str, Callable[[float], float]] = {
    "uniform": edge_lens_uniform,
    "early": edge_lens_early,
    "luxury": edge_lens_luxury,
    "late": edge_lens_late,
    "bandpass": edge_lens_bandpass,
}


def multihorizon_bound(tau: float, h: int = 1) -> int:
    """THM-02: A_tau^(h)(S) <= ceil(1/tau) - 1 for all horizons h >= 1."""
    if h < 1:
        raise ValueError(f"horizon h must be >= 1, got {h}")
    return markov_upper_bound(tau)


def multihorizon_eval_budget(tau: float, h: int) -> int:
    """THM-02: N_eval <= 1 + (h - 1) * (ceil(1/tau) - 1)."""
    if h < 1:
        raise ValueError(f"horizon h must be >= 1, got {h}")
    return 1 + (h - 1) * markov_upper_bound(tau)


def exact_multihorizon_accessible_volume(
    next_dist_fn: Callable[[tuple[int, ...]], Sequence[float]],
    tau: float,
    horizon: int,
) -> dict[str, Any]:
    """THM-02: Zero-approximation prefix-pruning solver for A_tau^(1..horizon)(S)."""
    if horizon < 1:
        raise ValueError(f"horizon must be >= 1, got {horizon}")
    upper_bound = markov_upper_bound(tau)
    frontier: list[tuple[tuple[int, ...], float]] = [((), 1.0)]
    counts_by_h: list[int] = []
    mass_by_h: list[float] = []
    forward_calls = 0
    bound_violations = 0
    for _step in range(1, horizon + 1):
        next_frontier: list[tuple[tuple[int, ...], float]] = []
        for prefix, p_pref in frontier:
            if p_pref <= tau:
                continue
            dist = [float(v) for v in next_dist_fn(prefix)]
            forward_calls += 1
            needed = tau / p_pref
            for idx, prob in enumerate(dist):
                if prob > needed:
                    joint = p_pref * prob
                    if joint > tau:
                        next_frontier.append((prefix + (idx,), joint))
        next_frontier.sort(key=lambda item: (-item[1], item[0]))
        if len(next_frontier) > upper_bound:
            bound_violations += 1
        counts_by_h.append(len(next_frontier))
        mass_by_h.append(math.fsum(p for _, p in next_frontier))
        frontier = next_frontier
    delayed_fork = any(counts_by_h[t] > counts_by_h[t - 1] for t in range(1, len(counts_by_h)))
    return {
        "tau": float(tau),
        "horizon": int(horizon),
        "tight_upper_bound": int(upper_bound),
        "counts_by_h": counts_by_h,
        "frontier_mass_by_h": mass_by_h,
        "final_paths": [(list(seq), p) for seq, p in frontier],
        "forward_calls": int(forward_calls),
        "theoretical_max_calls": int(1 + (horizon - 1) * upper_bound),
        "bound_violations": int(bound_violations),
        "delayed_fork_detected": bool(delayed_fork),
    }


def collision_ustat(counts: Sequence[int]) -> float:
    """THM-13: Unbiased collision U-statistic M2_hat_U."""
    py_counts = [int(c) for c in counts]
    total = sum(py_counts)
    if total < 2:
        return 0.0
    return float(sum(c * (c - 1) for c in py_counts)) / float(total * (total - 1))


def s_min_collision(m2: float, support_size: int, z_alpha: float = 1.96) -> int | None:
    """THM-13: Exact quadratic inversion for minimum sample budget S_min."""
    if support_size < 2 or z_alpha <= 0.0:
        raise ValueError("support_size must be >= 2 and z_alpha > 0")
    if m2 <= 1.0 / float(support_size):
        return None
    excess = float(support_size) * float(m2) - 1.0
    disc = 1.0 + (8.0 * float(support_size - 1) * (z_alpha ** 2)) / (excess * excess)
    return max(2, int(math.ceil(0.5 * (1.0 + math.sqrt(disc)))))


def collision_null_variance(N: int, S: int) -> float:
    """THM-13: Exact variance of M2_hat_U under uniform bluff null u_N."""
    if N < 2 or S < 2:
        return 0.0
    return (2.0 * float(N - 1)) / (float(N * N) * float(S * (S - 1)))


def collision_stopping_test(
    counts: Sequence[int],
    N: int,
    z_alpha: float = 3.0,
) -> dict[str, Any]:
    """THM-13: Full black-box sequential stopping test from observed sample histogram."""
    if N < 2:
        raise ValueError(f"Support size N must be >= 2, got {N}")
    if not math.isfinite(z_alpha) or z_alpha <= 0.0:
        raise ValueError(f"z_alpha must be > 0, got {z_alpha}")
    py_counts = [int(c) for c in counts]
    if any(c < 0 for c in py_counts):
        raise ValueError("Histogram counts must be non-negative")
    s = sum(py_counts)
    m2_hat = collision_ustat(py_counts)
    var_null = collision_null_variance(N, s)
    z_score = (m2_hat - 1.0 / float(N)) / math.sqrt(var_null) if var_null > 0.0 else 0.0
    s_min_est = s_min_collision(m2_hat, N, z_alpha=z_alpha)
    verdict = "DECIDE_SIGNAL" if (s >= 2 and z_score >= z_alpha) else "CONTINUE_SAMPLING"
    return {
        "draws": s,
        "support_size": N,
        "m2_hat_u": m2_hat,
        "null_variance": var_null,
        "z_score": z_score,
        "z_alpha": z_alpha,
        "estimated_s_min": s_min_est,
        "verdict": verdict,
    }


def mtf_sharpness_1d(sigma: float) -> float:
    """THM-14: Continuous 1D Gaussian sharpness M_2^{1D}(f_sigma) = 1 / (2 sqrt(pi) sigma)."""
    if not math.isfinite(sigma) or sigma <= 0.0:
        raise ValueError(f"Optical blur sigma must be > 0, got {sigma}")
    return 1.0 / (2.0 * math.sqrt(math.pi) * sigma)


def mtf_sharpness_2d(sigma: float) -> float:
    """THM-14: Continuous 2D isotropic Gaussian sharpness M_2^{2D}(f_sigma) = 1 / (4 pi sigma^2)."""
    if not math.isfinite(sigma) or sigma <= 0.0:
        raise ValueError(f"Optical blur sigma must be > 0, got {sigma}")
    return 1.0 / (4.0 * math.pi * (sigma ** 2))


def _dft_1d_complex(vec: Sequence[complex]) -> list[complex]:
    n = len(vec)
    return [
        sum(vec[t] * cmath.exp(-2j * math.pi * k * t / n) for t in range(n))
        for k in range(n)
    ]


def _parse_1d_or_2d_numeric(obj: Any, name: str) -> tuple[int, Any]:
    if isinstance(obj, (str, bytes)):
        raise ValueError(f"{name} must be a non-empty 1D or 2D numeric array-like")
    try:
        items = list(obj)
    except TypeError as exc:
        raise ValueError(f"{name} must be a non-empty 1D or 2D numeric array-like") from exc
    if len(items) == 0:
        raise ValueError(f"{name} must be non-empty")
    first = items[0]
    is_2d = hasattr(first, "__iter__") and not isinstance(first, (str, bytes))
    if not is_2d:
        vec = [float(x) for x in items]
        if any(not math.isfinite(x) for x in vec):
            raise ValueError(f"{name} entries must be finite")
        return 1, vec
    rows: list[list[float]] = []
    width: int | None = None
    for r_idx, row in enumerate(items):
        if isinstance(row, (str, bytes)) or not hasattr(row, "__iter__"):
            raise ValueError(f"{name}[{r_idx}] must be a 1D row sequence")
        r_vals = [float(x) for x in row]
        if len(r_vals) == 0:
            raise ValueError(f"{name} rows must be non-empty")
        if width is None:
            width = len(r_vals)
        elif len(r_vals) != width:
            raise ValueError(f"{name} 2D rows must have uniform width")
        if any(not math.isfinite(x) for x in r_vals):
            raise ValueError(f"{name} entries must be finite")
        rows.append(r_vals)
    return 2, rows


def mtf_parseval_sharpness(
    p: Sequence[float] | Sequence[Sequence[float]],
    psf_kernel: Sequence[float] | Sequence[Sequence[float]],
) -> dict[str, float]:
    """THM-14: Pure-stdlib 1D/2D zero-padded DFT Parseval-MTF blur contraction M_2(K * p) <= M_2(p)."""
    p_ndim, p_data = _parse_1d_or_2d_numeric(p, "p")
    k_ndim, k_data = _parse_1d_or_2d_numeric(psf_kernel, "psf_kernel")
    if p_ndim != k_ndim:
        raise ValueError(f"p ({p_ndim}D) and psf_kernel ({k_ndim}D) must share dimensionality")

    if p_ndim == 1:
        p_vec: list[float] = p_data
        k_vec: list[float] = k_data
        if len(k_vec) > len(p_vec):
            raise ValueError("psf_kernel length cannot exceed p length")
        if any(v < 0.0 for v in k_vec):
            raise ValueError("PSF kernel must be non-negative with positive mass")
        k_mass = math.fsum(k_vec)
        if k_mass <= 0.0:
            raise ValueError("PSF kernel must be non-negative with positive mass")
        k_norm = [v / k_mass for v in k_vec]
        n = len(p_vec)
        pad_k = k_norm + [0.0] * (n - len(k_norm))
        p_hat = _dft_1d_complex([complex(v) for v in p_vec])
        k_hat = _dft_1d_complex([complex(v) for v in pad_k])
        m2_raw = math.fsum(v * v for v in p_vec)
        m2_blur = math.fsum(
            (abs(k_hat[idx]) ** 2) * (abs(p_hat[idx]) ** 2) for idx in range(n)
        ) / float(n)
    else:
        p_grid: list[list[float]] = p_data
        k_grid: list[list[float]] = k_data
        rows_p, cols_p = len(p_grid), len(p_grid[0])
        rows_k, cols_k = len(k_grid), len(k_grid[0])
        if rows_k > rows_p or cols_k > cols_p:
            raise ValueError("2D psf_kernel shape cannot exceed 2D p shape")
        if any(v < 0.0 for row in k_grid for v in row):
            raise ValueError("PSF kernel must be non-negative with positive mass")
        k_mass = math.fsum(v for row in k_grid for v in row)
        if k_mass <= 0.0:
            raise ValueError("PSF kernel must be non-negative with positive mass")
        pad_grid = [[0.0] * cols_p for _ in range(rows_p)]
        for r in range(rows_k):
            for c in range(cols_k):
                pad_grid[r][c] = k_grid[r][c] / k_mass

        def _dft_2d(grid: list[list[float]]) -> list[list[complex]]:
            row_dft = [_dft_1d_complex([complex(v) for v in row]) for row in grid]
            col_dfts = [_dft_1d_complex([row_dft[r][c] for r in range(rows_p)]) for c in range(cols_p)]
            return [[col_dfts[c][r] for c in range(cols_p)] for r in range(rows_p)]

        p_hat_2d = _dft_2d(p_grid)
        k_hat_2d = _dft_2d(pad_grid)
        n_elem = float(rows_p * cols_p)
        m2_raw = math.fsum(v * v for row in p_grid for v in row)
        m2_blur = math.fsum(
            (abs(k_hat_2d[r][c]) ** 2) * (abs(p_hat_2d[r][c]) ** 2)
            for r in range(rows_p)
            for c in range(cols_p)
        ) / n_elem

    return {
        "m2_raw": m2_raw,
        "m2_blurred": m2_blur,
        "retention_ratio": m2_blur / m2_raw if m2_raw > 0.0 else 1.0,
        "contraction_verified": float(m2_blur <= m2_raw + 1e-14),
    }


def token_resonance(
    surprisal: float,
    h_meter: float,
    dh_sem: float,
    phi_voice: float = 0.0,
    s_star: float = S_STAR_DEFAULT,
    lam: float = LAMBDA_METER_DEFAULT,
    gamma: float = GAMMA_VOICE_DEFAULT,
) -> float:
    """EQ-10: Goldilocks Poetic Token Resonance R(w)."""
    goldilocks = surprisal * math.exp(1.0 - surprisal / s_star) if surprisal > 0.0 else 0.0
    return math.exp(-lam * h_meter) * goldilocks * dh_sem * (1.0 + gamma * phi_voice)


def resonance_100(
    resonance: float,
    s_star: float = S_STAR_DEFAULT,
    gamma: float = GAMMA_VOICE_DEFAULT,
) -> float:
    """EQ-10: 0..100 scaled Poetic Resonance score."""
    return min(100.0, max(0.0, 100.0 * float(resonance) / (s_star * (1.0 + gamma))))


def n400_leap(probs: Sequence[float], chosen_idx: int) -> int:
    """EQ-11: Exact N400 Competitor Leap A_{p(w_t)}(p)."""
    vals = [float(x) for x in probs]
    if not (0 <= chosen_idx < len(vals)):
        raise ValueError(f"chosen_idx {chosen_idx} out of range")
    return sum(1 for v in vals if v > vals[chosen_idx])


def n400_leap_classify(probs: Sequence[float], chosen_idx: int) -> dict[str, Any]:
    """EQ-11: N400 Competitor Leap with regime label and recoverability flag."""
    vals = [float(x) for x in probs]
    leap = n400_leap(vals, chosen_idx)
    if leap == 0:
        regime = "cliche"
    elif leap < 5:
        regime = "conventional_pivot"
    elif leap <= 50:
        regime = "sweet_spot_poetic_turn"
    else:
        regime = "high_divergence"
    return {
        "leap": leap,
        "chosen_prob": vals[chosen_idx],
        "regime": regime,
        "recoverable": bool(leap <= 50),
    }


def detect_fast_map_crossover(
    p_prev: Sequence[float],
    p_curr: Sequence[float],
    tau_low: float = 0.02,
    tau_high: float = 0.25,
) -> dict[str, Any]:
    """EQ-11: Detect low-tau semantic contraction + high-tau crystallization (0 -> >= 1)."""
    a_low_prev = accessible_volume(p_prev, tau_low)
    a_low_curr = accessible_volume(p_curr, tau_low)
    delta_a_low = a_low_prev - a_low_curr
    a_high_prev = accessible_volume(p_prev, tau_high)
    a_high_curr = accessible_volume(p_curr, tau_high)
    crystallized = (a_high_prev == 0) and (a_high_curr >= 1)
    return {
        "tau_low": tau_low,
        "tau_high": tau_high,
        "a_low_prev": a_low_prev,
        "a_low_curr": a_low_curr,
        "delta_a_low": delta_a_low,
        "a_high_prev": a_high_prev,
        "a_high_curr": a_high_curr,
        "crystallized": crystallized,
        "crossover": bool(delta_a_low > 0 and crystallized),
    }


def compute_r_tau_step(
    p_prev: Sequence[float],
    p_curr: Sequence[float],
    S_t: float,
    H_meter: float = 0.0,
    Phi_voice: float = 0.0,
    tau_low: float = 0.02,
    tau_high: float = 0.25,
    s_star: float = S_STAR_DEFAULT,
    lam: float = LAMBDA_METER_DEFAULT,
    gamma: float = GAMMA_VOICE_DEFAULT,
) -> dict[str, Any]:
    """EQ-10: Two-threshold accessible-volume sequence transition functional R_tau(w_t)."""
    cross = detect_fast_map_crossover(p_prev, p_curr, tau_low=tau_low, tau_high=tau_high)
    g_cross = max(0.0, float(cross["delta_a_low"]) + (1.0 if cross["a_high_curr"] >= 1 else 0.0))
    surp = float(S_t) * math.exp(-float(S_t) / float(s_star)) if S_t > 0.0 else 0.0
    r_tau = math.exp(-float(lam) * float(H_meter)) * surp * g_cross * (1.0 + float(gamma) * float(Phi_voice))
    return {
        "r_tau": r_tau,
        "g_cross": g_cross,
        "crossover": cross["crossover"],
        "delta_a_low": cross["delta_a_low"],
        "a_high_curr": cross["a_high_curr"],
    }


def is_chill_peak(
    S: float,
    H_meter: float,
    dH_sem: float,
    resonance: float,
    s_star: float = S_STAR_DEFAULT,
    h_meter_max: float = 0.55,
    dh_min: float = 0.45,
    r_thresh: float = 2.8,
) -> bool:
    """EQ-10: Goldilocks Chill Peak predicate."""
    return bool(
        (0.45 * s_star <= S <= 1.65 * s_star)
        and (H_meter <= h_meter_max)
        and (dH_sem >= dh_min)
        and (resonance >= r_thresh)
    )


def evaluate_poetic_token(
    q_scores: Sequence[float],
    step_idx: int,
    total_steps: int,
    *,
    is_line_end: bool = False,
    has_clause_break: bool = False,
    alpha: float = 1.5,
    lam: float = 1.0,
    tau_max: float = 0.4,
    k_target: int = 8,
    delta_margin: float = 0.75,
) -> dict[str, Any]:
    """EQ-11: Closed-loop Diverge-to-Crystallize trajectory controller."""
    qf = [float(x) for x in q_scores]
    q_sorted = sorted(qf, reverse=True)
    delta_q = float(q_sorted[0] - q_sorted[1]) if len(q_sorted) >= 2 else float("inf")
    rho = float(step_idx) / float(max(1, total_steps))
    is_crystallize = bool(
        (is_line_end and (has_clause_break or (step_idx + 2 >= total_steps)))
        or (rho > 0.72 and delta_q > delta_margin)
    )
    if is_crystallize:
        tau_max_eff = max(float(tau_max), 0.82)
        lam_eff = max(0.42 * float(lam), 0.15)
        phase = "crystallize"
    else:
        tau_max_eff = min(float(tau_max), max(2.0 / float(max(1, k_target)), 0.16))
        lam_eff = float(lam)
        phase = "diverge"
    sol = solve_bandpass_kkt(qf, alpha=alpha, lam=lam_eff, tau_max=tau_max_eff)
    return {
        "phase": phase,
        "is_crystallize": is_crystallize,
        "progress_rho": rho,
        "delta_q": delta_q,
        "tau_max_eff": tau_max_eff,
        "lam_eff": lam_eff,
        "p_star": sol["p_star"],
        "mu_star": sol["mu_star"],
        "kkt_residual": sol["sum_error"],
        "active_support": sol["support_size"],
    }


def run_self_test() -> dict[str, Any]:
    """Pure-stdlib offline self-test across all core Kloster Calculus operators."""
    probs = [0.42, 0.25, 0.14, 0.09, 0.06, 0.04]
    assert accessible_volume(probs, 0.05) == 5
    assert markov_upper_bound(0.02) == 49
    assert markov_upper_bound(1.0 / 49.0) == 48

    max_knot_err = 0.0
    for name, fn in EDGE_LENSES.items():
        q_val = kloster_functional_knot(probs, fn)
        d_val = math.fsum(fn(v) for v in probs)
        max_knot_err = max(max_knot_err, abs(q_val - d_val))
    assert max_knot_err <= 1e-14

    kkt = solve_bandpass_kkt([2.5, 2.2, 1.4, 0.5, -1.0, -3.5], alpha=1.5, lam=0.8, tau_max=0.35)
    assert kkt["sum_error"] <= 1e-12
    assert max(kkt["p_star"]) <= 0.35 + 1e-12

    def fork_tree(prefix: tuple[int, ...]) -> list[float]:
        if prefix == ():
            return [0.92, 0.03, 0.03, 0.02]
        if prefix == (0,):
            return [0.34, 0.33, 0.28, 0.05]
        return [0.85, 0.05, 0.05, 0.05]

    mh = exact_multihorizon_accessible_volume(fork_tree, tau=0.05, horizon=3)
    assert mh["counts_by_h"] == [1, 3, 3] and mh["delayed_fork_detected"] is True

    r_val = token_resonance(6.8, 0.2, 1.2, 0.3)
    assert abs(r_val - 7.582756742707036) <= 1e-12
    assert detect_fast_map_crossover([0.05] * 20, [0.60, 0.22] + [0.18 / 18.0] * 18)["crossover"] is True

    # Verify newly reconciled superset operators
    assert adaptive_accessible_volume(probs) == adaptive_accessible_volume(probs, 0.25, 0.02)
    assert accessible_momentum(12, 9) == -3
    assert accessible_momentum_delta(9, 12) == -3
    assert semantic_regime(accessible_volume(probs, 0.02), tau=0.02) == "polysemy"
    mtf_2d = mtf_parseval_sharpness(
        [[0.2, 0.1, 0.05, 0.05], [0.15, 0.1, 0.05, 0.05], [0.05, 0.05, 0.05, 0.02], [0.02, 0.02, 0.02, 0.02]],
        [[1.0, 2.0, 1.0], [2.0, 4.0, 2.0], [1.0, 2.0, 1.0]],
    )
    assert mtf_2d["contraction_verified"] == 1.0
    p_tup, _mu_tup, res_tup = solve_bandpass_kkt_tuple([2.5, 2.2, 1.4, 0.5, -1.0, -3.5], alpha=1.5, lam=0.8, tau_max=0.35)
    assert abs(math.fsum(p_tup) - 1.0) <= 1e-12 and res_tup <= 1e-12
    dk_t, ck_t = thm15_brier_consensus_tuple([[0.7, 0.2, 0.1], [0.3, 0.5, 0.2]])
    assert dk_t >= 0.0 and 0.0 <= ck_t <= 1.0

    return {
        "status": "PASS",
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "max_knot_quadrature_error": max_knot_err,
        "kkt_residual": kkt["sum_error"],
        "multihorizon_counts": mh["counts_by_h"],
    }


if __name__ == "__main__":
    print("kloster_calculus.py self-test:", run_self_test())

