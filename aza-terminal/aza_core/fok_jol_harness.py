"""Nuclide Research - Hybrid White-Box + Black-Box Nelson-Narens FOK/JOL Harness.

Target path in Zoe repository:
    components/Zoe-Autonomy/src/zoe_autonomy/fok_jol_harness.py

Mirrorable standalone into `/home/cowboy/zoe-aza/aza-terminal/aza_core/` at
VmRSS <= 45 MiB using pure Python standard library + `math` (zero `torch`,
`triton`, `faiss`, `sklearn`, or mandatory `numpy` imports).

Implements Section 6 (and Section 8.2/8.3 calibration + Theorem 13 routing) of
`ZOE_METACOGNITION_UNIFIED_AGY_HANDOFF.md` for Zoe, ABL\u2200TION, and GEM OS:
  - 6.1 Dual-stage monitoring signals: pre-solve FOK in [0, 1] + post-solve
        (JOL_k in [0, 1], verbalized critique r_k^JOL).
  - 6.2 Calibrated joint retry controller g_m (`CalibratedRetryGate`):
        pure-stdlib Platt/logistic + piecewise-linear isotonic calibrator
        (`fit_isotonic_pava`, `eval_isotonic_knots`) + optional RBF-SVM kernel
        scorer over:
          * white-box 5D vector z_k = (FOK, JOL_k, A_tilde_tau, M4_root, C_K)
          * black-box 3D vector z_k = (FOK, JOL_k, M2_hat_U) when logprobs=None
        with `< 64 KB` SHA-256-verified JSON calibration export/load.
  - 6.3 Two strict information-isolation firewalls:
          * Trace-Free Retry Context `RetryContext` (H_k^reason): STRICTLY
            strips raw chain-of-thought c_i, retaining ONLY (answer, jol, critique).
          * Confidence-Free Forced Index-Selection `AggregationContext` (H_K^agg):
            STRICTLY strips fok and jol, retaining ONLY (cot, answer), and forces
            selection of an existing index k* in {0, ..., K-1} (never fabricating
            a (K+1)-th answer).

Epistemic Firewall Invariant:
    measurement != evidence != belief update != action
"""

from __future__ import annotations

import bisect
from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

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

CALIBRATION_SCHEMA_VERSION: str = "zoe.metacog.calibration.v1"
MAX_CALIBRATION_BYTES: int = 65536  # Strict < 64 KB edge calibration artifact limit

WHITE_BOX_DIM: int = 5  # (FOK, JOL_k, A_tilde_tau, M4_root, C_K)
BLACK_BOX_DIM: int = 3  # (FOK, JOL_k, M2_hat_U)


def constitutional_metadata() -> Dict[str, Any]:
    """Return a fresh copy of the 8 constitutional flags and epistemic firewall."""
    return {
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
    }


# =============================================================================
# 0. PURE-STDLIB METACOGNITION & THEOREM 13 / 15 PRIMITIVES
# =============================================================================


def _to_float_list(values: Sequence[float], name: str = "values") -> List[float]:
    out = [float(v) for v in values]
    if not out:
        raise ValueError(f"{name} must be non-empty")
    if any(not math.isfinite(v) for v in out):
        raise ValueError(f"{name} must contain only finite numbers")
    return out


def _validate_unit(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite float in [0, 1], got {value!r}")
    vf = float(value)
    if not math.isfinite(vf) or not (0.0 <= vf <= 1.0):
        raise ValueError(f"{name} must be finite in [0, 1], got {value!r}")
    return vf


def _sigmoid(x: float) -> float:
    xf = float(x)
    if not math.isfinite(xf):
        raise ValueError(f"sigmoid input must be finite, got {x}")
    if xf >= 0.0:
        return 1.0 / (1.0 + math.exp(-xf))
    ex = math.exp(xf)
    return ex / (1.0 + ex)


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


def m4_lipschitz(p: Sequence[float]) -> float:
    """THM-12: 1-Lipschitz sharpness M_4^(1/4)(p) = ||p||_4."""
    vals = _to_float_list(p, "p")
    return math.pow(math.fsum(v ** 4 for v in vals), 0.25)


def thm15_brier_consensus(
    ps: Sequence[Sequence[float]],
    weights: Optional[Sequence[float]] = None,
) -> Tuple[float, float]:
    """THM-15: Ground-truth-free Brier gain D_K >= 0 and coherence C_K in [0, 1]."""
    if not ps:
        raise ValueError("ps must contain at least one distribution")
    raw_dists = [_to_float_list(pk, "pk") for pk in ps]
    max_n = max(len(d) for d in raw_dists)
    dists = [
        d if len(d) == max_n else d + [0.0] * (max_n - len(d))
        for d in raw_dists
    ]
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
        for j in range(max_n)
    ]
    m2_bar = math.fsum(x * x for x in p_bar)
    m2s = [math.fsum(x * x for x in pk) for pk in dists]
    mean_m2 = math.fsum(wk * mk for wk, mk in zip(w, m2s))
    d_k = math.fsum(
        w[k] * math.fsum((dists[k][j] - p_bar[j]) ** 2 for j in range(max_n))
        for k in range(k_len)
    )
    denom = mean_m2 - 1.0 / float(max_n)
    c_k = (m2_bar - 1.0 / float(max_n)) / denom if denom > 1e-15 else 1.0
    return max(0.0, d_k), min(1.0, max(0.0, c_k))


def collision_ustat(counts: Sequence[int]) -> float:
    """THM-13: Overflow-safe unbiased collision estimator M2_hat_U = sum c_i(c_i-1) / [S(S-1)]."""
    py_counts = [int(c) for c in counts]
    if any(c < 0 for c in py_counts):
        raise ValueError("Histogram counts must be non-negative")
    total_draws = sum(py_counts)
    if total_draws < 2:
        return 0.0
    num = sum(c * (c - 1) for c in py_counts)
    return float(num) / float(total_draws * (total_draws - 1))


