"""Nuclide Research - Shim 4: Capability-Probing ModelRouter & Offline Edge Replay.

100% pure Python standard-library implementation (zero numpy/torch/sklearn).
Routes logical roles (`LIVE_MULTIMODAL`, `SIMA_MOTOR_SIDECAR`, `WORLD_REHEARSAL`)
with environment overrides (`ZOE_MODEL_LIVE`, `ZOE_MODEL_SIDECAR`, `ZOE_MODEL_WORLD`)
and air-gapped enforcement (`ZOE_AIRGAPPED=1`) across a 3-tier fallback chain:
  1. Configured studio target (`gemini-4-live`, `gemini-3.5-flash-lite`, `genie-4`)
  2. Active `google-genai` SDK fallback (`gemini-2.5-flash-native-audio-preview`,
     `gemini-2.5-flash-lite`, `gemini-2.5-flash`)
  3. Deterministic `OfflineEdgeReplayModel` preserving:
     - Mandatory `75s` Genie-4 idle auto-teardown state machine (`tick_idle`, `is_torn_down`)
     - Mindful Guided Vision `64-token LOW -> 256-token HIGH` zoom loupe state machine.

Epistemic Firewall:
    measurement != evidence != belief update != action
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
import os
import time
from typing import Any, Callable, Mapping, Sequence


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

GENIE4_IDLE_TIMEOUT_SECONDS: float = 75.0


class ModelRole(str, Enum):
    LIVE_MULTIMODAL = "live_multimodal"
    SIMA_MOTOR_SIDECAR = "sima_motor_sidecar"
    WORLD_REHEARSAL = "world_rehearsal"


@dataclass(frozen=True)
class RoleSpec:
    role: ModelRole
    env_var: str
    studio_default: str
    sdk_fallback: str
    proactive_video: bool = False
    idle_timeout_s: float | None = None
    reversible_only_default: bool = True


ROLE_SPECS: dict[ModelRole, RoleSpec] = {
    ModelRole.LIVE_MULTIMODAL: RoleSpec(
        role=ModelRole.LIVE_MULTIMODAL,
        env_var="ZOE_MODEL_LIVE",
        studio_default="gemini-4-live",
        sdk_fallback="gemini-2.5-flash-native-audio-preview",
        proactive_video=True,
        idle_timeout_s=None,
        reversible_only_default=True,
    ),
    ModelRole.SIMA_MOTOR_SIDECAR: RoleSpec(
        role=ModelRole.SIMA_MOTOR_SIDECAR,
        env_var="ZOE_MODEL_SIDECAR",
        studio_default="gemini-3.5-flash-lite",
        sdk_fallback="gemini-2.5-flash-lite",
        proactive_video=False,
        idle_timeout_s=None,
        reversible_only_default=True,
    ),
    ModelRole.WORLD_REHEARSAL: RoleSpec(
        role=ModelRole.WORLD_REHEARSAL,
        env_var="ZOE_MODEL_WORLD",
        studio_default="genie-4",
        sdk_fallback="gemini-2.5-flash",
        proactive_video=False,
        idle_timeout_s=GENIE4_IDLE_TIMEOUT_SECONDS,
        reversible_only_default=True,
    ),
}


def _env_truthy(val: str | None) -> bool:
    if val is None:
        return False
    return val.strip().lower() in {"1", "true", "yes", "on"}


class OfflineEdgeReplayModel:
    """Deterministic air-gapped stub preserving Genie-4 75s teardown and Guided Vision loupe."""

    def __init__(
        self,
        role: ModelRole,
        *,
        idle_timeout_s: float = GENIE4_IDLE_TIMEOUT_SECONDS,
        created_ts: float | None = None,
        delta_center: float = 0.10,
        m2_min: float = 0.15,
    ) -> None:
        self.role: ModelRole = ModelRole(role)
        self.model_id: str = f"offline-edge-replay/{self.role.value}"
        self.idle_timeout_s: float = float(idle_timeout_s)
        now = time.monotonic() if created_ts is None else float(created_ts)
        self.created_ts: float = now
        self.last_activity_ts: float = now
        self.is_torn_down: bool = False
        self.teardown_reason: str | None = None

        # Mindful Guided Vision 64-token LOW -> 256-token HIGH state machine
        self.delta_center: float = float(delta_center)
        self.m2_min: float = float(m2_min)
        self.vision_stage: str = "LOW"
        self.token_budget: int = 64
        self.consecutive_stable_frames: int = 0
        self.frame_history_count: int = 0

    def elapsed_idle(self, now_ts: float | None = None) -> float:
        now = time.monotonic() if now_ts is None else float(now_ts)
        return max(0.0, now - self.last_activity_ts)

    def tick_idle(self, now_ts: float | None = None) -> bool:
        """Check idle duration against `75s` Genie-4 auto-teardown threshold.

        Returns True if the session is now torn down.
        """
        if self.is_torn_down:
            return True
        if self.elapsed_idle(now_ts) >= self.idle_timeout_s:
            self.is_torn_down = True
            self.teardown_reason = f"idle_auto_teardown_{int(self.idle_timeout_s)}s"
            return True
        return False

    def touch(self, now_ts: float | None = None) -> None:
        """Record activity timestamp if session is still active."""
        now = time.monotonic() if now_ts is None else float(now_ts)
        if self.tick_idle(now):
            raise RuntimeError(
                f"OfflineEdgeReplayModel({self.role.value}) is torn down: {self.teardown_reason}"
            )
        self.last_activity_ts = now

    def restart(self, now_ts: float | None = None) -> None:
        """Explicitly restart a torn-down world rehearsal session."""
        now = time.monotonic() if now_ts is None else float(now_ts)
        self.is_torn_down = False
        self.teardown_reason = None
        self.last_activity_ts = now

    def step_guided_vision(
        self,
        bbox: Sequence[float],
        m2_sharpness: float,
        *,
        delta_center: float | None = None,
        m2_min: float | None = None,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Advance Mindful Guided Vision `64-token LOW -> 256-token HIGH` loupe state."""
        if len(bbox) != 4:
            raise ValueError("bbox must be [cx, cy, w, h]")
        cx, cy, w, h = (float(v) for v in bbox)
        if not all(math.isfinite(v) for v in (cx, cy, w, h, m2_sharpness)):
            raise ValueError("bbox and m2_sharpness must be finite")
        if now_ts is not None and not self.is_torn_down:
            self.last_activity_ts = float(now_ts)

        d_thr = self.delta_center if delta_center is None else float(delta_center)
        m_thr = self.m2_min if m2_min is None else float(m2_min)
        center_dist = math.hypot(cx - 0.5, cy - 0.5)
        is_centered = center_dist <= d_thr
        is_sharp = float(m2_sharpness) >= m_thr

        if is_centered and is_sharp:
            self.consecutive_stable_frames += 1
        else:
            self.consecutive_stable_frames = 0

        self.frame_history_count += 1
        if self.consecutive_stable_frames >= 2:
            self.vision_stage = "HIGH"
            self.token_budget = 256
            mode_label = "256-token HIGH"
            guidance = "loupe_locked"
        else:
            self.vision_stage = "LOW"
            self.token_budget = 64
            mode_label = "64-token LOW"
            if not is_centered:
                dx = cx - 0.5
                dy = cy - 0.5
                if abs(dx) >= abs(dy):
                    guidance = "pan_right" if dx > 0.0 else "pan_left"
                else:
                    guidance = "tilt_down" if dy > 0.0 else "tilt_up"
            elif not is_sharp:
                guidance = "stabilize_focus"
            else:
                guidance = "hold_steady_for_frame_2"

        return {
            "stage": self.vision_stage,
            "token_budget": self.token_budget,
            "mode_label": mode_label,
            "center_distance": center_dist,
            "is_centered": is_centered,
            "is_sharp": is_sharp,
            "m2_sharpness": float(m2_sharpness),
            "consecutive_stable_frames": self.consecutive_stable_frames,
            "guidance": guidance,
            "proactive_video": self.role == ModelRole.LIVE_MULTIMODAL,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "advisory_only": True,
        }

    def emit_sima_action(
        self,
        key: str,
        *,
        roi: Sequence[float] | None = None,
        reversible: bool = True,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Emit a deterministic structured SIMA WASD/ROI motor primitive."""
        allowed_keys = {"W", "A", "S", "D", "HOLD", "FOCUS"}
        norm_key = str(key).upper()
        if norm_key not in allowed_keys:
            raise ValueError(f"Unsupported SIMA motor primitive {key!r}; expected one of {sorted(allowed_keys)}")
        if now_ts is not None:
            self.touch(now_ts)
        return {
            "role": self.role.value,
            "model_id": self.model_id,
            "primitive": norm_key,
            "roi": [float(v) for v in roi] if roi is not None else None,
            "reversible": bool(reversible),
            "advisory_only": True,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }

    def rehearse_step(
        self,
        scenario: str,
        *,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Run a deterministic offline world-rehearsal turn guarded by 75s idle teardown."""
        self.touch(now_ts)
        return {
            "role": self.role.value,
            "model_id": self.model_id,
            "scenario": str(scenario),
            "is_torn_down": self.is_torn_down,
            "idle_timeout_s": self.idle_timeout_s,
            "advisory_only": True,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }


@dataclass(frozen=True)
class RouteResolution:
    """Resolved model endpoint and metadata from `ModelRouter`."""

    role: ModelRole
    model_id: str
    tier: str
    airgapped: bool
    proactive_video: bool
    idle_timeout_s: float | None
    reversible_only_default: bool
    candidates_probed: tuple[str, ...] = field(default_factory=tuple)
    offline_model: OfflineEdgeReplayModel | None = None
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    advisory_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role.value,
            "model_id": self.model_id,
            "tier": self.tier,
            "airgapped": self.airgapped,
            "proactive_video": self.proactive_video,
            "idle_timeout_s": self.idle_timeout_s,
            "reversible_only_default": self.reversible_only_default,
            "candidates_probed": list(self.candidates_probed),
            "has_offline_stub": self.offline_model is not None,
            "epistemic_firewall": self.epistemic_firewall,
            "advisory_only": self.advisory_only,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
        }


