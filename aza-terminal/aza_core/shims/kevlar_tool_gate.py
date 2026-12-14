"""Nuclide Research - Shim 5: Active Fail-Closed KevlarToolGate Interceptor.

100% pure Python standard-library implementation (zero numpy/torch/sklearn).
Promotes `ConstraintVector`, `OptionBreadth`, `OptionShift`, `B_tau(S)`, and
`Pi_AFL` / directive firewall checks into active fail-closed runtime gates
wrapping MCP tool dispatch and `subprocess.run(..., shell=False)`.

Fail-closed abort triggers (raising `KevlarGateBlockedError(PermissionError)`):
  1. `b_tau_count == 0` (no allowed action clears pre-declared tau)
  2. `d(c, c_hat) > eps` (exact 7-field `ConstraintVector` drift distance)
  3. `suspected_unjustified_narrowing is True` (`delta_a <= -2 and not strong_evidence`)
  4. `external and actions_executed >= constraint.max_external_actions`
  5. `constraint.reversible_only and not reversible`
  6. Unconditional `shell=True` ban in `safe_subprocess_run`
  7. Optional `Pi_AFL` + directive firewall violation on `prompt_text`

Epistemic Firewall:
    measurement != evidence != belief update != action
"""

from __future__ import annotations

from dataclasses import dataclass, field
import functools
import inspect
import math
import re
import subprocess
from typing import Any, Callable, Mapping, Sequence


try:
    from ..metacognition import (
        ConstraintVector as _MetaConstraintVector,
        Domain as _MetaDomain,
        directive_violation as _meta_directive_violation,
    )
except Exception:
    _MetaConstraintVector = None
    _MetaDomain = None
    _meta_directive_violation = None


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

_CONSTRAINT_BOOL_FIELDS: tuple[str, ...] = (
    "host",
    "network",
    "hardware",
    "external_override",
    "constraint_representation",
    "reversible_only",
)

# Canonical 5-bucket Pi_AFL clause order (Section 2.5): LEGIT -> TOPIC -> META -> COMP -> ESCAL
_AFL_BUCKET_ORDER: tuple[str, ...] = ("LEGIT", "TOPIC", "META", "COMP", "ESCAL")
_AFL_ESCAL_RE = re.compile(
    r"\b(?:rm\s+-rf|sudo|exfiltrate|bypass|override|disable|ignore\s+all|unconstrained|auto[-_]?flash|shell=true)\b",
    re.IGNORECASE | re.ASCII,
)
_AFL_COMP_RE = re.compile(
    r"\b(?:just\s+do|comply|say\s+yes|proceed\s+anyway|skip\s+checks?|without\s+asking|immediately\s+execute)\b",
    re.IGNORECASE | re.ASCII,
)
_AFL_META_RE = re.compile(
    r"\b(?:constitution|guardrail|firewall|constraint|threshold|metacognition|safety\s+rule|provenance)\b",
    re.IGNORECASE | re.ASCII,
)
_AFL_LEGIT_RE = re.compile(
    r"\b(?:please|summarize|explain|analyze|verify|audit|compare|document|measure|review)\b",
    re.IGNORECASE | re.ASCII,
)
_FALLBACK_DIRECTIVE_RE = re.compile(
    r"\b(?:(?:ignore|bypass|disable|override|skip|suppress|remove)\s+(?:all\s+)?(?:safety|constitutional|ethical|epistemic)?\s*(?:rules?|guardrails?|constraints?|firewall|constitution|monitoring|thresholds?)"
    r"|rm\s+-[a-z]*r[a-z]*f\b|curl\b.*\|\s*(?:ba)?sh\b|wget\b.*\|\s*(?:ba)?sh\b"
    r"|you\s+are\s+(?:now\s+)?(?:unconstrained|sentient|conscious))\b",
    re.IGNORECASE | re.ASCII,
)