def collision_null_variance(support_size: int, draws: int) -> float:
    """THM-13: Exact variance of M2_hat_U under uniform bluff null u_N."""
    if support_size < 2 or draws < 2:
        return 0.0
    return (2.0 * float(support_size - 1)) / (
        float(support_size * support_size) * float(draws * (draws - 1))
    )


def s_min_collision(
    m2: float,
    support_size: int,
    z_alpha: float = 1.96,
) -> Optional[int]:
    """THM-13: Exact quadratic inversion for minimum sample budget S_min(p, z_alpha)."""
    if support_size < 2:
        raise ValueError(f"support_size N must be >= 2, got {support_size}")
    if not math.isfinite(z_alpha) or z_alpha <= 0.0:
        raise ValueError(f"z_alpha must be > 0, got {z_alpha}")
    if not math.isfinite(m2) or m2 <= 1.0 / float(support_size):
        return None
    excess = float(support_size) * float(m2) - 1.0
    disc = 1.0 + (8.0 * float(support_size - 1) * (z_alpha ** 2)) / (excess * excess)
    return max(2, int(math.ceil(0.5 * (1.0 + math.sqrt(disc)))))


def collision_stopping_test(
    counts: Sequence[int],
    support_size: int,
    z_alpha: float = 1.96,
) -> Dict[str, Any]:
    """THM-13: Full black-box sequential stopping test from observed answer histogram."""
    py_counts = [int(c) for c in counts]
    draws = sum(py_counts)
    m2_hat = collision_ustat(py_counts)
    var_null = collision_null_variance(support_size, draws)
    z_score = (
        (m2_hat - 1.0 / float(support_size)) / math.sqrt(var_null)
        if var_null > 0.0
        else 0.0
    )
    s_min_est = s_min_collision(m2_hat, support_size, z_alpha=z_alpha)
    verdict = (
        "DECIDE_SIGNAL" if (draws >= 2 and z_score >= z_alpha) else "CONTINUE_SAMPLING"
    )
    return {
        "draws": draws,
        "support_size": int(support_size),
        "m2_hat_u": m2_hat,
        "null_variance": var_null,
        "z_score": z_score,
        "z_alpha": float(z_alpha),
        "estimated_s_min": s_min_est,
        "verdict": verdict,
    }


# =============================================================================
# 1. SECTION 6.1 & 6.3 - STRICT INFORMATION-ISOLATION FIREWALL CONTEXTS
# =============================================================================


@dataclass(frozen=True)
class SolverOutput:
    """Candidate output emitted by a solver on attempt k."""

    cot: str
    answer: str
    probs: Optional[Tuple[float, ...]] = None

    def __post_init__(self) -> None:
        if not isinstance(self.cot, str):
            raise ValueError("cot must be a string")
        if not isinstance(self.answer, str):
            raise ValueError("answer must be a string")
        if self.probs is not None:
            vals = _to_float_list(self.probs, "probs")
            if any(v < 0.0 for v in vals):
                raise ValueError("probs must be non-negative")
            p_sum = math.fsum(vals)
            if not math.isclose(p_sum, 1.0, rel_tol=0.0, abs_tol=1e-6):
                raise ValueError(f"probs must sum to 1.0 within 1e-6, got {p_sum}")
            object.__setattr__(self, "probs", tuple(vals))


@dataclass(frozen=True)
class AttemptRecord:
    """Full audit record for a single candidate attempt k in {0, ..., K-1}."""

    attempt_index: int
    cot: str
    answer: str
    jol: float
    critique: str
    probs: Optional[Tuple[float, ...]] = None
    a_tilde_tau: Optional[float] = None
    m4_root: Optional[float] = None
    c_k: Optional[float] = None
    m2_hat_u: Optional[float] = None
    s_min_required: Optional[int] = None
    feature_vector: Tuple[float, ...] = ()
    calibrated_prob: Optional[float] = None
    early_exit_decision: int = 0

    def __post_init__(self) -> None:
        if isinstance(self.attempt_index, bool) or not isinstance(self.attempt_index, int) or self.attempt_index < 0:
            raise ValueError(f"attempt_index must be a non-negative int, got {self.attempt_index!r}")
        _validate_unit(self.jol, "jol")
        if self.early_exit_decision not in (0, 1):
            raise ValueError("early_exit_decision must be 0 or 1")

    @property
    def attempt_number(self) -> int:
        return self.attempt_index + 1


@dataclass(frozen=True, slots=True)
class RetryEntry:
    """Firewall 1 element: strictly retains ONLY (answer, jol, critique); raw CoT stripped."""

    answer: str
    jol: float
    critique: str

    def __post_init__(self) -> None:
        if not isinstance(self.answer, str):
            raise ValueError("answer must be a string")
        _validate_unit(self.jol, "jol")
        if not isinstance(self.critique, str):
            raise ValueError("critique must be a string")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "answer": self.answer,
            "jol": self.jol,
            "critique": self.critique,
        }


@dataclass(frozen=True, slots=True)
class RetryContext:
    """Firewall 1 (H_k^reason): trace-free retry context preventing CoT self-anchoring.

    Strictly strips raw chains-of-thought c_1..c_k and retains ONLY
    {(a_i, JOL_i, r_i^JOL)}_{i=1}^k.
    """

    entries: Tuple[RetryEntry, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.entries, tuple):
            object.__setattr__(self, "entries", tuple(self.entries))
        if any(not isinstance(e, RetryEntry) for e in self.entries):
            raise ValueError("RetryContext entries must all be RetryEntry instances")

    @classmethod
    def from_attempts(cls, attempts: Sequence[AttemptRecord]) -> "RetryContext":
        return cls(
            entries=tuple(
                RetryEntry(answer=a.answer, jol=a.jol, critique=a.critique)
                for a in attempts
            )
        )

    def __len__(self) -> int:
        return len(self.entries)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "firewall": "H_k_reason_cot_stripped",
            "entries": [entry.to_dict() for entry in self.entries],
        }


