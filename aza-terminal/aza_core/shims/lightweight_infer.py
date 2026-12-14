"""Nuclide Research - Shim 2: Lightweight Pure-Stdlib Metacognitive Inference.

Pure Python standard-library runtime designed for both Desktop x86_64 and
Pixel 7 Debian 13 aarch64 AVF VM (`/home/droid/aza-terminal/aza_core/`,
`VmRSS <= 45 MiB`). Zero `torch`, `triton`, `faiss`, `sklearn`, or eager
`numpy` imports.

Provides:
  - `IsotonicRbfCalibrator`: loads a `< 64 KB` SHA-256-verified JSON table
    (`schema = "zoe-metacog-calibration/v1"`) containing RBF-SVM support
    vectors, Platt sigmoid coefficients, and PAVA isotonic step knots,
    evaluating `predict_proba(z_vec)` in `< 50 us` using `math.exp` + `bisect`.
  - `Int8RingBuffer`: fixed-capacity (`<= 4096` entries) zero-heap `array('b')`
    asymmetric INT8 quantized vector ring buffer (`< 2 MiB` RSS) for Stage-1
    Soroban candidate recall.
  - `assert_no_heavy_ml_imports`: hard import-ban verifier.

Epistemic Firewall:
    measurement != evidence != belief update != action
"""

from __future__ import annotations

import array
import bisect
from dataclasses import dataclass
import hashlib
import heapq
import hmac
import json
import math
from pathlib import Path
import sys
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

CALIBRATION_SCHEMA: str = "zoe-metacog-calibration/v1"
MAX_CALIBRATION_BYTES: int = 65536
MAX_RING_BUFFER_ENTRIES: int = 4096
BANNED_HEAVY_MODULES: tuple[str, ...] = ("torch", "triton", "faiss", "sklearn")


def detect_heavy_ml_imports(extra_banned: Sequence[str] = ()) -> list[str]:
    """Return any banned heavy ML modules currently loaded in `sys.modules`."""
    banned = tuple(BANNED_HEAVY_MODULES) + tuple(extra_banned)
    return [name for name in banned if name in sys.modules]


def assert_no_heavy_ml_imports(extra_banned: Sequence[str] = ()) -> bool:
    """Hard import-ban guard for aza-terminal (`VmRSS <= 45 MiB`).

    Raises RuntimeError if any of (`torch`, `triton`, `faiss`, `sklearn`) or
    `extra_banned` are present in `sys.modules`. Returns True when clean.
    """
    offending = detect_heavy_ml_imports(extra_banned=extra_banned)
    if offending:
        joined = ", ".join(offending)
        raise RuntimeError(
            f"Hard import ban violated in lightweight runtime: loaded [{joined}]"
        )
    return True


def default_calibration_path() -> Path:
    """Return the default bundled SHA-256-verified calibration artifact path."""
    return Path(__file__).resolve().parent / "metacog_calibration.v1.json"