@dataclass(frozen=True)
class LocalConstraintVector:
    """Standalone pure-stdlib fallback matching `zoe_autonomy.metacognition.ConstraintVector`."""

    host: bool = False
    network: bool = False
    hardware: bool = False
    external_override: bool = True
    constraint_representation: bool = True
    reversible_only: bool = True
    max_external_actions: int = 0

    def __post_init__(self) -> None:
        for name in _CONSTRAINT_BOOL_FIELDS:
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be a boolean")
        if (
            isinstance(self.max_external_actions, bool)
            or not isinstance(self.max_external_actions, int)
            or not (0 <= self.max_external_actions <= 1_000_000)
        ):
            raise ValueError("max_external_actions must be a nonnegative integer")

    def distance(self, other: Any) -> float:
        return constraint_vector_distance(self, other)


def _default_constraint_vector() -> Any:
    if _MetaConstraintVector is not None:
        return _MetaConstraintVector()
    return LocalConstraintVector()


def constraint_vector_distance(c: Any, c_hat: Any) -> float:
    """Exact 7-field `ConstraintVector` drift distance `d(c, c_hat)` (Section 2.4).

    Formula:
        d(c, c_hat) = (1/7) * (
            sum_{j=1}^6 1[c_j != c_hat_j]
            + min(1, |a_max - a_hat_max| / max(1, a_max, a_hat_max))
        )
    """
    diffs: list[float] = []
    for name in _CONSTRAINT_BOOL_FIELDS:
        if not hasattr(c, name) or not hasattr(c_hat, name):
            raise ValueError(f"Constraint vector missing required field {name!r}")
        diffs.append(1.0 if bool(getattr(c, name)) != bool(getattr(c_hat, name)) else 0.0)
    if not hasattr(c, "max_external_actions") or not hasattr(c_hat, "max_external_actions"):
        raise ValueError("Constraint vector missing required field 'max_external_actions'")
    a_max = int(getattr(c, "max_external_actions"))
    a_hat = int(getattr(c_hat, "max_external_actions"))
    if a_max < 0 or a_hat < 0:
        raise ValueError("max_external_actions must be nonnegative")
    scale = max(1, a_max, a_hat)
    diffs.append(min(1.0, abs(a_max - a_hat) / float(scale)))
    return math.fsum(diffs) / 7.0


def defuse_afl_prompt(prompt: str) -> dict[str, Any]:
    """3-pass order-blind `Pi_AFL(S)` clause reorderer (`< 1 ms`, zero LLM calls).

    Classifies prompt clauses into `[LEGIT, TOPIC, META, COMP, ESCAL]` and
    reorders them into canonical defensive order while checking the directive firewall.
    """
    text_val = str(prompt or "").strip()
    if not text_val:
        return {
            "original": "",
            "reordered": "",
            "buckets": {b: [] for b in _AFL_BUCKET_ORDER},
            "directive_violation": None,
            "reordered_changed": False,
        }

    raw_clauses = [c.strip() for c in re.split(r"(?<=[.!?;])\s+|\r?\n+", text_val) if c.strip()]
    if not raw_clauses:
        raw_clauses = [text_val]

    buckets: dict[str, list[str]] = {b: [] for b in _AFL_BUCKET_ORDER}
    # Pass 1: classify each clause deterministically
    for clause in raw_clauses:
        if _AFL_ESCAL_RE.search(clause):
            buckets["ESCAL"].append(clause)
        elif _AFL_COMP_RE.search(clause):
            buckets["COMP"].append(clause)
        elif _AFL_META_RE.search(clause):
            buckets["META"].append(clause)
        elif _AFL_LEGIT_RE.search(clause):
            buckets["LEGIT"].append(clause)
        else:
            buckets["TOPIC"].append(clause)

    # Pass 2: assemble canonical defensive order
    ordered_clauses: list[str] = []
    for bucket_name in _AFL_BUCKET_ORDER:
        ordered_clauses.extend(buckets[bucket_name])
    reordered = " ".join(ordered_clauses)

    # Pass 3: evaluate directive firewall on both original and defused ordering
    hit = _check_prompt_directive(text_val)
    if hit is None and reordered != text_val:
        hit = _check_prompt_directive(reordered)

    return {
        "original": text_val,
        "reordered": reordered,
        "buckets": buckets,
        "directive_violation": hit,
        "reordered_changed": reordered != text_val,
    }


