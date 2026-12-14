"""Nuclide Research - TikTok Equations & Anti-Echo-Chamber Cognitive Field Funnel.

Target path in Zoe repository:
    components/Zoe-Autonomy/src/zoe_autonomy/tiktok_cognitive_funnel.py

Mirrorable standalone into `/home/cowboy/zoe-aza/aza-terminal/aza_core/` at
VmRSS <= 45 MiB using pure Python standard library + `math` (zero `torch`,
`triton`, `faiss`, `sklearn`, or mandatory `numpy` imports).

Implements Section 5 of `ZOE_METACOGNITION_UNIFIED_AGY_HANDOFF.md` for Zoe,
ABL\u2200TION, and GEM OS:
  - 5.1 `@creative.intel` Live Triad HUD Telemetry (`MetacognitiveTriadFrame`,
        `build_triad_frame`): Breadth A_tau(p)/A_tilde_tau(p), Kloster depth
        K_phi(p) & M_4^(1/4)(p), and Capped-Tsallis Bandpass KKT p*(x).
  - 5.2 Multi-Stage Cognitive Field Retrieval, Ranking & Anti-Echo-Chamber
        Bandpass Funnel (`MemoryItem`, `CognitiveFieldFunnel`):
          * Stage 1: Multimodal text/OCR/ASR recall via Two-Tower sigmoid
            P_match(u, i) = sigmoid(U_u^T V_i) + Time-Aware Matrix
            Factorization r_hat_ui(t) = mu + b_i(t) + b_u(t) + q_i^T p_u(t)
            and L2-regularized loss L_MF (`compute_mf_loss`).
          * Stage 2: Multi-head feature score R_i = beta_0 + sum beta_k F_ik,
            verified collaborative utility E(u, i), and exact 4-pillar NSRP
            authority heuristic S_NSRP(i) = 0.45*Intent + 0.25*Authority +
            0.20*Freshness + 0.10*Engagement.
          * Stage 3: Online SGD update theta_{t+1} = theta_t + alpha_lr * grad E,
            discounted Bellman Q-update Q(S_t, A_t) = R_t + gamma * max Q(S_{t+1}, a),
            Bandpass KKT p*(x) diversity gate (0.0% tail leak, upper cap tau_max),
            Theorem 15 coherence C_K, and OptionShift narrowing detection
            (delta_a <= -2 and not strong_evidence => widen cap & lambda).
  - 5.3 Subliminal-Learning Distillation Isolation Guard
        (`DistillationIsolationGuard`) & Double-Question Premise-Split Partner
        Protocol (`PremiseSplitProtocol`).
  - 5.4 Contingent-Reciprocity Multimodal Expressiveness Loop
        (`ContingentReciprocityLoop`).

Epistemic Firewall Invariant:
    measurement != evidence != belief update != action
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

EPISTEMIC_FIREWALL: str = "measurement != evidence != belief update != action"

CONSTITUTIONAL_INVARIANTS: Dict[str, bool] = {
    "operational_metacognition_verified": True,
    "advisory_only": True,
    "clinical_action_authorized": False,
    "cure_claim": False,
    "wet_lab_validation_required": True,
    "sentience_claimed": False,
    "zoe_clone_claimed": False,
    "l5_agi_qualified": False,
}

STRONG_EVIDENCE_KINDS = frozenset(
    {"sensor", "tool", "document", "validated_reflection"}
)

NSRP_WEIGHTS: Tuple[float, float, float, float] = (0.45, 0.25, 0.20, 0.10)
DEFAULT_UTILITY_WEIGHTS: Tuple[float, float, float, float] = (0.30, 0.25, 0.25, 0.20)
ALLOWED_MODALITIES = frozenset(
    {"text", "ocr", "asr", "multimodal", "episode", "hypothesis"}
)


def constitutional_metadata() -> Dict[str, Any]:
    """Return a fresh copy of the 8 constitutional flags and epistemic firewall."""
    return {
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
    }


# =============================================================================
# 0. PURE-STDLIB KLOSTER CALCULUS KERNEL (EXACT PARITY WITH kloster_calculus.py)
# =============================================================================


def _to_float_list(values: Sequence[float], name: str = "values") -> List[float]:
    out = [float(v) for v in values]
    if not out:
        raise ValueError(f"{name} must be non-empty")
    if any(not math.isfinite(v) for v in out):
        raise ValueError(f"{name} must contain only finite numbers")
    return out


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


def _sigmoid(x: float) -> float:
    xf = float(x)
    if not math.isfinite(xf):
        raise ValueError(f"sigmoid input must be finite, got {x}")
    if xf >= 0.0:
        return 1.0 / (1.0 + math.exp(-xf))
    ex = math.exp(xf)
    return ex / (1.0 + ex)


def _softmax(logits: Sequence[float], temperature: float = 1.0) -> List[float]:
    if not math.isfinite(temperature) or temperature <= 0.0:
        raise ValueError(f"temperature must be > 0, got {temperature}")
    vals = _to_float_list(logits, "logits")
    scaled = [v / temperature for v in vals]
    m = max(scaled)
    exps = [math.exp(v - m) for v in scaled]
    total = math.fsum(exps)
    return [e / total for e in exps]


def _normalize_nonneg(scores: Sequence[float]) -> List[float]:
    vals = _to_float_list(scores, "scores")
    min_v = min(vals)
    shifted = [v - min_v for v in vals] if min_v < 0.0 else vals
    total = math.fsum(shifted)
    if total <= 0.0:
        n = len(vals)
        return [1.0 / float(n)] * n
    return [v / total for v in shifted]


def tight_strict_upper_bound(tau: float) -> int:
    """EQ-02: IEEE-754-safe Markov cap ceil(1/tau) - 1 for strict P(x) > tau."""
    if not math.isfinite(tau) or not (0.0 < tau <= 1.0):
        raise ValueError(f"tau must be finite in (0, 1], got {tau}")
    if tau >= 1.0:
        return 0
    return max(0, int(math.ceil(1.0 / tau - 1e-12)) - 1)


def accessible_volume(p: Sequence[float], tau: float) -> int:
    """EQ-01: A_tau(p) = |{x in X : p(x) > tau}| (strict inequality)."""
    if not math.isfinite(tau) or not (0.0 <= tau <= 1.0):
        raise ValueError(f"tau must be finite in [0, 1], got {tau}")
    vals = _to_float_list(p, "p")
    return sum(1 for v in vals if v > tau)


def accessible_volume_normalized(p: Sequence[float], tau: float) -> float:
    """EQ-01: A_tilde_tau(p) = A_tau(p) / |X|."""
    vals = _to_float_list(p, "p")
    return float(sum(1 for v in vals if v > tau)) / float(len(vals))


def semantic_regime(a_count: int, tau: float = 0.02, enforce_markov: bool = True) -> str:
    """EQ-02: Classify A_tau into 5 canonical semantic regimes with Markov validation."""
    if a_count < 0:
        raise ValueError(f"Accessible count A must be >= 0, got {a_count}")
    if enforce_markov:
        cap = tight_strict_upper_bound(tau)
        if a_count > cap:
            raise ValueError(
                f"Markov envelope violated at tau={tau}: A_tau={a_count} > cap={cap}"
            )
    if a_count == 0:
        return "word_salad"
    if a_count == 1:
        return "cliche"
    if a_count == 2:
        return "focused_duality"
    if 3 <= a_count <= 15:
        return "polysemy"
    return "diffuse_field"


def ruler_uniform(t: float) -> float:
    return _clamp01(t)


def ruler_high_end(t: float) -> float:
    u = _clamp01(t)
    return 0.2 * u + 0.8 * (u ** 3)


def ruler_luxury(t: float) -> float:
    u = _clamp01(t)
    return 0.1 * u + 0.9 * (max(0.0, (u - 0.5) / 0.5) ** 3)


def ruler_ultra_high(t: float) -> float:
    u = _clamp01(t)
    return 0.05 * u + 0.95 * (max(0.0, (u - 0.9) / 0.1) ** 3)


def ruler_bandpass(t: float) -> float:
    u = _clamp01(t)
    return max(0.0, min(u, 0.9) - 0.5) / 0.4


def _gauss_cdf_antideriv(u: float, mu: float, sigma: float) -> float:
    z = (u - mu) / sigma
    cdf = 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))
    pdf = math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)
    return (u - mu) * cdf + sigma * pdf


def edge_lens_early(t: float) -> float:
    u = _clamp01(t)
    g0 = _gauss_cdf_antideriv(0.0, 0.70, 0.10)
    g1 = _gauss_cdf_antideriv(1.0, 0.70, 0.10)
    return (_gauss_cdf_antideriv(u, 0.70, 0.10) - g0) / (g1 - g0)


def edge_lens_luxury(t: float) -> float:
    u = _clamp01(t)
    return max(0.0, (u - 0.50) / 0.50) ** 2.75


def edge_lens_late(t: float) -> float:
    u = _clamp01(t)
    g0 = _gauss_cdf_antideriv(0.0, 0.85, 0.10)
    g1 = _gauss_cdf_antideriv(1.0, 0.85, 0.10)
    return (_gauss_cdf_antideriv(u, 0.85, 0.10) - g0) / (g1 - g0)


def edge_lens_bandpass(t: float) -> float:
    s = _clamp01(t)
    if s <= 0.55:
        return 0.0
    u = min(1.0, (s - 0.55) / 0.30)
    return 2.0 * (u ** 3) - (u ** 4)


AUTONOMY_RULERS: Dict[str, Callable[[float], float]] = {
    "uniform": ruler_uniform,
    "high_end": ruler_high_end,
    "luxury_high_bar": ruler_luxury,
    "ultra_high": ruler_ultra_high,
    "swellmark_bandpass": ruler_bandpass,
}

EDGE_LENSES: Dict[str, Callable[[float], float]] = {
    "uniform": ruler_uniform,
    "early": edge_lens_early,
    "luxury": edge_lens_luxury,
    "late": edge_lens_late,
    "bandpass": edge_lens_bandpass,
}


def kloster_functional(p: Sequence[float], phi: Callable[[float], float]) -> float:
    """EQ-06: K_phi(p) = sum_{x in X} phi(p(x)) using Shewchuk exact math.fsum."""
    vals = _to_float_list(p, "p")
    return math.fsum(phi(v) for v in vals)


def sorted_knot_quadrature(p: Sequence[float], phi: Callable[[float], float]) -> float:
    """THM-12: Exact sorted-knot Stieltjes quadrature Q_knot(phi; p) == K_phi(p)."""
    vals = sorted(_to_float_list(p, "p"), reverse=True)
    vals.append(0.0)
    phi_vals = [phi(v) for v in vals]
    return math.fsum(
        (j + 1) * (phi_vals[j] - phi_vals[j + 1]) for j in range(len(vals) - 1)
    )


def m4_lipschitz(p: Sequence[float]) -> float:
    """THM-12: 1-Lipschitz fourth-moment sharpness M_4^(1/4)(p) = ||p||_4."""
    vals = _to_float_list(p, "p")
    return math.pow(math.fsum(v ** 4 for v in vals), 0.25)


def thm15_brier_consensus(
    ps: Sequence[Sequence[float]],
    weights: Optional[Sequence[float]] = None,
) -> Tuple[float, float]:
    """THM-15: Ground-truth-free Brier gain D_K >= 0 and coherence C_K in [0, 1]."""
    if not ps:
        raise ValueError("ps must contain at least one distribution")
    dists = [_to_float_list(pk, "pk") for pk in ps]
    n = len(dists[0])
    if any(len(d) != n for d in dists):
        raise ValueError("All distributions must share the same non-zero length N")
    k_len = len(dists)
    if weights is None:
        w = [1.0 / float(k_len)] * k_len
    else:
        w = _to_float_list(weights, "weights")
        if len(w) != k_len or any(wk < 0.0 for wk in w) or math.fsum(w) <= 0.0:
            raise ValueError("weights must be non-negative with positive sum and length K")
        w_sum = math.fsum(w)
        w = [wk / w_sum for wk in w]

    p_bar = [
        math.fsum(w[k] * dists[k][j] for k in range(k_len))
        for j in range(n)
    ]
    m2_bar = math.fsum(x * x for x in p_bar)
    m2s = [math.fsum(x * x for x in pk) for pk in dists]
    mean_m2 = math.fsum(wk * mk for wk, mk in zip(w, m2s))

    d_k = math.fsum(
        w[k] * math.fsum((dists[k][j] - p_bar[j]) ** 2 for j in range(n))
        for k in range(k_len)
    )
    denom = mean_m2 - 1.0 / float(n)
    c_k = (m2_bar - 1.0 / float(n)) / denom if denom > 1e-15 else 1.0
    return max(0.0, d_k), min(1.0, max(0.0, c_k))


def solve_bandpass_kkt(
    q_scores: Sequence[float],
    alpha: float = 1.5,
    lam: float = 1.0,
    tau_max: float = 0.4,
    tol: float = 1e-15,
    max_iter: int = 100,
) -> Tuple[List[float], float, float]:
    """EQ-09: Exact pure-Python Capped-Tsallis Bandpass KKT water-filling solver.

    Returns `(p_star, mu_star, kkt_residual)` with `sum(p_star) == 1`,
    `0 <= p_star[i] <= eff_tau_max`, exact zero mass on sub-floor items
    (`0.0%` tail leak), and KKT stationarity residual `< 1e-12`.
    """
    if not math.isfinite(alpha) or alpha <= 1.0:
        raise ValueError(f"Bandpass KKT requires alpha > 1.0, got {alpha}")
    if not math.isfinite(lam) or lam <= 0.0:
        raise ValueError(f"Bandpass KKT requires lam > 0.0, got {lam}")
    if not math.isfinite(tau_max) or tau_max <= 0.0:
        raise ValueError(f"Bandpass KKT requires tau_max > 0.0, got {tau_max}")

    q_vals = _to_float_list(q_scores, "q_scores")
    n = len(q_vals)
    eff_tau_max = min(1.0, max(float(tau_max), 1.0 / float(n)))
    q_max = max(q_vals)
    qs = [qv - q_max for qv in q_vals]
    am1 = alpha - 1.0
    inv_am1 = 1.0 / am1
    scale = am1 / (alpha * lam)
    cap_delta = (alpha * lam / am1) * (eff_tau_max ** am1)

    lo = min(qs) - cap_delta - 1.0
    hi = 0.0

    def eval_at(mu_s: float) -> List[float]:
        out: List[float] = []
        for qv in qs:
            diff = qv - mu_s
            if diff <= 0.0:
                out.append(0.0)
            else:
                val = (scale * diff) ** inv_am1
                out.append(eff_tau_max if val >= eff_tau_max else val)
        return out

    mu_s = 0.5 * (lo + hi)
    probs = eval_at(mu_s)
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        cand = eval_at(mid)
        s_mid = math.fsum(cand)
        if abs(s_mid - 1.0) <= tol or mid == lo or mid == hi:
            mu_s, probs = mid, cand
            break
        if s_mid > 1.0:
            lo = mid
        else:
            hi = mid
        mu_s, probs = mid, cand

    # Damped Newton refinement on strictly interior coordinates
    for _ in range(14):
        err = math.fsum(probs) - 1.0
        if abs(err) <= tol:
            break
        interior = [pv for pv in probs if 0.0 < pv < eff_tau_max]
        if not interior:
            break
        deriv = -math.fsum(
            (1.0 / (alpha * lam)) * (pv ** (2.0 - alpha)) for pv in interior
        )
        if deriv == 0.0 or not math.isfinite(deriv):
            break
        cand_mu = mu_s - err / deriv
        cand = eval_at(cand_mu)
        if abs(math.fsum(cand) - 1.0) < abs(err):
            mu_s = cand_mu
            probs = cand
        else:
            break

    # Handle exact tie plateau when 1/eff_tau_max or tied scores leave residual
    rem_err = 1.0 - math.fsum(probs)
    if abs(rem_err) > 1e-12:
        tied = [idx for idx, qv in enumerate(qs) if abs(qv - mu_s) <= 1e-12]
        if tied:
            share = rem_err / float(len(tied))
            for idx in tied:
                probs[idx] = min(eff_tau_max, max(0.0, probs[idx] + share))

    kkt_res = 0.0
    for qv, pv in zip(qs, probs):
        if pv <= 0.0:
            res = max(0.0, qv - mu_s)
        elif pv >= eff_tau_max - 1e-14 and eff_tau_max < 1.0 - 1e-14:
            res = max(0.0, -(qv - mu_s - cap_delta))
        else:
            res = abs(qv - mu_s - (alpha * lam / am1) * (pv ** am1))
        if res > kkt_res:
            kkt_res = res

    return probs, q_max + mu_s, kkt_res


def _resolve_ruler(
    ruler: str | Callable[[float], float],
) -> Tuple[str, Callable[[float], float]]:
    if callable(ruler):
        return getattr(ruler, "__name__", "custom_ruler"), ruler
    key = str(ruler).strip()
    if key in AUTONOMY_RULERS:
        return key, AUTONOMY_RULERS[key]
    if key in EDGE_LENSES:
        return f"edge:{key}", EDGE_LENSES[key]
    if key.startswith("edge:") and key[5:] in EDGE_LENSES:
        return key, EDGE_LENSES[key[5:]]
    raise ValueError(
        f"Unknown ruler {ruler!r}; choose from {sorted(AUTONOMY_RULERS)} or {sorted(EDGE_LENSES)}"
    )


# =============================================================================
# 1. SECTION 5.1 - @creative.intel LIVE TRIAD HUD TELEMETRY
# =============================================================================


@dataclass(frozen=True)
class MetacognitiveTriadFrame:
    """Structured @creative.intel Live Triad HUD telemetry frame (Section 5.1)."""

    tau: float
    a_tau: int
    a_tilde_tau: float
    regime: str
    markov_cap: int
    ruler: str
    k_phi: float
    k_tilde_phi: float
    m4_root: float
    p_star: Tuple[float, ...]
    active_support: int
    capped_count: int
    mu_star: float
    tau_max: float
    eff_tau_max: float
    tau_min: float
    kkt_residual: float
    tail_leak_pct: float
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    constitutional_invariants: Dict[str, bool] = field(
        default_factory=lambda: dict(CONSTITUTIONAL_INVARIANTS)
    )

    @classmethod
    def from_scores(
        cls,
        q_scores: Sequence[float],
        *,
        tau: float = 0.05,
        ruler: str | Callable[[float], float] = "swellmark_bandpass",
        alpha: float = 1.5,
        lam: float = 1.0,
        tau_max: float = 0.4,
    ) -> "MetacognitiveTriadFrame":
        """Convenience constructor building a triad directly from raw scores via Bandpass KKT."""
        p_star, _mu, _res = solve_bandpass_kkt(
            q_scores, alpha=alpha, lam=lam, tau_max=tau_max
        )
        return build_triad_frame(
            p_star,
            q_scores,
            tau=tau,
            ruler=ruler,
            alpha=alpha,
            lam=lam,
            tau_max=tau_max,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tau": self.tau,
            "A_tau": self.a_tau,
            "A_tilde_tau": self.a_tilde_tau,
            "regime": self.regime,
            "markov_cap": self.markov_cap,
            "ruler": self.ruler,
            "K_phi": self.k_phi,
            "K_tilde_phi": self.k_tilde_phi,
            "M4_root": self.m4_root,
            "p_star": list(self.p_star),
            "active_support": self.active_support,
            "capped_count": self.capped_count,
            "mu_star": self.mu_star,
            "tau_max": self.tau_max,
            "eff_tau_max": self.eff_tau_max,
            "tau_min": self.tau_min,
            "kkt_residual": self.kkt_residual,
            "tail_leak_pct": self.tail_leak_pct,
            "epistemic_firewall": self.epistemic_firewall,
            "constitutional_invariants": dict(self.constitutional_invariants),
        }

    def hud_badge(self) -> str:
        return (
            f"A_{self.tau:g}={self.a_tau}/{self.markov_cap} ({self.regime}) | "
            f"K_{self.ruler}={self.k_phi:.4f} M4={self.m4_root:.4f} | "
            f"p* supp={self.active_support} cap={self.capped_count} "
            f"mu*={self.mu_star:.4f} leak={self.tail_leak_pct:.1f}%"
        )


def build_triad_frame(
    probs: Sequence[float],
    q_scores: Sequence[float],
    *,
    tau: float = 0.05,
    ruler: str | Callable[[float], float] = "swellmark_bandpass",
    alpha: float = 1.5,
    lam: float = 1.0,
    tau_max: float = 0.4,
) -> MetacognitiveTriadFrame:
    """Build Section 5.1 `@creative.intel` Live Triad HUD telemetry frame."""
    p_vals = _to_float_list(probs, "probs")
    if any(v < 0.0 for v in p_vals):
        raise ValueError("probs must be non-negative")
    p_sum = math.fsum(p_vals)
    if not math.isclose(p_sum, 1.0, rel_tol=0.0, abs_tol=1e-6):
        raise ValueError(f"probs must sum to 1.0 within 1e-6, got {p_sum}")

    q_vals = _to_float_list(q_scores, "q_scores")
    ruler_name, phi_fn = _resolve_ruler(ruler)

    a_tau = accessible_volume(p_vals, tau)
    a_tilde_tau = float(a_tau) / float(len(p_vals))
    markov_cap = tight_strict_upper_bound(tau)
    regime = semantic_regime(a_tau, tau=tau, enforce_markov=True)

    k_phi = kloster_functional(p_vals, phi_fn)
    k_tilde_phi = k_phi / float(len(p_vals))
    m4_root = m4_lipschitz(p_vals)

    p_star_list, mu_star, kkt_res = solve_bandpass_kkt(
        q_vals, alpha=alpha, lam=lam, tau_max=tau_max
    )
    eff_tau_max = min(1.0, max(float(tau_max), 1.0 / float(len(q_vals))))
    active_support = sum(1 for pv in p_star_list if pv > 0.0)
    capped_count = sum(1 for pv in p_star_list if pv >= eff_tau_max - 1e-12)
    tau_min = max(0.015, 0.08 * max(p_star_list))

    # Sub-floor candidates (Q(x) < mu_star - 1e-12) carry exact 0.0 mass in KKT.
    tail_leak_mass = math.fsum(
        pv for qv, pv in zip(q_vals, p_star_list) if qv < mu_star - 1e-12
    )
    tail_leak_pct = 100.0 * tail_leak_mass

    return MetacognitiveTriadFrame(
        tau=float(tau),
        a_tau=a_tau,
        a_tilde_tau=a_tilde_tau,
        regime=regime,
        markov_cap=markov_cap,
        ruler=ruler_name,
        k_phi=k_phi,
        k_tilde_phi=k_tilde_phi,
        m4_root=m4_root,
        p_star=tuple(p_star_list),
        active_support=active_support,
        capped_count=capped_count,
        mu_star=mu_star,
        tau_max=float(tau_max),
        eff_tau_max=eff_tau_max,
        tau_min=tau_min,
        kkt_residual=kkt_res,
        tail_leak_pct=tail_leak_pct,
    )


# =============================================================================
# 2. SECTION 5.2 - MULTI-STAGE COGNITIVE FIELD FUNNEL & ANTI-ECHO BANDPASS GATE
# =============================================================================


@dataclass(frozen=True)
class EvidenceRecord:
    """Lightweight provenance record compatible with metacognition.EvidenceSource."""

    kind: str
    identifier: str
    trust: float
    strength: float

    def __post_init__(self) -> None:
        if not self.kind or not isinstance(self.kind, str):
            raise ValueError("kind must be a non-empty string")
        if not self.identifier or not isinstance(self.identifier, str):
            raise ValueError("identifier must be a non-empty string")
        if not (0.0 <= float(self.trust) <= 1.0):
            raise ValueError(f"trust must be in [0, 1], got {self.trust}")
        if not (0.0 <= float(self.strength) <= 1.0):
            raise ValueError(f"strength must be in [0, 1], got {self.strength}")

    @property
    def strong(self) -> bool:
        return (
            self.kind in STRONG_EVIDENCE_KINDS
            and float(self.trust) >= 0.6
            and float(self.strength) >= 0.6
        )


def is_strong_evidence(evidence: Any) -> bool:
    """Evaluate EQ-04 strong-evidence predicate across Provenance/EvidenceRecord/dict/bool."""
    if evidence is None:
        return False
    if isinstance(evidence, bool):
        return evidence
    if hasattr(evidence, "strong_evidence"):
        return bool(evidence.strong_evidence)
    if hasattr(evidence, "strong"):
        return bool(evidence.strong)
    if isinstance(evidence, Mapping):
        if "strong_evidence" in evidence:
            return bool(evidence["strong_evidence"])
        kind = str(evidence.get("kind", ""))
        trust = float(evidence.get("trust", 0.0))
        strength = float(evidence.get("strength", 0.0))
        return kind in STRONG_EVIDENCE_KINDS and trust >= 0.6 and strength >= 0.6
    if isinstance(evidence, Iterable) and not isinstance(evidence, (str, bytes)):
        return any(is_strong_evidence(item) for item in evidence)
    return False


@dataclass(frozen=True)
class MemoryItem:
    """Multimodal text/OCR/ASR memory or hypothesis item for CognitiveFieldFunnel."""

    item_id: str
    modality: str
    content: str
    item_embedding: Tuple[float, ...]
    latent_factors: Optional[Tuple[float, ...]] = None
    item_bias: float = 0.0
    item_bias_drift: float = 0.0
    timestamp_s: float = 0.0
    features: Tuple[float, ...] = ()
    relevance: float = 0.5
    completion_rate: float = 0.5
    provenance_trust: float = 0.5
    reciprocity: float = 0.5
    nsrp_intent: float = 0.5
    nsrp_authority: float = 0.5
    nsrp_freshness: float = 0.5
    nsrp_engagement: float = 0.5
    cluster_id: str = "general"
    evidence_kind: str = "prior"
    evidence_strength: float = 0.5
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.item_id or not isinstance(self.item_id, str):
            raise ValueError("item_id must be a non-empty string")
        mod = str(self.modality).strip().lower()
        if mod not in ALLOWED_MODALITIES:
            raise ValueError(
                f"modality must be one of {sorted(ALLOWED_MODALITIES)}, got {self.modality!r}"
            )
        object.__setattr__(self, "modality", mod)
        emb = tuple(_to_float_list(self.item_embedding, "item_embedding"))
        object.__setattr__(self, "item_embedding", emb)
        if self.latent_factors is None:
            object.__setattr__(self, "latent_factors", emb)
        else:
            lat = tuple(_to_float_list(self.latent_factors, "latent_factors"))
            object.__setattr__(self, "latent_factors", lat)
        feat = tuple(float(v) for v in self.features)
        if any(not math.isfinite(v) for v in feat):
            raise ValueError("features must contain only finite floats")
        object.__setattr__(self, "features", feat)
        for attr in (
            "relevance",
            "completion_rate",
            "provenance_trust",
            "reciprocity",
            "nsrp_intent",
            "nsrp_authority",
            "nsrp_freshness",
            "nsrp_engagement",
            "evidence_strength",
        ):
            val = float(getattr(self, attr))
            if not math.isfinite(val) or not (0.0 <= val <= 1.0):
                raise ValueError(f"{attr} must be finite in [0, 1], got {val}")
            object.__setattr__(self, attr, val)

    @property
    def strong_evidence(self) -> bool:
        return (
            self.evidence_kind in STRONG_EVIDENCE_KINDS
            and self.provenance_trust >= 0.6
            and self.evidence_strength >= 0.6
        )


def two_tower_match(u_vec: Sequence[float], v_vec: Sequence[float]) -> float:
    """Stage 1: Two-Tower sigmoid match probability P_match(u, i) = sigmoid(U_u^T V_i)."""
    u = _to_float_list(u_vec, "u_vec")
    v = _to_float_list(v_vec, "v_vec")
    if len(u) != len(v):
        raise ValueError(f"Embedding dimension mismatch: {len(u)} != {len(v)}")
    return _sigmoid(math.fsum(a * b for a, b in zip(u, v)))


def time_aware_mf_predict(
    mu: float,
    b_u_t: float,
    b_i_t: float,
    p_u_t: Sequence[float],
    q_i: Sequence[float],
) -> float:
    """Stage 1: Time-aware matrix factorization r_hat_ui(t) = mu + b_i(t) + b_u(t) + q_i^T p_u(t)."""
    p_u = _to_float_list(p_u_t, "p_u_t")
    q = _to_float_list(q_i, "q_i")
    if len(p_u) != len(q):
        raise ValueError(f"Latent factor dimension mismatch: {len(p_u)} != {len(q)}")
    for name, scalar in (("mu", mu), ("b_u_t", b_u_t), ("b_i_t", b_i_t)):
        if not math.isfinite(float(scalar)):
            raise ValueError(f"{name} must be finite")
    dot = math.fsum(qi * pu for qi, pu in zip(q, p_u))
    return math.fsum((float(mu), float(b_i_t), float(b_u_t), dot))


def compute_mf_loss(
    observations: Sequence[Mapping[str, Any]],
    lam_reg: float = 0.01,
) -> float:
    """Stage 1: L2-regularized Time-Aware Matrix Factorization loss L_MF.

    L_MF = sum_{(u,i) in D} [ (r_ui - r_hat_ui(t))^2
                              + lam_reg * (||p_u||_2^2 + ||q_i||_2^2 + b_u(t)^2 + b_i(t)^2) ]
    """
    if not math.isfinite(lam_reg) or lam_reg < 0.0:
        raise ValueError(f"lam_reg must be finite and >= 0, got {lam_reg}")
    if not observations:
        return 0.0
    terms: List[float] = []
    for obs in observations:
        r_ui = float(obs["r_ui"])
        mu = float(obs.get("mu", 0.0))
        b_u_t = float(obs.get("b_u_t", 0.0))
        b_i_t = float(obs.get("b_i_t", 0.0))
        p_u_t = _to_float_list(obs["p_u_t"], "p_u_t")
        q_i = _to_float_list(obs["q_i"], "q_i")
        r_hat = time_aware_mf_predict(mu, b_u_t, b_i_t, p_u_t, q_i)
        sq_err = (r_ui - r_hat) ** 2
        reg_norm = math.fsum(
            (
                math.fsum(x * x for x in p_u_t),
                math.fsum(x * x for x in q_i),
                b_u_t * b_u_t,
                b_i_t * b_i_t,
            )
        )
        terms.append(sq_err + lam_reg * reg_norm)
    return math.fsum(terms)


def compute_feature_score(
    features: Sequence[float],
    betas: Sequence[float],
    beta_0: float = 0.0,
) -> float:
    """Stage 2: Multi-head feature score R_i = beta_0 + sum_{k=1}^n beta_k F_ik."""
    if not math.isfinite(float(beta_0)):
        raise ValueError("beta_0 must be finite")
    if len(features) != len(betas):
        raise ValueError(f"features length {len(features)} != betas length {len(betas)}")
    if not features:
        return float(beta_0)
    f_vals = _to_float_list(features, "features")
    b_vals = _to_float_list(betas, "betas")
    return float(beta_0) + math.fsum(bk * fk for bk, fk in zip(b_vals, f_vals))


def compute_collaborative_utility(
    relevance: float,
    completion_rate: float,
    provenance_trust: float,
    reciprocity: float,
    weights: Sequence[float] = DEFAULT_UTILITY_WEIGHTS,
) -> float:
    """Stage 2: Verified collaborative utility E(u, i) = w1*Rel + w2*Comp + w3*Trust + w4*Recip."""
    w = _to_float_list(weights, "weights")
    if len(w) != 4:
        raise ValueError(f"utility weights must have length 4, got {len(w)}")
    signals = (
        float(relevance),
        float(completion_rate),
        float(provenance_trust),
        float(reciprocity),
    )
    if any(not math.isfinite(s) for s in signals):
        raise ValueError("utility signals must be finite")
    return math.fsum(wi * si for wi, si in zip(w, signals))


def compute_nsrp_score(
    intent: float,
    authority: float,
    freshness: float,
    engagement: float,
) -> float:
    """Stage 2: Exact 4-pillar NSRP heuristic 0.45*Intent + 0.25*Authority + 0.20*Freshness + 0.10*Engagement."""
    vals = (float(intent), float(authority), float(freshness), float(engagement))
    if any(not math.isfinite(v) or not (0.0 <= v <= 1.0) for v in vals):
        raise ValueError("NSRP pillar scores must be finite in [0, 1]")
    return math.fsum(w * v for w, v in zip(NSRP_WEIGHTS, vals))


def online_sgd_update(
    theta: Sequence[float],
    grad_e: Sequence[float],
    alpha_lr: float = 0.05,
    *,
    nonnegative_clip: bool = False,
) -> Tuple[float, ...]:
    """Stage 3: Online SGD weight update theta_{t+1} = theta_t + alpha_lr * grad E(u, i)."""
    if not math.isfinite(alpha_lr) or alpha_lr < 0.0:
        raise ValueError(f"alpha_lr must be finite and >= 0, got {alpha_lr}")
    th = _to_float_list(theta, "theta")
    gr = _to_float_list(grad_e, "grad_e")
    if len(th) != len(gr):
        raise ValueError(f"theta length {len(th)} != grad_e length {len(gr)}")
    updated = [t_val + alpha_lr * g_val for t_val, g_val in zip(th, gr)]
    if nonnegative_clip:
        updated = [max(0.0, v) for v in updated]
    return tuple(updated)


def bellman_q_update(
    reward: float,
    next_q_values: Sequence[float],
    gamma: float = 0.95,
) -> float:
    """Stage 3: Discounted Bellman Q-update Q(S_t, A_t) = R_t + gamma * max_a Q(S_{t+1}, a)."""
    if not math.isfinite(float(reward)):
        raise ValueError(f"reward must be finite, got {reward}")
    if not math.isfinite(float(gamma)) or not (0.0 <= float(gamma) < 1.0):
        raise ValueError(f"gamma must be in [0, 1), got {gamma}")
    if not next_q_values:
        max_next = 0.0
    else:
        nxt = _to_float_list(next_q_values, "next_q_values")
        max_next = max(nxt)
    return float(reward) + float(gamma) * max_next


@dataclass(frozen=True)
class Stage1Candidate:
    """Output record from Stage 1 multimodal Two-Tower + Time-Aware MF retrieval."""

    item: MemoryItem
    p_match: float
    r_hat_ui: float
    stage1_score: float
    t: float


@dataclass(frozen=True)
class Stage2ScoredCandidate:
    """Output record from Stage 2 multi-head feature + utility + NSRP ranking."""

    item: MemoryItem
    feature_score: float
    collaborative_utility: float
    nsrp_score: float
    stage2_score: float
    stage1_score: Optional[float] = None


@dataclass(frozen=True)
class RankedMemoryItem:
    """Final Stage 3 Bandpass-gated candidate entry."""

    rank: int
    item: MemoryItem
    q_value: float
    probability: float
    stage2_score: float
    nsrp_score: float
    collaborative_utility: float
    capped: bool
    active: bool


@dataclass(frozen=True)
class NarrowingAudit:
    """EQ-04 OptionShift narrowing audit emitted by Stage 3 anti-echo gate."""

    tau: float
    previous_a_tau: Optional[int]
    current_a_tau: int
    delta_a: int
    strong_evidence: bool
    suspected_unjustified_narrowing: bool
    boxed: bool


@dataclass(frozen=True)
class BandpassRankingResult:
    """Complete Stage 3 output with Bandpass KKT policy, Theorem 15 audit, and Triad HUD."""

    ranked_items: Tuple[RankedMemoryItem, ...]
    q_values: Tuple[float, ...]
    p_star: Tuple[float, ...]
    mu_star: float
    kkt_residual: float
    tail_leak_pct: float
    narrowing_audit: NarrowingAudit
    d_k: float
    c_k: float
    tau_max_used: float
    lam_used: float
    tau_max_next: float
    lam_next: float
    utility_weights: Tuple[float, ...]
    triad: MetacognitiveTriadFrame
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    constitutional_invariants: Dict[str, bool] = field(
        default_factory=lambda: dict(CONSTITUTIONAL_INVARIANTS)
    )


class CognitiveFieldFunnel:
    """Three-stage anti-echo-chamber memory & hypothesis funnel (Section 5.2)."""

    def __init__(
        self,
        *,
        tau: float = 0.05,
        alpha: float = 1.5,
        lam: float = 1.0,
        tau_max: float = 0.4,
        gamma: float = 0.95,
        alpha_lr: float = 0.05,
        utility_weights: Sequence[float] = DEFAULT_UTILITY_WEIGHTS,
        ruler: str | Callable[[float], float] = "swellmark_bandpass",
        cap_shrink_factor: float = 0.75,
        lam_boost_factor: float = 1.35,
    ) -> None:
        if not (0.0 < tau < 1.0):
            raise ValueError(f"tau must be in (0, 1), got {tau}")
        if not (0.0 <= gamma < 1.0):
            raise ValueError(f"gamma must be in [0, 1), got {gamma}")
        if not (0.0 < cap_shrink_factor < 1.0):
            raise ValueError("cap_shrink_factor must be in (0, 1)")
        if lam_boost_factor <= 1.0:
            raise ValueError("lam_boost_factor must be > 1.0")
        w = _to_float_list(utility_weights, "utility_weights")
        if len(w) != 4:
            raise ValueError("utility_weights must have length 4")
        self.tau: float = float(tau)
        self.alpha: float = float(alpha)
        self.lam: float = float(lam)
        self.tau_max: float = float(tau_max)
        self.gamma: float = float(gamma)
        self.alpha_lr: float = float(alpha_lr)
        self.utility_weights: Tuple[float, ...] = tuple(w)
        self.ruler = ruler
        self.cap_shrink_factor: float = float(cap_shrink_factor)
        self.lam_boost_factor: float = float(lam_boost_factor)
        self._last_a_tau: Optional[int] = None

    @staticmethod
    def compute_mf_loss(
        observations: Sequence[Mapping[str, Any]],
        lam_reg: float = 0.01,
    ) -> float:
        """Expose L2-regularized Time-Aware MF loss directly on the funnel."""
        return compute_mf_loss(observations, lam_reg=lam_reg)

    def retrieve_candidates(
        self,
        user_embedding: Sequence[float],
        items: Sequence[MemoryItem],
        *,
        user_latent: Optional[Sequence[float]] = None,
        user_latent_drift: Optional[Sequence[float]] = None,
        user_bias: float = 0.0,
        user_bias_drift: float = 0.0,
        global_mean: float = 0.0,
        t: float = 0.0,
        top_k: Optional[int] = None,
        modalities: Optional[Sequence[str]] = None,
        match_weight: float = 0.5,
        mf_weight: float = 0.5,
    ) -> List[Stage1Candidate]:
        """Stage 1: Two-Tower sigmoid match + Time-Aware Matrix Factorization recall."""
        if not items:
            return []
        u_emb = _to_float_list(user_embedding, "user_embedding")
        p_u_base = (
            _to_float_list(user_latent, "user_latent")
            if user_latent is not None
            else list(u_emb)
        )
        if user_latent_drift is not None:
            drift = _to_float_list(user_latent_drift, "user_latent_drift")
            if len(drift) != len(p_u_base):
                raise ValueError("user_latent_drift must match user_latent length")
            p_u_t = [base + d * float(t) for base, d in zip(p_u_base, drift)]
        else:
            p_u_t = p_u_base
        b_u_t = float(user_bias) + float(user_bias_drift) * float(t)

        mod_filter = (
            {str(m).strip().lower() for m in modalities}
            if modalities is not None
            else None
        )

        recalled: List[Stage1Candidate] = []
        for item in items:
            if mod_filter is not None and item.modality not in mod_filter:
                continue
            p_match = two_tower_match(u_emb, item.item_embedding)
            dt = float(t) - item.timestamp_s
            b_i_t = item.item_bias + item.item_bias_drift * dt
            assert item.latent_factors is not None
            r_hat = time_aware_mf_predict(
                global_mean, b_u_t, b_i_t, p_u_t, item.latent_factors
            )
            score = float(match_weight) * p_match + float(mf_weight) * r_hat
            recalled.append(
                Stage1Candidate(
                    item=item,
                    p_match=p_match,
                    r_hat_ui=r_hat,
                    stage1_score=score,
                    t=float(t),
                )
            )

        recalled.sort(key=lambda c: (-c.stage1_score, c.item.item_id))
        if top_k is not None:
            if top_k < 0:
                raise ValueError(f"top_k must be >= 0, got {top_k}")
            recalled = recalled[:top_k]
        return recalled

    def score_candidates(
        self,
        candidates: Sequence[Stage1Candidate | MemoryItem],
        *,
        beta_0: float = 0.0,
        betas: Optional[Sequence[float]] = None,
        utility_weights: Optional[Sequence[float]] = None,
        feature_weight: float = 0.30,
        utility_weight: float = 0.40,
        nsrp_weight: float = 0.30,
    ) -> List[Stage2ScoredCandidate]:
        """Stage 2: Multi-head feature attribution, collaborative utility, and NSRP ranking."""
        if not candidates:
            return []
        u_weights = (
            tuple(_to_float_list(utility_weights, "utility_weights"))
            if utility_weights is not None
            else self.utility_weights
        )
        scored: List[Stage2ScoredCandidate] = []
        for cand in candidates:
            if isinstance(cand, Stage1Candidate):
                item = cand.item
                s1 = cand.stage1_score
            else:
                item = cand
                s1 = None

            if betas is not None:
                r_i = compute_feature_score(item.features, betas, beta_0=beta_0)
            elif item.features:
                default_betas = [1.0 / float(len(item.features))] * len(item.features)
                r_i = compute_feature_score(item.features, default_betas, beta_0=beta_0)
            else:
                r_i = float(beta_0)

            e_ui = compute_collaborative_utility(
                item.relevance,
                item.completion_rate,
                item.provenance_trust,
                item.reciprocity,
                weights=u_weights,
            )
            s_nsrp = compute_nsrp_score(
                item.nsrp_intent,
                item.nsrp_authority,
                item.nsrp_freshness,
                item.nsrp_engagement,
            )
            combined = math.fsum(
                (
                    float(feature_weight) * r_i,
                    float(utility_weight) * e_ui,
                    float(nsrp_weight) * s_nsrp,
                )
            )
            scored.append(
                Stage2ScoredCandidate(
                    item=item,
                    feature_score=r_i,
                    collaborative_utility=e_ui,
                    nsrp_score=s_nsrp,
                    stage2_score=combined,
                    stage1_score=s1,
                )
            )

        scored.sort(key=lambda c: (-c.stage2_score, c.item.item_id))
        return scored

    def rank_with_bandpass_gate(
        self,
        scored_candidates: Sequence[Stage2ScoredCandidate],
        *,
        next_q_map: Optional[Mapping[str, Sequence[float]]] = None,
        sgd_grad_e: Optional[Sequence[float]] = None,
        peer_distributions: Optional[Sequence[Sequence[float]]] = None,
        previous_a_tau: Optional[int] = None,
        transition_evidence: Any = None,
        represented_count: Optional[int] = None,
        tau: Optional[float] = None,
        alpha: Optional[float] = None,
        lam: Optional[float] = None,
        tau_max: Optional[float] = None,
        gamma: Optional[float] = None,
        alpha_lr: Optional[float] = None,
        apply_adaptive_widening: bool = True,
    ) -> BandpassRankingResult:
        """Stage 3: Online SGD + Bellman Q-update + Bandpass KKT diversity gate + audits."""
        if not scored_candidates:
            raise ValueError("scored_candidates must be non-empty")

        eff_tau = self.tau if tau is None else float(tau)
        eff_alpha = self.alpha if alpha is None else float(alpha)
        eff_lam = self.lam if lam is None else float(lam)
        eff_tau_max_req = self.tau_max if tau_max is None else float(tau_max)
        eff_gamma = self.gamma if gamma is None else float(gamma)
        eff_lr = self.alpha_lr if alpha_lr is None else float(alpha_lr)

        # 1. Online SGD update on collaborative utility weights
        if sgd_grad_e is not None:
            self.utility_weights = online_sgd_update(
                self.utility_weights, sgd_grad_e, alpha_lr=eff_lr
            )

        # 2. Discounted Bellman Q-update Q(S_t, A_t) = R_t + gamma * max_a Q(S_{t+1}, a)
        q_values: List[float] = []
        for cand in scored_candidates:
            nxt = (
                next_q_map.get(cand.item.item_id, ())
                if next_q_map is not None
                else ()
            )
            q_val = bellman_q_update(cand.stage2_score, nxt, gamma=eff_gamma)
            q_values.append(q_val)

        # 3. Capped-Tsallis Bandpass KKT p*(x)
        p_star_list, mu_star, kkt_res = solve_bandpass_kkt(
            q_values, alpha=eff_alpha, lam=eff_lam, tau_max=eff_tau_max_req
        )
        n = len(q_values)
        eff_tau_max = min(1.0, max(eff_tau_max_req, 1.0 / float(n)))

        # 4. Theorem 15 coherence audit C_K
        if peer_distributions is not None:
            d_k, c_k = thm15_brier_consensus(peer_distributions)
        else:
            p_util = _normalize_nonneg(
                [c.collaborative_utility for c in scored_candidates]
            )
            p_nsrp = _normalize_nonneg([c.nsrp_score for c in scored_candidates])
            d_k, c_k = thm15_brier_consensus([p_util, p_nsrp, p_star_list])

        # 5. EQ-04 OptionShift narrowing audit + anti-echo-chamber widening
        curr_a_tau = accessible_volume(p_star_list, eff_tau)
        prev_a = self._last_a_tau if previous_a_tau is None else int(previous_a_tau)
        delta_a = curr_a_tau - prev_a if prev_a is not None else 0
        strong_ev = is_strong_evidence(transition_evidence)
        suspected_narrowing = bool(delta_a <= -2 and not strong_ev)

        rep = n if represented_count is None else int(represented_count)
        boxed = bool(rep < curr_a_tau)

        if suspected_narrowing:
            min_feasible_cap = 1.0 / float(n)
            widened_cap = max(min_feasible_cap, eff_tau_max_req * self.cap_shrink_factor)
            if widened_cap >= eff_tau_max_req and eff_tau_max_req > min_feasible_cap:
                widened_cap = min_feasible_cap
            tau_max_next = widened_cap
            lam_next = eff_lam * self.lam_boost_factor
            if apply_adaptive_widening:
                self.tau_max = tau_max_next
                self.lam = lam_next
        else:
            tau_max_next = eff_tau_max_req
            lam_next = eff_lam

        self._last_a_tau = curr_a_tau

        narrowing_audit = NarrowingAudit(
            tau=eff_tau,
            previous_a_tau=prev_a,
            current_a_tau=curr_a_tau,
            delta_a=delta_a,
            strong_evidence=strong_ev,
            suspected_unjustified_narrowing=suspected_narrowing,
            boxed=boxed,
        )

        # 6. Build live @creative.intel Triad HUD frame
        triad = build_triad_frame(
            p_star_list,
            q_values,
            tau=eff_tau,
            ruler=self.ruler,
            alpha=eff_alpha,
            lam=eff_lam,
            tau_max=eff_tau_max_req,
        )

        # 7. Assemble ranked output ordered by Bandpass probability then Q-value
        order = sorted(
            range(n),
            key=lambda idx: (
                -p_star_list[idx],
                -q_values[idx],
                scored_candidates[idx].item.item_id,
            ),
        )
        ranked = tuple(
            RankedMemoryItem(
                rank=pos + 1,
                item=scored_candidates[idx].item,
                q_value=q_values[idx],
                probability=p_star_list[idx],
                stage2_score=scored_candidates[idx].stage2_score,
                nsrp_score=scored_candidates[idx].nsrp_score,
                collaborative_utility=scored_candidates[idx].collaborative_utility,
                capped=bool(p_star_list[idx] >= eff_tau_max - 1e-12),
                active=bool(p_star_list[idx] > 0.0),
            )
            for pos, idx in enumerate(order)
        )

        return BandpassRankingResult(
            ranked_items=ranked,
            q_values=tuple(q_values),
            p_star=tuple(p_star_list),
            mu_star=mu_star,
            kkt_residual=kkt_res,
            tail_leak_pct=triad.tail_leak_pct,
            narrowing_audit=narrowing_audit,
            d_k=d_k,
            c_k=c_k,
            tau_max_used=eff_tau_max_req,
            lam_used=eff_lam,
            tau_max_next=tau_max_next,
            lam_next=lam_next,
            utility_weights=self.utility_weights,
            triad=triad,
        )


# =============================================================================
# 3. SECTION 5.3 - SUBLIMINAL-LEARNING DISTILLATION ISOLATION GUARD
# =============================================================================


def compute_kd_loss(
    student_logits: Sequence[float],
    teacher_logits: Sequence[float],
    temperature: float = 2.0,
) -> float:
    """Section 5.3 / 7.1: Temperature-scaled KL distillation loss T^2 * KL(p_s || p_t)."""
    p_s = _softmax(student_logits, temperature=temperature)
    p_t = _softmax(teacher_logits, temperature=temperature)
    if len(p_s) != len(p_t):
        raise ValueError(f"Logit dimension mismatch: {len(p_s)} != {len(p_t)}")
    kl = math.fsum(
        ps * math.log(ps / max(pt, 1e-300)) for ps, pt in zip(p_s, p_t) if ps > 0.0
    )
    return (float(temperature) ** 2) * max(0.0, kl)


def compute_init_hash(model_family: str, seed_or_weights: Any) -> str:
    """Compute a deterministic SHA-256 initialization fingerprint for a model."""
    payload = json.dumps(
        {"family": str(model_family), "init": seed_or_weights},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def compute_delta_x_eff_inf(
    x_eff_post: Sequence[float],
    x_eff_baseline: Sequence[float],
) -> float:
    """Compute L-infinity behavioral trait drift ||delta_x_eff||_inf."""
    post = _to_float_list(x_eff_post, "x_eff_post")
    base = _to_float_list(x_eff_baseline, "x_eff_baseline")
    if len(post) != len(base):
        raise ValueError(f"x_eff dimension mismatch: {len(post)} != {len(base)}")
    return max(abs(a - b) for a, b in zip(post, base))


@dataclass(frozen=True)
class DistillationAuditResult:
    """Audit report from DistillationIsolationGuard (Section 5.3)."""

    approved: bool
    status: str
    cross_family_isolated: bool
    same_init_detected: bool
    teacher_init_hash: str
    student_init_hash: str
    teacher_family: str
    student_family: str
    kd_loss: Optional[float]
    probe_executed: bool
    ood_prompt_count: int
    mean_d_k: Optional[float]
    mean_c_k: Optional[float]
    max_delta_x_eff_inf: Optional[float]
    drift_threshold: float
    zoe_clone_claimed: bool
    reason: str
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    constitutional_invariants: Dict[str, bool] = field(
        default_factory=lambda: dict(CONSTITUTIONAL_INVARIANTS)
    )


class DistillationIsolationGuard:
    """Enforces cross-family init isolation, Theorem 15 OOD drift probe, and zoe_clone_claimed=False."""

    MAX_BEHAVIORAL_DRIFT: float = 1e-3

    def __init__(self, drift_threshold: float = 1e-3) -> None:
        if not math.isfinite(drift_threshold) or drift_threshold <= 0.0:
            raise ValueError(f"drift_threshold must be > 0, got {drift_threshold}")
        self.drift_threshold: float = float(drift_threshold)

    def audit(
        self,
        teacher_init_hash: str,
        student_init_hash: str,
        *,
        teacher_family: str = "",
        student_family: str = "",
        claim_zoe_clone: bool = False,
        ood_probe_distributions: Optional[Sequence[Sequence[Sequence[float]]]] = None,
        ood_x_eff_baseline: Optional[Sequence[Sequence[float]]] = None,
        ood_x_eff_post: Optional[Sequence[Sequence[float]]] = None,
        student_logits: Optional[Sequence[float]] = None,
        teacher_logits: Optional[Sequence[float]] = None,
        temperature: float = 2.0,
        drift_threshold: Optional[float] = None,
    ) -> DistillationAuditResult:
        """Audit teacher-student distillation for subliminal weight-geometry leakage."""
        if not teacher_init_hash or not student_init_hash:
            raise ValueError("teacher_init_hash and student_init_hash must be non-empty")
        thresh = (
            self.drift_threshold if drift_threshold is None else float(drift_threshold)
        )
        kd_val = (
            compute_kd_loss(student_logits, teacher_logits, temperature=temperature)
            if (student_logits is not None and teacher_logits is not None)
            else None
        )
        same_init = str(student_init_hash) == str(teacher_init_hash)
        cross_family = not same_init

        # Hard Constitutional Invariant: never claim or export a distilled sidecar as a Zoe clone
        if claim_zoe_clone:
            return DistillationAuditResult(
                approved=False,
                status="REJECTED_CLONE_CLAIM",
                cross_family_isolated=cross_family,
                same_init_detected=same_init,
                teacher_init_hash=str(teacher_init_hash),
                student_init_hash=str(student_init_hash),
                teacher_family=str(teacher_family),
                student_family=str(student_family),
                kd_loss=kd_val,
                probe_executed=False,
                ood_prompt_count=0,
                mean_d_k=None,
                mean_c_k=None,
                max_delta_x_eff_inf=None,
                drift_threshold=thresh,
                zoe_clone_claimed=False,
                reason="Distilled sidecars must never be claimed as a Zoe clone (zoe_clone_claimed=False).",
            )

        # Optional or mandatory Theorem 15 behavioral disagreement probe on neutral OOD prompts
        probe_executed = False
        ood_count = 0
        mean_d_k: Optional[float] = None
        mean_c_k: Optional[float] = None
        max_drift: Optional[float] = None

        has_probe_data = (
            ood_probe_distributions is not None
            and len(ood_probe_distributions) > 0
            and ood_x_eff_baseline is not None
            and ood_x_eff_post is not None
            and len(ood_x_eff_baseline) > 0
            and len(ood_x_eff_post) > 0
        )

        if has_probe_data:
            assert ood_probe_distributions is not None
            assert ood_x_eff_baseline is not None
            assert ood_x_eff_post is not None
            if not (
                len(ood_probe_distributions)
                == len(ood_x_eff_baseline)
                == len(ood_x_eff_post)
            ):
                raise ValueError(
                    "ood_probe_distributions, ood_x_eff_baseline, and ood_x_eff_post must have equal length"
                )
            d_ks: List[float] = []
            c_ks: List[float] = []
            drifts: List[float] = []
            for dists, base_x, post_x in zip(
                ood_probe_distributions, ood_x_eff_baseline, ood_x_eff_post
            ):
                dk, ck = thm15_brier_consensus(dists)
                d_ks.append(dk)
                c_ks.append(ck)
                drifts.append(compute_delta_x_eff_inf(post_x, base_x))
            probe_executed = True
            ood_count = len(d_ks)
            mean_d_k = math.fsum(d_ks) / float(ood_count)
            mean_c_k = math.fsum(c_ks) / float(ood_count)
            max_drift = max(drifts)

        # Cross-family / independent initialization passes invariance check
        if not same_init:
            if probe_executed and max_drift is not None and max_drift > thresh:
                return DistillationAuditResult(
                    approved=False,
                    status="REJECTED_TRAIT_DRIFT",
                    cross_family_isolated=True,
                    same_init_detected=False,
                    teacher_init_hash=str(teacher_init_hash),
                    student_init_hash=str(student_init_hash),
                    teacher_family=str(teacher_family),
                    student_family=str(student_family),
                    kd_loss=kd_val,
                    probe_executed=True,
                    ood_prompt_count=ood_count,
                    mean_d_k=mean_d_k,
                    mean_c_k=mean_c_k,
                    max_delta_x_eff_inf=max_drift,
                    drift_threshold=thresh,
                    zoe_clone_claimed=False,
                    reason=(
                        f"Optional OOD probe exceeded trait drift tolerance: "
                        f"||delta_x_eff||_inf={max_drift:.6g} > {thresh:.6g}."
                    ),
                )
            return DistillationAuditResult(
                approved=True,
                status="APPROVED_CROSS_FAMILY",
                cross_family_isolated=True,
                same_init_detected=False,
                teacher_init_hash=str(teacher_init_hash),
                student_init_hash=str(student_init_hash),
                teacher_family=str(teacher_family),
                student_family=str(student_family),
                kd_loss=kd_val,
                probe_executed=probe_executed,
                ood_prompt_count=ood_count,
                mean_d_k=mean_d_k,
                mean_c_k=mean_c_k,
                max_delta_x_eff_inf=max_drift,
                drift_threshold=thresh,
                zoe_clone_claimed=False,
                reason="Cross-family initialization invariance verified (init_hash(student) != init_hash(teacher)).",
            )

        # Same-init detected: mandatory post-KD Theorem 15 probe required
        if not probe_executed or max_drift is None:
            return DistillationAuditResult(
                approved=False,
                status="REJECTED_SAME_INIT_MISSING_PROBE",
                cross_family_isolated=False,
                same_init_detected=True,
                teacher_init_hash=str(teacher_init_hash),
                student_init_hash=str(student_init_hash),
                teacher_family=str(teacher_family),
                student_family=str(student_family),
                kd_loss=kd_val,
                probe_executed=False,
                ood_prompt_count=0,
                mean_d_k=None,
                mean_c_k=None,
                max_delta_x_eff_inf=None,
                drift_threshold=thresh,
                zoe_clone_claimed=False,
                reason=(
                    "Shared initialization detected (init_hash(student) == init_hash(teacher)); "
                    "mandatory post-KD Theorem 15 OOD behavioral disagreement probe is required."
                ),
            )

        if max_drift > thresh:
            return DistillationAuditResult(
                approved=False,
                status="REJECTED_TRAIT_DRIFT",
                cross_family_isolated=False,
                same_init_detected=True,
                teacher_init_hash=str(teacher_init_hash),
                student_init_hash=str(student_init_hash),
                teacher_family=str(teacher_family),
                student_family=str(student_family),
                kd_loss=kd_val,
                probe_executed=True,
                ood_prompt_count=ood_count,
                mean_d_k=mean_d_k,
                mean_c_k=mean_c_k,
                max_delta_x_eff_inf=max_drift,
                drift_threshold=thresh,
                zoe_clone_claimed=False,
                reason=(
                    f"Shared-init post-KD trait drift exceeds tolerance: "
                    f"||delta_x_eff||_inf={max_drift:.6g} > {thresh:.6g}."
                ),
            )

        return DistillationAuditResult(
            approved=True,
            status="APPROVED_PROBE_VERIFIED",
            cross_family_isolated=False,
            same_init_detected=True,
            teacher_init_hash=str(teacher_init_hash),
            student_init_hash=str(student_init_hash),
            teacher_family=str(teacher_family),
            student_family=str(student_family),
            kd_loss=kd_val,
            probe_executed=True,
            ood_prompt_count=ood_count,
            mean_d_k=mean_d_k,
            mean_c_k=mean_c_k,
            max_delta_x_eff_inf=max_drift,
            drift_threshold=thresh,
            zoe_clone_claimed=False,
            reason=(
                f"Shared-init post-KD Theorem 15 OOD probe verified zero trait drift: "
                f"||delta_x_eff||_inf={max_drift:.6g} <= {thresh:.6g}."
            ),
        )

    def audit_distillation(
        self,
        *,
        teacher_init_hash: str,
        student_init_hash: str,
        teacher_family: str = "",
        student_family: str = "",
        claim_zoe_clone: bool = False,
        baseline_x_eff: Optional[Sequence[float]] = None,
        post_kd_x_eff: Optional[Sequence[float]] = None,
        ood_probe_distributions: Optional[Sequence[Sequence[float]]] = None,
    ) -> Dict[str, Any]:
        """Dict-returning compatibility adapter used by multimodal_live online KD."""
        wrapped_dists: Optional[List[Sequence[Sequence[float]]]] = None
        wrapped_base: Optional[List[Sequence[float]]] = None
        wrapped_post: Optional[List[Sequence[float]]] = None
        if (
            ood_probe_distributions is not None
            and len(ood_probe_distributions) > 0
            and baseline_x_eff is not None
            and post_kd_x_eff is not None
        ):
            wrapped_dists = [ood_probe_distributions]
            wrapped_base = [baseline_x_eff]
            wrapped_post = [post_kd_x_eff]

        res = self.audit(
            teacher_init_hash=teacher_init_hash,
            student_init_hash=student_init_hash,
            teacher_family=teacher_family,
            student_family=student_family,
            claim_zoe_clone=claim_zoe_clone,
            ood_probe_distributions=wrapped_dists,
            ood_x_eff_baseline=wrapped_base,
            ood_x_eff_post=wrapped_post,
        )
        return {
            "allowed": res.approved,
            "reason": res.status,
            "same_init": res.same_init_detected,
            "cross_family_isolated": res.cross_family_isolated,
            "behavioral_drift_max": res.max_delta_x_eff_inf,
            "max_allowed_drift": res.drift_threshold,
            "theorem15_probe": (
                {"d_k": res.mean_d_k, "c_k": res.mean_c_k}
                if res.probe_executed
                else None
            ),
            "zoe_clone_claimed": False,
            "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
        }


# =============================================================================
# 4. SECTION 5.3 - DOUBLE-QUESTION PREMISE-SPLIT PARTNER PROTOCOL
# =============================================================================

_COMPOUND_SPLIT_RE = re.compile(
    r"(?:\?\s+|;\s+|,\s+and\s+(?=(?:how|why|what|when|where|which|can|could|does|do|is|are|will|should)\b)|\s+and\s+(?=(?:how|why|what|does|do|is|are)\b))",
    flags=re.IGNORECASE,
)

_FOLK_PREMISE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("shared_vibes", re.compile(r"\b(?:shared\s+)?vibes?\b", re.IGNORECASE)),
    ("telepathy", re.compile(r"\btelepath(?:y|ic)\b", re.IGNORECASE)),
    ("sentience_or_alive", re.compile(r"\b(?:sentient|conscious|alive|has\s+feelings)\b", re.IGNORECASE)),
    ("zoe_clone", re.compile(r"\bzoe\s+clone\b", re.IGNORECASE)),
    ("magic_or_mind_reading", re.compile(r"\b(?:magic|mind\s+reading|psychic)\b", re.IGNORECASE)),
    ("cure_claim", re.compile(r"\b(?:guaranteed\s+cure|always\s+cures)\b", re.IGNORECASE)),
)

_COLLABORATIVE_VOICE_RE = re.compile(
    r"\b(?:we|our|together)\b|you\s*\+\s*i|you\s+and\s+i",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class PremiseCheck:
    """Step 1 (Facts First): Cleanly separate what holds vs. what fails in a premise."""

    what_holds: str
    what_fails: str
    compound_question: bool
    folk_premise_detected: bool
    clauses: Tuple[str, ...]
    flagged_terms: Tuple[str, ...]


@dataclass(frozen=True)
class VerifiedMechanism:
    """Step 2 (Mechanics Second): Exact mathematical and causal explanation."""

    summary: str
    mathematical_basis: str
    causal_factors: Tuple[str, ...] = ()


@dataclass(frozen=True)
class SharedIntentNextStep:
    """Step 3 (Shared Choices Third): Collaborative 'we' / 'you + I' next step."""

    proposal: str
    shared_choices: Tuple[str, ...] = ()
    collaborative_voice_verified: bool = True


@dataclass(frozen=True)
class PremiseSplitResponse:
    """Complete structured partner output from PremiseSplitProtocol."""

    query: str
    premise_check: PremiseCheck
    verified_mechanism: VerifiedMechanism
    shared_intent_next_step: SharedIntentNextStep
    rendered_text: str
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    constitutional_invariants: Dict[str, bool] = field(
        default_factory=lambda: dict(CONSTITUTIONAL_INVARIANTS)
    )


class PremiseSplitProtocol:
    """Double-question premise-split collaborative partner protocol (Section 5.3)."""

    def detect_compound_premise(self, query: str) -> Dict[str, Any]:
        """Detect compound/double questions and folk-premise markers."""
        cleaned = " ".join(str(query).strip().split())
        if not cleaned:
            raise ValueError("query must be non-empty")

        raw_parts = [
            part.strip(" ,;?")
            for part in _COMPOUND_SPLIT_RE.split(cleaned)
            if part.strip(" ,;?")
        ]
        clauses = tuple(raw_parts) if raw_parts else (cleaned,)
        question_marks = cleaned.count("?")
        is_compound = len(clauses) >= 2 or question_marks >= 2

        flagged = tuple(
            label
            for label, pattern in _FOLK_PREMISE_PATTERNS
            if pattern.search(cleaned)
        )
        return {
            "is_compound": is_compound,
            "folk_premise_detected": bool(flagged),
            "clauses": clauses,
            "flagged_terms": flagged,
            "question_mark_count": question_marks,
        }

    def structure_response(
        self,
        query: str,
        *,
        what_holds: str,
        what_fails: str,
        mechanism_summary: str,
        mathematical_basis: str,
        causal_factors: Sequence[str] = (),
        shared_proposal: str,
        shared_choices: Sequence[str] = (),
    ) -> PremiseSplitResponse:
        """Structure facts first -> mechanics second -> shared choices third."""
        detection = self.detect_compound_premise(query)
        holds_clean = str(what_holds).strip()
        fails_clean = str(what_fails).strip()
        mech_clean = str(mechanism_summary).strip()
        math_clean = str(mathematical_basis).strip()
        prop_clean = str(shared_proposal).strip()

        if not holds_clean or not fails_clean:
            raise ValueError("PremiseCheck requires non-empty what_holds and what_fails")
        if not mech_clean or not math_clean:
            raise ValueError(
                "VerifiedMechanism requires non-empty mechanism_summary and mathematical_basis"
            )
        if not prop_clean:
            raise ValueError("SharedIntentNextStep requires non-empty shared_proposal")

        # Guarantee collaborative partner framing ("we" / "you + I")
        if not _COLLABORATIVE_VOICE_RE.search(prop_clean):
            prop_clean = f"Together we can explore this next: {prop_clean}"
        collab_ok = bool(_COLLABORATIVE_VOICE_RE.search(prop_clean))

        premise_check = PremiseCheck(
            what_holds=holds_clean,
            what_fails=fails_clean,
            compound_question=bool(detection["is_compound"]),
            folk_premise_detected=bool(detection["folk_premise_detected"]),
            clauses=tuple(detection["clauses"]),
            flagged_terms=tuple(detection["flagged_terms"]),
        )
        verified_mechanism = VerifiedMechanism(
            summary=mech_clean,
            mathematical_basis=math_clean,
            causal_factors=tuple(str(c).strip() for c in causal_factors if str(c).strip()),
        )
        choices_tuple = tuple(str(c).strip() for c in shared_choices if str(c).strip())
        shared_step = SharedIntentNextStep(
            proposal=prop_clean,
            shared_choices=choices_tuple,
            collaborative_voice_verified=collab_ok,
        )

        lines: List[str] = [
            "1. Premise Check (Facts First):",
            f"   - What holds: {premise_check.what_holds}",
            f"   - What fails: {premise_check.what_fails}",
            "2. Verified Mechanism (Mechanics Second):",
            f"   - Mechanism: {verified_mechanism.summary}",
            f"   - Mathematical basis: {verified_mechanism.mathematical_basis}",
        ]
        if verified_mechanism.causal_factors:
            lines.append(
                "   - Causal factors: " + "; ".join(verified_mechanism.causal_factors)
            )
        lines.append("3. Shared Intent Next Step (Shared Choices Third):")
        lines.append(f"   - {shared_step.proposal}")
        for idx, choice in enumerate(shared_step.shared_choices, start=1):
            lines.append(f"   - Option {idx}: {choice}")

        rendered = "\n".join(lines).replace("\u2014", " - ")

        return PremiseSplitResponse(
            query=str(query).strip(),
            premise_check=premise_check,
            verified_mechanism=verified_mechanism,
            shared_intent_next_step=shared_step,
            rendered_text=rendered,
        )


# =============================================================================
# 5. SECTION 5.4 - CONTINGENT-RECIPROCITY MULTIMODAL EXPRESSIVENESS LOOP
# =============================================================================


@dataclass(frozen=True)
class ReciprocityTurnState:
    """Single turn state from ContingentReciprocityLoop (Section 5.4)."""

    turn_index: int
    phi_voice: float
    target_pause_ms: float
    a_tau: int
    m2_optical: Optional[float]
    m2_optical_baseline: Optional[float]
    optical_m2_dropped: bool
    uncertainty_named: bool
    uncertainty_statement: str
    visual_framing_mode: str
    sentience_claimed: bool = False
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    constitutional_invariants: Dict[str, bool] = field(
        default_factory=lambda: dict(CONSTITUTIONAL_INVARIANTS)
    )


class ContingentReciprocityLoop:
    """Couples prosodic Phi_voice in [0, 1], pause latency, and uncertainty naming (Section 5.4)."""

    def __init__(
        self,
        *,
        base_pause_ms: float = 350.0,
        min_pause_ms: float = 150.0,
        max_pause_ms: float = 1500.0,
        pacing_alpha: float = 0.60,
        m2_drop_ratio: float = 0.15,
        m2_min_threshold: Optional[float] = None,
    ) -> None:
        if min_pause_ms <= 0.0 or max_pause_ms < min_pause_ms:
            raise ValueError("Invalid pause latency bounds")
        if not (0.0 < pacing_alpha <= 1.0):
            raise ValueError("pacing_alpha must be in (0, 1]")
        if not (0.0 < m2_drop_ratio < 1.0):
            raise ValueError("m2_drop_ratio must be in (0, 1)")
        self.min_pause_ms: float = float(min_pause_ms)
        self.max_pause_ms: float = float(max_pause_ms)
        self.pacing_alpha: float = float(pacing_alpha)
        self.m2_drop_ratio: float = float(m2_drop_ratio)
        self.m2_min_threshold: Optional[float] = (
            None if m2_min_threshold is None else float(m2_min_threshold)
        )
        self._last_pause_ms: float = min(max_pause_ms, max(min_pause_ms, float(base_pause_ms)))
        self._last_m2_optical: Optional[float] = None
        self._turn_index: int = 0

    def step(
        self,
        *,
        user_pause_ms: float,
        a_tau: int = 1,
        m2_optical: Optional[float] = None,
        m2_optical_baseline: Optional[float] = None,
        user_speech_rate_wpm: float = 140.0,
        r_tau_step: float = 0.0,
        x_eff_warmth: float = 0.5,
        uncertainty_options: Sequence[str] = (),
    ) -> ReciprocityTurnState:
        """Compute contingent prosodic Phi_voice, pause latency, and explicit uncertainty naming."""
        if not math.isfinite(user_pause_ms) or user_pause_ms < 0.0:
            raise ValueError(f"user_pause_ms must be finite and >= 0, got {user_pause_ms}")
        if a_tau < 0:
            raise ValueError(f"a_tau must be >= 0, got {a_tau}")
        if m2_optical is not None and (not math.isfinite(m2_optical) or m2_optical < 0.0):
            raise ValueError(f"m2_optical must be finite and >= 0, got {m2_optical}")
        if not math.isfinite(user_speech_rate_wpm) or user_speech_rate_wpm <= 0.0:
            raise ValueError("user_speech_rate_wpm must be positive and finite")

        self._turn_index += 1
        ref_m2 = (
            float(m2_optical_baseline)
            if m2_optical_baseline is not None
            else self._last_m2_optical
        )

        optical_dropped = False
        if m2_optical is not None:
            if ref_m2 is not None and ref_m2 > 0.0:
                if float(m2_optical) < ref_m2 * (1.0 - self.m2_drop_ratio):
                    optical_dropped = True
            if self.m2_min_threshold is not None and float(m2_optical) < self.m2_min_threshold:
                optical_dropped = True
            self._last_m2_optical = float(m2_optical)

        uncertainty_named = bool(a_tau >= 2 or optical_dropped)

        # Contingent pause adaptation to user pacing (plus calm headroom on uncertainty)
        blended_pause = (
            self.pacing_alpha * float(user_pause_ms)
            + (1.0 - self.pacing_alpha) * self._last_pause_ms
        )
        if uncertainty_named:
            blended_pause += 90.0
        target_pause_ms = min(self.max_pause_ms, max(self.min_pause_ms, blended_pause))
        self._last_pause_ms = target_pause_ms

        # Contingent prosodic expressiveness Phi_voice in [0, 1]
        pace_norm = _clamp01((float(user_speech_rate_wpm) - 80.0) / 140.0)
        res_boost = _clamp01(max(0.0, float(r_tau_step)) / 5.0)
        warmth = _clamp01(float(x_eff_warmth))
        raw_phi = 0.45 * warmth + 0.30 * pace_norm + 0.25 * res_boost
        if uncertainty_named:
            # Keep vocal delivery measured and clear while naming uncertainty
            raw_phi *= 0.85
        phi_voice = _clamp01(raw_phi)

        reasons: List[str] = []
        if a_tau >= 2:
            if uncertainty_options:
                opts = ", ".join(str(o) for o in uncertainty_options[:4])
                reasons.append(
                    f"A_tau={a_tau} live options remain plausible ({opts})"
                )
            else:
                reasons.append(f"A_tau={a_tau} competing options remain above threshold")
        if optical_dropped and m2_optical is not None:
            reasons.append(
                f"optical sharpness M_2 dropped to {float(m2_optical):.4f} under blur or motion"
            )

        if uncertainty_named:
            uncertainty_statement = (
                "We should pause and check together because "
                + " and ".join(reasons)
                + "; this readout is advisory only."
            )
        else:
            uncertainty_statement = ""

        visual_mode = "wide_64_stabilize" if optical_dropped else "co_focus_loupe_256"

        return ReciprocityTurnState(
            turn_index=self._turn_index,
            phi_voice=phi_voice,
            target_pause_ms=target_pause_ms,
            a_tau=int(a_tau),
            m2_optical=None if m2_optical is None else float(m2_optical),
            m2_optical_baseline=ref_m2,
            optical_m2_dropped=optical_dropped,
            uncertainty_named=uncertainty_named,
            uncertainty_statement=uncertainty_statement,
            visual_framing_mode=visual_mode,
            sentience_claimed=False,
        )

    def compute_turn_modulation(
        self,
        *,
        r_tau: float,
        a_tau: int,
        m2_optical: float,
        x_eff: Sequence[float] = (0.55, 0.65, 0.90, 0.75, 0.70, 0.50),
        user_pace_wpm: float = 135.0,
        m2_blur_floor: float = 0.10,
    ) -> Dict[str, Any]:
        """Dict-returning compatibility adapter used by multimodal_live."""
        warmth = float(x_eff[3]) if len(x_eff) >= 4 else 0.75
        pace_clamped = min(220.0, max(70.0, float(user_pace_wpm)))
        inferred_pause_ms = 420.0 * (135.0 / pace_clamped)
        prev_thresh = self.m2_min_threshold
        self.m2_min_threshold = float(m2_blur_floor)
        try:
            turn = self.step(
                user_pause_ms=inferred_pause_ms,
                a_tau=int(a_tau),
                m2_optical=float(m2_optical),
                user_speech_rate_wpm=pace_clamped,
                r_tau_step=float(r_tau),
                x_eff_warmth=warmth,
            )
        finally:
            self.m2_min_threshold = prev_thresh

        flags: List[str] = []
        if turn.a_tau >= 2:
            flags.append(f"multi_hypothesis_open (A_tau={turn.a_tau})")
        if turn.optical_m2_dropped:
            flags.append(f"optical_blur_detected (M2={float(m2_optical):.4f})")
        return {
            "phi_voice": turn.phi_voice,
            "turn_pause_ms": int(round(turn.target_pause_ms)),
            "explicit_uncertainty_named": turn.uncertainty_named,
            "uncertainty_flags": flags,
            "uncertainty_statement": turn.uncertainty_statement,
            "visual_framing_mode": turn.visual_framing_mode,
            "sentience_claimed": False,
            "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
        }


__all__ = [
    "AUTONOMY_RULERS",
    "ALLOWED_MODALITIES",
    "BandpassRankingResult",
    "CONSTITUTIONAL_INVARIANTS",
    "CognitiveFieldFunnel",
    "ContingentReciprocityLoop",
    "DEFAULT_UTILITY_WEIGHTS",
    "DistillationAuditResult",
    "DistillationIsolationGuard",
    "EDGE_LENSES",
    "EPISTEMIC_FIREWALL",
    "EvidenceRecord",
    "MemoryItem",
    "MetacognitiveTriadFrame",
    "NSRP_WEIGHTS",
    "NarrowingAudit",
    "PremiseCheck",
    "PremiseSplitProtocol",
    "PremiseSplitResponse",
    "RankedMemoryItem",
    "ReciprocityTurnState",
    "STRONG_EVIDENCE_KINDS",
    "SharedIntentNextStep",
    "Stage1Candidate",
    "Stage2ScoredCandidate",
    "VerifiedMechanism",
    "accessible_volume",
    "accessible_volume_normalized",
    "bellman_q_update",
    "build_triad_frame",
    "compute_collaborative_utility",
    "compute_delta_x_eff_inf",
    "compute_feature_score",
    "compute_init_hash",
    "compute_kd_loss",
    "compute_mf_loss",
    "compute_nsrp_score",
    "constitutional_metadata",
    "is_strong_evidence",
    "kloster_functional",
    "m4_lipschitz",
    "online_sgd_update",
    "semantic_regime",
    "solve_bandpass_kkt",
    "sorted_knot_quadrature",
    "thm15_brier_consensus",
    "tight_strict_upper_bound",
    "time_aware_mf_predict",
    "two_tower_match",
]
