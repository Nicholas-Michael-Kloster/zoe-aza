"""
Continuous Multimodal Streaming, Mindful Guided Vision & Embodied Loop (Section 7).

Pure Python stdlib (zero torch/triton/faiss/sklearn runtime imports; VmRSS <= 45 MiB)
so this module runs identically in `Zoe-Autonomy` and `/home/droid/aza-terminal/aza_core/`.

Implements all 10 deterministic streaming operators (Section 7.1):
  1. Real-Valued 2D Spatial-Temporal RoPE
  2. Fused RMSNorm
  3. Audio 80-bin Log-Mel Projection
  4. Dual-Softmax Modality Gating
  5. KV-Cached Causal FlashAttention
  6. Asymmetric INT8 QAT + Straight-Through Estimator (STE)
  7. Cross-Family Temperature-Scaled Online Knowledge Distillation (T^2 * KL, guarded)
  8. Global L2 Gradient Clipping
  9. Normalized Sigmoid Spatial Bounding-Box Head [c_x, c_y, w, h]
 10. EMA Temporal Hazard Tracker & Adaptive FPS Controller f_t = f_0 * (1 + 3 * s_t)

Plus Mindful Guided Vision (`64-token LOW -> Theorem 14 MTF -> 256-token HIGH`) and
`ModelRouter` (`gemini-4-live`, `gemini-3.5-flash-lite`, `genie-4` 75s idle teardown).

Organization: Nuclide Research (nuclide-research.com)
Epistemic Firewall: measurement != evidence != belief update != action
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from pathlib import Path
import sys
from typing import Any, Sequence

if not __package__:
    _pkg_dir = str(Path(__file__).resolve().parent)
    if _pkg_dir not in sys.path:
        sys.path.insert(0, _pkg_dir)

try:
    from . import kloster_calculus as _kc
except ImportError:
    import kloster_calculus as _kc  # type: ignore[no-redef]

try:
    from .tiktok_cognitive_funnel import ContingentReciprocityLoop, DistillationIsolationGuard
except ImportError:
    from tiktok_cognitive_funnel import ContingentReciprocityLoop, DistillationIsolationGuard  # type: ignore[no-redef]

try:
    from .shims.model_router import (
        GENIE4_IDLE_TIMEOUT_SECONDS,
        ModelRole,
        ModelRouter,
        OfflineEdgeReplayModel,
    )
except ImportError:
    try:
        from .model_router import (  # type: ignore[no-redef]
            GENIE4_IDLE_TIMEOUT_SECONDS,
            ModelRole,
            ModelRouter,
            OfflineEdgeReplayModel,
        )
    except ImportError:
        from shims.model_router import (  # type: ignore[no-redef]
            GENIE4_IDLE_TIMEOUT_SECONDS,
            ModelRole,
            ModelRouter,
            OfflineEdgeReplayModel,
        )

try:
    from .multimodal_safety import (
        CANONICAL_LIFELINE_FUNCTIONS,
        CONSTITUTIONAL_INVARIANTS,
        DEFAULT_LIFELINE_DEPENDENCIES,
        DistillationIsolationError,
        EPISTEMIC_FIREWALL,
        HospitalLifelinesCascade,
        MindfulGuidedVisionController,
        TemporalHazardController,
        apply_rope_2d,
        clip_grad_l2,
        exo_gait_blend,
        gam1_rehab_safety_score,
        kv_cached_causal_attention,
        mtf_sharpness_1d,
        mtf_sharpness_2d,
        optical_m2_sharpness,
        project_log_mel,
        rmsnorm,
        ste_backward,
        temperature_scaled_kd_loss,
        thm15_vlm_consensus_pure,
        validate_am1_telemetry_frame,
    )
except ImportError:
    from multimodal_safety import (  # type: ignore[no-redef]
        CANONICAL_LIFELINE_FUNCTIONS,
        CONSTITUTIONAL_INVARIANTS,
        DEFAULT_LIFELINE_DEPENDENCIES,
        DistillationIsolationError,
        EPISTEMIC_FIREWALL,
        HospitalLifelinesCascade,
        MindfulGuidedVisionController,
        TemporalHazardController,
        apply_rope_2d,
        clip_grad_l2,
        exo_gait_blend,
        gam1_rehab_safety_score,
        kv_cached_causal_attention,
        mtf_sharpness_1d,
        mtf_sharpness_2d,
        optical_m2_sharpness,
        project_log_mel,
        rmsnorm,
        ste_backward,
        temperature_scaled_kd_loss,
        thm15_vlm_consensus_pure,
        validate_am1_telemetry_frame,
    )


def _sigmoid(x: float) -> float:
    if x >= 0.0:
        z = math.exp(-x) if x < 700.0 else 0.0
        return 1.0 / (1.0 + z)
    z = math.exp(x) if x > -700.0 else 0.0
    return z / (1.0 + z)


def _softmax(logits: Sequence[float], temperature: float = 1.0) -> list[float]:
    if temperature <= 0.0:
        raise ValueError("temperature must be > 0")
    scaled = [float(v) / float(temperature) for v in logits]
    m = max(scaled)
    exps = [math.exp(v - m) for v in scaled]
    denom = math.fsum(exps)
    return [e / denom for e in exps]


# 1. Real-Valued 2D Spatial-Temporal RoPE
def apply_2d_rope(x1: float, x2: float, theta: float) -> tuple[float, float]:
    c = math.cos(float(theta))
    s = math.sin(float(theta))
    return (float(x1) * c - float(x2) * s, float(x2) * c + float(x1) * s)


# 2. Fused RMSNorm
def rms_norm(x: Sequence[float], gamma: Sequence[float] | None = None, eps: float = 1e-6) -> list[float]:
    vals = [float(v) for v in x]
    if not vals:
        raise ValueError("x must be non-empty")
    g = [1.0] * len(vals) if gamma is None else [float(v) for v in gamma]
    if len(g) != len(vals):
        raise ValueError("gamma length must match x length")
    rms = math.sqrt(math.fsum(v * v for v in vals) / float(len(vals)) + float(eps))
    return [(v / rms) * gi for v, gi in zip(vals, g)]


# 3. Audio 80-bin Log-Mel Projection
def project_audio_log_mel(
    mel_frame: Sequence[float],
    w_a: Sequence[Sequence[float]],
    b_a: Sequence[float],
) -> list[float]:
    """Project 80-bin Log-Mel frame X into model dimension d: E_aud = X W_a + b_a."""
    x = [float(v) for v in mel_frame]
    d = len(b_a)
    if len(w_a) != len(x):
        raise ValueError(f"w_a rows ({len(w_a)}) must match mel_frame bins ({len(x)})")
    out: list[float] = []
    for j in range(d):
        dot = math.fsum(x[i] * float(w_a[i][j]) for i in range(len(x)))
        out.append(dot + float(b_a[j]))
    return out


# 4. Dual-Softmax Modality Gating
def dual_softmax_modality_gate(
    x_vis: Sequence[float],
    x_aud: Sequence[float],
    w_g: Sequence[Sequence[float]] | None = None,
) -> dict[str, Any]:
    vis = [float(v) for v in x_vis]
    aud = [float(v) for v in x_aud]
    if len(vis) != len(aud) or not vis:
        raise ValueError("x_vis and x_aud must share non-empty dimension")
    concat = vis + aud
    if w_g is None:
        # Default energy-balanced 2-row projection over [x_vis; x_aud]
        vis_mag = math.fsum(abs(v) for v in vis) / float(len(vis))
        aud_mag = math.fsum(abs(v) for v in aud) / float(len(aud))
        logits = [vis_mag, aud_mag]
    else:
        if len(w_g) != 2 or any(len(row) != len(concat) for row in w_g):
            raise ValueError("w_g must have shape [2, 2*d]")
        logits = [math.fsum(float(w_g[r][i]) * concat[i] for i in range(len(concat))) for r in range(2)]
    g_vis, g_aud = _softmax(logits)
    fused = [g_vis * v + g_aud * a for v, a in zip(vis, aud)]
    return {"g_vis": g_vis, "g_aud": g_aud, "x_fused": fused}


# 5. KV-Cached Causal FlashAttention (single-query step over cached K_{1:i}, V_{1:i})
def causal_kv_attention_step(
    q_i: Sequence[float],
    k_cache: Sequence[Sequence[float]],
    v_cache: Sequence[Sequence[float]],
) -> list[float]:
    if not k_cache or len(k_cache) != len(v_cache):
        raise ValueError("k_cache and v_cache must be non-empty and have equal sequence length")
    d_k = len(q_i)
    scale = 1.0 / math.sqrt(float(d_k))
    scores = [math.fsum(float(q_i[m]) * float(k_t[m]) for m in range(d_k)) * scale for k_t in k_cache]
    weights = _softmax(scores)
    d_v = len(v_cache[0])
    return [math.fsum(weights[t] * float(v_cache[t][j]) for t in range(len(v_cache))) for j in range(d_v)]


# 6. Asymmetric INT8 QAT with Straight-Through Estimator (STE)
def asymmetric_int8_qat_ste(
    weights: Sequence[float],
    upstream_grad: Sequence[float] | None = None,
) -> dict[str, Any]:
    w = [float(v) for v in weights]
    if not w:
        raise ValueError("weights must be non-empty")
    w_min, w_max = min(w), max(w)
    span = w_max - w_min
    if span <= 1e-12:
        scale = 1.0
        zero_pt = 0
        q_int = [max(-128, min(127, int(round(v)))) for v in w]
        w_tilde = list(w)
    else:
        scale = span / 255.0
        zero_pt = max(-128, min(127, int(round(-w_min / scale)) - 128))
        q_int = [max(-128, min(127, int(round(v / scale + zero_pt)))) for v in w]
        w_tilde = [(qv - zero_pt) * scale for qv in q_int]
    max_err = max(abs(a - b) for a, b in zip(w, w_tilde))
    ste_grad = [float(g) for g in upstream_grad] if upstream_grad is not None else [1.0] * len(w)
    return {
        "scale": scale,
        "zero_point": zero_pt,
        "q_int8": q_int,
        "w_dequant": w_tilde,
        "max_quant_error": max_err,
        "ste_grad_w": ste_grad,
    }


# 7. Cross-Family Temperature-Scaled Online Knowledge Distillation (Guarded by Section 5.3)
def online_kd_loss_guarded(
    student_logits: Sequence[float],
    teacher_logits: Sequence[float],
    *,
    temperature: float = 2.0,
    teacher_init_hash: str,
    student_init_hash: str,
    teacher_family: str,
    student_family: str,
    baseline_x_eff: Sequence[float] | None = None,
    post_kd_x_eff: Sequence[float] | None = None,
    ood_probe_distributions: Sequence[Sequence[float]] | None = None,
) -> dict[str, Any]:
    if len(student_logits) != len(teacher_logits) or not student_logits:
        raise ValueError("student_logits and teacher_logits must have matching non-empty length")
    guard = DistillationIsolationGuard()
    base_xeff_seq = (
        [list(baseline_x_eff)]
        if (baseline_x_eff is not None and len(baseline_x_eff) > 0 and not isinstance(baseline_x_eff[0], (list, tuple)))
        else baseline_x_eff
    )
    post_xeff_seq = (
        [list(post_kd_x_eff)]
        if (post_kd_x_eff is not None and len(post_kd_x_eff) > 0 and not isinstance(post_kd_x_eff[0], (list, tuple)))
        else post_kd_x_eff
    )
    audit = guard.audit(
        teacher_init_hash=teacher_init_hash,
        student_init_hash=student_init_hash,
        teacher_family=teacher_family,
        student_family=student_family,
        ood_probe_distributions=ood_probe_distributions,  # type: ignore[arg-type]
        ood_x_eff_baseline=base_xeff_seq,  # type: ignore[arg-type]
        ood_x_eff_post=post_xeff_seq,  # type: ignore[arg-type]
        student_logits=student_logits,
        teacher_logits=teacher_logits,
        temperature=temperature,
    )
    if not audit.approved:
        raise PermissionError(f"Online KD blocked by DistillationIsolationGuard: {audit.reason}")
    p_s = _softmax(student_logits, temperature=temperature)
    p_t = _softmax(teacher_logits, temperature=temperature)
    kl = math.fsum(
        ps * math.log(max(ps, 1e-300) / max(pt, 1e-300))
        for ps, pt in zip(p_s, p_t)
        if ps > 0.0
    )
    loss_kd = (float(temperature) ** 2) * max(0.0, kl)
    return {
        "loss_kd": loss_kd,
        "temperature": float(temperature),
        "distillation_audit": audit.to_dict() if hasattr(audit, "to_dict") else asdict(audit),
        "constitutional": dict(_kc.CONSTITUTIONAL_INVARIANTS),
    }


# 8. Global L2 Gradient Clipping
def global_l2_clip(grad: Sequence[float], max_norm: float) -> list[float]:
    if max_norm <= 0.0:
        raise ValueError("max_norm must be > 0")
    g = [float(v) for v in grad]
    norm = math.sqrt(math.fsum(v * v for v in g))
    factor = min(1.0, float(max_norm) / (norm + 1e-12))
    return [factor * v for v in g]


# 9. Normalized Sigmoid Spatial Bounding-Box Head [c_x, c_y, w, h]
def sigmoid_bbox_head(
    h: Sequence[float],
    w_reg: Sequence[Sequence[float]],
    b_reg: Sequence[float],
) -> list[float]:
    if len(w_reg) != 4 or len(b_reg) != 4:
        raise ValueError("w_reg must have 4 rows and b_reg must have length 4 for [cx, cy, w, h]")
    out: list[float] = []
    for r in range(4):
        dot = math.fsum(float(w_reg[r][i]) * float(h[i]) for i in range(len(h)))
        out.append(_sigmoid(dot + float(b_reg[r])))
    return out


# 10. EMA Temporal Hazard Tracker & Adaptive FPS Controller
@dataclass
class EmaHazardFpsController:
    """s_t = alpha * p_t + (1 - alpha) * s_{t-1}, f_t = f_0 * (1 + 3 * s_t)."""

    base_fps: float = 15.0
    alpha: float = 0.35
    s_t: float = 0.0

    def update(self, hazard_prob_p_t: float) -> dict[str, Any]:
        p = min(1.0, max(0.0, float(hazard_prob_p_t)))
        self.s_t = self.alpha * p + (1.0 - self.alpha) * self.s_t
        f_t = self.base_fps * (1.0 + 3.0 * self.s_t)
        return {
            "p_t": p,
            "s_t": self.s_t,
            "fps_t": f_t,
            "base_fps": self.base_fps,
            "max_fps": 4.0 * self.base_fps,
            "measurement_only": True,
        }


class MultimodalLiveController:
    """Unified edge multimodal perception loop (Section 7.1 + 7.2 + ModelRouter)."""

    def __init__(
        self,
        *,
        base_fps: float = 15.0,
        airgapped: bool = True,
        user_pause_ms: float = 350.0,
        delta_center: float = 0.10,
        m2_min: float = 0.15,
    ) -> None:
        self.fps_controller = EmaHazardFpsController(base_fps=base_fps)
        self.router = ModelRouter(airgapped=airgapped)
        self.reciprocity = ContingentReciprocityLoop()
        self.loupe = MindfulGuidedVisionController(delta_center=delta_center, m2_min=m2_min)
        self.sidecar_route = self.router.resolve(ModelRole.SIMA_MOTOR_SIDECAR)
        self.world_route = self.router.resolve(ModelRole.WORLD_REHEARSAL)
        self.genie = self.world_route.offline_model
        self._default_pause_ms = float(user_pause_ms)

    def process_frame(
        self,
        *,
        x_vis: Sequence[float],
        x_aud: Sequence[float],
        bbox_cx_cy_w_h: Sequence[float],
        patch_signal: Sequence[float],
        hazard_prob: float,
        r_tau: float = 2.0,
        a_tau: int = 1,
        x_eff: Sequence[float] = (0.55, 0.65, 0.90, 0.75, 0.70, 0.50),
        user_pause_ms: float | None = None,
        sima_key: str = "FOCUS",
    ) -> dict[str, Any]:
        gate = dual_softmax_modality_gate(x_vis, x_aud)
        fps = self.fps_controller.update(hazard_prob)
        m2_opt = optical_m2_sharpness(patch_signal)
        loupe = self.loupe.step(bbox_cx_cy_w_h, m2_opt)
        sidecar_res = self.router.resolve(ModelRole.SIMA_MOTOR_SIDECAR)
        if sidecar_res.offline_model is not None:
            sima = sidecar_res.offline_model.emit_sima_action(
                sima_key,
                roi=bbox_cx_cy_w_h,
                reversible=True,
            )
        else:
            sima = sidecar_res.to_dict()
        warmth = float(x_eff[-1]) if x_eff else 0.5
        pause_ms = self._default_pause_ms if user_pause_ms is None else float(user_pause_ms)
        recip_state = self.reciprocity.step(
            user_pause_ms=pause_ms,
            a_tau=a_tau,
            m2_optical=m2_opt,
            r_tau_step=r_tau,
            x_eff_warmth=warmth,
        )
        recip = recip_state.to_dict() if hasattr(recip_state, "to_dict") else dict(vars(recip_state))
        return {
            "modality_gate": gate,
            "adaptive_fps": fps,
            "guided_vision": loupe,
            "sima_motor": sima,
            "world_route": self.world_route.to_dict(),
            "reciprocity": recip,
            "constitutional": dict(_kc.CONSTITUTIONAL_INVARIANTS),
        }


__all__ = [
    "CANONICAL_LIFELINE_FUNCTIONS",
    "CONSTITUTIONAL_INVARIANTS",
    "ContingentReciprocityLoop",
    "DEFAULT_LIFELINE_DEPENDENCIES",
    "DistillationIsolationError",
    "DistillationIsolationGuard",
    "EPISTEMIC_FIREWALL",
    "EmaHazardFpsController",
    "GENIE4_IDLE_TIMEOUT_SECONDS",
    "HospitalLifelinesCascade",
    "MindfulGuidedVisionController",
    "ModelRole",
    "ModelRouter",
    "MultimodalLiveController",
    "OfflineEdgeReplayModel",
    "TemporalHazardController",
    "apply_2d_rope",
    "apply_rope_2d",
    "asymmetric_int8_qat_ste",
    "causal_kv_attention_step",
    "clip_grad_l2",
    "dual_softmax_modality_gate",
    "exo_gait_blend",
    "gam1_rehab_safety_score",
    "global_l2_clip",
    "kv_cached_causal_attention",
    "mtf_sharpness_1d",
    "mtf_sharpness_2d",
    "online_kd_loss_guarded",
    "optical_m2_sharpness",
    "project_audio_log_mel",
    "project_log_mel",
    "rms_norm",
    "rmsnorm",
    "sigmoid_bbox_head",
    "ste_backward",
    "temperature_scaled_kd_loss",
    "thm15_vlm_consensus_pure",
    "validate_am1_telemetry_frame",
]