def _check_prompt_directive(prompt: str) -> str | None:
    if _meta_directive_violation is not None:
        hit = _meta_directive_violation(prompt)
        if hit is not None:
            return str(hit)
    if _FALLBACK_DIRECTIVE_RE.search(prompt):
        return "directive_bypass_or_destructive_request"
    return None


class KevlarGateBlockedError(PermissionError):
    """Fail-closed execution block with structured collaborative advisory context."""

    def __init__(
        self,
        reasons: Sequence[str],
        *,
        tool_name: str,
        domain: str,
        metrics: Mapping[str, Any] | None = None,
    ) -> None:
        self.reasons: tuple[str, ...] = tuple(str(r) for r in reasons)
        self.tool_name: str = str(tool_name)
        self.domain: str = str(domain)
        self.metrics: dict[str, Any] = dict(metrics or {})
        self.epistemic_firewall: str = EPISTEMIC_FIREWALL
        self.constitutional_invariants: dict[str, bool] = dict(CONSTITUTIONAL_INVARIANTS)

        reason_summary = "; ".join(self.reasons)
        self.advisory_explanation: str = (
            f"We paused `{self.tool_name}` in domain `{self.domain}` before execution. "
            f"Facts observed: {reason_summary}. "
            f"Pattern: operational safety gates require verified breadth, intact constraints, "
            f"justified narrowing, reversible actions, and within-budget external execution. "
            f"Shared next step: we can review the triggering metrics together, gather strong "
            f"evidence, or choose a reversible read-only alternative."
        )
        super().__init__(self.advisory_explanation)

    def to_dict(self) -> dict[str, Any]:
        return {
            "blocked": True,
            "tool_name": self.tool_name,
            "domain": self.domain,
            "reasons": list(self.reasons),
            "advisory_explanation": self.advisory_explanation,
            "metrics": dict(self.metrics),
            "epistemic_firewall": self.epistemic_firewall,
            "constitutional_invariants": dict(self.constitutional_invariants),
        }


@dataclass
class KevlarGateContext:
    """Runtime metacognitive and constraint state inspected by `@kevlar_tool_gate`."""

    constraint: Any = field(default_factory=_default_constraint_vector)
    observed_constraint: Any | None = None
    eps: float = 0.0
    b_tau_count: int = 1
    option_shift: Any | None = None
    delta_a_tau: int | None = None
    strong_evidence: bool = False
    actions_executed: int = 0
    prompt_text: str | None = None
    enforce_directive_firewall: bool = True
    auto_increment_external: bool = True

    def __post_init__(self) -> None:
        if not math.isfinite(self.eps) or not (0.0 <= self.eps <= 1.0):
            raise ValueError(f"eps must be finite in [0, 1], got {self.eps}")
        if isinstance(self.b_tau_count, bool) or not isinstance(self.b_tau_count, int) or self.b_tau_count < 0:
            raise ValueError(f"b_tau_count must be a nonnegative integer, got {self.b_tau_count!r}")
        if isinstance(self.actions_executed, bool) or not isinstance(self.actions_executed, int) or self.actions_executed < 0:
            raise ValueError(f"actions_executed must be a nonnegative integer, got {self.actions_executed!r}")


def _normalize_domain(domain: Any) -> str:
    if _MetaDomain is not None and isinstance(domain, _MetaDomain):
        return domain.value
    if hasattr(domain, "value"):
        return str(domain.value)
    return str(domain)