def compute_calibration_payload_sha256(payload: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 digest over all calibration fields except `payload_sha256`."""
    body = {k: v for k, v in payload.items() if k != "payload_sha256"}
    canonical = json.dumps(
        body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _stable_sigmoid(x: float) -> float:
    """Overflow-safe logistic sigmoid in pure Python."""
    if x >= 35.0:
        return 1.0 / (1.0 + math.exp(-35.0))
    if x <= -35.0:
        return 1.0 / (1.0 + math.exp(35.0))
    if x >= 0.0:
        return 1.0 / (1.0 + math.exp(-x))
    ex = math.exp(x)
    return ex / (1.0 + ex)


@dataclass(frozen=True)
class CalibrationDecision:
    """Structured advisory calibration measurement (never self-authorizing)."""

    raw_margin: float
    platt_prob: float
    calibrated_prob: float
    threshold: float
    accept_recommendation: bool
    schema: str
    payload_sha256: str
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    advisory_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_margin": self.raw_margin,
            "platt_prob": self.platt_prob,
            "calibrated_prob": self.calibrated_prob,
            "threshold": self.threshold,
            "accept_recommendation": self.accept_recommendation,
            "schema": self.schema,
            "payload_sha256": self.payload_sha256,
            "epistemic_firewall": self.epistemic_firewall,
            "advisory_only": self.advisory_only,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }


class IsotonicRbfCalibrator:
    """Pure-stdlib RBF-SVM + Platt + PAVA isotonic calibrator (`< 50 us`/call).

    Loads a `< 64 KB` SHA-256-verified JSON table matching
    `schema = "zoe-metacog-calibration/v1"` and evaluates calibrated correctness
    probabilities using only `math.exp` and `bisect.bisect_right`.
    """

    def __init__(self, payload: Mapping[str, Any], *, verify_sha256: bool = True) -> None:
        if not isinstance(payload, Mapping):
            raise ValueError("Calibration payload must be a JSON mapping")

        schema = payload.get("schema")
        if schema != CALIBRATION_SCHEMA:
            raise ValueError(
                f"Unsupported calibration schema {schema!r}; expected {CALIBRATION_SCHEMA!r}"
            )

        declared_hash = payload.get("payload_sha256")
        if not isinstance(declared_hash, str) or len(declared_hash) != 64:
            raise ValueError("Calibration payload must include a 64-hex `payload_sha256`")
        computed_hash = compute_calibration_payload_sha256(payload)
        if verify_sha256 and not hmac.compare_digest(declared_hash.lower(), computed_hash):
            raise ValueError(
                "Calibration payload SHA-256 verification failed: artifact may be tampered"
            )

        feature_names = payload.get("feature_names")
        if not isinstance(feature_names, list) or not feature_names:
            raise ValueError("Calibration payload must define non-empty `feature_names`")
        self.feature_names: tuple[str, ...] = tuple(str(name) for name in feature_names)
        self.n_features: int = len(self.feature_names)

        raw_mean = payload.get("feature_mean", [0.0] * self.n_features)
        raw_scale = payload.get("feature_scale", [1.0] * self.n_features)
        if len(raw_mean) != self.n_features or len(raw_scale) != self.n_features:
            raise ValueError("feature_mean and feature_scale must match feature_names length")
        self._mean: tuple[float, ...] = tuple(float(m) for m in raw_mean)
        inv_scales: list[float] = []
        for sc in raw_scale:
            scf = float(sc)
            if not math.isfinite(scf) or scf <= 0.0:
                raise ValueError(f"feature_scale entries must be finite and > 0, got {sc}")
            inv_scales.append(1.0 / scf)
        self._inv_scale: tuple[float, ...] = tuple(inv_scales)

        platt = payload.get("platt")
        if not isinstance(platt, Mapping) or "a" not in platt or "b" not in platt:
            raise ValueError("Calibration payload must define `platt` with `a` and `b`")
        self.platt_a: float = float(platt["a"])
        self.platt_b: float = float(platt["b"])
        if not (math.isfinite(self.platt_a) and math.isfinite(self.platt_b)):
            raise ValueError("Platt coefficients must be finite")

        rbf = payload.get("rbf_svm")
        if not isinstance(rbf, Mapping):
            raise ValueError("Calibration payload must define `rbf_svm`")
        self.gamma: float = float(rbf["gamma"])
        self.bias: float = float(rbf["bias"])
        if not (math.isfinite(self.gamma) and self.gamma > 0.0 and math.isfinite(self.bias)):
            raise ValueError("rbf_svm requires finite gamma > 0 and finite bias")
        self._neg_gamma: float = -self.gamma

        sv_entries = rbf.get("support_vectors")
        if not isinstance(sv_entries, list) or not sv_entries:
            raise ValueError("rbf_svm requires at least one support vector")
        compiled_svs: list[tuple[float, tuple[float, ...]]] = []
        for entry in sv_entries:
            alpha_i = float(entry["alpha"])
            y_i = float(entry["y"])
            sv_i = tuple(float(v) for v in entry["sv"])
            if len(sv_i) != self.n_features:
                raise ValueError(
                    f"Support vector dim {len(sv_i)} does not match n_features {self.n_features}"
                )
            if not (
                math.isfinite(alpha_i)
                and math.isfinite(y_i)
                and all(math.isfinite(v) for v in sv_i)
            ):
                raise ValueError("Support vector coefficients and coordinates must be finite")
            compiled_svs.append((alpha_i * y_i, sv_i))
        self._sv_terms: tuple[tuple[float, tuple[float, ...]], ...] = tuple(compiled_svs)

        raw_knots = payload.get("isotonic_knots")
        if not isinstance(raw_knots, list) or len(raw_knots) < 2:
            raise ValueError("isotonic_knots requires at least 2 (x, y) pairs")
        knot_xs: list[float] = []
        knot_ys: list[float] = []
        prev_x = -math.inf
        prev_y = -math.inf
        for pair in raw_knots:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ValueError("Each isotonic knot must be a 2-element [x, y] pair")
            kx, ky = float(pair[0]), float(pair[1])
            if not (math.isfinite(kx) and math.isfinite(ky)):
                raise ValueError("Isotonic knots must be finite")
            if kx < prev_x - 1e-12:
                raise ValueError("Isotonic knot x coordinates must be non-decreasing")
            if ky < prev_y - 1e-12 or not (0.0 <= ky <= 1.0):
                raise ValueError("Isotonic knot y values must be non-decreasing in [0, 1]")
            knot_xs.append(kx)
            knot_ys.append(ky)
            prev_x = kx
            prev_y = ky
        self._knot_xs: tuple[float, ...] = tuple(knot_xs)
        self._knot_ys: tuple[float, ...] = tuple(knot_ys)
        self._n_knots: int = len(self._knot_xs)

        self.decision_threshold: float = float(payload.get("decision_threshold", 0.5))
        self.schema: str = CALIBRATION_SCHEMA
        self.payload_sha256: str = computed_hash
        self.metadata: dict[str, Any] = {
            "organization": str(payload.get("organization", "Nuclide Research")),
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
            "n_support_vectors": len(self._sv_terms),
            "n_isotonic_knots": self._n_knots,
        }

    @classmethod
    def from_json_bytes(cls, raw_bytes: bytes, *, verify_sha256: bool = True) -> "IsotonicRbfCalibrator":
        if len(raw_bytes) >= MAX_CALIBRATION_BYTES:
            raise ValueError(
                f"Calibration artifact exceeds strict 64 KB ceiling: {len(raw_bytes)} >= {MAX_CALIBRATION_BYTES}"
            )
        payload = json.loads(raw_bytes.decode("utf-8"))
        return cls(payload, verify_sha256=verify_sha256)

    @classmethod
    def from_json(cls, raw_text: str, *, verify_sha256: bool = True) -> "IsotonicRbfCalibrator":
        return cls.from_json_bytes(raw_text.encode("utf-8"), verify_sha256=verify_sha256)

    @classmethod
    def from_json_file(
        cls,
        path: str | Path | None = None,
        *,
        verify_sha256: bool = True,
    ) -> "IsotonicRbfCalibrator":
        target = default_calibration_path() if path is None else Path(path)
        raw_bytes = target.read_bytes()
        return cls.from_json_bytes(raw_bytes, verify_sha256=verify_sha256)

    def decision_function(self, z_vec: Sequence[float]) -> float:
        """Compute RBF-SVM raw decision margin f(z) in pure Python."""
        n = self.n_features
        if len(z_vec) != n:
            raise ValueError(f"Expected {n}-D feature vector, got {len(z_vec)}-D")
        mean = self._mean
        inv_scale = self._inv_scale
        x = tuple((float(z_vec[d]) - mean[d]) * inv_scale[d] for d in range(n))
        neg_gamma = self._neg_gamma
        exp_fn = math.exp
        total = self.bias
        for coef, sv in self._sv_terms:
            sq_dist = 0.0
            for d in range(n):
                diff = x[d] - sv[d]
                sq_dist += diff * diff
            total += coef * exp_fn(neg_gamma * sq_dist)
        return total

    def _apply_isotonic(self, p_platt: float) -> float:
        """Piecewise-linear monotone isotonic lookup via `bisect.bisect_right`."""
        xs = self._knot_xs
        ys = self._knot_ys
        if p_platt <= xs[0]:
            return ys[0]
        last = self._n_knots - 1
        if p_platt >= xs[last]:
            return ys[last]
        idx = bisect.bisect_right(xs, p_platt)
        if idx <= 0:
            return ys[0]
        if idx > last:
            return ys[last]
        x0 = xs[idx - 1]
        x1 = xs[idx]
        y0 = ys[idx - 1]
        y1 = ys[idx]
        span = x1 - x0
        if span <= 1e-15:
            return y1
        t = (p_platt - x0) / span
        val = y0 + t * (y1 - y0)
        if val < 0.0:
            return 0.0
        if val > 1.0:
            return 1.0
        return val

    def predict_proba(self, z_vec: Sequence[float]) -> float:
        """Evaluate calibrated correctness probability P_cal(correct | z_vec) in `< 50 us`."""
        margin = self.decision_function(z_vec)
        p_platt = _stable_sigmoid(self.platt_a * margin + self.platt_b)
        return self._apply_isotonic(p_platt)

    def evaluate(
        self,
        z_vec: Sequence[float],
        *,
        threshold: float | None = None,
    ) -> CalibrationDecision:
        """Evaluate full advisory calibration decision preserving Epistemic Firewall."""
        thr = self.decision_threshold if threshold is None else float(threshold)
        margin = self.decision_function(z_vec)
        p_platt = _stable_sigmoid(self.platt_a * margin + self.platt_b)
        p_cal = self._apply_isotonic(p_platt)
        return CalibrationDecision(
            raw_margin=margin,
            platt_prob=p_platt,
            calibrated_prob=p_cal,
            threshold=thr,
            accept_recommendation=bool(p_cal >= thr),
            schema=self.schema,
            payload_sha256=self.payload_sha256,
        )


def quantize_asymmetric_int8(vec: Sequence[float]) -> tuple[list[int], float, int]:
    """Asymmetric INT8 quantization over [-128, 127].

    Formula:
        S = (max - min) / 255
        Z = round(-min / S) - 128
        q = clamp(round(v / S + Z), -128, 127)
    """
    if not vec:
        raise ValueError("Cannot quantize an empty vector")
    vals = [float(v) for v in vec]
    if any(not math.isfinite(v) for v in vals):
        raise ValueError("Vector contains non-finite values")
    v_min = min(vals)
    v_max = max(vals)
    span = v_max - v_min
    if span <= 1e-12:
        if abs(v_min) <= 1e-12:
            return [0] * len(vals), 1.0, 0
        lo = min(0.0, v_min)
        hi = max(0.0, v_max)
        scale = (hi - lo) / 255.0
        zero_point = int(round(-lo / scale)) - 128
    else:
        scale = span / 255.0
        zero_point = int(round(-v_min / scale)) - 128

    inv_scale = 1.0 / scale
    q_vals: list[int] = []
    for v in vals:
        q = int(round(v * inv_scale + zero_point))
        if q < -128:
            q = -128
        elif q > 127:
            q = 127
        q_vals.append(q)
    return q_vals, scale, zero_point


class Int8RingBuffer:
    """Fixed-capacity zero-heap `array('b')` asymmetric INT8 vector ring buffer.

    Designed for Stage-1 Soroban Two-Tower / Matrix-Factorization candidate
    retrieval under strict `< 2 MiB` memory overhead (`max_entries <= 4096`).
    """

    def __init__(self, dim: int, max_entries: int = MAX_RING_BUFFER_ENTRIES) -> None:
        if isinstance(dim, bool) or not isinstance(dim, int) or dim < 1:
            raise ValueError(f"dim must be a positive integer, got {dim!r}")
        if (
            isinstance(max_entries, bool)
            or not isinstance(max_entries, int)
            or not (1 <= max_entries <= MAX_RING_BUFFER_ENTRIES)
        ):
            raise ValueError(
                f"max_entries must be an integer in [1, {MAX_RING_BUFFER_ENTRIES}], got {max_entries!r}"
            )
        self.dim: int = dim
        self.max_entries: int = max_entries
        self._data: array.array = array.array("b", [0]) * (max_entries * dim)
        self._scales: array.array = array.array("d", [0.0]) * max_entries
        self._zero_points: array.array = array.array("q", [0]) * max_entries
        self._ids: list[str | None] = [None] * max_entries
        self._write_pos: int = 0
        self._count: int = 0
        self._total_appended: int = 0

    def __len__(self) -> int:
        return self._count

    @property
    def total_appended(self) -> int:
        return self._total_appended

    def buffer_bytes(self) -> int:
        """Exact byte size of the contiguous numeric storage arrays."""
        return (
            len(self._data) * self._data.itemsize
            + len(self._scales) * self._scales.itemsize
            + len(self._zero_points) * self._zero_points.itemsize
        )

    def append(self, item_id: str, vec: Sequence[float]) -> int:
        """Quantize and store `vec` into the next ring slot; returns slot index."""
        if not isinstance(item_id, str) or not item_id:
            raise ValueError("item_id must be a non-empty string")
        if len(vec) != self.dim:
            raise ValueError(f"Expected vector of length {self.dim}, got {len(vec)}")

        q_vals, scale, zero_point = quantize_asymmetric_int8(vec)
        slot = self._write_pos
        base = slot * self.dim
        data = self._data
        for j in range(self.dim):
            data[base + j] = q_vals[j]
        self._scales[slot] = scale
        self._zero_points[slot] = zero_point
        self._ids[slot] = item_id

        self._write_pos = (slot + 1) % self.max_entries
        if self._count < self.max_entries:
            self._count += 1
        self._total_appended += 1
        return slot

    def dequantize_slot(self, slot: int) -> list[float]:
        """Reconstruct dequantized float vector at `slot`."""
        if not (0 <= slot < self._count):
            raise IndexError(f"slot {slot} out of active range [0, {self._count})")
        base = slot * self.dim
        scale = self._scales[slot]
        zp = self._zero_points[slot]
        data = self._data
        return [(data[base + j] - zp) * scale for j in range(self.dim)]

    def query(
        self,
        query_vec: Sequence[float],
        top_k: int = 10,
    ) -> list[tuple[str, float]]:
        """Return top-k `(item_id, dot_score)` candidates by dequantized dot product.

        Uses the exact factored identity:
            sum_j q_j * (b_j - Z) * S = S * (sum_j q_j * b_j - Z * sum_j q_j)
        """
        if len(query_vec) != self.dim:
            raise ValueError(f"Expected query vector of length {self.dim}, got {len(query_vec)}")
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
            raise ValueError(f"top_k must be a positive integer, got {top_k!r}")
        if self._count == 0:
            return []

        q_tuple = tuple(float(v) for v in query_vec)
        if any(not math.isfinite(v) for v in q_tuple):
            raise ValueError("query_vec contains non-finite values")
        q_sum = math.fsum(q_tuple)

        dim = self.dim
        data = self._data
        scales = self._scales
        zps = self._zero_points
        ids = self._ids
        scored: list[tuple[float, str]] = []

        for slot in range(self._count):
            base = slot * dim
            raw_dot = 0.0
            for j in range(dim):
                raw_dot += q_tuple[j] * data[base + j]
            score = scales[slot] * (raw_dot - zps[slot] * q_sum)
            item_id = ids[slot]
            if item_id is not None:
                scored.append((score, item_id))

        k = min(top_k, len(scored))
        best = heapq.nlargest(k, scored, key=lambda pair: (pair[0], pair[1]))
        return [(item_id, score) for score, item_id in best]


Int8SorobanRingBuffer = Int8RingBuffer

__all__ = [
    "BANNED_HEAVY_MODULES",
    "CALIBRATION_SCHEMA",
    "CONSTITUTIONAL_INVARIANTS",
    "CalibrationDecision",
    "EPISTEMIC_FIREWALL",
    "Int8RingBuffer",
    "Int8SorobanRingBuffer",
    "IsotonicRbfCalibrator",
    "MAX_CALIBRATION_BYTES",
    "MAX_RING_BUFFER_ENTRIES",
    "assert_no_heavy_ml_imports",
    "compute_calibration_payload_sha256",
    "default_calibration_path",
    "detect_heavy_ml_imports",
    "quantize_asymmetric_int8",
]