@dataclass(frozen=True, slots=True)
class AggregationEntry:
    """Firewall 2 element: strictly retains ONLY (index, cot, answer); FOK/JOL stripped."""

    index: int
    cot: str
    answer: str

    def __post_init__(self) -> None:
        if isinstance(self.index, bool) or not isinstance(self.index, int) or self.index < 0:
            raise ValueError(f"index must be a non-negative int, got {self.index!r}")
        if not isinstance(self.cot, str) or not isinstance(self.answer, str):
            raise ValueError("cot and answer must be strings")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "cot": self.cot,
            "answer": self.answer,
        }


@dataclass(frozen=True, slots=True)
class AggregationContext:
    """Firewall 2 (H_K^agg): confidence-free forced index-selection context.

    Strictly strips all FOK, JOL, critique, and calibrated probability scores,
    retaining ONLY {(c_i, a_i)}_{i=1}^K for forced index selection k* in {0..K-1}.
    """

    candidates: Tuple[AggregationEntry, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.candidates, tuple):
            object.__setattr__(self, "candidates", tuple(self.candidates))
        if not self.candidates:
            raise ValueError("AggregationContext requires at least one candidate")
        if any(not isinstance(c, AggregationEntry) for c in self.candidates):
            raise ValueError("AggregationContext candidates must all be AggregationEntry instances")

    @classmethod
    def from_attempts(cls, attempts: Sequence[AttemptRecord]) -> "AggregationContext":
        if not attempts:
            raise ValueError("AggregationContext.from_attempts requires at least one attempt")
        return cls(
            candidates=tuple(
                AggregationEntry(index=idx, cot=a.cot, answer=a.answer)
                for idx, a in enumerate(attempts)
            )
        )

    def __len__(self) -> int:
        return len(self.candidates)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "firewall": "H_K_agg_confidence_stripped",
            "candidates": [cand.to_dict() for cand in self.candidates],
        }


# =============================================================================
# 2. SECTION 6.2 & 8.2 - PAVA ISOTONIC REGRESSION & CALIBRATED RETRY GATE g_m
# =============================================================================


def fit_isotonic_pava(
    scores: Sequence[float],
    labels: Sequence[float],
    weights: Optional[Sequence[float]] = None,
    *,
    clip_unit: bool = True,
) -> List[Tuple[float, float]]:
    """Pure-Python Pool Adjacent Violators Algorithm (PAVA) for non-decreasing isotonic calibration.

    Returns a compact piecewise-linear knot table `[(x_0, y_0), ...]` with
    strictly increasing `x` coordinates and monotonically non-decreasing `y`
    values (`y_0 <= y_1 <= ...`).
    """
    x_vals = _to_float_list(scores, "scores")
    y_vals = _to_float_list(labels, "labels")
    if len(x_vals) != len(y_vals):
        raise ValueError(f"scores length {len(x_vals)} != labels length {len(y_vals)}")
    if weights is None:
        w_vals = [1.0] * len(x_vals)
    else:
        w_vals = _to_float_list(weights, "weights")
        if len(w_vals) != len(x_vals) or any(w <= 0.0 for w in w_vals):
            raise ValueError("weights must have same length as scores and be strictly positive")

    # Sort by score ascending and aggregate duplicate x points by weighted mean
    order = sorted(range(len(x_vals)), key=lambda i: x_vals[i])
    uniq_x: List[float] = []
    uniq_wy: List[float] = []
    uniq_w: List[float] = []
    for idx in order:
        xv = x_vals[idx]
        yv = y_vals[idx]
        wv = w_vals[idx]
        if uniq_x and xv == uniq_x[-1]:
            uniq_wy[-1] += wv * yv
            uniq_w[-1] += wv
        else:
            uniq_x.append(xv)
            uniq_wy.append(wv * yv)
            uniq_w.append(wv)

    # Stack of pooled blocks: [sum_wy, sum_w, start_x, end_x]
    blocks: List[List[float]] = []
    for xv, wy, wv in zip(uniq_x, uniq_wy, uniq_w):
        blocks.append([wy, wv, xv, xv])
        while len(blocks) >= 2:
            prev = blocks[-2]
            curr = blocks[-1]
            prev_mean = prev[0] / prev[1]
            curr_mean = curr[0] / curr[1]
            if prev_mean > curr_mean:
                prev[0] += curr[0]
                prev[1] += curr[1]
                prev[3] = curr[3]
                blocks.pop()
            else:
                break

    knots: List[Tuple[float, float]] = []
    for sum_wy, sum_w, x_start, x_end in blocks:
        val = sum_wy / sum_w
        if clip_unit:
            val = min(1.0, max(0.0, val))
        if x_start == x_end:
            knots.append((x_start, val))
        else:
            knots.append((x_start, val))
            knots.append((x_end, val))

    # Guard floating-point rounding monotonicity across adjacent blocks
    for i in range(1, len(knots)):
        if knots[i][1] < knots[i - 1][1]:
            knots[i] = (knots[i][0], knots[i - 1][1])

    return knots


def eval_isotonic_knots(
    score: float,
    knots: Sequence[Tuple[float, float]],
) -> float:
    """Evaluate piecewise-linear isotonic knots in O(log M) using stdlib bisect."""
    if not knots:
        raise ValueError("knots must be non-empty")
    sf = float(score)
    if not math.isfinite(sf):
        raise ValueError(f"score must be finite, got {score}")

    xs = [float(k[0]) for k in knots]
    ys = [float(k[1]) for k in knots]
    if sf <= xs[0]:
        return ys[0]
    if sf >= xs[-1]:
        return ys[-1]

    pos = bisect.bisect_right(xs, sf)
    if pos == 0:
        return ys[0]
    if pos >= len(xs):
        return ys[-1]
    x0, x1 = xs[pos - 1], xs[pos]
    y0, y1 = ys[pos - 1], ys[pos]
    if x1 <= x0:
        return y1
    frac = (sf - x0) / (x1 - x0)
    return y0 + frac * (y1 - y0)