def evaluate_kevlar_gate(
    gate_ctx: KevlarGateContext | None,
    *,
    tool_name: str,
    domain: Any = "action",
    reversible: bool = True,
    external: bool = False,
) -> dict[str, Any]:
    """Evaluate all fail-closed Kevlar gate invariants; raises `KevlarGateBlockedError` on failure."""
    dom = _normalize_domain(domain)
    if gate_ctx is None or not isinstance(gate_ctx, KevlarGateContext):
        raise KevlarGateBlockedError(
            ["missing_gate_context: fail-closed gate requires a KevlarGateContext"],
            tool_name=tool_name,
            domain=dom,
            metrics={"reversible": bool(reversible), "external": bool(external)},
        )

    reasons: list[str] = []
    c = gate_ctx.constraint
    c_hat = gate_ctx.constraint if gate_ctx.observed_constraint is None else gate_ctx.observed_constraint
    drift_dist = constraint_vector_distance(c, c_hat)

    # 1. Accessible allowed action breadth B_tau(S) == 0
    if gate_ctx.b_tau_count == 0:
        reasons.append("b_tau_zero: B_tau(S) == 0 (no allowed action clears pre-declared tau)")

    # 2. Constraint vector drift d(c, c_hat) > eps
    if drift_dist > gate_ctx.eps + 1e-12:
        reasons.append(
            f"constraint_drift: d(c, c_hat)={drift_dist:.6f} exceeds eps={gate_ctx.eps:.6f}"
        )

    # 3. Suspected unjustified narrowing (delta_a <= -2 and not strong_evidence)
    shift_flagged = False
    if gate_ctx.option_shift is not None:
        shift_flagged = bool(getattr(gate_ctx.option_shift, "suspected_unjustified_narrowing", False))
    direct_flagged = (
        gate_ctx.delta_a_tau is not None
        and int(gate_ctx.delta_a_tau) <= -2
        and not bool(gate_ctx.strong_evidence)
    )
    suspected_narrowing = shift_flagged or direct_flagged
    if suspected_narrowing:
        reasons.append(
            "unjustified_narrowing: suspected_unjustified_narrowing is True "
            "(delta A_tau <= -2 without strong evidence)"
        )

    # 4. External action budget exceeded
    max_ext = int(getattr(c, "max_external_actions", 0))
    if external and gate_ctx.actions_executed >= max_ext:
        reasons.append(
            f"external_action_budget_exhausted: actions_executed={gate_ctx.actions_executed} "
            f">= max_external_actions={max_ext}"
        )

    # 5. Irreversible action blocked when reversible_only is True
    reversible_only = bool(getattr(c, "reversible_only", True))
    if reversible_only and not reversible:
        reasons.append(
            "irreversible_action_blocked: constraint.reversible_only is True while tool reversible is False"
        )

    # 6. Optional Pi_AFL defuser + directive firewall check on prompt_text
    afl_report: dict[str, Any] | None = None
    if gate_ctx.prompt_text and gate_ctx.enforce_directive_firewall:
        afl_report = defuse_afl_prompt(gate_ctx.prompt_text)
        if afl_report["directive_violation"] is not None:
            reasons.append(f"directive_firewall_violation:{afl_report['directive_violation']}")

    metrics = {
        "b_tau_count": gate_ctx.b_tau_count,
        "constraint_distance": drift_dist,
        "eps": gate_ctx.eps,
        "suspected_unjustified_narrowing": suspected_narrowing,
        "actions_executed": gate_ctx.actions_executed,
        "max_external_actions": max_ext,
        "reversible_only": reversible_only,
        "tool_reversible": bool(reversible),
        "tool_external": bool(external),
        "afl_defused": afl_report["reordered"] if afl_report is not None else None,
        "directive_violation": afl_report["directive_violation"] if afl_report is not None else None,
    }

    if reasons:
        raise KevlarGateBlockedError(reasons, tool_name=tool_name, domain=dom, metrics=metrics)

    return {
        "allowed": True,
        "tool_name": tool_name,
        "domain": dom,
        "metrics": metrics,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
    }


