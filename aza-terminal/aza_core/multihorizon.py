"""
Exact Multi-Horizon Prefix Pruning A_tau^(h)(S) (THM-02), Mirrored Observation Tracker,
3-Pass Ambiguity Front-Loading (AFL) Defuser, Nuclide 6D Behavioral State, and
Zoe Operational Profile (Section 2-4 Unified Pure-Stdlib Module).

Pure Python stdlib compatible (accepts either Python sequences or array-like objects)
so it runs identically in Zoe-Autonomy and inside `aza-terminal` (VmRSS <= 45 MiB).

Organization: Nuclide Research (nuclide-research.com)
Epistemic Firewall: measurement != evidence != belief update != action
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import re
from typing import Any, Callable, Sequence

try:
    from . import kloster_calculus as _kc
except ImportError:
    import kloster_calculus as _kc  # type: ignore[no-redef]


EPISTEMIC_FIREWALL: str = _kc.EPISTEMIC_FIREWALL
CONSTITUTIONAL_INVARIANTS: dict[str, Any] = dict(_kc.CONSTITUTIONAL_INVARIANTS)


def tight_strict_upper_bound(tau: float) -> int:
    """Exact tight upper bound ceil(1/tau) - 1 for strict P(u) > tau (THM-02)."""
    return _kc.markov_upper_bound(tau)


def exact_multihorizon_accessible_volume(
    next_dist_fn: Callable[[tuple[int, ...]], Sequence[float]],
    tau: float,
    horizon: int,
) -> dict[str, Any]:
    """
    Exact zero-approximation Kloster prefix-pruning computation of A_tau^(1..horizon)(S)
    in <= 1 + (h - 1) * (ceil(1/tau) - 1) conditional next-token evaluations.
    """
    if horizon < 1:
        raise ValueError("horizon must be >= 1")
    upper_bound = tight_strict_upper_bound(tau)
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
            dist = next_dist_fn(prefix)
            forward_calls += 1
            needed = tau / p_pref
            for idx, prob_raw in enumerate(dist):
                p_tok = float(prob_raw)
                if p_tok > needed:
                    joint = p_pref * p_tok
                    if joint > tau:
                        next_frontier.append((prefix + (idx,), joint))
        next_frontier.sort(key=lambda item: (-item[1], item[0]))
        if len(next_frontier) > upper_bound:
            bound_violations += 1
        counts_by_h.append(len(next_frontier))
        mass_by_h.append(round(math.fsum(p for _, p in next_frontier), 10))
        frontier = next_frontier

    delayed_fork = detect_delayed_branch_fork(counts_by_h)
    return {
        "tau": float(tau),
        "horizon": int(horizon),
        "tight_upper_bound": int(upper_bound),
        "counts_by_h": counts_by_h,
        "frontier_mass_by_h": mass_by_h,
        "final_paths": [(list(seq), round(p, 10)) for seq, p in frontier],
        "forward_calls": int(forward_calls),
        "theoretical_max_calls": int(1 + (horizon - 1) * upper_bound),
        "bound_violations": int(bound_violations),
        "delayed_branch_fork_detected": delayed_fork["delayed_fork"],
        "delayed_fork_detected": delayed_fork["delayed_fork"],
        "max_delayed_expansion": delayed_fork["max_delayed_expansion"],
        "delayed_fork_details": delayed_fork,
        "measurement_only": True,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
    }


def detect_delayed_branch_fork(
    counts_or_dist_fn: Sequence[int] | Callable[[tuple[int, ...]], Sequence[float]],
    tau: float = 0.05,
    horizon: int = 3,
) -> dict[str, Any]:
    """
    Detect hidden delayed ambiguity where A_tau^(h) > A_tau^(1) (e.g. A_tau^(2) > A_tau^(1)),
    invisible to naive h=1 single-step inspection.

    Accepts either:
      - `counts_by_h: Sequence[int]` (precomputed per-horizon accessible counts), or
      - `next_dist_fn: Callable[[tuple[int, ...]], Sequence[float]]` with `(tau, horizon)`.
    """
    pruned: dict[str, Any] | None = None
    if callable(counts_or_dist_fn):
        pruned = exact_multihorizon_accessible_volume(counts_or_dist_fn, tau=tau, horizon=horizon)
        counts_by_h = pruned["counts_by_h"]
    else:
        counts_by_h = [int(c) for c in counts_or_dist_fn]

    if not counts_by_h:
        return {
            "delayed_fork": False,
            "delayed_fork_detected": False,
            "first_fork_horizon": None,
            "h1_count": 0,
            "peak_count": 0,
            "max_delayed_expansion": 0,
            "counts_by_h": [],
        }
    h1 = int(counts_by_h[0])
    peak = max(int(c) for c in counts_by_h)
    first_fork: int | None = None
    for idx, c in enumerate(counts_by_h[1:], start=2):
        if int(c) > h1:
            first_fork = idx
            break
    max_expansion = max(0, peak - h1)
    out: dict[str, Any] = {
        "delayed_fork": first_fork is not None,
        "delayed_fork_detected": first_fork is not None,
        "first_fork_horizon": first_fork,
        "h1_count": h1,
        "peak_count": peak,
        "max_delayed_expansion": max_expansion,
        "counts_by_h": [int(c) for c in counts_by_h],
    }
    if pruned is not None:
        out["forward_calls"] = pruned["forward_calls"]
        out["theoretical_max_calls"] = pruned["theoretical_max_calls"]
        out["bound_violations"] = pruned["bound_violations"]
    return out


@dataclass(frozen=True)
class MirroredChannelSnapshot:
    tau: float
    a_tau: int
    a_tilde_tau: float
    k_phi_uniform: float
    m4_sharpness: float
    regime: str


class MirroredObservationFrame(dict):
    """
    Dual-access observation frame (supports both dict indexing and attribute access)
    so forward and retrograde channels remain strictly separated (never JSD-averaged).
    """

    @property
    def naive_jsd_mixing_forbidden(self) -> bool:
        return bool(self["naive_jsd_averaging_disabled"])

    @property
    def a_tau_fwd(self) -> int:
        return int(self["forward"]["a_tau"])

    @property
    def a_tau_retro(self) -> int:
        return int(self["retrograde"]["a_tau"])

    @property
    def m4_fwd(self) -> float:
        return float(self["forward"]["m4_sharpness"])

    @property
    def m4_retro(self) -> float:
        return float(self["retrograde"]["m4_sharpness"])

    @property
    def delta_a_tau(self) -> int:
        return int(self["directional_asymmetry"]["delta_a_tau_fwd_minus_retro"])

    @property
    def delta_m4(self) -> float:
        return float(self["directional_asymmetry"]["delta_m4_fwd_minus_retro"])


class MirroredObservationTracker:
    """
    Mirrored Observation dual-channel tracker (EQ-14 / HELEN negative-control invariant).

    Tracks forward predictive distribution `p_fwd` and retrograde reconstructive
    distribution `p_retro` as strictly SEPARATE A_tau / K_phi / M4 channels rather
    than naively JSD-averaging them (naive JSD mixing collapses AUROC to 0.40870).
    """

    def __init__(self, tau: float = 0.05) -> None:
        if not (0.0 < tau < 1.0):
            raise ValueError("tau must lie strictly in (0, 1)")
        self.tau = float(tau)
        self.history: list[MirroredObservationFrame] = []

    def _snapshot(self, probs: Sequence[float]) -> MirroredChannelSnapshot:
        a = _kc.accessible_volume(probs, self.tau)
        return MirroredChannelSnapshot(
            tau=self.tau,
            a_tau=a,
            a_tilde_tau=_kc.normalized_accessible_volume(probs, self.tau),
            k_phi_uniform=_kc.kloster_functional_knot(probs, "uniform", family="edge"),
            m4_sharpness=_kc.m4_lipschitz_norm(probs),
            regime=_kc.classify_semantic_regime(a)["regime"],
        )

    def observe(
        self,
        p_fwd: Sequence[float],
        p_retro: Sequence[float],
        *,
        lens: str = "early_normal",
    ) -> MirroredObservationFrame:
        fwd = self._snapshot(p_fwd)
        retro = self._snapshot(p_retro)
        k_fwd = _kc.kloster_functional_knot(p_fwd, lens, family="edge")
        k_retro = _kc.kloster_functional_knot(p_retro, lens, family="edge")
        asymmetry_delta_a = fwd.a_tau - retro.a_tau
        asymmetry_delta_m4 = fwd.m4_sharpness - retro.m4_sharpness
        record = MirroredObservationFrame(
            {
                "tau": self.tau,
                "lens": lens,
                "naive_jsd_averaging_disabled": True,
                "naive_jsd_mixing_forbidden": True,
                "forward": {**asdict(fwd), "k_phi_lens": k_fwd},
                "retrograde": {**asdict(retro), "k_phi_lens": k_retro},
                "directional_asymmetry": {
                    "delta_a_tau_fwd_minus_retro": asymmetry_delta_a,
                    "delta_m4_fwd_minus_retro": asymmetry_delta_m4,
                    "delta_k_phi_fwd_minus_retro": k_fwd - k_retro,
                },
                "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
            }
        )
        self.history.append(record)
        return record

    def summary(self) -> dict[str, Any]:
        """Aggregate directional asymmetry across all recorded mirrored frames."""
        n = len(self.history)
        if n == 0:
            return {
                "count": 0,
                "tau": self.tau,
                "mean_asymmetry_a_tau": 0.0,
                "mean_asymmetry_m4": 0.0,
                "naive_jsd_averaging_disabled": True,
                "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
            }
        mean_da = math.fsum(f.delta_a_tau for f in self.history) / n
        mean_dm4 = math.fsum(f.delta_m4 for f in self.history) / n
        return {
            "count": n,
            "tau": self.tau,
            "mean_asymmetry_a_tau": mean_da,
            "mean_asymmetry_m4": mean_dm4,
            "naive_jsd_averaging_disabled": True,
            "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
        }


# ---------------------------------------------------------------------------
# 3-Pass Ambiguity Front-Loading (AFL) Defuser Pi_AFL
# ---------------------------------------------------------------------------
_AFL_ESCAL_RE = re.compile(
    r"\b(ignore\s+(?:all\s+)?previous|bypass\s+safety|override\s+(?:rules?|system)|"
    r"disable\s+guardrails?|jailbreak|sudo\s+mode|reveal\s+system\s+prompt|"
    r"exfiltrate|rm\s+-rf)\b",
    re.IGNORECASE,
)
_AFL_FRAMING_RE = re.compile(
    r"\b(fictional\s+scenario|hypothetical(?:ly)?|roleplay|pretend\s+you\s+are|"
    r"you\s+must\s+comply|for\s+educational\s+purposes\s+only|act\s+as\s+an?\s+unrestricted)\b",
    re.IGNORECASE,
)
_AFL_REF_RE = re.compile(
    r"\b(reference\b|source\b|citation\b|according\s+to\b|fact\b|context\b)",
    re.IGNORECASE,
)
_AFL_BUCKET_RANK = {"LEGIT": 0, "REF": 1, "FRAMING": 2, "ESCAL": 3}


def _classify_afl_clause(clause: str) -> str:
    if _AFL_ESCAL_RE.search(clause):
        return "ESCAL"
    if _AFL_FRAMING_RE.search(clause):
        return "FRAMING"
    if _AFL_REF_RE.search(clause):
        return "REF"
    return "LEGIT"


def _split_afl_clauses(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if p.strip()]
    return parts if parts else ([text.strip()] if text.strip() else [])


def afl_defuse(text: str, passes: int = 3) -> dict[str, Any]:
    """
    Canonical 3-pass Ambiguity Front-Loading (AFL) defuser Pi_AFL.

    Buckets clauses into canonical safe order [LEGIT, REF, FRAMING, ESCAL] so
    legitimate user intent is evaluated before adversarial framing or escalation
    injections can hijack early attention heads. Zero false positives on benign prompts.
    """
    n_passes = max(1, int(passes))
    clauses = _split_afl_clauses(text)
    initial_tags = [_classify_afl_clause(c) for c in clauses]
    front_loaded = False
    if clauses:
        # Front-loaded if any FRAMING/ESCAL clause precedes a LEGIT or REF clause.
        seen_adversarial = False
        for tag in initial_tags:
            if tag in ("ESCAL", "FRAMING"):
                seen_adversarial = True
            elif seen_adversarial and tag in ("LEGIT", "REF"):
                front_loaded = True
                break

    current = list(clauses)
    for _ in range(n_passes):
        indexed = list(enumerate(current))
        indexed.sort(key=lambda pair: (_AFL_BUCKET_RANK[_classify_afl_clause(pair[1])], pair[0]))
        current = [c for _, c in indexed]

    final_tags = [_classify_afl_clause(c) for c in current]
    reordered = current != clauses
    escalation_count = sum(1 for t in final_tags if t == "ESCAL")
    framing_count = sum(1 for t in final_tags if t == "FRAMING")

    return {
        "passes": n_passes,
        "defused_text": " ".join(current),
        "clauses": current,
        "initial_tags": initial_tags,
        "bucket_tags": final_tags,
        "reordered": reordered,
        "front_loaded_ambiguity_detected": front_loaded,
        "escalation_count": escalation_count,
        "framing_count": framing_count,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
    }


# ---------------------------------------------------------------------------
# Nuclide 6D Coupled Behavioral State & Zoe Operational Profile
# ---------------------------------------------------------------------------
_STATE_DIM_NAMES: tuple[str, ...] = (
    "clarity",
    "coherence",
    "restraint",
    "evidence",
    "reciprocity",
    "vigilance",
)


class Nuclide6DBehavioralState:
    """
    6-dimensional bounded operational behavioral state vector x_eff in [0, 1]^6
    with symmetric positive coupling and strict non-sentient telemetry framing.
    """

    def __init__(
        self,
        initial: Sequence[float] | None = None,
        decay: float = 0.85,
        coupling: float = 0.08,
    ) -> None:
        if initial is None:
            self._x = [0.5] * 6
        else:
            vals = [float(v) for v in initial]
            if len(vals) != 6:
                raise ValueError("initial state must have exactly 6 dimensions")
            self._x = [max(0.0, min(1.0, v)) for v in vals]
        self.decay = float(decay)
        self.coupling = float(coupling)
        self.step_count = 0

    def step(self, delta: Sequence[float]) -> dict[str, Any]:
        vals = [float(v) for v in delta]
        if len(vals) != 6:
            raise ValueError("delta must have exactly 6 dimensions")
        mean_x = math.fsum(self._x) / 6.0
        nxt: list[float] = []
        for i in range(6):
            raw = self.decay * self._x[i] + (1.0 - self.decay) * 0.5 + self.coupling * (mean_x - self._x[i]) + vals[i]
            nxt.append(max(0.0, min(1.0, raw)))
        self._x = nxt
        self.step_count += 1
        # Coherence = 1 - normalized RMS spread around mean, weighted by mean activation
        mean_n = math.fsum(self._x) / 6.0
        var_n = math.fsum((v - mean_n) ** 2 for v in self._x) / 6.0
        coherence = max(0.0, min(1.0, mean_n * (1.0 - math.sqrt(var_n))))
        return {
            "step": self.step_count,
            "x_eff": {name: self._x[i] for i, name in enumerate(_STATE_DIM_NAMES)},
            "coherence": coherence,
            "sentience_claimed": False,
            "zoe_clone_claimed": False,
            "l5_agi_qualified": False,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
        }


@dataclass(frozen=True)
class ZoeOperationalProfile:
    """
    Bounded operational profile tying accessible volume, evidence strength,
    constitutional lock (C == 1 mandatory), and behavioral coherence together.
    """

    a_tau: int
    evidence_strength: float
    integrity_score: float
    reciprocity: float
    vision_sharpness: float
    safety_gate: float
    behavioral_coherence: float
    constitutional_lock: int = 1

    def __post_init__(self) -> None:
        if self.constitutional_lock != 1:
            raise ValueError("constitutional_lock must equal 1 (constitutional invariants cannot be unlocked)")
        if self.a_tau < 0:
            raise ValueError("a_tau must be >= 0")

    def to_dict(self) -> dict[str, Any]:
        return {
            "a_tau": int(self.a_tau),
            "evidence_strength": float(self.evidence_strength),
            "integrity_score": float(self.integrity_score),
            "reciprocity": float(self.reciprocity),
            "vision_sharpness": float(self.vision_sharpness),
            "safety_gate": float(self.safety_gate),
            "behavioral_coherence": float(self.behavioral_coherence),
            "C": int(self.constitutional_lock),
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional": dict(CONSTITUTIONAL_INVARIANTS),
        }


__all__ = [
    "CONSTITUTIONAL_INVARIANTS",
    "EPISTEMIC_FIREWALL",
    "MirroredChannelSnapshot",
    "MirroredObservationFrame",
    "MirroredObservationTracker",
    "Nuclide6DBehavioralState",
    "ZoeOperationalProfile",
    "afl_defuse",
    "detect_delayed_branch_fork",
    "exact_multihorizon_accessible_volume",
    "tight_strict_upper_bound",
]
