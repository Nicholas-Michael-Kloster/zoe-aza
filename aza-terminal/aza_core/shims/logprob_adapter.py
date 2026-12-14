"""Nuclide Research - Shim 3: Truncated Top-K Cloud Logprob Envelope & Auto-THM-13 Router.

100% pure Python standard-library implementation (zero numpy/torch/sklearn).
Handles hosted LLM APIs that expose only top-K truncated logprobs or return
text-only completions (`logprobs = None`).

Equations implemented:
  - Top-K Exact Tail-Mass Envelope (Section 8.3):
        p_rem = max(0, 1 - fsum_{i=1}^K p_(i))
        A_tau^min = sum_{i=1}^K 1[p_(i) > tau]
        A_tau^max = A_tau^min                          if min(p_(K), p_rem) <= tau
                  = min(ceil(1/tau)-1,
                        A_tau^min + ceil(p_rem / max(tau, 1e-12) - 1e-12) - 1)
                                                       otherwise
  - Theorem 13 Unbiased Collision U-Statistic & Sequential Stopping (when `logprobs is None`):
        M2_hat_U = sum_i c_i (c_i - 1) / [S (S - 1)]
        Var_uN(M2_hat_U) = 2 (N - 1) / [N^2 S (S - 1)]
        S_min(p, z_alpha) = ceil((1 + sqrt(1 + 8 (N - 1) z_alpha^2 / (N M2 - 1)^2)) / 2)

Epistemic Firewall:
    measurement != evidence != belief update != action
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping, Sequence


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


def tight_strict_upper_bound(tau: float) -> int:
    """Exact Markov upper bound ceil(1/tau) - 1 for strict P(x) > tau."""
    if not math.isfinite(tau) or not (0.0 < tau <= 1.0):
        raise ValueError(f"tau must be finite in (0, 1], got {tau}")
    if tau >= 1.0:
        return 0
    return max(0, int(math.ceil(1.0 / tau - 1e-12)) - 1)


def collision_ustat(counts: Sequence[int]) -> float:
    """THM-13: Overflow-safe unbiased collision estimator M2_hat_U."""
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


def s_min_collision(m2: float, support_size: int, z_alpha: float = 3.0) -> int | None:
    """THM-13: Exact quadratic inversion for minimum sample budget S_min(p, z_alpha).

    Returns None when m2 <= 1/N (indistinguishable from uniform noise u_N).
    """
    if support_size < 2:
        raise ValueError(f"support_size must be >= 2, got {support_size}")
    if not math.isfinite(z_alpha) or z_alpha <= 0.0:
        raise ValueError(f"z_alpha must be finite and > 0, got {z_alpha}")
    if not math.isfinite(m2) or m2 <= 1.0 / float(support_size):
        return None
    excess = float(support_size) * float(m2) - 1.0
    disc = 1.0 + (8.0 * float(support_size - 1) * (z_alpha * z_alpha)) / (excess * excess)
    return max(2, int(math.ceil(0.5 * (1.0 + math.sqrt(disc)))))


def collision_stopping_test(
    counts: Sequence[int],
    support_size: int,
    z_alpha: float = 3.0,
) -> dict[str, Any]:
    """THM-13: Pure-stdlib black-box sequential stopping test."""
    py_counts = [int(c) for c in counts]
    draws = sum(py_counts)
    m2_hat = collision_ustat(py_counts)
    var_null = collision_null_variance(support_size, draws)
    z_score = (m2_hat - 1.0 / float(support_size)) / math.sqrt(var_null) if var_null > 0.0 else 0.0
    s_min_est = s_min_collision(m2_hat, support_size, z_alpha=z_alpha)
    verdict = "DECIDE_SIGNAL" if (draws >= 2 and z_score >= z_alpha) else "CONTINUE_SAMPLING"
    return {
        "draws": draws,
        "support_size": support_size,
        "m2_hat_u": m2_hat,
        "null_variance": var_null,
        "z_score": z_score,
        "z_alpha": z_alpha,
        "s_min": s_min_est,
        "estimated_s_min": s_min_est,
        "verdict": verdict,
    }


@dataclass(frozen=True)
class TopKEnvelope:
    """Deterministic lower/upper Accessible Volume envelope for top-K logprobs."""

    tau: float
    k_observed: int
    p_observed_sum: float
    p_last: float
    p_rem: float
    a_min: int
    a_max: int
    markov_cap: int
    is_exact: bool
    mode: str
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    advisory_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "tau": self.tau,
            "k_observed": self.k_observed,
            "p_observed_sum": self.p_observed_sum,
            "p_last": self.p_last,
            "p_rem": self.p_rem,
            "a_min": self.a_min,
            "a_max": self.a_max,
            "markov_cap": self.markov_cap,
            "is_exact": self.is_exact,
            "mode": self.mode,
            "epistemic_firewall": self.epistemic_firewall,
            "advisory_only": self.advisory_only,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


@dataclass(frozen=True)
class StreamEvaluation:
    """Unified measurement envelope across white-box top-K and black-box THM-13 streams."""

    mode: str
    tau: float
    a_min: int | None
    a_max: int | None
    is_exact: bool
    p_rem: float | None
    p_last: float | None
    p_observed_sum: float | None
    markov_cap: int
    m2_hat_u: float | None
    s_min: int | None
    z_score: float | None
    verdict: str
    draws: int
    support_size: int
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    advisory_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "tau": self.tau,
            "a_min": self.a_min,
            "a_max": self.a_max,
            "is_exact": self.is_exact,
            "p_rem": self.p_rem,
            "p_last": self.p_last,
            "p_observed_sum": self.p_observed_sum,
            "markov_cap": self.markov_cap,
            "m2_hat_u": self.m2_hat_u,
            "s_min": self.s_min,
            "estimated_s_min": self.s_min,
            "z_score": self.z_score,
            "verdict": self.verdict,
            "draws": self.draws,
            "support_size": self.support_size,
            "epistemic_firewall": self.epistemic_firewall,
            "advisory_only": self.advisory_only,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


class LogprobAdapter:
    """Adapter bridging truncated top-K cloud API logprobs and black-box THM-13 streams."""

    @staticmethod
    def evaluate_top_k(top_k_probs: Sequence[float], tau: float) -> TopKEnvelope:
        """Compute exact [A_tau^min, A_tau^max] envelope via Shewchuk `math.fsum`."""
        if not math.isfinite(tau) or not (0.0 < tau <= 1.0):
            raise ValueError(f"tau must be finite in (0, 1], got {tau}")
        if not top_k_probs:
            raise ValueError("top_k_probs must be non-empty")

        probs = [float(p) for p in top_k_probs]
        for p in probs:
            if not math.isfinite(p) or p < 0.0 or p > 1.0 + 1e-9:
                raise ValueError(f"Invalid probability value in top_k_probs: {p}")
        probs = [min(1.0, max(0.0, p)) for p in probs]
        probs.sort(reverse=True)

        p_sum = math.fsum(probs)
        if p_sum > 1.0 + 1e-6:
            raise ValueError(f"Sum of top_k_probs exceeds 1.0: {p_sum}")

        p_rem = max(0.0, 1.0 - p_sum)
        p_last = probs[-1]
        markov_cap = tight_strict_upper_bound(tau)
        a_min = sum(1 for p in probs if p > tau)

        if min(p_last, p_rem) <= tau:
            a_max = a_min
        else:
            denom = max(tau, 1e-12)
            extra = max(0, int(math.ceil(p_rem / denom - 1e-12)) - 1)
            a_max = min(markov_cap, a_min + extra)

        a_min = min(a_min, markov_cap)
        a_max = max(a_min, min(a_max, markov_cap))
        is_exact = a_min == a_max
        mode = "top_k_exact" if is_exact else "top_k_bounded"

        return TopKEnvelope(
            tau=float(tau),
            k_observed=len(probs),
            p_observed_sum=p_sum,
            p_last=p_last,
            p_rem=p_rem,
            a_min=a_min,
            a_max=a_max,
            markov_cap=markov_cap,
            is_exact=is_exact,
            mode=mode,
        )

    @staticmethod
    def _coerce_probabilities(
        logprobs: Sequence[float] | Mapping[str, float],
        *,
        is_log_space: bool | None = None,
    ) -> list[float]:
        raw_vals = list(logprobs.values()) if isinstance(logprobs, Mapping) else list(logprobs)
        if not raw_vals:
            raise ValueError("logprobs collection must be non-empty")
        floats = [float(v) for v in raw_vals]
        if any(not math.isfinite(v) for v in floats):
            raise ValueError("logprobs values must be finite")

        if is_log_space is None:
            # Natural log-probabilities are <= 0.0 (at least one negative, or all <= 0)
            use_log = any(v < 0.0 for v in floats) or all(v <= 0.0 for v in floats)
        else:
            use_log = bool(is_log_space)

        if use_log:
            if any(v > 1e-9 for v in floats):
                raise ValueError("Log-probabilities must be <= 0.0")
            return [math.exp(min(0.0, v)) for v in floats]
        return floats

    @classmethod
    def evaluate_stream(
        cls,
        logprobs: Sequence[float] | Mapping[str, float] | None,
        tau: float = 0.05,
        *,
        sample_counts: Sequence[int] | Mapping[Any, int] | None = None,
        support_size: int = 20000,
        z_alpha: float = 3.0,
        is_log_space: bool | None = None,
    ) -> StreamEvaluation:
        """Route streams automatically between Top-K envelope and THM-13 black-box mode."""
        markov_cap = tight_strict_upper_bound(tau)
        if logprobs is None:
            if sample_counts is None:
                counts: list[int] = []
            elif isinstance(sample_counts, Mapping):
                counts = [int(v) for v in sample_counts.values()]
            else:
                counts = [int(v) for v in sample_counts]
            thm13 = collision_stopping_test(counts, support_size=support_size, z_alpha=z_alpha)
            return StreamEvaluation(
                mode="blackbox_thm13",
                tau=float(tau),
                a_min=None,
                a_max=None,
                is_exact=False,
                p_rem=None,
                p_last=None,
                p_observed_sum=None,
                markov_cap=markov_cap,
                m2_hat_u=float(thm13["m2_hat_u"]),
                s_min=thm13["s_min"],
                z_score=float(thm13["z_score"]),
                verdict=str(thm13["verdict"]),
                draws=int(thm13["draws"]),
                support_size=int(support_size),
            )

        probs = cls._coerce_probabilities(logprobs, is_log_space=is_log_space)
        env = cls.evaluate_top_k(probs, tau=tau)
        verdict = "EXACT_ENVELOPE" if env.is_exact else "BOUNDED_ENVELOPE"
        return StreamEvaluation(
            mode=env.mode,
            tau=env.tau,
            a_min=env.a_min,
            a_max=env.a_max,
            is_exact=env.is_exact,
            p_rem=env.p_rem,
            p_last=env.p_last,
            p_observed_sum=env.p_observed_sum,
            markov_cap=env.markov_cap,
            m2_hat_u=None,
            s_min=None,
            z_score=None,
            verdict=verdict,
            draws=env.k_observed,
            support_size=int(support_size),
        )


__all__ = [
    "CONSTITUTIONAL_INVARIANTS",
    "EPISTEMIC_FIREWALL",
    "LogprobAdapter",
    "StreamEvaluation",
    "TopKEnvelope",
    "collision_null_variance",
    "collision_stopping_test",
    "collision_ustat",
    "s_min_collision",
    "tight_strict_upper_bound",
]