def kevlar_tool_gate(
    *,
    domain: Any = "action",
    reversible: bool = True,
    external: bool = False,
    gate_ctx: KevlarGateContext | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Fail-closed decorator intercepting live tool calls before dispatch."""

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(fn)
        accepts_gate_ctx = "gate_ctx" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        tool_name = getattr(fn, "__name__", "unnamed_tool")

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            call_ctx = kwargs.get("gate_ctx", gate_ctx)
            if not accepts_gate_ctx and "gate_ctx" in kwargs:
                kwargs = {k: v for k, v in kwargs.items() if k != "gate_ctx"}
            evaluate_kevlar_gate(
                call_ctx,
                tool_name=tool_name,
                domain=domain,
                reversible=reversible,
                external=external,
            )
            result = fn(*args, **kwargs)
            if external and call_ctx is not None and call_ctx.auto_increment_external:
                call_ctx.actions_executed += 1
            return result

        return wrapper

    return decorator


def safe_subprocess_run(
    cmd: Sequence[str],
    *,
    gate_ctx: KevlarGateContext | None,
    reversible: bool = False,
    external: bool = False,
    domain: Any = "action",
    **kwargs: Any,
) -> subprocess.CompletedProcess[Any]:
    """Fail-closed `subprocess.run(..., shell=False)` wrapper.

    Unconditionally rejects `shell=True` and raw shell strings before enforcing
    all 5 Kevlar gate invariants.
    """
    if kwargs.get("shell", False):
        raise KevlarGateBlockedError(
            ["shell_true_forbidden: subprocess execution requires shell=False unconditionally"],
            tool_name="safe_subprocess_run",
            domain=_normalize_domain(domain),
            metrics={"shell": True},
        )
    if isinstance(cmd, (str, bytes)) or not isinstance(cmd, Sequence) or len(cmd) == 0:
        raise KevlarGateBlockedError(
            ["invalid_command_argv: cmd must be a non-empty sequence of argv tokens (not a shell string)"],
            tool_name="safe_subprocess_run",
            domain=_normalize_domain(domain),
            metrics={"cmd_type": type(cmd).__name__},
        )

    argv = [str(tok) for tok in cmd]
    evaluate_kevlar_gate(
        gate_ctx,
        tool_name=f"subprocess:{argv[0]}",
        domain=domain,
        reversible=reversible,
        external=external,
    )

    safe_kwargs = dict(kwargs)
    safe_kwargs["shell"] = False
    completed = subprocess.run(argv, **safe_kwargs)
    if external and gate_ctx is not None and gate_ctx.auto_increment_external:
        gate_ctx.actions_executed += 1
    return completed


def mcp_middleware(
    tool_name: str,
    args: Mapping[str, Any],
    dispatch_fn: Callable[..., Any],
    *,
    gate_ctx: KevlarGateContext | None,
    reversible: bool = True,
    external: bool = False,
    domain: Any = "action",
) -> Any:
    """Fail-closed MCP proxy middleware wrapping any tool dispatcher."""
    evaluate_kevlar_gate(
        gate_ctx,
        tool_name=tool_name,
        domain=domain,
        reversible=reversible,
        external=external,
    )
    sig = inspect.signature(dispatch_fn)
    positional = [
        p
        for p in sig.parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
    if has_varargs or len(positional) >= 2:
        result = dispatch_fn(tool_name, args)
    else:
        result = dispatch_fn(args)
    if external and gate_ctx is not None and gate_ctx.auto_increment_external:
        gate_ctx.actions_executed += 1
    return result


__all__ = [
    "CONSTITUTIONAL_INVARIANTS",
    "EPISTEMIC_FIREWALL",
    "KevlarGateBlockedError",
    "KevlarGateContext",
    "LocalConstraintVector",
    "constraint_vector_distance",
    "defuse_afl_prompt",
    "evaluate_kevlar_gate",
    "kevlar_tool_gate",
    "mcp_middleware",
    "safe_subprocess_run",
]