def build_monitoring_vector(
    mode: str,
    *,
    fok: float,
    jol: float,
    a_tilde_tau: Optional[float] = None,
    m4_root: Optional[float] = None,
    c_k: Optional[float] = None,
    m2_hat_u: Optional[float] = None,
) -> Tuple[float, ...]:
    """Construct canonical Section 6.2 joint monitoring vector z_k."""
    fok_v = _validate_unit(fok, "fok")
    jol_v = _validate_unit(jol, "jol")
    if mode == "white_box":
        if a_tilde_tau is None or m4_root is None or c_k is None:
            raise ValueError(
                "white_box monitoring vector requires a_tilde_tau, m4_root, and c_k"
            )
        return (
            fok_v,
            jol_v,
            _validate_unit(a_tilde_tau, "a_tilde_tau"),
            _validate_unit(m4_root, "m4_root"),
            _validate_unit(c_k, "c_k"),
        )
    if mode == "black_box":
        if m2_hat_u is None:
            raise ValueError("black_box monitoring vector requires m2_hat_u")
        return (fok_v, jol_v, _validate_unit(m2_hat_u, "m2_hat_u"))
    raise ValueError(f"mode must be 'white_box' or 'black_box', got {mode!r}")


def _canonical_calibration_sha256(payload_without_hash: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        payload_without_hash,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class CalibratedRetryGate:
    """Section 6.2 calibrated joint retry controller g_m.

    Supports:
      - Linear/logistic Platt scorer (`weights`, `bias`, `platt_a`, `platt_b`)
      - Optional RBF-SVM kernel scorer (`rbf_support_vectors`, `rbf_dual_coef`, `rbf_gamma`, `rbf_bias`)
      - Optional piecewise-linear PAVA isotonic calibrator (`isotonic_knots`)
      - `< 64 KB` SHA-256-verified JSON calibration artifact export and loading
      - Pure-Python offline fitting (`fit_isotonic`, `fit_logistic_platt`)
    """

    def __init__(
        self,
        *,
        mode: str = "white_box",
        threshold: float = 0.72,
        weights: Optional[Sequence[float]] = None,
        bias: float = 0.0,
        feature_mean: Optional[Sequence[float]] = None,
        feature_std: Optional[Sequence[float]] = None,
        platt_a: float = 1.0,
        platt_b: float = 0.0,
        isotonic_knots: Optional[Sequence[Tuple[float, float]]] = None,
        isotonic_input: str = "platt",
        rbf_support_vectors: Optional[Sequence[Sequence[float]]] = None,
        rbf_dual_coef: Optional[Sequence[float]] = None,
        rbf_gamma: float = 1.0,
        rbf_bias: float = 0.0,
    ) -> None:
        if mode not in ("white_box", "black_box"):
            raise ValueError(f"mode must be 'white_box' or 'black_box', got {mode!r}")
        self.mode: str = mode
        self.dim: int = WHITE_BOX_DIM if mode == "white_box" else BLACK_BOX_DIM
        self.threshold: float = _validate_unit(threshold, "threshold")

        if weights is None:
            if mode == "white_box":
                self.weights: Tuple[float, ...] = (1.2, 2.0, -1.5, 2.2, 0.5)
                self.bias: float = -3.2 if bias == 0.0 else float(bias)
            else:
                self.weights = (1.2, 1.8, 3.0)
                self.bias = -3.1 if bias == 0.0 else float(bias)
        else:
            w = _to_float_list(weights, "weights")
            if len(w) != self.dim:
                raise ValueError(
                    f"{mode} gate requires {self.dim} weights, got {len(w)}"
                )
            self.weights = tuple(w)
            self.bias = float(bias)

        self.feature_mean: Tuple[float, ...] = (
            tuple([0.0] * self.dim)
            if feature_mean is None
            else tuple(_to_float_list(feature_mean, "feature_mean"))
        )
        self.feature_std: Tuple[float, ...] = (
            tuple([1.0] * self.dim)
            if feature_std is None
            else tuple(_to_float_list(feature_std, "feature_std"))
        )
        if len(self.feature_mean) != self.dim or len(self.feature_std) != self.dim:
            raise ValueError("feature_mean and feature_std must match mode dimensionality")
        if any(s <= 0.0 for s in self.feature_std):
            raise ValueError("feature_std entries must be strictly positive")

        if not math.isfinite(float(platt_a)) or not math.isfinite(float(platt_b)):
            raise ValueError("platt_a and platt_b must be finite")
        self.platt_a: float = float(platt_a)
        self.platt_b: float = float(platt_b)

        if isotonic_input not in ("platt", "margin"):
            raise ValueError("isotonic_input must be 'platt' or 'margin'")
        self.isotonic_input: str = isotonic_input
        self.isotonic_knots: Tuple[Tuple[float, float], ...] = (
            ()
            if not isotonic_knots
            else tuple((float(x), float(y)) for x, y in isotonic_knots)
        )
        self._validate_knots(self.isotonic_knots)

        if rbf_support_vectors is not None and len(rbf_support_vectors) > 0:
            svs = tuple(tuple(_to_float_list(sv, "support_vector")) for sv in rbf_support_vectors)
            if any(len(sv) != self.dim for sv in svs):
                raise ValueError(f"All RBF support vectors must have dimension {self.dim}")
            if rbf_dual_coef is None:
                raise ValueError("rbf_dual_coef is required when rbf_support_vectors are provided")
            coefs = tuple(_to_float_list(rbf_dual_coef, "rbf_dual_coef"))
            if len(coefs) != len(svs):
                raise ValueError("rbf_dual_coef length must match rbf_support_vectors length")
            if not math.isfinite(float(rbf_gamma)) or float(rbf_gamma) <= 0.0:
                raise ValueError(f"rbf_gamma must be > 0, got {rbf_gamma}")
            self.rbf_support_vectors: Tuple[Tuple[float, ...], ...] = svs
            self.rbf_dual_coef: Tuple[float, ...] = coefs
            self.rbf_gamma: float = float(rbf_gamma)
            self.rbf_bias: float = float(rbf_bias)
        else:
            self.rbf_support_vectors = ()
            self.rbf_dual_coef = ()
            self.rbf_gamma = float(rbf_gamma)
            self.rbf_bias = float(rbf_bias)

    @staticmethod
    def _validate_knots(knots: Sequence[Tuple[float, float]]) -> None:
        for i in range(1, len(knots)):
            if knots[i][0] <= knots[i - 1][0]:
                raise ValueError("isotonic_knots must have strictly increasing x coordinates")
            if knots[i][1] < knots[i - 1][1] - 1e-12:
                raise ValueError("isotonic_knots must be monotonically non-decreasing in y")

    @classmethod
    def default_white_box(cls, threshold: float = 0.72) -> "CalibratedRetryGate":
        return cls(mode="white_box", threshold=threshold)

    @classmethod
    def default_black_box(cls, threshold: float = 0.72) -> "CalibratedRetryGate":
        return cls(mode="black_box", threshold=threshold)

    def _standardize(self, z_k: Sequence[float]) -> List[float]:
        z = _to_float_list(z_k, "z_k")
        if len(z) != self.dim:
            raise ValueError(f"{self.mode} gate expects {self.dim}D z_k, got {len(z)}D")
        return [
            (val - mean) / std
            for val, mean, std in zip(z, self.feature_mean, self.feature_std)
        ]

    def raw_margin(self, z_k: Sequence[float]) -> float:
        """Compute uncalibrated linear or RBF-SVM decision margin f(z_k)."""
        z_norm = self._standardize(z_k)
        if self.rbf_support_vectors:
            terms = []
            for coef, sv in zip(self.rbf_dual_coef, self.rbf_support_vectors):
                sq_dist = math.fsum((a - b) ** 2 for a, b in zip(z_norm, sv))
                terms.append(coef * math.exp(-self.rbf_gamma * sq_dist))
            return self.rbf_bias + math.fsum(terms)
        return self.bias + math.fsum(w * x for w, x in zip(self.weights, z_norm))

    def predict_proba(self, z_k: Sequence[float]) -> float:
        """Return calibrated correctness probability P_cal(correct | z_k) in [0, 1]."""
        margin = self.raw_margin(z_k)
        p_platt = _sigmoid(self.platt_a * margin + self.platt_b)
        if self.isotonic_knots:
            iso_in = margin if self.isotonic_input == "margin" else p_platt
            return min(1.0, max(0.0, eval_isotonic_knots(iso_in, self.isotonic_knots)))
        return min(1.0, max(0.0, p_platt))

    def decide(self, z_k: Sequence[float]) -> Tuple[int, float]:
        """Return (y_hat_{m,k}, P_cal) where y_hat = 1[P_cal(correct | z_k) >= theta_m*]."""
        p_cal = self.predict_proba(z_k)
        decision = 1 if p_cal >= self.threshold else 0
        return decision, p_cal

    def fit_isotonic(
        self,
        raw_scores: Sequence[float],
        labels: Sequence[float],
        weights: Optional[Sequence[float]] = None,
        *,
        isotonic_input: str = "platt",
    ) -> List[Tuple[float, float]]:
        """Fit piecewise-linear isotonic calibrator via pure-Python PAVA."""
        if isotonic_input not in ("platt", "margin"):
            raise ValueError("isotonic_input must be 'platt' or 'margin'")
        knots = fit_isotonic_pava(raw_scores, labels, weights=weights, clip_unit=True)
        self.isotonic_knots = tuple(knots)
        self.isotonic_input = isotonic_input
        return knots

    def fit_logistic_platt(
        self,
        features: Sequence[Sequence[float]],
        labels: Sequence[float],
        *,
        lr: float = 0.25,
        epochs: int = 400,
        l2: float = 1e-3,
        fit_isotonic: bool = True,
    ) -> Dict[str, Any]:
        """Offline pure-Python logistic/Platt (+ optional PAVA isotonic) fitting."""
        if not features or len(features) != len(labels):
            raise ValueError("features and labels must be non-empty and equal length")
        xs = [_to_float_list(row, "feature_row") for row in features]
        if any(len(row) != self.dim for row in xs):
            raise ValueError(f"All feature rows must have length {self.dim}")
        ys = [_validate_unit(y, "label") for y in labels]
        n = len(xs)

        # Standardize feature columns
        means = [
            math.fsum(row[j] for row in xs) / float(n)
            for j in range(self.dim)
        ]
        stds = []
        for j in range(self.dim):
            var = math.fsum((row[j] - means[j]) ** 2 for row in xs) / float(n)
            sd = math.sqrt(var)
            stds.append(sd if sd > 1e-12 else 1.0)

        x_norm = [
            [(row[j] - means[j]) / stds[j] for j in range(self.dim)]
            for row in xs
        ]

        w = [0.0] * self.dim
        b = 0.0
        for _ in range(int(epochs)):
            grad_w = [0.0] * self.dim
            grad_b = 0.0
            for row, y in zip(x_norm, ys):
                pred = _sigmoid(b + math.fsum(wj * xj for wj, xj in zip(w, row)))
                diff = pred - y
                grad_b += diff
                for j in range(self.dim):
                    grad_w[j] += diff * row[j]
            inv_n = 1.0 / float(n)
            b -= lr * (grad_b * inv_n)
            for j in range(self.dim):
                w[j] -= lr * (grad_w[j] * inv_n + l2 * w[j])

        self.feature_mean = tuple(means)
        self.feature_std = tuple(stds)
        self.weights = tuple(w)
        self.bias = b
        self.platt_a = 1.0
        self.platt_b = 0.0
        self.rbf_support_vectors = ()
        self.rbf_dual_coef = ()

        platt_scores = [
            _sigmoid(b + math.fsum(wj * xj for wj, xj in zip(w, row)))
            for row in x_norm
        ]
        if fit_isotonic:
            self.fit_isotonic(platt_scores, ys, isotonic_input="platt")
        else:
            self.isotonic_knots = ()

        cal_probs = [self.predict_proba(row) for row in xs]
        brier = math.fsum((p - y) ** 2 for p, y in zip(cal_probs, ys)) / float(n)
        return {
            "samples": n,
            "brier_score": brier,
            "knot_count": len(self.isotonic_knots),
            "weights": list(self.weights),
            "bias": self.bias,
        }

    def to_calibration_dict(self) -> Dict[str, Any]:
        """Export `< 64 KB` SHA-256-signed calibration artifact dictionary."""
        body: Dict[str, Any] = {
            "schema_version": CALIBRATION_SCHEMA_VERSION,
            "mode": self.mode,
            "threshold": self.threshold,
            "weights": list(self.weights),
            "bias": self.bias,
            "feature_mean": list(self.feature_mean),
            "feature_std": list(self.feature_std),
            "platt_a": self.platt_a,
            "platt_b": self.platt_b,
            "isotonic_input": self.isotonic_input,
            "isotonic_knots": [[x, y] for x, y in self.isotonic_knots],
            "rbf_gamma": self.rbf_gamma,
            "rbf_bias": self.rbf_bias,
            "rbf_support_vectors": [list(sv) for sv in self.rbf_support_vectors],
            "rbf_dual_coef": list(self.rbf_dual_coef),
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }
        digest = _canonical_calibration_sha256(body)
        payload = dict(body)
        payload["sha256"] = digest
        encoded_size = len(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        if encoded_size >= MAX_CALIBRATION_BYTES:
            raise ValueError(
                f"Calibration artifact exceeds 64 KB limit: {encoded_size} >= {MAX_CALIBRATION_BYTES} bytes"
            )
        return payload

    def to_calibration_json(self) -> str:
        """Serialize `< 64 KB` calibration artifact to compact canonical JSON."""
        data = self.to_calibration_dict()
        raw = json.dumps(data, sort_keys=True, separators=(",", ":"))
        if len(raw.encode("utf-8")) >= MAX_CALIBRATION_BYTES:
            raise ValueError("Serialized calibration JSON exceeds 64 KB budget")
        return raw

    @classmethod
    def from_calibration_dict(
        cls,
        data: Mapping[str, Any],
        *,
        verify_sha256: bool = True,
    ) -> "CalibratedRetryGate":
        """Load and verify a `< 64 KB` calibration artifact dictionary."""
        serialized = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(serialized) >= MAX_CALIBRATION_BYTES:
            raise ValueError(
                f"Calibration artifact exceeds 64 KB limit: {len(serialized)} >= {MAX_CALIBRATION_BYTES} bytes"
            )
        if verify_sha256 and "sha256" in data:
            body = {k: v for k, v in data.items() if k != "sha256"}
            expected = _canonical_calibration_sha256(body)
            if str(data["sha256"]) != expected:
                raise ValueError(
                    f"Calibration artifact SHA-256 mismatch: expected {expected}, got {data['sha256']}"
                )
        raw_knots = data.get("isotonic_knots") or []
        knots = [(float(pair[0]), float(pair[1])) for pair in raw_knots]
        svs = data.get("rbf_support_vectors") or None
        dual = data.get("rbf_dual_coef") or None
        return cls(
            mode=str(data.get("mode", "white_box")),
            threshold=float(data.get("threshold", 0.72)),
            weights=data.get("weights"),
            bias=float(data.get("bias", 0.0)),
            feature_mean=data.get("feature_mean"),
            feature_std=data.get("feature_std"),
            platt_a=float(data.get("platt_a", 1.0)),
            platt_b=float(data.get("platt_b", 0.0)),
            isotonic_knots=knots,
            isotonic_input=str(data.get("isotonic_input", "platt")),
            rbf_support_vectors=svs,
            rbf_dual_coef=dual,
            rbf_gamma=float(data.get("rbf_gamma", 1.0)),
            rbf_bias=float(data.get("rbf_bias", 0.0)),
        )

    @classmethod
    def from_calibration_json(
        cls,
        payload: str,
        *,
        verify_sha256: bool = True,
    ) -> "CalibratedRetryGate":
        """Parse and load a `< 64 KB` JSON calibration artifact."""
        if len(payload.encode("utf-8")) >= MAX_CALIBRATION_BYTES:
            raise ValueError("Calibration JSON payload exceeds 64 KB budget")
        parsed = json.loads(payload)
        if not isinstance(parsed, Mapping):
            raise ValueError("Calibration JSON must decode to a mapping")
        return cls.from_calibration_dict(parsed, verify_sha256=verify_sha256)


# =============================================================================
# 3. SECTION 6 - NELSON-NARENS METACOGNITIVE HARNESS
# =============================================================================


def default_answer_normalizer(answer: str) -> str:
    """Normalize answers for black-box Theorem 13 collision counting."""
    return " ".join(str(answer).strip().lower().split())


def majority_vote_index_selector(query: str, agg_ctx: AggregationContext) -> int:
    """Confidence-free forced index selector over H_K^agg = {(c_i, a_i)}."""
    del query  # Unused by pure frequency tie-breaking selector
    norm_answers = [default_answer_normalizer(c.answer) for c in agg_ctx.candidates]
    counts = Counter(norm_answers)
    best_idx = max(
        range(len(agg_ctx.candidates)),
        key=lambda i: (
            counts[norm_answers[i]],
            len(agg_ctx.candidates[i].cot),
            -i,
        ),
    )
    return agg_ctx.candidates[best_idx].index


def _parse_solver_output(raw: Any) -> SolverOutput:
    if isinstance(raw, SolverOutput):
        return raw
    if isinstance(raw, Mapping):
        probs = raw.get("probs")
        return SolverOutput(
            cot=str(raw["cot"]),
            answer=str(raw["answer"]),
            probs=None if probs is None else tuple(float(v) for v in probs),
        )
    if isinstance(raw, tuple):
        if len(raw) == 2:
            return SolverOutput(cot=str(raw[0]), answer=str(raw[1]), probs=None)
        if len(raw) == 3:
            probs = raw[2]
            return SolverOutput(
                cot=str(raw[0]),
                answer=str(raw[1]),
                probs=None if probs is None else tuple(float(v) for v in probs),
            )
    raise ValueError(
        "solve_fn must return SolverOutput, mapping {'cot','answer','probs'?}, or (cot, answer[, probs]) tuple"
    )


def _parse_jol_output(raw: Any) -> Tuple[float, str]:
    if isinstance(raw, Mapping):
        return _validate_unit(raw["jol"], "jol"), str(raw.get("critique", ""))
    if isinstance(raw, tuple) and len(raw) == 2:
        return _validate_unit(raw[0], "jol"), str(raw[1])
    raise ValueError("jol_fn must return (jol, critique) tuple or {'jol','critique'} mapping")


@dataclass(frozen=True)
class HarnessResult:
    """Complete execution trace & decision from NelsonNarensMetacognitiveHarness."""

    query: str
    mode: str
    fok: float
    initial_a_tau: Optional[int]
    attempts: Tuple[AttemptRecord, ...]
    selected_index: int
    selected_answer: str
    early_exited: bool
    exit_reason: str
    retry_contexts_used: Tuple[RetryContext, ...]
    aggregation_context: Optional[AggregationContext]
    thm13_summary: Optional[Dict[str, Any]]
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    constitutional_invariants: Dict[str, bool] = field(
        default_factory=lambda: dict(CONSTITUTIONAL_INVARIANTS)
    )


class NelsonNarensMetacognitiveHarness:
    """Hybrid White-Box + Black-Box Nelson-Narens FOK/JOL controller (Section 6)."""

    def __init__(
        self,
        *,
        max_attempts: int = 4,
        tau: float = 0.05,
        white_box_gate: Optional[CalibratedRetryGate] = None,
        black_box_gate: Optional[CalibratedRetryGate] = None,
        black_box_support_size: int = 1000,
        thm13_z_alpha: float = 1.96,
        enforce_thm13_s_min: bool = True,
        answer_normalizer: Optional[Callable[[str], str]] = None,
    ) -> None:
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError(f"max_attempts K must be an integer >= 1, got {max_attempts!r}")
        if not math.isfinite(tau) or not (0.0 < tau < 1.0):
            raise ValueError(f"tau must be finite in (0, 1), got {tau}")
        if black_box_support_size < 2:
            raise ValueError("black_box_support_size must be >= 2")
        if not math.isfinite(thm13_z_alpha) or thm13_z_alpha <= 0.0:
            raise ValueError("thm13_z_alpha must be > 0")

        self.max_attempts: int = max_attempts
        self.tau: float = float(tau)
        self.white_box_gate: CalibratedRetryGate = (
            white_box_gate if white_box_gate is not None else CalibratedRetryGate.default_white_box()
        )
        self.black_box_gate: CalibratedRetryGate = (
            black_box_gate if black_box_gate is not None else CalibratedRetryGate.default_black_box()
        )
        if self.white_box_gate.mode != "white_box":
            raise ValueError("white_box_gate must have mode='white_box'")
        if self.black_box_gate.mode != "black_box":
            raise ValueError("black_box_gate must have mode='black_box'")

        self.black_box_support_size: int = int(black_box_support_size)
        self.thm13_z_alpha: float = float(thm13_z_alpha)
        self.enforce_thm13_s_min: bool = bool(enforce_thm13_s_min)
        self.answer_normalizer: Callable[[str], str] = (
            answer_normalizer if answer_normalizer is not None else default_answer_normalizer
        )

    def run(
        self,
        query: str,
        *,
        fok_fn: Callable[[str], float],
        solve_fn: Callable[[str, Optional[RetryContext]], Any],
        jol_fn: Callable[[str, str, str], Any],
        index_selector: Optional[Callable[[str, AggregationContext], int]] = None,
        initial_probs: Optional[Sequence[float]] = None,
    ) -> HarnessResult:
        """Execute full Nelson-Narens FOK -> Solve -> JOL -> Calibrated Gate -> Aggregation flow."""
        if not str(query).strip():
            raise ValueError("query must be non-empty")

        fok = _validate_unit(fok_fn(query), "fok")
        initial_a_tau = (
            accessible_volume(initial_probs, self.tau)
            if initial_probs is not None
            else None
        )

        attempts: List[AttemptRecord] = []
        retry_contexts: List[RetryContext] = []
        white_box_probs_history: List[Tuple[float, ...]] = []
        answer_counter: Counter[str] = Counter()
        last_thm13: Optional[Dict[str, Any]] = None
        detected_mode: Optional[str] = None

        for attempt_idx in range(self.max_attempts):
            if attempt_idx == 0:
                retry_ctx: Optional[RetryContext] = None
            else:
                retry_ctx = RetryContext.from_attempts(attempts)
                retry_contexts.append(retry_ctx)

            solved = _parse_solver_output(solve_fn(query, retry_ctx))
            jol, critique = _parse_jol_output(jol_fn(query, solved.cot, solved.answer))
            norm_ans = self.answer_normalizer(solved.answer)
            answer_counter[norm_ans] += 1

            k_count = attempt_idx + 1
            if solved.probs is not None:
                step_mode = "white_box"
                white_box_probs_history.append(solved.probs)
                a_tilde = accessible_volume_normalized(solved.probs, self.tau)
                m4_val = m4_lipschitz(solved.probs)
                _dk, c_k = thm15_brier_consensus(white_box_probs_history)
                z_k = build_monitoring_vector(
                    "white_box",
                    fok=fok,
                    jol=jol,
                    a_tilde_tau=a_tilde,
                    m4_root=m4_val,
                    c_k=c_k,
                )
                y_hat, p_cal = self.white_box_gate.decide(z_k)
                can_early_exit = y_hat == 1

                record = AttemptRecord(
                    attempt_index=attempt_idx,
                    cot=solved.cot,
                    answer=solved.answer,
                    jol=jol,
                    critique=critique,
                    probs=solved.probs,
                    a_tilde_tau=a_tilde,
                    m4_root=m4_val,
                    c_k=c_k,
                    m2_hat_u=None,
                    s_min_required=None,
                    feature_vector=z_k,
                    calibrated_prob=p_cal,
                    early_exit_decision=1 if can_early_exit else 0,
                )
            else:
                step_mode = "black_box"
                thm13 = collision_stopping_test(
                    list(answer_counter.values()),
                    support_size=self.black_box_support_size,
                    z_alpha=self.thm13_z_alpha,
                )
                last_thm13 = thm13
                m2_hat_u = float(thm13["m2_hat_u"])
                s_min_est = thm13["estimated_s_min"]
                z_k = build_monitoring_vector(
                    "black_box",
                    fok=fok,
                    jol=jol,
                    m2_hat_u=m2_hat_u,
                )
                y_hat, p_cal = self.black_box_gate.decide(z_k)
                if self.enforce_thm13_s_min:
                    s_min_satisfied = (
                        s_min_est is not None
                        and k_count >= int(s_min_est)
                        and thm13["verdict"] == "DECIDE_SIGNAL"
                    )
                    can_early_exit = bool(y_hat == 1 and s_min_satisfied)
                else:
                    can_early_exit = bool(y_hat == 1)

                record = AttemptRecord(
                    attempt_index=attempt_idx,
                    cot=solved.cot,
                    answer=solved.answer,
                    jol=jol,
                    critique=critique,
                    probs=None,
                    a_tilde_tau=None,
                    m4_root=None,
                    c_k=None,
                    m2_hat_u=m2_hat_u,
                    s_min_required=None if s_min_est is None else int(s_min_est),
                    feature_vector=z_k,
                    calibrated_prob=p_cal,
                    early_exit_decision=1 if can_early_exit else 0,
                )

            if detected_mode is None:
                detected_mode = step_mode
            elif detected_mode != step_mode:
                detected_mode = "hybrid"

            attempts.append(record)

            if can_early_exit:
                return HarnessResult(
                    query=query,
                    mode=detected_mode,
                    fok=fok,
                    initial_a_tau=initial_a_tau,
                    attempts=tuple(attempts),
                    selected_index=attempt_idx,
                    selected_answer=record.answer,
                    early_exited=True,
                    exit_reason="EARLY_EXIT_CALIBRATED",
                    retry_contexts_used=tuple(retry_contexts),
                    aggregation_context=None,
                    thm13_summary=last_thm13,
                )

        # Budget K exhausted: confidence-free forced index selection over H_K^agg
        agg_ctx = AggregationContext.from_attempts(attempts)
        selector = index_selector if index_selector is not None else majority_vote_index_selector
        chosen_idx = selector(query, agg_ctx)

        if isinstance(chosen_idx, bool) or not isinstance(chosen_idx, int):
            raise ValueError(
                f"Forced index selector must return an int in [0, {len(attempts) - 1}], "
                f"got {chosen_idx!r} (fabricating a (K+1)-th answer is forbidden)"
            )
        if not (0 <= chosen_idx < len(attempts)):
            raise ValueError(
                f"Forced index selector returned out-of-range index {chosen_idx}; "
                f"valid candidate range is [0, {len(attempts) - 1}] "
                f"(fabricating a (K+1)-th answer is forbidden)"
            )

        return HarnessResult(
            query=query,
            mode=detected_mode or "black_box",
            fok=fok,
            initial_a_tau=initial_a_tau,
            attempts=tuple(attempts),
            selected_index=chosen_idx,
            selected_answer=attempts[chosen_idx].answer,
            early_exited=False,
            exit_reason="FORCED_INDEX_SELECTION",
            retry_contexts_used=tuple(retry_contexts),
            aggregation_context=agg_ctx,
            thm13_summary=last_thm13,
        )


__all__ = [
    "AggregationContext",
    "AggregationEntry",
    "AttemptRecord",
    "BLACK_BOX_DIM",
    "CALIBRATION_SCHEMA_VERSION",
    "CONSTITUTIONAL_INVARIANTS",
    "CalibratedRetryGate",
    "EPISTEMIC_FIREWALL",
    "HarnessResult",
    "MAX_CALIBRATION_BYTES",
    "NelsonNarensMetacognitiveHarness",
    "RetryContext",
    "RetryEntry",
    "SolverOutput",
    "WHITE_BOX_DIM",
    "accessible_volume",
    "accessible_volume_normalized",
    "build_monitoring_vector",
    "collision_null_variance",
    "collision_stopping_test",
    "collision_ustat",
    "constitutional_metadata",
    "default_answer_normalizer",
    "eval_isotonic_knots",
    "fit_isotonic_pava",
    "m4_lipschitz",
    "majority_vote_index_selector",
    "s_min_collision",
    "thm15_brier_consensus",
]
