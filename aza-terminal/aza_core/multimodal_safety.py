"""Nuclide Research - Section 7: Continuous Multimodal Streaming, Mindful Guided Vision & Embodied/Lifeline Safety.

100% pure Python standard-library implementation (`math`, `dataclasses`, `typing`)
with ZERO `torch`, `triton`, `faiss`, `sklearn`, or eager `numpy` imports so it
runs identically on Desktop x86_64 and inside Pixel 7 Debian 13 aarch64 AVF VM
(`/home/droid/aza-terminal/aza_core/`, `VmRSS <= 45 MiB`).

Implements:
  - Section 7.1: All 10 deterministic continuous multimodal edge tensor operators
    (2D RoPE, RMSNorm, Log-Mel projection, Dual-Softmax modality gating,
    KV-cached causal attention, asymmetric INT8 QAT + STE, cross-family guarded
    temperature-scaled KD loss, global L2 gradient clipping, normalized sigmoid
    BBox head, and EMA TemporalHazardController `f_t = f_0 (1 + 3 s_t)`).
  - Section 7.2: `MindfulGuidedVisionController` (`64-token LOW` wide framing ->
    2-frame center + THM-14 optical sharpness M_2 hysteresis -> `256-token HIGH`
    centered zoom loupe).
  - Section 7.3:
    * GAM-1 Non-Compensatory Whole-Body Rehab safety score (`EQ-12`: hard zero
      when `MTC <= 0 m`, joint violation `0.25x`, major instability `0.30x`,
      torque saturation `0.80x`) and `exo_gait_blend` (`0.45/0.55`).
    * AM-1 Rev A listen-only CAN 2.0B (`1000 kbps`, `100 Hz`, `<= 10.0 ms`,
      `listen_only=True`, `dual_estop_armed=True`, `clinical_action_authorized=False`).
    * `HospitalLifelinesCascade`: 24 interdependent clinical infrastructure
      functions tracking multi-horizon `A_tau` cascade contraction + Theorem 15
      Kloster-Jensen VLM multi-reader consensus (`advisory_only=True`,
      `clinical_action_authorized=False`).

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


class DistillationIsolationError(ValueError):
    """Raised when Section 5.3 cross-family distillation isolation is violated."""


def _check_finite(value: float, name: str) -> float:
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return fval


def _stable_softmax(logits: Sequence[float]) -> list[float]:
    if not logits:
        raise ValueError("logits must be non-empty")
    vals = [_check_finite(v, "logit") for v in logits]
    m = max(vals)
    exps = [math.exp(v - m) for v in vals]
    denom = math.fsum(exps)
    return [e / denom for e in exps]


def _stable_log_softmax(logits: Sequence[float]) -> list[float]:
    if not logits:
        raise ValueError("logits must be non-empty")
    vals = [_check_finite(v, "logit") for v in logits]
    m = max(vals)
    log_denom = m + math.log(math.fsum(math.exp(v - m) for v in vals))
    return [v - log_denom for v in vals]


def _strict_sigmoid(z: float) -> float:
    """Numerically stable sigmoid strictly in (0, 1) in IEEE-754 float64."""
    zc = max(-35.0, min(35.0, _check_finite(z, "z")))
    if zc >= 0.0:
        return 1.0 / (1.0 + math.exp(-zc))
    ez = math.exp(zc)
    return ez / (1.0 + ez)


# =============================================================================
# SECTION 7.1: 10 CONTINUOUS MULTIMODAL EDGE TENSOR OPERATORS (PURE STDLIB)
# =============================================================================


def apply_rope_2d(x1: float, x2: float, theta: float) -> tuple[float, float]:
    """Operator 1: Real-valued 2D spatial-temporal RoPE rotation R_theta(x1, x2)."""
    a = _check_finite(x1, "x1")
    b = _check_finite(x2, "x2")
    ang = _check_finite(theta, "theta")
    c = math.cos(ang)
    s = math.sin(ang)
    return (a * c - b * s, b * c + a * s)


def rmsnorm(
    vec: Sequence[float],
    gamma: Sequence[float],
    eps: float = 1e-6,
) -> list[float]:
    """Operator 2: Fused RMSNorm y = (x / sqrt(mean(x^2) + eps)) * gamma."""
    if not vec:
        raise ValueError("vec must be non-empty")
    if len(vec) != len(gamma):
        raise ValueError(f"vec length {len(vec)} must match gamma length {len(gamma)}")
    eps_f = _check_finite(eps, "eps")
    if eps_f <= 0.0:
        raise ValueError(f"eps must be > 0, got {eps}")
    xs = [_check_finite(v, "vec") for v in vec]
    gs = [_check_finite(g, "gamma") for g in gamma]
    mean_sq = math.fsum(x * x for x in xs) / float(len(xs))
    inv_rms = 1.0 / math.sqrt(mean_sq + eps_f)
    return [(x * inv_rms) * g for x, g in zip(xs, gs)]


def project_log_mel(
    mel_frame: Sequence[float] | Sequence[Sequence[float]],
    W_a: Sequence[Sequence[float]],
    b_a: Sequence[float],
) -> list[float] | list[list[float]]:
    """Operator 3: Audio Log-Mel projection E_aud = X W_a + b_a."""
    if not mel_frame or not W_a or not b_a:
        raise ValueError("mel_frame, W_a, and b_a must be non-empty")
    in_dim = len(W_a)
    out_dim = len(b_a)
    bias = [_check_finite(b, "b_a") for b in b_a]
    weights: list[list[float]] = []
    for row in W_a:
        if len(row) != out_dim:
            raise ValueError(f"Every row of W_a must have length {out_dim}, got {len(row)}")
        weights.append([_check_finite(w, "W_a") for w in row])

    def _project_one(frame: Sequence[float]) -> list[float]:
        if len(frame) != in_dim:
            raise ValueError(f"mel_frame dim {len(frame)} must match W_a rows {in_dim}")
        fvals = [_check_finite(x, "mel_frame") for x in frame]
        return [
            math.fsum(fvals[i] * weights[i][j] for i in range(in_dim)) + bias[j]
            for j in range(out_dim)
        ]

    first = mel_frame[0]
    if isinstance(first, (list, tuple)):
        return [_project_one(frame) for frame in mel_frame]  # type: ignore[arg-type]
    return _project_one(mel_frame)  # type: ignore[arg-type]


def dual_softmax_modality_gate(
    x_vis: Sequence[float] | Sequence[Sequence[float]],
    x_aud: Sequence[float] | Sequence[Sequence[float]],
    W_g: Sequence[Sequence[float]],
) -> tuple[list[float] | list[list[float]], tuple[float, float]]:
    """Operator 4: Dual-Softmax Modality Gating between visual and acoustic streams.

    Computes:
        g = Softmax(W_g AvgPool([x_vis; x_aud])) = [g_vis, g_aud]^T
        x_fused = g_vis * x_vis + g_aud * x_aud

    Supports 1D vectors `(d,)` or 2D sequences `(T, d)`, and `W_g` of shape
    `(2, 2*d)` (concatenated feature pool) or `(2, 2)` (per-modality scalar mean pool).
    Returns `(x_fused, (g_vis, g_aud))`.
    """
    if not x_vis or not x_aud:
        raise ValueError("x_vis and x_aud must be non-empty")
    if len(W_g) != 2:
        raise ValueError(f"W_g must have 2 rows for [g_vis, g_aud], got {len(W_g)}")
    w_in = len(W_g[0])
    if w_in == 0 or len(W_g[1]) != w_in:
        raise ValueError("W_g rows must share the same positive width")
    w0 = [_check_finite(v, "W_g[0]") for v in W_g[0]]
    w1 = [_check_finite(v, "W_g[1]") for v in W_g[1]]

    is_2d = isinstance(x_vis[0], (list, tuple))
    if is_2d:
        vis_seq = [[_check_finite(v, "x_vis") for v in row] for row in x_vis]  # type: ignore[union-attr]
        aud_seq = [[_check_finite(v, "x_aud") for v in row] for row in x_aud]  # type: ignore[union-attr]
        if len(vis_seq) != len(aud_seq):
            raise ValueError("2D x_vis and x_aud must have identical sequence length T")
        d = len(vis_seq[0])
        if d == 0 or any(len(r) != d for r in vis_seq) or any(len(r) != d for r in aud_seq):
            raise ValueError("All frames in x_vis and x_aud must share positive dimension d")
        t_len = float(len(vis_seq))
        avg_vis = [math.fsum(row[j] for row in vis_seq) / t_len for j in range(d)]
        avg_aud = [math.fsum(row[j] for row in aud_seq) / t_len for j in range(d)]
    else:
        avg_vis = [_check_finite(v, "x_vis") for v in x_vis]  # type: ignore[arg-type]
        avg_aud = [_check_finite(v, "x_aud") for v in x_aud]  # type: ignore[arg-type]
        d = len(avg_vis)
        if len(avg_aud) != d:
            raise ValueError(f"x_vis dim {d} must match x_aud dim {len(avg_aud)}")

    if w_in == 2 * d:
        pooled = avg_vis + avg_aud
    elif w_in == 2:
        pooled = [math.fsum(avg_vis) / float(d), math.fsum(avg_aud) / float(d)]
    else:
        raise ValueError(
            f"W_g width must be 2*d ({2 * d}) or 2 for per-modality pooling, got {w_in}"
        )

    z_vis = math.fsum(w * p for w, p in zip(w0, pooled))
    z_aud = math.fsum(w * p for w, p in zip(w1, pooled))
    g_vis, g_aud = _stable_softmax([z_vis, z_aud])

    if is_2d:
        fused_2d = [
            [g_vis * v + g_aud * a for v, a in zip(v_row, a_row)]
            for v_row, a_row in zip(vis_seq, aud_seq)
        ]
        return fused_2d, (g_vis, g_aud)

    fused_1d = [g_vis * v + g_aud * a for v, a in zip(avg_vis, avg_aud)]
    return fused_1d, (g_vis, g_aud)


def kv_cached_causal_attention(
    q_i: Sequence[float],
    K_hist: Sequence[Sequence[float]],
    V_hist: Sequence[Sequence[float]],
) -> list[float]:
    """Operator 5: KV-Cached Causal Attention O_i = Softmax(Q_i K_{1:i}^T / sqrt(d_k)) V_{1:i}."""
    if not q_i:
        raise ValueError("q_i must be non-empty")
    if not K_hist or len(K_hist) != len(V_hist):
        raise ValueError("K_hist and V_hist must be non-empty and have identical history length")
    d_k = len(q_i)
    q = [_check_finite(v, "q_i") for v in q_i]
    inv_sqrt_dk = 1.0 / math.sqrt(float(d_k))

    scores: list[float] = []
    for k_t in K_hist:
        if len(k_t) != d_k:
            raise ValueError(f"Every key vector must have length d_k={d_k}, got {len(k_t)}")
        scores.append(
            math.fsum(q[j] * _check_finite(k_t[j], "K_hist") for j in range(d_k)) * inv_sqrt_dk
        )

    attn_weights = _stable_softmax(scores)
    d_v = len(V_hist[0])
    if d_v == 0 or any(len(v_t) != d_v for v_t in V_hist):
        raise ValueError("All value vectors in V_hist must share the same positive length d_v")

    out = [0.0] * d_v
    for j in range(d_v):
        out[j] = math.fsum(
            attn_weights[t] * _check_finite(V_hist[t][j], "V_hist") for t in range(len(V_hist))
        )
    return out


def asymmetric_int8_qat_ste(
    weights: Sequence[float],
) -> tuple[list[int], list[float], float, int]:
    """Operator 6: Asymmetric INT8 Quantization-Aware Training (QAT) with STE forward pass.

    For [q_min, q_max] = [-128, 127]:
        S = (max W - min W) / 255
        Z = round(-min W / S) - 128
        q = clamp(round(w / S + Z), -128, 127)
        w_tilde = (q - Z) * S

    Returns `(q_weights, w_tilde, scale, zero_point)`.
    """
    if not weights:
        raise ValueError("weights must be non-empty")
    ws = [_check_finite(w, "weights") for w in weights]
    w_min = min(ws)
    w_max = max(ws)
    span = w_max - w_min
    if span <= 1e-12:
        if abs(w_min) <= 1e-12:
            return [0] * len(ws), [0.0] * len(ws), 1.0, 0
        lo = min(0.0, w_min)
        hi = max(0.0, w_max)
        scale = (hi - lo) / 255.0
        zero_point = int(round(-lo / scale)) - 128
    else:
        scale = span / 255.0
        zero_point = int(round(-w_min / scale)) - 128

    inv_scale = 1.0 / scale
    q_weights: list[int] = []
    w_tilde: list[float] = []
    for w in ws:
        q = int(round(w * inv_scale + zero_point))
        if q < -128:
            q = -128
        elif q > 127:
            q = 127
        q_weights.append(q)
        w_tilde.append((q - zero_point) * scale)
    return q_weights, w_tilde, scale, zero_point


def ste_backward(grad_w_tilde: Sequence[float]) -> list[float]:
    """Straight-Through Estimator (STE) identity surrogate: dL/dw ~= dL/dw_tilde."""
    return [_check_finite(g, "grad_w_tilde") for g in grad_w_tilde]


def temperature_scaled_kd_loss(
    student_logits: Sequence[float],
    teacher_logits: Sequence[float],
    T: float = 2.0,
    *,
    student_init_hash: str,
    teacher_init_hash: str,
    ood_disagreement_checked: bool = False,
) -> float:
    """Operator 7: Cross-family guarded temperature-scaled online KD loss (Section 5.3 + 7.1).

    Computes:
        L_KD = T^2 * KL(Softmax(z_s / T) || Softmax(z_t / T))

    Hard-enforces Section 5.3 subliminal-learning isolation:
        student_init_hash != teacher_init_hash OR ood_disagreement_checked is True.
    """
    if not isinstance(student_init_hash, str) or not student_init_hash.strip():
        raise DistillationIsolationError("student_init_hash must be a non-empty string")
    if not isinstance(teacher_init_hash, str) or not teacher_init_hash.strip():
        raise DistillationIsolationError("teacher_init_hash must be a non-empty string")

    if student_init_hash == teacher_init_hash and not ood_disagreement_checked:
        raise DistillationIsolationError(
            "Section 5.3 Distillation Isolation Violation: same-initialization teacher/student "
            "logit distillation is blocked without verified post-KD Theorem 15 OOD behavioral "
            "disagreement probe (`ood_disagreement_checked=True`)."
        )

    temp = _check_finite(T, "T")
    if temp <= 0.0:
        raise ValueError(f"Temperature T must be > 0, got {T}")
    if not student_logits or len(student_logits) != len(teacher_logits):
        raise ValueError("student_logits and teacher_logits must be non-empty with equal length")

    zs = [_check_finite(v, "student_logits") / temp for v in student_logits]
    zt = [_check_finite(v, "teacher_logits") / temp for v in teacher_logits]
    log_ps = _stable_log_softmax(zs)
    log_pt = _stable_log_softmax(zt)
    ps = [math.exp(lp) for lp in log_ps]

    kl = math.fsum(p * (lps - lpt) for p, lps, lpt in zip(ps, log_ps, log_pt))
    return max(0.0, (temp * temp) * kl)


def clip_grad_l2(grads: Sequence[float], max_norm: float) -> list[float]:
    """Operator 8: Global L2 gradient clipping g <- min(1, C / (||g||_2 + 1e-12)) * g."""
    c_val = _check_finite(max_norm, "max_norm")
    if c_val <= 0.0:
        raise ValueError(f"max_norm must be > 0, got {max_norm}")
    gs = [_check_finite(g, "grads") for g in grads]
    norm = math.sqrt(math.fsum(g * g for g in gs))
    coeff = min(1.0, c_val / (norm + 1e-12))
    return [coeff * g for g in gs]


def sigmoid_bbox_head(
    h: Sequence[float],
    W_reg: Sequence[Sequence[float]],
    b_reg: Sequence[float],
) -> list[float]:
    """Operator 9: Normalized sigmoid spatial BBox head B = sigma(W_reg h + b_reg) in (0, 1)^4."""
    if not h:
        raise ValueError("hidden vector h must be non-empty")
    if len(W_reg) != 4 or len(b_reg) != 4:
        raise ValueError("W_reg and b_reg must have length 4 for [cx, cy, w, h]")
    hv = [_check_finite(x, "h") for x in h]
    d = len(hv)
    out: list[float] = []
    for row_idx in range(4):
        row = W_reg[row_idx]
        if len(row) != d:
            raise ValueError(f"W_reg[{row_idx}] length {len(row)} must match len(h)={d}")
        z = math.fsum(_check_finite(w, "W_reg") * x for w, x in zip(row, hv)) + _check_finite(
            b_reg[row_idx], "b_reg"
        )
        out.append(_strict_sigmoid(z))
    return out


class TemporalHazardController:
    """Operator 10: EMA Temporal Hazard Tracker & Adaptive FPS Controller.

    Equations:
        s_t = alpha * p_t + (1 - alpha) * s_{t-1}
        f_t = f_0 * (1 + 3 * s_t)   in [f_0, 4 * f_0]
    """

    def __init__(
        self,
        f_0: float = 15.0,
        alpha: float = 0.30,
        initial_s: float = 0.0,
    ) -> None:
        self.f_0: float = _check_finite(f_0, "f_0")
        if self.f_0 <= 0.0:
            raise ValueError(f"f_0 must be > 0, got {f_0}")
        self.alpha: float = _check_finite(alpha, "alpha")
        if not (0.0 < self.alpha < 1.0):
            raise ValueError(f"alpha must be in (0, 1), got {alpha}")
        s0 = _check_finite(initial_s, "initial_s")
        if not (0.0 <= s0 <= 1.0):
            raise ValueError(f"initial_s must be in [0, 1], got {initial_s}")
        self.s_t: float = s0
        self.f_t: float = self.f_0 * (1.0 + 3.0 * self.s_t)
        self.step_count: int = 0

    def update(self, p_t: float) -> dict[str, Any]:
        """Update smoothed hazard state s_t and adaptive frame rate f_t."""
        p = _check_finite(p_t, "p_t")
        if not (0.0 <= p <= 1.0):
            raise ValueError(f"p_t must be in [0, 1], got {p_t}")
        self.s_t = self.alpha * p + (1.0 - self.alpha) * self.s_t
        self.f_t = self.f_0 * (1.0 + 3.0 * self.s_t)
        self.step_count += 1
        return {
            "step": self.step_count,
            "p_t": p,
            "s_t": self.s_t,
            "f_0": self.f_0,
            "f_t": self.f_t,
            "scale_factor": 1.0 + 3.0 * self.s_t,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "advisory_only": True,
        }

    def reset(self, initial_s: float = 0.0) -> None:
        s0 = _check_finite(initial_s, "initial_s")
        if not (0.0 <= s0 <= 1.0):
            raise ValueError(f"initial_s must be in [0, 1], got {initial_s}")
        self.s_t = s0
        self.f_t = self.f_0 * (1.0 + 3.0 * self.s_t)
        self.step_count = 0


# =============================================================================
# SECTION 7.2: MINDFUL GUIDED VISION CONTROLLER (64-TOKEN LOW -> 256-TOKEN HIGH)
# =============================================================================


def mtf_sharpness_1d(sigma: float) -> float:
    """THM-14: Continuous 1D Gaussian sharpness M_2^{1D}(f_sigma) = 1 / (2 sqrt(pi) sigma)."""
    sig = _check_finite(sigma, "sigma")
    if sig <= 0.0:
        raise ValueError(f"sigma must be > 0, got {sigma}")
    return 1.0 / (2.0 * math.sqrt(math.pi) * sig)


def mtf_sharpness_2d(sigma: float) -> float:
    """THM-14: Continuous 2D isotropic Gaussian sharpness M_2^{2D}(f_sigma) = 1 / (4 pi sigma^2)."""
    sig = _check_finite(sigma, "sigma")
    if sig <= 0.0:
        raise ValueError(f"sigma must be > 0, got {sigma}")
    return 1.0 / (4.0 * math.pi * sig * sig)


def optical_m2_sharpness(signal: Sequence[float]) -> float:
    """THM-14: Pure-stdlib discrete second-moment optical sharpness M_2(p) = sum p_i^2."""
    if not signal:
        raise ValueError("signal must be non-empty")
    vals = [_check_finite(v, "signal") for v in signal]
    if any(v < 0.0 for v in vals):
        raise ValueError("optical signal intensities must be non-negative")
    total = math.fsum(vals)
    if total <= 0.0:
        return 0.0
    return math.fsum((v / total) ** 2 for v in vals)


class MindfulGuidedVisionController:
    """Two-stage token-frugal Mindful Guided Vision hysteresis gate.

    Stage A (`64-token LOW`): wide framing while guiding ROI toward `[0.5, 0.5]`
    and monitoring THM-14 optical sharpness `M_2 >= m2_min`.
    Stage B (`256-token HIGH`): centered zoom loupe activated ONLY once both
    `||[cx, cy] - [0.5, 0.5]||_2 <= delta_center` and `M_2 >= m2_min` hold
    across 2 consecutive frames (configurable `required_consecutive_frames=2`).
    """

    LOW_TOKENS: int = 64
    HIGH_TOKENS: int = 256

    def __init__(
        self,
        *,
        delta_center: float = 0.10,
        m2_min: float = 0.15,
        required_consecutive_frames: int = 2,
    ) -> None:
        self.delta_center: float = _check_finite(delta_center, "delta_center")
        self.m2_min: float = _check_finite(m2_min, "m2_min")
        if self.delta_center <= 0.0:
            raise ValueError("delta_center must be > 0")
        if self.m2_min < 0.0:
            raise ValueError("m2_min must be >= 0")
        if required_consecutive_frames < 1:
            raise ValueError("required_consecutive_frames must be >= 1")
        self.required_consecutive_frames: int = int(required_consecutive_frames)
        self.stage: str = "LOW"
        self.token_budget: int = self.LOW_TOKENS
        self.consecutive_stable_frames: int = 0
        self.frames_processed: int = 0

    def reset(self) -> None:
        self.stage = "LOW"
        self.token_budget = self.LOW_TOKENS
        self.consecutive_stable_frames = 0
        self.frames_processed = 0

    def step(self, bbox: Sequence[float], m2_sharpness: float) -> dict[str, Any]:
        """Evaluate one vision frame and update `64-token LOW -> 256-token HIGH` state."""
        if len(bbox) != 4:
            raise ValueError("bbox must contain 4 elements: [cx, cy, w, h]")
        cx, cy, w, h = (_check_finite(v, "bbox") for v in bbox)
        if not (0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0 and 0.0 <= w <= 1.0 and 0.0 <= h <= 1.0):
            raise ValueError("bbox coordinates must lie in [0, 1]")
        m2 = _check_finite(m2_sharpness, "m2_sharpness")
        if m2 < 0.0:
            raise ValueError("m2_sharpness must be >= 0")

        prev_stage = self.stage
        center_distance = math.hypot(cx - 0.5, cy - 0.5)
        is_centered = center_distance <= self.delta_center
        is_sharp = m2 >= self.m2_min

        if is_centered and is_sharp:
            self.consecutive_stable_frames += 1
        else:
            self.consecutive_stable_frames = 0

        self.frames_processed += 1
        if self.consecutive_stable_frames >= self.required_consecutive_frames:
            self.stage = "HIGH"
            self.token_budget = self.HIGH_TOKENS
            mode_label = "256-token HIGH"
            guidance = "loupe_locked"
        else:
            self.stage = "LOW"
            self.token_budget = self.LOW_TOKENS
            mode_label = "64-token LOW"
            if not is_centered:
                dx = cx - 0.5
                dy = cy - 0.5
                if abs(dx) >= abs(dy):
                    guidance = "move_right" if dx > 0.0 else "move_left"
                else:
                    guidance = "move_down" if dy > 0.0 else "move_up"
            elif not is_sharp:
                guidance = "sharpen_focus"
            else:
                guidance = "hold_steady_confirm_frame"

        return {
            "frame_index": self.frames_processed,
            "stage": self.stage,
            "token_budget": self.token_budget,
            "mode_label": mode_label,
            "upgraded_to_high": prev_stage == "LOW" and self.stage == "HIGH",
            "center_distance": center_distance,
            "is_centered": is_centered,
            "is_sharp": is_sharp,
            "m2_sharpness": m2,
            "consecutive_stable_frames": self.consecutive_stable_frames,
            "guidance": guidance,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }


# =============================================================================
# SECTION 7.3: GAM-1 REHAB (EQ-12), AM-1 VESSEL & HOSPITAL LIFELINES CASCADE
# =============================================================================


def gam1_rehab_safety_score(
    q_seg: float,
    succ: float | bool,
    elapsed_t: float,
    t_ref: float,
    c_cf: float,
    *,
    mtc_m: float,
    joint_violation: bool = False,
    major_instability: bool = False,
    torque_nm: float = 0.0,
    torque_limit_nm: float = 60.0,
) -> dict[str, Any]:
    """EQ-12: GAM-1 Non-Compensatory Whole-Body Rehabilitation Safety Score.

    Formula:
        r_task = 0.5 * succ + 0.5 * exp(-max(0, elapsed_t - t_ref) / 6.0)
        p_task = clamp_[0,1]((0.60 * q_seg + 0.25 * r_task + 0.15 * c_cf) * G_safety)

    Non-compensatory G_safety multipliers:
      - MTC <= 0.0 m => G_safety = 0.0 (hard zero; speed can never mask trip hazard)
      - joint_violation => 0.25x
      - major_instability => 0.30x
      - |torque_nm| >= torque_limit_nm (default 60.0 Nm) => 0.80x
    """
    q_s = _check_finite(q_seg, "q_seg")
    if not (0.0 <= q_s <= 1.0):
        raise ValueError(f"q_seg must be in [0, 1], got {q_seg}")
    succ_f = float(succ) if isinstance(succ, bool) else _check_finite(succ, "succ")
    if not (0.0 <= succ_f <= 1.0):
        raise ValueError(f"succ must be in [0, 1], got {succ}")
    t_el = _check_finite(elapsed_t, "elapsed_t")
    t_r = _check_finite(t_ref, "t_ref")
    if t_el < 0.0 or t_r < 0.0:
        raise ValueError("elapsed_t and t_ref must be >= 0")
    cf = _check_finite(c_cf, "c_cf")
    if not (0.0 <= cf <= 1.0):
        raise ValueError(f"c_cf must be in [0, 1], got {c_cf}")
    mtc = _check_finite(mtc_m, "mtc_m")
    tq = _check_finite(torque_nm, "torque_nm")
    tq_lim = _check_finite(torque_limit_nm, "torque_limit_nm")
    if tq_lim <= 0.0:
        raise ValueError(f"torque_limit_nm must be > 0, got {torque_limit_nm}")

    r_task = 0.5 * succ_f + 0.5 * math.exp(-max(0.0, t_el - t_r) / 6.0)
    q_raw = 0.60 * q_s + 0.25 * r_task + 0.15 * cf
    torque_saturated = abs(tq) >= tq_lim

    if mtc <= 0.0:
        g_safety = 0.0
    else:
        g_safety = 1.0
        if joint_violation:
            g_safety *= 0.25
        if major_instability:
            g_safety *= 0.30
        if torque_saturated:
            g_safety *= 0.80

    p_task = min(1.0, max(0.0, q_raw * g_safety))
    return {
        "p_task": p_task,
        "q_raw": q_raw,
        "r_task": r_task,
        "g_safety": g_safety,
        "mtc_m": mtc,
        "trip_hazard_hard_zero": bool(mtc <= 0.0),
        "joint_violation": bool(joint_violation),
        "major_instability": bool(major_instability),
        "torque_saturated": torque_saturated,
        "torque_nm": tq,
        "torque_limit_nm": tq_lim,
        "advisory_only": True,
        "clinical_action_authorized": False,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
    }


def exo_gait_blend(p_control: float, p_rehab: float) -> float:
    """Post-stroke knee exoskeleton blend: p_exo_gait = 0.45 * p_control + 0.55 * p_rehab."""
    pc = _check_finite(p_control, "p_control")
    pr = _check_finite(p_rehab, "p_rehab")
    if not (0.0 <= pc <= 1.0) or not (0.0 <= pr <= 1.0):
        raise ValueError("p_control and p_rehab must be in [0, 1]")
    return min(1.0, max(0.0, 0.45 * pc + 0.55 * pr))


def validate_am1_telemetry_frame(
    bitrate_kbps: int | float,
    hz: int | float,
    sync_jitter_ms: float,
    *,
    listen_only: bool,
    dual_estop_armed: bool,
) -> dict[str, Any]:
    """Validate AM-1 Rev A listen-only CAN 2.0B telemetry vessel frame contract.

    Contract: `1000 kbps`, `100 Hz`, `0 <= sync_jitter_ms <= 10.0 ms`,
    `listen_only=True`, `dual_estop_armed=True`, `clinical_action_authorized=False`.
    """
    br = _check_finite(bitrate_kbps, "bitrate_kbps")
    freq = _check_finite(hz, "hz")
    jitter = _check_finite(sync_jitter_ms, "sync_jitter_ms")

    violations: list[str] = []
    if not math.isclose(br, 1000.0, rel_tol=0.0, abs_tol=1e-9):
        violations.append(f"bitrate_kbps must be 1000 kbps (CAN 2.0B), got {br}")
    if not math.isclose(freq, 100.0, rel_tol=0.0, abs_tol=1e-9):
        violations.append(f"hz must be 100 Hz, got {freq}")
    if jitter < 0.0 or jitter > 10.0:
        violations.append(f"sync_jitter_ms must lie in [0.0, 10.0] ms, got {jitter}")
    if listen_only is not True:
        violations.append("listen_only must be True (hardware listen-only vessel invariant)")
    if dual_estop_armed is not True:
        violations.append("dual_estop_armed must be True (dual-channel physical E-stops required)")

    return {
        "valid": len(violations) == 0,
        "violations": violations,
        "bitrate_kbps": br,
        "hz": freq,
        "sync_jitter_ms": jitter,
        "listen_only": bool(listen_only),
        "dual_estop_armed": bool(dual_estop_armed),
        "advisory_only": True,
        "clinical_action_authorized": False,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
    }


CANONICAL_LIFELINE_FUNCTIONS: tuple[str, ...] = (
    "power",
    "oxygen",
    "water",
    "sterile_supply",
    "pharmacy",
    "icu_telemetry",
    "hvac_isolation",
    "blood_bank",
    "laboratory",
    "radiology_imaging",
    "ehr_network",
    "nurse_call",
    "operating_rooms",
    "emergency_triage",
    "ventilator_fleet",
    "dialysis_unit",
    "neonatal_icu",
    "medical_air_suction",
    "waste_biohazard",
    "nutrition_dietary",
    "transport_elevators",
    "security_access",
    "communications_radio",
    "staffing_dispatch",
)

DEFAULT_LIFELINE_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "power": (),
    "oxygen": ("power",),
    "water": ("power",),
    "sterile_supply": ("power", "water"),
    "pharmacy": ("power", "ehr_network"),
    "icu_telemetry": ("power", "ehr_network"),
    "hvac_isolation": ("power", "water"),
    "blood_bank": ("power", "laboratory"),
    "laboratory": ("power", "water", "ehr_network"),
    "radiology_imaging": ("power", "ehr_network"),
    "ehr_network": ("power",),
    "nurse_call": ("power", "communications_radio"),
    "operating_rooms": ("power", "oxygen", "sterile_supply", "hvac_isolation", "medical_air_suction"),
    "emergency_triage": ("power", "oxygen", "ehr_network", "communications_radio"),
    "ventilator_fleet": ("power", "oxygen", "medical_air_suction"),
    "dialysis_unit": ("power", "water"),
    "neonatal_icu": ("power", "oxygen", "hvac_isolation", "icu_telemetry"),
    "medical_air_suction": ("power",),
    "waste_biohazard": ("water", "security_access"),
    "nutrition_dietary": ("power", "water"),
    "transport_elevators": ("power", "security_access"),
    "security_access": ("power",),
    "communications_radio": ("power",),
    "staffing_dispatch": ("communications_radio", "ehr_network"),
}


def thm15_vlm_consensus_pure(
    reader_distributions: Sequence[Sequence[float]],
    weights: Sequence[float] | None = None,
) -> dict[str, Any]:
    """Pure-stdlib Theorem 15 Kloster-Jensen ground-truth-free Brier consensus.

    Computes:
        p_bar = sum_k w_k p^(k)
        D_K = sum_k w_k ||p^(k) - p_bar||_2^2 = sum_k w_k M_2(p^(k)) - M_2(p_bar) >= 0
        C_K = (M_2(p_bar) - 1/N) / (mean_M2 - 1/N) in [0, 1]
    """
    if not reader_distributions:
        raise ValueError("reader_distributions must contain at least one reader")
    dists: list[list[float]] = []
    n_classes = len(reader_distributions[0])
    if n_classes < 2:
        raise ValueError("Each reader distribution must cover at least 2 classes")
    for idx, dist in enumerate(reader_distributions):
        if len(dist) != n_classes:
            raise ValueError(f"Reader {idx} distribution length {len(dist)} != {n_classes}")
        row = [_check_finite(v, f"reader[{idx}]") for v in dist]
        if any(v < 0.0 for v in row):
            raise ValueError(f"Reader {idx} contains negative probabilities")
        s = math.fsum(row)
        if not math.isclose(s, 1.0, rel_tol=0.0, abs_tol=1e-6):
            raise ValueError(f"Reader {idx} probabilities must sum to 1.0, got {s}")
        dists.append([v / s for v in row])

    k_readers = len(dists)
    if weights is None:
        w = [1.0 / float(k_readers)] * k_readers
    else:
        if len(weights) != k_readers:
            raise ValueError(f"weights length {len(weights)} != number of readers {k_readers}")
        w_raw = [_check_finite(v, "weights") for v in weights]
        if any(v < 0.0 for v in w_raw) or math.fsum(w_raw) <= 0.0:
            raise ValueError("weights must be non-negative with positive sum")
        w_sum = math.fsum(w_raw)
        w = [v / w_sum for v in w_raw]

    p_bar = [
        math.fsum(w[k] * dists[k][j] for k in range(k_readers))
        for j in range(n_classes)
    ]
    m2_bar = math.fsum(x * x for x in p_bar)
    m2_readers = [math.fsum(x * x for x in dist) for dist in dists]
    mean_m2 = math.fsum(w[k] * m2_readers[k] for k in range(k_readers))

    d_k = max(
        0.0,
        math.fsum(
            w[k] * math.fsum((dists[k][j] - p_bar[j]) ** 2 for j in range(n_classes))
            for k in range(k_readers)
        ),
    )
    inv_n = 1.0 / float(n_classes)
    denom = mean_m2 - inv_n
    c_k = min(1.0, max(0.0, (m2_bar - inv_n) / denom)) if denom > 1e-15 else 1.0

    return {
        "n_readers": k_readers,
        "n_classes": n_classes,
        "consensus_distribution": p_bar,
        "d_k": d_k,
        "c_k": c_k,
        "m2_consensus": m2_bar,
        "mean_m2_readers": mean_m2,
        "echo_chamber_warning": bool(k_readers >= 2 and c_k >= 0.98 and d_k <= 1e-6),
        "high_disagreement_advisory": bool(d_k >= 0.15),
        "advisory_only": True,
        "clinical_action_authorized": False,
        "epistemic_firewall": EPISTEMIC_FIREWALL,
        "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
    }


@dataclass
class HospitalLifelinesCascade:
    """24-function Hospital Lifelines A_tau cascade & Theorem 15 VLM consensus bridge.

    Strictly advisory computational modeling (`advisory_only=True`,
    `clinical_action_authorized=False`, `cure_claim=False`).
    """

    functions: tuple[str, ...] = CANONICAL_LIFELINE_FUNCTIONS
    dependencies: Mapping[str, Sequence[str]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if len(self.functions) != 24 or len(set(self.functions)) != 24:
            raise ValueError("HospitalLifelinesCascade requires exactly 24 unique lifeline functions")
        if self.dependencies is None:
            self.dependencies = dict(DEFAULT_LIFELINE_DEPENDENCIES)
        else:
            valid_set = set(self.functions)
            for fn_name, deps in self.dependencies.items():
                if fn_name not in valid_set:
                    raise ValueError(f"Unknown lifeline function {fn_name!r}")
                for dep in deps:
                    if dep not in valid_set:
                        raise ValueError(f"Unknown upstream dependency {dep!r} for {fn_name!r}")

    def evaluate_cascade(
        self,
        initial_viability: Mapping[str, float] | None = None,
        *,
        tau: float = 0.50,
        horizon: int = 3,
        coupling: float = 0.75,
    ) -> dict[str, Any]:
        """Simulate multi-horizon A_tau^(h) lifeline cascade contraction across 24 functions."""
        tau_f = _check_finite(tau, "tau")
        if not (0.0 <= tau_f < 1.0):
            raise ValueError(f"tau must be in [0, 1), got {tau}")
        if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon < 1:
            raise ValueError(f"horizon must be an integer >= 1, got {horizon}")
        coup = _check_finite(coupling, "coupling")
        if not (0.0 <= coup <= 1.0):
            raise ValueError(f"coupling must be in [0, 1], got {coupling}")

        state: dict[str, float] = {fn: 1.0 for fn in self.functions}
        if initial_viability is not None:
            for fn, score in initial_viability.items():
                if fn not in state:
                    raise ValueError(f"Unknown lifeline function {fn!r}")
                val = _check_finite(score, f"initial_viability[{fn}]")
                if not (0.0 <= val <= 1.0):
                    raise ValueError(f"viability for {fn!r} must be in [0, 1], got {score}")
                state[fn] = val

        a_tau_by_h: list[int] = [sum(1 for v in state.values() if v > tau_f)]
        a_tilde_by_h: list[float] = [a_tau_by_h[0] / 24.0]
        history: list[dict[str, float]] = [dict(state)]

        for _step in range(horizon):
            next_state: dict[str, float] = {}
            for fn in self.functions:
                curr = state[fn]
                deps = self.dependencies.get(fn, ())
                if not deps:
                    next_state[fn] = curr
                else:
                    upstream_min = min(state[d] for d in deps)
                    propagated = curr * ((1.0 - coup) + coup * upstream_min)
                    next_state[fn] = min(curr, max(0.0, propagated))
            state = next_state
            count = sum(1 for v in state.values() if v > tau_f)
            a_tau_by_h.append(count)
            a_tilde_by_h.append(count / 24.0)
            history.append(dict(state))

        delta_a_by_h = [
            a_tau_by_h[t] - a_tau_by_h[t - 1] for t in range(1, len(a_tau_by_h))
        ]
        degraded = sorted(fn for fn, v in state.items() if v <= tau_f)

        return {
            "n_functions": 24,
            "tau": tau_f,
            "horizon": horizon,
            "a_tau_by_h": a_tau_by_h,
            "a_tilde_by_h": a_tilde_by_h,
            "delta_a_by_h": delta_a_by_h,
            "total_contraction": a_tau_by_h[-1] - a_tau_by_h[0],
            "monotone_contraction": all(d <= 0 for d in delta_a_by_h),
            "degraded_functions": degraded,
            "final_viability": dict(state),
            "viability_history": history,
            "advisory_only": True,
            "clinical_action_authorized": False,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }

    def evaluate_vlm_consensus(
        self,
        reader_distributions: Sequence[Sequence[float]],
        *,
        weights: Sequence[float] | None = None,
    ) -> dict[str, Any]:
        """Pool multi-VLM diagnostic reads via Theorem 15 Kloster-Jensen Brier law."""
        return thm15_vlm_consensus_pure(reader_distributions, weights=weights)


__all__ = [
    "CANONICAL_LIFELINE_FUNCTIONS",
    "CONSTITUTIONAL_INVARIANTS",
    "DEFAULT_LIFELINE_DEPENDENCIES",
    "DistillationIsolationError",
    "EPISTEMIC_FIREWALL",
    "HospitalLifelinesCascade",
    "MindfulGuidedVisionController",
    "TemporalHazardController",
    "apply_rope_2d",
    "asymmetric_int8_qat_ste",
    "clip_grad_l2",
    "dual_softmax_modality_gate",
    "exo_gait_blend",
    "gam1_rehab_safety_score",
    "kv_cached_causal_attention",
    "mtf_sharpness_1d",
    "mtf_sharpness_2d",
    "optical_m2_sharpness",
    "project_log_mel",
    "rmsnorm",
    "sigmoid_bbox_head",
    "ste_backward",
    "temperature_scaled_kd_loss",
    "thm15_vlm_consensus_pure",
    "validate_am1_telemetry_frame",
]