class ModelRouter:
    """Capability-probing 3-tier router for Zoe live, sidecar, and world models."""

    def __init__(
        self,
        *,
        probe_fn: Callable[[str, ModelRole], bool] | None = None,
        sdk_probe_fn: Callable[[str, ModelRole], bool] | None = None,
        env: Mapping[str, str] | None = None,
        airgapped: bool | None = None,
        clock_fn: Callable[[], float] | None = None,
    ) -> None:
        self._probe_fn = probe_fn
        self._sdk_probe_fn = sdk_probe_fn
        self._env = env
        self._airgapped_override = airgapped
        self._clock_fn = clock_fn or time.monotonic
        self._cache: dict[ModelRole, RouteResolution] = {}

    def _get_env(self) -> Mapping[str, str]:
        return os.environ if self._env is None else self._env

    @property
    def is_airgapped(self) -> bool:
        if self._airgapped_override is not None:
            return bool(self._airgapped_override)
        return _env_truthy(self._get_env().get("ZOE_AIRGAPPED"))

    def configured_studio_target(self, role: ModelRole | str) -> str:
        role_enum = ModelRole(role)
        spec = ROLE_SPECS[role_enum]
        override = self._get_env().get(spec.env_var, "").strip()
        return override if override else spec.studio_default

    def _safe_probe(
        self,
        fn: Callable[[str, ModelRole], bool] | None,
        model_id: str,
        role: ModelRole,
    ) -> bool:
        if fn is None:
            return False
        try:
            return bool(fn(model_id, role))
        except Exception:
            return False

    def resolve(
        self,
        role: ModelRole | str,
        *,
        force_refresh: bool = False,
    ) -> RouteResolution:
        """Resolve `role` through Studio -> active `google-genai` SDK -> OfflineEdgeReplayModel."""
        role_enum = ModelRole(role)
        if not force_refresh and role_enum in self._cache:
            return self._cache[role_enum]

        spec = ROLE_SPECS[role_enum]
        studio_target = self.configured_studio_target(role_enum)
        sdk_target = spec.sdk_fallback
        airgapped = self.is_airgapped
        probed: list[str] = []

        if not airgapped:
            # Tier 1: Configured studio endpoint (env-overridable)
            probed.append(studio_target)
            if self._safe_probe(self._probe_fn, studio_target, role_enum):
                res = RouteResolution(
                    role=role_enum,
                    model_id=studio_target,
                    tier="studio_primary",
                    airgapped=False,
                    proactive_video=spec.proactive_video,
                    idle_timeout_s=spec.idle_timeout_s,
                    reversible_only_default=spec.reversible_only_default,
                    candidates_probed=tuple(probed),
                    offline_model=None,
                )
                self._cache[role_enum] = res
                return res

            # Tier 2: Active google-genai SDK fallback
            sdk_checker = self._sdk_probe_fn if self._sdk_probe_fn is not None else self._probe_fn
            probed.append(sdk_target)
            if self._safe_probe(sdk_checker, sdk_target, role_enum):
                res = RouteResolution(
                    role=role_enum,
                    model_id=sdk_target,
                    tier="genai_sdk_fallback",
                    airgapped=False,
                    proactive_video=spec.proactive_video,
                    idle_timeout_s=spec.idle_timeout_s,
                    reversible_only_default=spec.reversible_only_default,
                    candidates_probed=tuple(probed),
                    offline_model=None,
                )
                self._cache[role_enum] = res
                return res

        # Tier 3: Deterministic OfflineEdgeReplayModel stub
        offline_stub = OfflineEdgeReplayModel(
            role_enum,
            idle_timeout_s=spec.idle_timeout_s or GENIE4_IDLE_TIMEOUT_SECONDS,
            created_ts=self._clock_fn(),
        )
        probed.append(offline_stub.model_id)
        res = RouteResolution(
            role=role_enum,
            model_id=offline_stub.model_id,
            tier="offline_edge_replay",
            airgapped=airgapped,
            proactive_video=spec.proactive_video,
            idle_timeout_s=spec.idle_timeout_s,
            reversible_only_default=spec.reversible_only_default,
            candidates_probed=tuple(probed),
            offline_model=offline_stub,
        )
        self._cache[role_enum] = res
        return res

    def route_table(self, *, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
        """Resolve and report all three logical roles."""
        return {
            role.value: self.resolve(role, force_refresh=force_refresh).to_dict()
            for role in ModelRole
        }


__all__ = [
    "CONSTITUTIONAL_INVARIANTS",
    "EPISTEMIC_FIREWALL",
    "GENIE4_IDLE_TIMEOUT_SECONDS",
    "ModelRole",
    "ModelRouter",
    "OfflineEdgeReplayModel",
    "ROLE_SPECS",
    "RoleSpec",
    "RouteResolution",
]
