"""
Bounded Creative Breadth (A_tau(p)) Explorer & Optimizer — pure Python 3.13 stdlib.

Implements:
- Accessible Volume A_tau(p) = sum(1[p(x) > tau]) with strict inequality
- Exact Decimal floor(1/tau) ceiling & breadth efficiency
- Shannon entropy H(p) and exact Layer-Cake step-function recovery identity
- Three-regime + poetic-regime classification
- N400 Poetic Leap A_{p(w)}(p)
- Fast-Map Crossover Curve (Delta A_tau)
- Log-Space exact A_tau sweep from logits (single log-sum-exp)
- Semantic / text deduplication & quality-distinctness scoring
- Deterministic local multi-branch divergence & survivor synthesis across 5 Zoe lenses
"""

from __future__ import annotations

import hashlib
import math
import re
from decimal import Decimal
from typing import Any, Optional, Sequence

from . import BadRequestError
from .simd_accel import (
    fast_accessible_volume_logits,
    fast_kloster_all_kernels,
    fast_solve_bandpass_kkt,
)

DEFAULT_TAU = 0.15
UI_MIN_TAU = 0.05
UI_MAX_TAU = 0.50

DEFAULT_K = 5
MIN_K = 2
MAX_K = 12

DEFAULT_DEDUP_THRESHOLD = 0.72
DEFAULT_TAU_GRID: tuple[float, ...] = tuple(round(0.02 * i, 2) for i in range(1, 26))
KLOSTER_KERNELS: tuple[str, ...] = ("shannon", "gini", "sqrt", "sharp")

_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "is",
        "it",
        "with",
        "as",
        "by",
        "at",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9']+")
_FENCE_RE = re.compile(r"```[a-zA-Z0-9_-]*\n?|```")
_INT_STR_RE = re.compile(r"^[+-]?\d+$")

LENS_ANGLES: dict[str, list[dict[str, str]]] = {
    "companion": [
        {
            "id": "quick-action",
            "label": "Quick Action",
            "cue": "immediate high-leverage command or first move on /home/droid",
        },
        {
            "id": "deep-refactor",
            "label": "Deep Refactor",
            "cue": "clean structural redesign eliminating root fragility",
        },
        {
            "id": "diagnostic-probe",
            "label": "Diagnostic Probe",
            "cue": "empirical verification check before committing changes",
        },
        {
            "id": "creative-twist",
            "label": "Creative Twist",
            "cue": "playful lateral reframing turning constraint into delight",
        },
        {
            "id": "minimal-patch",
            "label": "Minimal Patch",
            "cue": "smallest reversible diff preserving existing contracts",
        },
        {
            "id": "architecture-lens",
            "label": "Architecture Lens",
            "cue": "system boundary clarity and decoupled module interfaces",
        },
        {
            "id": "mobile-ux",
            "label": "Mobile UX",
            "cue": "thumb-friendly 360px layout and crisp scannable feedback",
        },
        {
            "id": "automation-hook",
            "label": "Automation Hook",
            "cue": "repeatable CLI/systemd workflow with zero manual toil",
        },
        {
            "id": "memory-diet",
            "label": "Memory Diet",
            "cue": "lean RSS budget and zero-dependency stdlib discipline",
        },
        {
            "id": "edge-guard",
            "label": "Edge Guard",
            "cue": "strict input validation and graceful error boundaries",
        },
        {
            "id": "live-telemetry",
            "label": "Live Telemetry",
            "cue": "real-time observable metrics streaming to the pocket UI",
        },
        {
            "id": "collaborative-handoff",
            "label": "Collaborative Handoff",
            "cue": "crisp summary bridging terminal, notes, and poetry studio",
        },
    ],
    "poet": [
        {
            "id": "haiku-cadence",
            "label": "Haiku Cadence",
            "cue": "compressed 5-7-5 breath catching silicon stillness",
        },
        {
            "id": "free-verse",
            "label": "Free Verse",
            "cue": "syncopated line breaks echoing packet jitter and night air",
        },
        {
            "id": "telemetry-elegy",
            "label": "Telemetry Elegy",
            "cue": "lyrical meditation woven from zram, uptime, and cooling fans",
        },
        {
            "id": "concrete-minimal",
            "label": "Concrete Minimal",
            "cue": "spare typographic stanzas carved like terminal prompts",
        },
        {
            "id": "spoken-rhythm",
            "label": "Spoken Rhythm",
            "cue": "percussive alliteration built to be read aloud on a train",
        },
        {
            "id": "sonnet-fragment",
            "label": "Sonnet Fragment",
            "cue": "measured iambic turn pivoting on an unexpected N400 leap",
        },
        {
            "id": "zen-couplet",
            "label": "Zen Couplet",
            "cue": "two antithetical lines balancing stillness and voltage",
        },
        {
            "id": "nocturne-imagery",
            "label": "Nocturne Imagery",
            "cue": "indigo pocket glow, glass reflections, and quiet background daemons",
        },
        {
            "id": "ars-poetica",
            "label": "Ars Poetica",
            "cue": "poem reflecting on how form and threshold tau prune noise",
        },
        {
            "id": "epigram-spark",
            "label": "Epigram Spark",
            "cue": "razor-sharp four-line aphorism with ironic volta",
        },
        {
            "id": "litany-list",
            "label": "Litany List",
            "cue": "anaphoric catalogue of small pocket miracles and kernel ghosts",
        },
        {
            "id": "pastoral-circuit",
            "label": "Pastoral Circuit",
            "cue": "botanical metaphors braided with ARM64 copper traces",
        },
    ],
    "alchemist": [
        {
            "id": "cgroup-cage",
            "label": "Cgroup Cage",
            "cue": "bounded MemoryMax and CPUQuota containment via nextos",
        },
        {
            "id": "zram-tuning",
            "label": "ZRAM Tuning",
            "cue": "lz4/zstd swap compression ratio and page-cache equilibrium",
        },
        {
            "id": "proc-telemetry",
            "label": "Proc Telemetry",
            "cue": "zero-overhead /proc/meminfo and VmRSS signal distillation",
        },
        {
            "id": "ebpf-probe",
            "label": "eBPF / Trace Probe",
            "cue": "surgical syscall latency inspection without heavy agents",
        },
        {
            "id": "systemd-hygiene",
            "label": "Systemd Hygiene",
            "cue": "clean unit restarts, zero failed units, zero orphaned children",
        },
        {
            "id": "bbr-network",
            "label": "BBR Network",
            "cue": "congestion pacing and low-jitter WebSocket frame delivery",
        },
        {
            "id": "oom-resilience",
            "label": "OOM Resilience",
            "cue": "pressure-stall safeguards keeping pocket shells responsive",
        },
        {
            "id": "zero-copy-io",
            "label": "Zero-Copy I/O",
            "cue": "pre-compressed ETag static caching and bounded buffers",
        },
        {
            "id": "thermal-pacing",
            "label": "Thermal Pacing",
            "cue": "throttling background bursts before mobile silicon heats up",
        },
        {
            "id": "entropy-distill",
            "label": "Entropy Distill",
            "cue": "measuring kernel noise versus structured signal density",
        },
        {
            "id": "lockless-state",
            "label": "Lockless State",
            "cue": "atomic temp-file swap and stateless API transformations",
        },
        {
            "id": "reaper-craft",
            "label": "Reaper Craft",
            "cue": "process-group SIGTERM/SIGKILL escalation with zero zombies",
        },
    ],
    "demoscene": [
        {
            "id": "plasma-shader",
            "label": "Plasma Shader",
            "cue": "sine-wave interference palette cycling at 60 FPS",
        },
        {
            "id": "torus-projection",
            "label": "Torus Projection",
            "cue": "rotating ASCII/Canvas 3D donut with z-buffer luminance",
        },
        {
            "id": "lfsr-starfield",
            "label": "LFSR Starfield",
            "cue": "branchless 16-bit Galois LFSR parallax star tunnel",
        },
        {
            "id": "conway-ca",
            "label": "Conway CA",
            "cue": "bitwise cellular automaton packed into 64-bit rows",
        },
        {
            "id": "fixed-point-arm64",
            "label": "Fixed-Point ARM64",
            "cue": "16.16 integer trigonometry dodging float division stalls",
        },
        {
            "id": "ansi-256-lut",
            "label": "ANSI 256 LUT",
            "cue": "precomputed escape sequence lookup table for single-write blit",
        },
        {
            "id": "audio-fm-synth",
            "label": "Audio FM Synth",
            "cue": "2-operator phase-modulation chiptune bytebeat loop",
        },
        {
            "id": "ascii-raymarch",
            "label": "ASCII Raymarch",
            "cue": "signed distance sphere-tracing rendered in terminal glyphs",
        },
        {
            "id": "copper-bars",
            "label": "Copper Bars",
            "cue": "scanline raster gradient bars synced to frame budget",
        },
        {
            "id": "rotozoomer",
            "label": "Rotozoomer",
            "cue": "affine texture steppers across a 64x64 procedural tile",
        },
        {
            "id": "metaballs-2d",
            "label": "Metaballs 2D",
            "cue": "inverse-square potential field thresholded into neon contours",
        },
        {
            "id": "sizecoding-4k",
            "label": "Sizecoding 4K",
            "cue": "crushing init + render loop under strict byte budget",
        },
    ],
    "storyteller": [
        {
            "id": "micro-fiction",
            "label": "Micro-Fiction",
            "cue": "three-beat pocket vignette with a sharp closing revelation",
        },
        {
            "id": "dialogue-spark",
            "label": "Dialogue Spark",
            "cue": "two voices debating over a blinking cursor at 02:14 AM",
        },
        {
            "id": "field-log",
            "label": "Field Log",
            "cue": "annotated expedition dispatch from an off-grid pocket node",
        },
        {
            "id": "fork-in-kernel",
            "label": "Fork in Kernel",
            "cue": "speculative fable about a child process remembering its parent",
        },
        {
            "id": "midnight-commit",
            "label": "Midnight Commit",
            "cue": "mystery hidden inside a forgotten git diff and poem margin",
        },
        {
            "id": "solarpunk-pocket",
            "label": "Solarpunk Pocket",
            "cue": "sun-charged mesh radio relaying verse across rooftops",
        },
        {
            "id": "ghost-process",
            "label": "Ghost Process",
            "cue": "eerie /proc artifact that only appears at low battery",
        },
        {
            "id": "epistolary",
            "label": "Epistolary",
            "cue": "unsent letter tucked inside a README on /home/droid",
        },
        {
            "id": "clockwork-parable",
            "label": "Clockwork Parable",
            "cue": "allegory of a cartographer pruning maps at threshold tau",
        },
        {
            "id": "noir-console",
            "label": "Noir Console",
            "cue": "rain-slicked neon monologue from an overworked TTY",
        },
        {
            "id": "reverse-chronicle",
            "label": "Reverse Chronicle",
            "cue": "told backward from the final exit code to the first spark",
        },
        {
            "id": "cartography-myth",
            "label": "Cartography Myth",
            "cue": "ancient mapmakers discovering multiple true paths in one valley",
        },
    ],
}


def _parse_finite_float(val: Any, field: str = "value") -> float:
    if isinstance(val, bool) or val is None:
        raise BadRequestError(f"Invalid {field}: expected finite number, got {type(val).__name__}")
    if isinstance(val, (int, float, Decimal)):
        f = float(val)
    elif isinstance(val, str):
        if "\x00" in val:
            raise BadRequestError(f"Invalid {field}: null byte not allowed")
        s = val.strip()
        if not s:
            raise BadRequestError(f"Invalid {field}: empty string")
        try:
            f = float(s)
        except ValueError:
            raise BadRequestError(f"Invalid {field}: {val!r} is not numeric")
    else:
        raise BadRequestError(f"Invalid {field}: expected number, got {type(val).__name__}")
    if not math.isfinite(f):
        raise BadRequestError(f"Invalid {field}: must be finite (no NaN/Inf)")
    return f


def validate_tau(tau: Any) -> float:
    f = _parse_finite_float(tau, field="tau")
    if f <= 0.0 or f >= 1.0:
        raise BadRequestError(f"Invalid tau {f!r}: must satisfy 0.0 < tau < 1.0")
    return f


def validate_k(k: Any) -> int:
    if isinstance(k, bool) or k is None:
        raise BadRequestError(f"Invalid k: expected integer in [{MIN_K}, {MAX_K}]")
    if isinstance(k, int):
        iv = k
    elif isinstance(k, float):
        if not math.isfinite(k) or not k.is_integer():
            raise BadRequestError(f"Invalid k {k!r}: must be an integer")
        iv = int(k)
    elif isinstance(k, str):
        if "\x00" in k:
            raise BadRequestError("Invalid k: null byte not allowed")
        s = k.strip()
        if not _INT_STR_RE.fullmatch(s):
            raise BadRequestError(f"Invalid k {k!r}: must be an integer")
        iv = int(s)
    else:
        raise BadRequestError(f"Invalid k: expected integer, got {type(k).__name__}")
    if iv < MIN_K or iv > MAX_K:
        raise BadRequestError(f"Invalid k {iv}: must be between {MIN_K} and {MAX_K}")
    return iv


def validate_weight(w: Any, field: str = "weight") -> float:
    f = _parse_finite_float(w, field=field)
    if f < 0.0:
        raise BadRequestError(f"Invalid {field} {f!r}: negative weights are not allowed")
    return f


def validate_phi(phi: Any = "shannon") -> str:
    if phi is None or phi == "":
        return "shannon"
    if not isinstance(phi, str) or "\x00" in phi:
        raise BadRequestError("Invalid phi kernel: must be one of shannon, gini, sqrt, sharp")
    val = phi.strip().lower()
    if val == "":
        return "shannon"
    if val not in KLOSTER_KERNELS:
        raise BadRequestError(
            f"Invalid phi kernel {val!r}: expected one of shannon, gini, sqrt, sharp"
        )
    return val


def _normalize_text(text: str) -> str:
    cleaned = _FENCE_RE.sub(" ", text.lower())
    return " ".join(_TOKEN_RE.findall(cleaned))


def _tokenize(text: str) -> list[str]:
    cleaned = _FENCE_RE.sub(" ", text.lower())
    return _TOKEN_RE.findall(cleaned)


def _content_tokens(text: str) -> set[str]:
    tokens = _tokenize(text)
    if not tokens:
        return set()
    content = {t for t in tokens if t not in _STOPWORDS}
    return content if content else set(tokens)


def _char_trigrams(norm_text: str) -> set[str]:
    if not norm_text:
        return set()
    if len(norm_text) < 3:
        return {norm_text}
    return {norm_text[i : i + 3] for i in range(len(norm_text) - 2)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union > 0 else 0.0


def text_similarity(a: str, b: str) -> float:
    if not isinstance(a, str) or not isinstance(b, str):
        return 0.0
    na = _normalize_text(a)
    nb = _normalize_text(b)
    if not na and not nb:
        return 1.0
    if na == nb:
        return 1.0
    if not na or not nb:
        return 0.0
    j_word = _jaccard(_content_tokens(a), _content_tokens(b))
    j_tri = _jaccard(_char_trigrams(na), _char_trigrams(nb))
    sim = 0.6 * j_word + 0.4 * j_tri
    return max(0.0, min(1.0, sim))


def _heuristic_quality(cand: dict[str, Any], seed_prompt: str = "", lens: str = "companion") -> float:
    explicit_q = cand.get("quality")
    if explicit_q is not None:
        q_val = validate_weight(explicit_q, field="quality")
        return max(0.05, min(1.0, q_val))

    text = str(cand.get("text", "") or "").strip()
    title = str(cand.get("title", "") or "").strip()
    combined = f"{title} {text}".strip()
    if not combined:
        return 0.05

    words = _tokenize(text or combined)
    n_words = len(words)

    # 1. Substance / length fitness (0..0.30)
    if n_words == 0:
        length_score = 0.02
    elif n_words < 4:
        length_score = 0.08 * (n_words / 4.0)
    elif 12 <= n_words <= 90:
        length_score = 0.30
    elif n_words < 12:
        length_score = 0.12 + 0.18 * ((n_words - 4) / 8.0)
    else:
        over = min(1.0, (n_words - 90) / 140.0)
        length_score = max(0.14, 0.30 - 0.16 * over)

    # 2. Lexical richness / vocabulary diversity (0..0.25)
    if n_words > 0:
        unique_ratio = len(set(words)) / n_words
        lex_score = 0.25 * min(1.0, unique_ratio / 0.85)
    else:
        lex_score = 0.0

    # 3. Prompt / seed relevance (0..0.25)
    seed_tokens = _content_tokens(seed_prompt)
    cand_tokens = _content_tokens(combined)
    if seed_tokens and cand_tokens:
        overlap = len(seed_tokens & cand_tokens) / max(1, min(len(seed_tokens), 6))
        relevance_score = 0.08 + 0.17 * min(1.0, overlap)
    else:
        relevance_score = 0.15 if cand_tokens else 0.05

    # 4. Structural / craft bonus (0..0.20)
    craft = 0.04
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    has_code_or_flag = bool(re.search(r"(`|--?[a-zA-Z]|/[a-z]+|\d+\s*(ms|mib|mb|gb|hz|fps|s))", text, re.I))
    has_dialogue_or_arc = bool(re.search(r'["“”]|—|\n', text))
    if lens == "poet":
        if len(lines) >= 2:
            craft += 0.08
        if any(ch in text for ch in (",", ";", "—", ":")):
            craft += 0.04
        if 3 <= len(lines) <= 8:
            craft += 0.04
    elif lens in ("alchemist", "demoscene", "companion"):
        if has_code_or_flag:
            craft += 0.09
        if len(lines) >= 2 or title:
            craft += 0.04
        if len(cand_tokens) >= 8:
            craft += 0.03
    elif lens == "storyteller":
        if has_dialogue_or_arc:
            craft += 0.08
        if len(lines) >= 2:
            craft += 0.04
        if len(cand_tokens) >= 10:
            craft += 0.04

    if cand.get("angle"):
        craft = min(0.20, craft + 0.02)

    total = length_score + lex_score + relevance_score + min(0.20, craft)
    return max(0.05, min(1.0, round(total, 6)))


def _extract_explicit_weight(cand: dict[str, Any]) -> Optional[float]:
    for key in ("raw_weight", "weight", "score", "p"):
        if key in cand and cand[key] is not None:
            return validate_weight(cand[key], field=key)
    return None


def _validate_candidate_strings(cand: dict[str, Any]) -> None:
    for field in ("id", "angle", "title", "text"):
        if field in cand and cand[field] is not None:
            val = cand[field]
            if not isinstance(val, str):
                raise BadRequestError(f"Candidate field {field!r} must be a string")
            if "\x00" in val:
                raise BadRequestError(f"Null byte not allowed in candidate field {field!r}")


def deduplicate_candidates(
    candidates: Sequence[dict[str, Any]],
    threshold: float = DEFAULT_DEDUP_THRESHOLD,
    seed_prompt: str = "",
    lens: str = "companion",
) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(candidates, (list, tuple)):
        raise BadRequestError("candidates must be a list")
    thresh = _parse_finite_float(threshold, field="dedup_threshold")
    if thresh < 0.0 or thresh > 1.0:
        raise BadRequestError("dedup_threshold must be in [0.0, 1.0]")

    for item in candidates:
        if not isinstance(item, dict):
            raise BadRequestError("Each candidate must be a JSON object")
        _validate_candidate_strings(item)

    if not candidates:
        return [], 0

    textless_indices: set[int] = set()
    non_empty_ranked: list[tuple[float, int]] = []
    for idx, item in enumerate(candidates):
        txt = str(item.get("text", "") or "").strip()
        if not txt:
            textless_indices.add(idx)
        else:
            exp_w = _extract_explicit_weight(item)
            rank_score = exp_w if exp_w is not None else _heuristic_quality(item, seed_prompt, lens)
            non_empty_ranked.append((rank_score, idx))

    # Process non-empty candidates in descending quality order
    non_empty_ranked.sort(key=lambda pair: (-pair[0], pair[1]))

    kept_non_empty_indices: list[int] = []
    removed = 0
    for _, idx in non_empty_ranked:
        cand_text = str(candidates[idx].get("text", ""))
        norm_cand = _normalize_text(cand_text)
        is_dup = False
        for rep_idx in kept_non_empty_indices:
            rep_text = str(candidates[rep_idx].get("text", ""))
            if norm_cand == _normalize_text(rep_text):
                is_dup = True
                break
            if text_similarity(cand_text, rep_text) >= thresh:
                is_dup = True
                break
        if is_dup:
            removed += 1
        else:
            kept_non_empty_indices.append(idx)

    kept_set = textless_indices | set(kept_non_empty_indices)
    kept_list = [dict(candidates[i]) for i in range(len(candidates)) if i in kept_set]
    return kept_list, removed


def _normalize_weights(weights: Sequence[Any]) -> list[float]:
    if not isinstance(weights, (list, tuple)):
        raise BadRequestError("weights must be a list")
    clean = [validate_weight(w, field="weight") for w in weights]
    if not clean:
        return []
    max_w = max(clean)
    if max_w <= 0.0:
        return [0.0] * len(clean)
    total = sum(clean)
    if not math.isfinite(total):
        scaled = [w / max_w for w in clean]
        total_s = sum(scaled)
        return [s / total_s for s in scaled]
    return [w / total for w in clean]


def _phi(u: float) -> float:
    return -u * math.log2(u) if u > 0.0 else 0.0


def _kloster_phi(phi_name: str, u: float) -> float:
    if u <= 0.0 or u >= 1.0:
        return 0.0
    if phi_name == "shannon":
        return -u * math.log2(u)
    if phi_name == "gini":
        return u * (1.0 - u)
    if phi_name == "sqrt":
        return math.sqrt(u) - u
    if phi_name == "sharp":
        return u * (1.0 - u * u)
    raise BadRequestError(f"Invalid phi kernel {phi_name!r}: expected one of shannon, gini, sqrt, sharp")


def _kloster_direct_py(norm_probs: Sequence[float], phi_val: str) -> float:
    phi_zero = _kloster_phi(phi_val, 0.0)
    total = sum(_kloster_phi(phi_val, p) - phi_zero for p in norm_probs)
    return 0.0 if total <= 0.0 else float(total)


def _kloster_layer_cake_py(norm_probs: Sequence[float], phi_val: str) -> float:
    breakpoints = sorted({p for p in norm_probs if p > 0.0})
    if not breakpoints:
        return 0.0
    prev_phi = _kloster_phi(phi_val, 0.0)
    total = 0.0
    for b in breakpoints:
        a_j = sum(1 for p in norm_probs if p >= b)
        cur_phi = _kloster_phi(phi_val, b)
        total += a_j * (cur_phi - prev_phi)
        prev_phi = cur_phi
    return 0.0 if total <= 0.0 else float(total)


def _compute_all_kloster_kernels(
    norm_probs: list[float],
) -> tuple[dict[str, float], dict[str, float]]:
    if not norm_probs or not any(p > 0.0 for p in norm_probs):
        zeros = {k: 0.0 for k in KLOSTER_KERNELS}
        return dict(zeros), dict(zeros)
    simd_res = fast_kloster_all_kernels(norm_probs)
    if simd_res is not None:
        return simd_res
    direct_map = {k: _kloster_direct_py(norm_probs, k) for k in KLOSTER_KERNELS}
    lc_map = {k: _kloster_layer_cake_py(norm_probs, k) for k in KLOSTER_KERNELS}
    return direct_map, lc_map


def kloster_functional(probs: Sequence[Any], phi_name: Any = "shannon") -> float:
    phi_val = validate_phi(phi_name)
    norm_probs = _normalize_weights(probs)
    if not norm_probs or not any(p > 0.0 for p in norm_probs):
        return 0.0
    simd_res = fast_kloster_all_kernels(norm_probs)
    if simd_res is not None:
        return simd_res[0][phi_val]
    return _kloster_direct_py(norm_probs, phi_val)


def kloster_layer_cake_integral(probs: Sequence[Any], phi_name: Any = "shannon") -> float:
    phi_val = validate_phi(phi_name)
    norm_probs = _normalize_weights(probs)
    if not norm_probs or not any(p > 0.0 for p in norm_probs):
        return 0.0
    simd_res = fast_kloster_all_kernels(norm_probs)
    if simd_res is not None:
        return simd_res[1][phi_val]
    return _kloster_layer_cake_py(norm_probs, phi_val)


def evaluate_autonomy_gate(
    probs: Sequence[Any],
    tau: Any = DEFAULT_TAU,
    phi_name: Any = "shannon",
) -> dict[str, Any]:
    tau_val = validate_tau(tau)
    phi_val = validate_phi(phi_name)
    norm_probs = _normalize_weights(probs)
    n = len(norm_probs)
    has_signal = any(p > 0.0 for p in norm_probs)
    a_tau = sum(1 for p in norm_probs if p > tau_val) if has_signal else 0

    kloster_val = kloster_functional(norm_probs, phi_name=phi_val)
    k_max = (n * _kloster_phi(phi_val, 1.0 / n)) if (n > 1 and has_signal) else 0.0
    kloster_norm = max(0.0, min(1.0, kloster_val / k_max)) if k_max > 0.0 else 0.0
    sharpness = (1.0 - kloster_norm) if has_signal else 0.0

    if not has_signal or a_tau == 0:
        decision = "recalibrate"
    elif a_tau == 1:
        decision = "recalibrate" if kloster_norm > 0.72 else "act"
    elif a_tau >= 5 and kloster_norm >= 0.995:
        decision = "recalibrate"
    elif kloster_norm <= 0.55:
        decision = "act"
    else:
        decision = "explore"

    if not has_signal:
        readiness_pct = 0.0
    elif a_tau == 0:
        readiness_pct = round(100.0 * 0.30 * sharpness, 1)
    elif a_tau == 1:
        readiness_pct = round(100.0 * (0.25 + 0.75 * sharpness), 1)
    else:
        readiness_pct = round(100.0 * (0.10 + 0.80 * sharpness), 1)

    if not has_signal:
        rationale = (
            f"No active probability mass under K_{phi_val} (A_tau=0 at tau={tau_val:.2f}); "
            "recalibrate inputs before acting."
        )
    elif decision == "act":
        rationale = (
            f"Sharp belief concentration (K_{phi_val}={kloster_val:.3f}, "
            f"{round(kloster_norm * 100.0, 1)}% of uniform max, A_tau={a_tau} at tau={tau_val:.2f}) — "
            "stop gathering evidence and commit to the lead branch."
        )
    elif decision == "explore":
        rationale = (
            f"Accessible room to choose (A_tau={a_tau} branches > tau={tau_val:.2f}) with open "
            f"K_{phi_val}={kloster_val:.3f} ({round(kloster_norm * 100.0, 1)}% dispersion) — "
            "keep exploring or synthesizing surviving options."
        )
    elif a_tau == 0:
        rationale = (
            f"No branch clears tau={tau_val:.2f} (A_tau=0, K_{phi_val}={kloster_val:.3f}); "
            "lower tau or recalibrate candidate weights."
        )
    elif a_tau == 1:
        rationale = (
            f"Only 1 branch clears tau={tau_val:.2f} (A_tau=1), yet tail mass remains diffuse "
            f"(K_{phi_val} norm {round(kloster_norm * 100.0, 1)}% > 72%); recalibrate before committing."
        )
    else:
        rationale = (
            f"Near-uniform dispersion across {a_tau} branches (K_{phi_val} norm "
            f"{round(kloster_norm * 100.0, 1)}% >= 99.5% at tau={tau_val:.2f}); "
            "recalibrate scoring to sharpen signal."
        )

    return {
        "kloster_value": round(kloster_val, 6),
        "kloster_normalized": round(kloster_norm, 6),
        "phi_kernel": phi_val,
        "decision": decision,
        "readiness_pct": readiness_pct,
        "rationale": rationale,
        "a_tau": a_tau,
        "tau": tau_val,
    }


def layer_cake_entropy(weights: Sequence[Any]) -> float:
    probs = _normalize_weights(weights)
    if not probs or not any(p > 0.0 for p in probs):
        return 0.0
    simd_res = fast_kloster_all_kernels(probs)
    if simd_res is not None:
        return max(0.0, simd_res[1]["shannon"])
    breakpoints = sorted({p for p in probs if p > 0.0})
    if not breakpoints:
        return 0.0
    prev_phi = 0.0
    total = 0.0
    for b in breakpoints:
        c_k = sum(1 for p in probs if p >= b)
        cur_phi = _phi(b)
        total += c_k * (cur_phi - prev_phi)
        prev_phi = cur_phi
    return max(0.0, total)


def classify_regime(a_tau: int, total_candidates: int = 0) -> dict[str, str]:
    if a_tau <= 0:
        return {
            "regime": "noise_floor_zero",
            "regime_label": "Noise Floor",
            "poetic_regime": "incoherent_noise",
            "poetic_label": "Word Salad / Noise Collapse",
        }
    if a_tau == 1:
        return {
            "regime": "mode_collapse",
            "regime_label": "Mode Collapse",
            "poetic_regime": "cliche_locked",
            "poetic_label": "Cliché / Locked Rail",
        }
    if a_tau > 15:
        poetic_regime = "wide_dispersion"
        poetic_label = "Wide Dispersion"
    elif total_candidates >= 3 and a_tau == 2:
        poetic_regime = "emerging_polysemy"
        poetic_label = "Dual-Branch Tension"
    else:
        poetic_regime = "poetic_polysemy"
        poetic_label = "Charged Poetic Polysemy"
    return {
        "regime": "optimal_breadth",
        "regime_label": "Optimal Breadth",
        "poetic_regime": poetic_regime,
        "poetic_label": poetic_label,
    }


def compute_breadth_metrics(weights: Sequence[Any], tau: Any) -> dict[str, Any]:
    tau_val = _parse_finite_float(tau, field="tau")
    probs = _normalize_weights(weights)
    n = len(probs)

    if n == 0:
        if tau_val <= 0.0 or tau_val >= 1.0:
            t_ceil = 0
        else:
            t_ceil = int(Decimal("1") / Decimal(str(tau_val)))
        reg = classify_regime(0, 0)
        return {
            "tau": tau_val,
            "total_candidates": 0,
            "probabilities": [],
            "a_tau": 0,
            "theoretical_ceiling": t_ceil,
            "effective_ceiling": 0,
            "breadth_efficiency": 0.0,
            "shannon_entropy": 0.0,
            "layer_cake_entropy": 0.0,
            "entropy_residual": 0.0,
            "normalized_entropy": 0.0,
            "perplexity": 0.0,
            "max_prob": 0.0,
            **reg,
        }

    if tau_val <= 0.0:
        t_ceil = n
        a_tau = sum(1 for p in probs if p > tau_val)
    elif tau_val >= 1.0:
        t_ceil = 0
        a_tau = 0
    else:
        t_ceil = int(Decimal("1") / Decimal(str(tau_val)))
        a_tau = sum(1 for p in probs if p > tau_val)

    eff_ceil = min(n, t_ceil)
    if eff_ceil <= 0:
        efficiency = 0.0
    else:
        efficiency = max(0.0, min(1.0, round(a_tau / eff_ceil, 4)))

    shannon = 0.0
    for p in probs:
        if p > 0.0:
            shannon -= p * math.log2(p)
    shannon = max(0.0, shannon)
    lc_entropy = layer_cake_entropy(probs)
    residual = abs(shannon - lc_entropy)

    norm_entropy = (shannon / math.log2(n)) if n > 1 else 0.0
    has_signal = any(p > 0.0 for p in probs)
    perplexity = (2.0 ** shannon) if has_signal else 0.0
    max_prob = max(probs) if probs else 0.0

    reg = classify_regime(a_tau, n)
    return {
        "tau": tau_val,
        "total_candidates": n,
        "probabilities": probs,
        "a_tau": a_tau,
        "theoretical_ceiling": t_ceil,
        "effective_ceiling": eff_ceil,
        "breadth_efficiency": efficiency,
        "shannon_entropy": shannon,
        "layer_cake_entropy": lc_entropy,
        "entropy_residual": residual,
        "normalized_entropy": norm_entropy,
        "perplexity": perplexity,
        "max_prob": max_prob,
        **reg,
    }


def _leap_zone_for(leap: int, n: int) -> str:
    if leap <= 0:
        return "cliche_rail"
    sweet_max = max(1, (n - 1) // 2)
    if leap <= sweet_max:
        return "sweet_spot_turn"
    return "far_leap"


def compute_poetic_leap(weights: Sequence[Any], chosen_index: Any) -> dict[str, Any]:
    if not isinstance(weights, (list, tuple)) or len(weights) == 0:
        raise BadRequestError("weights must be a non-empty list")
    probs = _normalize_weights(weights)
    if isinstance(chosen_index, bool) or not isinstance(chosen_index, int):
        raise BadRequestError("chosen_index must be an integer")
    if chosen_index < 0 or chosen_index >= len(probs):
        raise BadRequestError(f"chosen_index {chosen_index} out of range [0, {len(probs) - 1}]")
    p_chosen = probs[chosen_index]
    leap = sum(1 for p in probs if p > p_chosen)
    return {
        "chosen_index": chosen_index,
        "p_chosen": p_chosen,
        "poetic_leap": leap,
        "leap_zone": _leap_zone_for(leap, len(probs)),
    }


def compute_crossover_curve(
    before_weights: Sequence[Any],
    after_weights: Sequence[Any],
    tau_grid: Optional[Sequence[Any]] = None,
) -> dict[str, Any]:
    if tau_grid is None:
        grid = list(DEFAULT_TAU_GRID)
    else:
        if not isinstance(tau_grid, (list, tuple)) or len(tau_grid) == 0:
            raise BadRequestError("tau_grid must be a non-empty list")
        grid = [validate_tau(t) for t in tau_grid]

    before_probs = _normalize_weights(before_weights)
    after_probs = _normalize_weights(after_weights)

    before_curve = [sum(1 for p in before_probs if p > t) for t in grid]
    after_curve = [sum(1 for p in after_probs if p > t) for t in grid]
    delta_curve = [b - a for b, a in zip(before_curve, after_curve)]

    order = sorted(range(len(grid)), key=lambda i: grid[i])
    low_contraction = any(delta_curve[i] > 0 for i in order if grid[i] <= 0.25)

    crossover_tau: Optional[float] = None
    seen_prior_non_increase = False
    for i in order:
        if before_curve[i] >= after_curve[i]:
            seen_prior_non_increase = True
        elif after_curve[i] > before_curve[i] and after_curve[i] >= 1 and seen_prior_non_increase:
            crossover_tau = grid[i]
            break

    return {
        "tau_grid": grid,
        "before_curve": before_curve,
        "after_curve": after_curve,
        "delta_curve": delta_curve,
        "crossover_tau": crossover_tau,
        "crossover_detected": bool(low_contraction and crossover_tau is not None),
    }


def accessible_volume_from_logits(
    logits: Sequence[Any],
    taus: Any,
) -> dict[str, Any]:
    if not isinstance(logits, (list, tuple)):
        raise BadRequestError("logits must be a list")
    clean_logits = [_parse_finite_float(l, field="logit") for l in logits]

    is_scalar = not isinstance(taus, (list, tuple))
    if is_scalar:
        taus_list = [validate_tau(taus)]
    else:
        if len(taus) == 0:
            raise BadRequestError("taus must not be empty")
        taus_list = [validate_tau(t) for t in taus]

    if not clean_logits:
        zeros = [0] * len(taus_list)
        return {
            "taus": taus_list,
            "counts": zeros,
            "a_tau": 0 if is_scalar else list(zeros),
            "log_z": None,
            "max_logit": None,
        }

    simd_av = fast_accessible_volume_logits(clean_logits, taus_list)
    if simd_av is not None:
        counts, max_logit, log_z = simd_av
    else:
        max_logit = max(clean_logits)
        shifted = [l - max_logit for l in clean_logits]
        log_z = math.log(sum(math.exp(z) for z in shifted))

        counts = []
        for t in taus_list:
            cutoff = log_z + math.log(t)
            counts.append(sum(1 for z in shifted if z > cutoff))

    return {
        "taus": taus_list,
        "counts": counts,
        "a_tau": counts[0] if is_scalar else counts,
        "log_z": log_z,
        "max_logit": max_logit,
    }


def evaluate_candidates(
    candidates: Optional[list[dict[str, Any]]] = None,
    tau: Any = DEFAULT_TAU,
    seed_prompt: str = "",
    lens: str = "companion",
    deduplicate: bool = True,
    dedup_threshold: float = DEFAULT_DEDUP_THRESHOLD,
    before_weights: Optional[Sequence[Any]] = None,
    chosen_id: Optional[str] = None,
    chosen_index: Optional[int] = None,
    logits: Optional[Sequence[Any]] = None,
    phi_name: Any = "shannon",
) -> dict[str, Any]:
    tau_val = validate_tau(tau)
    phi_val = validate_phi(phi_name)
    if not isinstance(seed_prompt, str) or "\x00" in seed_prompt:
        raise BadRequestError("Invalid seed_prompt")
    if not isinstance(lens, str) or "\x00" in lens:
        raise BadRequestError("Invalid lens")

    if candidates is None and logits is None:
        raise BadRequestError("candidates or logits is required")

    if logits is not None:
        if not isinstance(logits, (list, tuple)):
            raise BadRequestError("logits must be a list")
        clean_logits = [_parse_finite_float(l, field="logit") for l in logits]
        if candidates is None:
            if clean_logits:
                max_l = max(clean_logits)
                working_input: list[dict[str, Any]] = [
                    {
                        "id": f"cand-{i + 1}",
                        "angle": "logit",
                        "title": f"Candidate {i + 1}",
                        "text": "",
                        "raw_weight": math.exp(l - max_l),
                    }
                    for i, l in enumerate(clean_logits)
                ]
            else:
                working_input = []
            deduplicate = False
        else:
            if not isinstance(candidates, (list, tuple)):
                raise BadRequestError("candidates must be a list")
            working_input = list(candidates)
    else:
        if not isinstance(candidates, (list, tuple)):
            raise BadRequestError("candidates must be a list")
        working_input = list(candidates)

    if chosen_index is not None:
        if isinstance(chosen_index, bool) or not isinstance(chosen_index, int):
            raise BadRequestError("chosen_index must be an integer")
        if chosen_index < 0 or chosen_index >= len(working_input):
            raise BadRequestError(
                f"chosen_index {chosen_index} out of range for {len(working_input)} candidates"
            )
    if chosen_id is not None:
        if not isinstance(chosen_id, str) or "\x00" in chosen_id or not chosen_id:
            raise BadRequestError("Invalid chosen_id")

    # Validate all input items upfront and tag original input index
    tagged_input: list[dict[str, Any]] = []
    for idx, item in enumerate(working_input):
        if not isinstance(item, dict):
            raise BadRequestError(f"Candidate at index {idx} must be a JSON object")
        _validate_candidate_strings(item)
        _extract_explicit_weight(item)
        if item.get("quality") is not None:
            validate_weight(item["quality"], field="quality")
        copy_item = dict(item)
        if not copy_item.get("id"):
            copy_item["id"] = f"cand-{idx + 1}"
        copy_item["_orig_idx"] = idx
        tagged_input.append(copy_item)

    if not tagged_input:
        if chosen_index is not None or chosen_id is not None:
            raise BadRequestError("Cannot select chosen candidate from empty list")
        prior_w = list(before_weights) if before_weights is not None else []
        empty_kloster = {
            "phi": phi_val,
            "value": 0.0,
            "layer_cake_value": 0.0,
            "residual": 0.0,
            "kernels": {k: 0.0 for k in KLOSTER_KERNELS},
            "autonomy": evaluate_autonomy_gate([], tau=tau_val, phi_name=phi_val),
        }
        return {
            "metrics": compute_breadth_metrics([], tau_val),
            "crossover": compute_crossover_curve(prior_w, []),
            "candidates": [],
            "survivors": [],
            "pruned": [],
            "dedup_removed": 0,
            "n400_leap": None,
            "kloster": empty_kloster,
        }

    if deduplicate:
        deduped, dedup_removed = deduplicate_candidates(
            tagged_input,
            threshold=dedup_threshold,
            seed_prompt=seed_prompt,
            lens=lens,
        )
    else:
        deduped = tagged_input
        dedup_removed = 0

    n = len(deduped)
    texts = [str(c.get("text", "") or "") for c in deduped]

    # Compute distinctness across the deduplicated set
    distinctness_scores: list[float] = []
    if n <= 1:
        distinctness_scores = [1.0] * n
    else:
        for i in range(n):
            if "distinctness" in deduped[i] and deduped[i]["distinctness"] is not None and _extract_explicit_weight(deduped[i]) is not None:
                d_val = validate_weight(deduped[i]["distinctness"], field="distinctness")
                distinctness_scores.append(max(0.0, min(1.0, d_val)))
                continue
            if not texts[i].strip():
                distinctness_scores.append(1.0)
                continue
            sims: list[float] = []
            for j in range(n):
                if i == j or not texts[j].strip():
                    continue
                sims.append(text_similarity(texts[i], texts[j]))
            if not sims:
                distinctness_scores.append(1.0)
            else:
                max_sim = max(sims)
                mean_sim = sum(sims) / len(sims)
                d_i = 1.0 - (0.65 * max_sim + 0.35 * mean_sim)
                distinctness_scores.append(max(0.05, min(1.0, round(d_i, 6))))

    raw_weights: list[float] = []
    qualities: list[float] = []
    for i, item in enumerate(deduped):
        exp_w = _extract_explicit_weight(item)
        if exp_w is not None:
            raw_weights.append(exp_w)
            if item.get("quality") is not None:
                q_val = max(0.0, min(1.0, validate_weight(item["quality"], field="quality")))
            elif texts[i].strip():
                q_val = _heuristic_quality(item, seed_prompt, lens)
            else:
                q_val = max(0.05, min(1.0, round(exp_w, 6))) if exp_w <= 1.0 else 1.0
            qualities.append(q_val)
        else:
            q_val = _heuristic_quality(item, seed_prompt, lens)
            d_val = distinctness_scores[i]
            w_val = (max(0.01, q_val) ** 1.35) * (0.45 + 0.55 * d_val)
            qualities.append(q_val)
            raw_weights.append(round(w_val, 8))

    metrics = compute_breadth_metrics(raw_weights, tau_val)
    probs = metrics["probabilities"]

    prior_w = list(before_weights) if before_weights is not None else [1.0] * len(raw_weights)
    crossover = compute_crossover_curve(prior_w, raw_weights)

    enriched: list[dict[str, Any]] = []
    for i, item in enumerate(deduped):
        p_i = probs[i]
        leap = sum(1 for pj in probs if pj > p_i)
        survived = p_i > tau_val
        orig_idx = int(item["_orig_idx"])
        out_cand = {k: v for k, v in item.items() if k != "_orig_idx"}
        out_cand.update(
            {
                "id": str(item.get("id") or f"cand-{i + 1}"),
                "angle": str(item.get("angle") or "general"),
                "title": str(item.get("title") or f"Branch {i + 1}"),
                "text": str(item.get("text") or ""),
                "quality": round(qualities[i], 4),
                "distinctness": round(distinctness_scores[i], 4),
                "weight": round(raw_weights[i], 6),
                "p": p_i,
                "poetic_leap": leap,
                "leap_zone": _leap_zone_for(leap, n),
                "survived": survived,
                "status": "surviving" if survived else "pruned",
                "_orig_idx": orig_idx,
            }
        )
        enriched.append(out_cand)

    # Sort descending by p(x), breaking ties by original input index
    enriched.sort(key=lambda c: (-c["p"], c["_orig_idx"]))
    metrics["probabilities"] = [c["p"] for c in enriched]

    n400_leap: Optional[dict[str, Any]] = None
    if chosen_index is not None or chosen_id is not None:
        matched_sorted_idx: Optional[int] = None
        if chosen_index is not None:
            for s_idx, c in enumerate(enriched):
                if c["_orig_idx"] == chosen_index:
                    matched_sorted_idx = s_idx
                    break
            if matched_sorted_idx is None:
                # Chosen input item was merged during deduplication; find its closest kept rep
                chosen_text = str(working_input[chosen_index].get("text", "") or "")
                best_sim = -1.0
                for s_idx, c in enumerate(enriched):
                    sim = text_similarity(chosen_text, c["text"]) if chosen_text.strip() else 0.0
                    if sim > best_sim:
                        best_sim = sim
                        matched_sorted_idx = s_idx
        elif chosen_id is not None:
            for s_idx, c in enumerate(enriched):
                if c["id"] == chosen_id:
                    matched_sorted_idx = s_idx
                    break
            if matched_sorted_idx is None:
                raise BadRequestError(f"Unknown chosen_id: {chosen_id!r}")

        assert matched_sorted_idx is not None
        chosen_cand = enriched[matched_sorted_idx]
        n400_leap = {
            "chosen_id": chosen_cand["id"],
            "chosen_index": matched_sorted_idx,
            "input_index": int(chosen_cand["_orig_idx"]),
            "p_chosen": chosen_cand["p"],
            "poetic_leap": chosen_cand["poetic_leap"],
            "leap_zone": chosen_cand["leap_zone"],
        }

    final_candidates: list[dict[str, Any]] = []
    for c in enriched:
        clean_c = {k: v for k, v in c.items() if k != "_orig_idx"}
        final_candidates.append(clean_c)

    survivors = [c for c in final_candidates if c["survived"]]
    pruned = [c for c in final_candidates if not c["survived"]]

    direct_kernels, lc_kernels = _compute_all_kloster_kernels(probs)
    kloster_val = direct_kernels[phi_val]
    kloster_lc_val = lc_kernels[phi_val]
    kloster_info = {
        "phi": phi_val,
        "value": kloster_val,
        "layer_cake_value": kloster_lc_val,
        "residual": abs(kloster_val - kloster_lc_val),
        "kernels": direct_kernels,
        "autonomy": evaluate_autonomy_gate(probs, tau=tau_val, phi_name=phi_val),
    }

    return {
        "metrics": metrics,
        "crossover": crossover,
        "candidates": final_candidates,
        "survivors": survivors,
        "pruned": pruned,
        "dedup_removed": dedup_removed,
        "n400_leap": n400_leap,
        "kloster": kloster_info,
    }


def _seed_subject(prompt: str) -> str:
    cleaned = " ".join(prompt.strip().split())
    words = [w for w in _TOKEN_RE.findall(cleaned.lower()) if w not in _STOPWORDS]
    if not words:
        return cleaned[:48] or "pocket linux"
    return " ".join(words[:5])


def _render_local_branch(
    prompt: str,
    lens: str,
    angle: dict[str, str],
    rank_idx: int,
    k: int,
    seed_int: int,
) -> dict[str, Any]:
    aid = angle["id"]
    label = angle["label"]
    cue = angle["cue"]
    subject = _seed_subject(prompt)
    prompt_line = " ".join(prompt.strip().split())[:110]

    # Spread quality smoothly so the fast-map distribution exhibits realistic focusing
    # across high-conviction core, mid-tier turns, and long-tail exploration.
    base_q = max(0.32, 0.90 - (rank_idx * (0.48 / max(1, k - 1))) + (((seed_int >> (rank_idx * 3)) & 3) - 1) * 0.025)
    quality = round(min(0.95, max(0.28, base_q)), 4)

    if lens == "poet":
        bodies = {
            "haiku-cadence": (
                f"Cold glass drinks the spark—\n"
                f"{subject} hums in compressed dark,\n"
                f"one pulse clears the gate."
            ),
            "free-verse": (
                f"Between two interrupts on /home/droid,\n"
                f"{subject} refuses the obvious rail;\n"
                f"compressed pages breathe silver mist\n"
                f"while unpruned stanzas wait above threshold tau."
            ),
            "telemetry-elegy": (
                f"Forty megabytes of quiet wakefulness,\n"
                f"zram folding memory like origami cranes—\n"
                f"remember how {subject} kept singing\n"
                f"long after heavier daemons fell asleep."
            ),
            "concrete-minimal": (
                f"root@pocket:~$ listen\n"
                f"  [ {subject} ]\n"
                f"  branch // uncollapsed\n"
                f"  signal > noise."
            ),
            "spoken-rhythm": (
                f"Tap the glass, clock the pulse, trace {subject} line by line—\n"
                f"not the first flat cliché, not static on the wire,\n"
                f"but the third sharp turn where copper catches fire."
            ),
            "sonnet-fragment": (
                f"While common tongues repeat the nearest phrase,\n"
                f"Our lean machine preserves a wider sky;\n"
                f"In {subject} the hidden cadence stays,\n"
                f"And leaps past rails the careless passerby."
            ),
            "zen-couplet": (
                f"Prune what is loud until silence speaks;\n"
                f"inside {subject}, three true branches bloom."
            ),
            "nocturne-imagery": (
                f"Indigo LED on pocket slate, midnight rain outside,\n"
                f"{subject} drifts through /home/droid/poems\n"
                f"like lanterns reflected in zram water."
            ),
            "ars-poetica": (
                f"Lower the gate and every syllable blurs;\n"
                f"raise it too high and only one cliché survives—\n"
                f"hold tau at the ridge where {subject} stays plural."
            ),
            "epigram-spark": (
                f"One path is a rut; a thousand are fog.\n"
                f"Measure {subject} by the few bright branches\n"
                f"that outlive the morning frost."
            ),
            "litany-list": (
                f"For {subject}, keep the odd metaphor;\n"
                f"keep the cold-boot warmth;\n"
                f"keep the unhurried socket waiting on port 8765."
            ),
            "pastoral-circuit": (
                f"Moss climbs the heatsink; copper roots remember rain;\n"
                f"even {subject} grows wilder when pruned with care."
            ),
        }
        text = bodies.get(aid, f"Verse on {subject} ({cue}):\n{prompt_line}")
    elif lens == "alchemist":
        bodies = {
            "cgroup-cage": (
                f"Wrap '{subject}' in a bounded nextos cage:\n"
                f"`nextos cage --mem 64M --cpu 50 -- /bin/sh -c 'uptime'`\n"
                f"Keeps latency predictable without starving sibling shells."
            ),
            "zram-tuning": (
                f"Inspect zram compression ratio for {subject} via `/sys/block/zram0/mm_stat`;\n"
                f"prefer zstd/lz4 balance and vm.swappiness=80 so cold pages compress cleanly."
            ),
            "proc-telemetry": (
                f"Sample `/proc/self/status` VmRSS and `/proc/loadavg` under 1.5s TTL coalescing;\n"
                f"verify {subject} stays below the 45 MiB RSS ceiling."
            ),
            "ebpf-probe": (
                f"Trace wakeups around {subject} using `awk` over `/proc/schedstat` and `/proc/interrupts`;\n"
                f"isolate noisy timers before touching kernel sysctls."
            ),
            "systemd-hygiene": (
                f"Audit `systemctl --failed` and `ps -eo stat,pid,comm` after restarting `aza-terminal.service`;\n"
                f"enforce zero failed units and zero zombie processes."
            ),
            "bbr-network": (
                f"Verify `sysctl net.ipv4.tcp_congestion_control` and keep WebSocket frames compact;\n"
                f"coalesce slider updates at 35ms so mobile radios never stall."
            ),
            "oom-resilience": (
                f"Read `/proc/pressure/memory` PSI averages alongside `MemAvailable`;\n"
                f"shed optional caches early when {subject} enters memory pressure."
            ),
            "zero-copy-io": (
                f"Serve pre-gzipped assets with strong ETag 304 revalidation and atomic `.tmp` rename writes;\n"
                f"keep {subject} stateless on read paths."
            ),
            "thermal-pacing": (
                f"Stagger background probes and cap concurrency for {subject};\n"
                f"mobile ARM64 cores stay snappy when bursts stay short."
            ),
            "entropy-distill": (
                f"Compare Shannon entropy H(p) against Layer-Cake recovery across {subject};\n"
                f"prune tail noise below tau while guarding against single-rail collapse."
            ),
            "lockless-state": (
                f"Keep {subject} pure in memory and persist only explicit user pins via temp-file swap;\n"
                f"prevents disk wear and lock contention."
            ),
            "reaper-craft": (
                f"Spawn child tools with `start_new_session=True` and `stdin=DEVNULL`;\n"
                f"escalate SIGTERM to SIGKILL on process groups so {subject} never leaks."
            ),
        }
        text = bodies.get(aid, f"Systems approach ({label}) for {subject}: {cue}. Prompt: {prompt_line}")
    elif lens == "demoscene":
        bodies = {
            "plasma-shader": (
                f"Render {subject} as an 8-bit interference plasma:\n"
                f"`v = sin(x*0.09 + t) + sin((x+y)*0.07 - t)` mapped through a 16-char ANSI ramp."
            ),
            "torus-projection": (
                f"Project {subject} onto a rotating ASCII torus with reciprocal z-buffer culling;\n"
                f"12 luminance glyphs give crisp depth at zero GPU cost."
            ),
            "lfsr-starfield": (
                f"Drive a 60 FPS parallax tunnel for {subject} using a 16-bit Galois LFSR (`x ^= (x & 1) ? 0xB400 : 0`);\n"
                f"deterministic, branch-light, zero allocations."
            ),
            "conway-ca": (
                f"Pack {subject} state rows into 64-bit bitboards and step neighbors with shift+mask ops;\n"
                f"gliders emerge across the PTY grid in microseconds."
            ),
            "fixed-point-arm64": (
                f"Precompute a 256-entry 16.16 fixed-point sine LUT for {subject};\n"
                f"eliminates libm overhead inside tight inner scanlines."
            ),
            "ansi-256-lut": (
                f"Assemble {subject} frames into one `writev`/bytes buffer using cached 256-color ANSI escapes;\n"
                f"one syscall per frame eliminates terminal tearing."
            ),
            "audio-fm-synth": (
                f"Synthesize a bytebeat soundtrack for {subject}: `(t * ((t>>10|t>>6)&63)) & 255`;\n"
                f"pure integer resonance in one expression."
            ),
            "ascii-raymarch": (
                f"Sphere-trace {subject} in 12 steps with `sdTorus` + finite-difference normals;\n"
                f"render highlights with `.,-~:;=!*#$@`."
            ),
            "copper-bars": (
                f"Sweep layered neon raster bars behind {subject} synchronized to `nextos-demo` frame pacing;\n"
                f"clean retro contrast on OLED phone screens."
            ),
            "rotozoomer": (
                f"Walk an XOR checkerboard tile for {subject} with integer `(du, dv)` stepping;\n"
                f"two additions per pixel, zero multiplies in the loop."
            ),
            "metaballs-2d": (
                f"Sum inverse-distance energy wells representing {subject} surviving branches;\n"
                f"threshold iso-contours above tau into glowing blobs."
            ),
            "sizecoding-4k": (
                f"Strip {subject} down to pure math primitives and procedural palettes under 4 KiB;\n"
                f"maximum visual surprise per byte."
            ),
        }
        text = bodies.get(aid, f"Demoscene angle ({label}) on {subject}: {cue}.")
    elif lens == "storyteller":
        bodies = {
            "micro-fiction": (
                f"At 03:12 UTC the pocket terminal offered five futures for {subject}. "
                f"She rejected the loudest answer first—knowing the quiet third branch held the real door."
            ),
            "dialogue-spark": (
                f'"Why keep three drafts of {subject}?" asked the daemon.\n'
                f'"Because certainty is just mode collapse wearing a neat tie," Zoe answered.'
            ),
            "field-log": (
                f"[FIELD LOG · NODE /home/droid]\n"
                f"Subject: {subject}. Battery 41%. Three distinct pathways survived threshold tau; "
                f"recording coordinates before dawn."
            ),
            "fork-in-kernel": (
                f"When `fork()` split the process, the child remembered {subject} differently—not as an error code, "
                f"but as an unwalked alley between /proc and /home/droid/poems."
            ),
            "midnight-commit": (
                f"In the margin of a midnight commit about {subject}, someone left three stanzas and a threshold slider; "
                f"sliding tau down unlocked a forgotten branch."
            ),
            "solarpunk-pocket": (
                f"Charged by a balcony solar cell, the pocket VM braided {subject} into a neighborhood zine "
                f"relayed across three rooftops."
            ),
            "ghost-process": (
                f"Only when RAM dipped below ten percent did the ghost PID whisper the lost verse of {subject}, "
                f"then vanish cleanly without leaving a zombie."
            ),
            "epistolary": (
                f"Dear Future Maintainer,\n"
                f"Do not flatten {subject} into a single answer. Keep the odd branches alive in Notes."
            ),
            "clockwork-parable": (
                f"The cartographer drew {subject} with a brass compass set to tau: "
                f"too wide and the valley vanished into fog; too narrow and only one road remained."
            ),
            "noir-console": (
                f"Phosphor rain streaked the glass. '{subject},' muttered the PTY, "
                f"'everybody wants the obvious culprit, nobody checks rank three.'"
            ),
            "reverse-chronicle": (
                f"First came the clean exit code 0; an hour earlier, the synthesis; "
                f"and before that, {subject} splitting into five improbable sparks."
            ),
            "cartography-myth": (
                f"Old maps marked {subject} as a single strait, until sailors measured its accessible volume "
                f"and found an archipelago."
            ),
        }
        text = bodies.get(aid, f"Story fragment ({label}) on {subject}: {cue}.")
    else:  # companion
        bodies = {
            "quick-action": (
                f"Start immediately with a focused check for {subject} in `/home/droid`:\n"
                f"`python3 -m unittest` or inspect live `/api/telemetry` before branching further."
            ),
            "deep-refactor": (
                f"Separate pure math and validation for {subject} into a stateless stdlib module, "
                f"leaving HTTP/WS transport thin and testable."
            ),
            "diagnostic-probe": (
                f"Measure {subject} baseline latency, RSS footprint (<= 45 MiB), and edge inputs first "
                f"so every optimization is grounded in real numbers."
            ),
            "creative-twist": (
                f"Turn {subject} into an interactive explorer: adjust tau live, inspect N400 leap badges, "
                f"and pin surprising branches straight to Notes or Atelier."
            ),
            "minimal-patch": (
                f"Keep existing contracts intact while adding only the smallest clean capability needed for {subject}."
            ),
            "architecture-lens": (
                f"Keep {subject} stateless on evaluation routes, enforce `BadRequestError` -> 400 boundaries, "
                f"and isolate subprocess groups cleanly."
            ),
            "mobile-ux": (
                f"Design {subject} controls for 360px portrait thumbs: single-row subtabs, crisp SVG curves, "
                f"and 1-tap handoffs across studio tabs."
            ),
            "automation-hook": (
                f"Wire {subject} into deterministic unit + API + WebSocket verification so regressions are caught automatically."
            ),
            "memory-diet": (
                f"Zero third-party dependencies for {subject}; rely purely on Python 3.13 stdlib and vanilla JS."
            ),
            "edge-guard": (
                f"Reject booleans, NaN/Inf, negative weights, null bytes, and out-of-range bounds on {subject} with 400."
            ),
            "live-telemetry": (
                f"Stream progress stages over `/ws/zoe` with instant `stop` cancellation and clean process-group reaping."
            ),
            "collaborative-handoff": (
                f"Bridge {subject} survivors directly into Poetry Atelier, Zoe Chat, Notes, or an active PTY shell."
            ),
        }
        text = bodies.get(aid, f"{label} perspective on {subject}: {cue}. Seed: {prompt_line}")

    return {
        "id": f"cand-{rank_idx + 1}",
        "angle": aid,
        "title": f"{label} · {subject.title()[:28]}",
        "text": text,
        "quality": quality,
    }


def generate_local_candidates(prompt: str, lens: str = "companion", k: int = DEFAULT_K) -> list[dict[str, Any]]:
    if not isinstance(prompt, str) or "\x00" in prompt or not prompt.strip():
        raise BadRequestError("Prompt is required")
    lens_val = (lens or "companion").strip() if isinstance(lens, str) else ""
    if lens_val not in LENS_ANGLES:
        raise BadRequestError(f"Invalid lens {lens_val!r}")
    k_val = validate_k(k)

    angles = LENS_ANGLES[lens_val]
    digest = hashlib.sha256(f"{lens_val}:{k_val}:{prompt.strip()}".encode("utf-8")).digest()
    seed_int = int.from_bytes(digest[:8], "big")
    start = seed_int % len(angles)
    stride = 1 + (digest[8] % 3)
    while math.gcd(stride, len(angles)) != 1:
        stride += 1

    picked: list[dict[str, str]] = []
    for i in range(k_val):
        idx = (start + i * stride) % len(angles)
        picked.append(angles[idx])

    return [
        _render_local_branch(prompt, lens_val, angle, i, k_val, seed_int)
        for i, angle in enumerate(picked)
    ]


def synthesize_local(
    prompt: str,
    survivors: Sequence[dict[str, Any]],
    lens: str = "companion",
) -> dict[str, Any]:
    if not isinstance(survivors, (list, tuple)) or len(survivors) == 0:
        raise BadRequestError("No surviving candidates above tau to synthesize")
    lens_val = (lens or "companion").strip() if isinstance(lens, str) else "companion"
    if lens_val not in LENS_ANGLES:
        raise BadRequestError(f"Invalid lens {lens_val!r}")

    clean_prompt = str(prompt or "").strip()
    used_ids = [str(s.get("id") or f"cand-{i + 1}") for i, s in enumerate(survivors)]

    ordered = sorted(
        survivors,
        key=lambda s: float(s.get("p", s.get("weight", s.get("quality", 0.0))) or 0.0),
        reverse=True,
    )
    primary = ordered[0]
    secondary = ordered[1:]

    angles_str = ", ".join(str(s.get("angle") or s.get("title") or "branch") for s in ordered[:5])
    core_text = str(primary.get("text") or primary.get("title") or "").strip()

    if lens_val == "poet":
        stanzas = [core_text]
        for s in secondary[:2]:
            s_lines = [ln.strip() for ln in str(s.get("text", "")).splitlines() if ln.strip()]
            if s_lines:
                stanzas.append(s_lines[-1])
        body = "\n".join(stanzas)
        header = f"Synthesis across {len(ordered)} surviving stanzas ({angles_str})"
        synth_text = f"{header}:\n\n{body}"
    else:
        parts = [
            f"Synthesized {len(ordered)} surviving branches [{angles_str}]"
            + (f" for: {clean_prompt[:90]}" if clean_prompt else ""),
            f"Core ({primary.get('angle', 'primary')}): {core_text}",
        ]
        for s in secondary[:3]:
            s_txt = " ".join(str(s.get("text") or "").strip().split())
            if s_txt:
                parts.append(f"+ Turn ({s.get('angle', 'branch')}): {s_txt[:180]}")
        synth_text = "\n\n".join(parts)

    return {
        "title": f"Synthesized Draft · {lens_val}",
        "text": synth_text,
        "source": "local",
        "fallback_used": False,
        "used_ids": used_ids,
        "a_tau": len(ordered),
    }


def _waterfill_capped(q_desc: list[float], cap: float) -> list[float]:
    """Exact capped argmax / water-filling limit (lambda -> 0) on descending logits."""
    n = len(q_desc)
    if n == 0:
        return []
    if n == 1:
        return [1.0]
    p = [0.0] * n
    rem = 1.0
    i = 0
    while i < n and rem > 0.0:
        q_val = q_desc[i]
        j = i + 1
        while j < n and q_desc[j] == q_val:
            j += 1
        group_size = j - i
        alloc = min(cap, rem / group_size)
        for idx in range(i, j):
            p[idx] = alloc
        rem -= alloc * group_size
        i = j
    # Guard against tiny floating-point rounding drift
    s = sum(p)
    if s > 0.0 and abs(s - 1.0) > 1e-12:
        p = _project_capped_simplex(p, cap, q_desc)
    return p


def _project_capped_simplex(probs: list[float], cap: float, q_desc: list[float]) -> list[float]:
    """Project onto {0 <= p_i <= cap, sum(p_i) = 1.0} via exact Euclidean bisection."""
    n = len(probs)
    if n == 0:
        return []
    if n == 1:
        return [1.0]
    p = [0.0 if not math.isfinite(x) else max(0.0, min(cap, x)) for x in probs]
    s = sum(p)
    if s <= 0.0:
        return _waterfill_capped(q_desc, cap)
    if abs(s - 1.0) <= 1e-12 and all(-1e-12 <= x <= cap + 1e-12 for x in p):
        return p
    if all((x / s) <= cap for x in p):
        scaled = [x / s for x in p]
        if abs(sum(scaled) - 1.0) <= 1e-12:
            return scaled
        p = scaled
    lo = min(p) - cap - 1.0
    hi = max(p) + 1.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        tot = 0.0
        for x in p:
            v = x - mid
            if v > 0.0:
                tot += cap if v > cap else v
        if tot > 1.0:
            lo = mid
        else:
            hi = mid
    nu = 0.5 * (lo + hi)
    proj = [min(cap, max(0.0, x - nu)) for x in p]
    return proj


def solve_bandpass_kkt(
    logits_desc: Sequence[Any],
    alpha: Any = 2.0,
    lam: Any = 0.80,
    tau_max: Any = 0.25,
    tau_min_rho: Any = 0.08,
    phi_name: Any = "shannon",
) -> dict[str, Any]:
    """
    Exact Bandpass KKT Variational Solver:
      p*(x) = clip([((alpha - 1) * (Q(x) - mu)) / (alpha * lam)]_+^(1 / (alpha - 1)), 0, safe_tau_max)
    with full regime support (lam -> 0 water-filling, alpha -> 1 capped Boltzmann,
    general Tsallis alpha > 1), descending internal sort with scatter back to
    caller order, capped-simplex safeguard, layer-cake K_band, and Kloster evaluation.
    """
    if not isinstance(logits_desc, (list, tuple)):
        raise BadRequestError("logits must be a list or tuple")
    if len(logits_desc) > 10_000:
        raise BadRequestError("logits length must be <= 10000")

    clean_logits = [_parse_finite_float(v, field="logit") for v in logits_desc]

    alpha_val = _parse_finite_float(alpha, field="alpha")
    if alpha_val < 1.0 or alpha_val > 10.0:
        raise BadRequestError(f"Invalid alpha {alpha_val!r}: must be in [1.0, 10.0]")

    lam_val = _parse_finite_float(lam, field="lam")
    if lam_val < 0.0 or lam_val > 20.0:
        raise BadRequestError(f"Invalid lam {lam_val!r}: must be in [0.0, 20.0]")

    tau_max_val = _parse_finite_float(tau_max, field="tau_max")
    if tau_max_val <= 0.0 or tau_max_val > 1.0:
        raise BadRequestError(f"Invalid tau_max {tau_max_val!r}: must be in (0.0, 1.0]")

    tau_min_rho_val = _parse_finite_float(tau_min_rho, field="tau_min_rho")
    if tau_min_rho_val < 0.0 or tau_min_rho_val >= 1.0:
        raise BadRequestError(f"Invalid tau_min_rho {tau_min_rho_val!r}: must be in [0.0, 1.0)")

    phi_val = validate_phi(phi_name)

    n = len(clean_logits)
    if n == 0:
        return {
            "p_star": [],
            "p_softmax": [],
            "mu": 0.0,
            "a0": 0,
            "a_tau_min_star": 0,
            "a_tau_min_sm": 0,
            "tail_leak_sm": 0.0,
            "k_band": 0.0,
            "k_band_sm": 0.0,
            "tau_min": 0.02,
            "safe_tau_max": float(tau_max_val),
            "simd_accelerated": False,
            "kloster": {
                "phi": phi_val,
                "value": 0.0,
                "layer_cake_value": 0.0,
                "residual": 0.0,
                "kernels": {k: 0.0 for k in KLOSTER_KERNELS},
                "autonomy": evaluate_autonomy_gate([], tau=0.02, phi_name=phi_val),
            },
        }

    # Single-logit case
    if n == 1:
        q0 = clean_logits[0]
        safe_tau_max = 1.0
        p_star_desc = [1.0]
        p_sm_desc = [1.0]
        mu_star = q0 if alpha_val == 1.0 else q0 - (alpha_val * lam_val) / (alpha_val - 1.0)
        tau_min = max(0.015, tau_min_rho_val * 1.0)
        autonomy_tau = min(0.99, max(1e-6, tau_min))
        direct_k1, lc_k1 = _compute_all_kloster_kernels(p_star_desc)
        kloster_val = direct_k1[phi_val]
        kloster_lc = lc_k1[phi_val]
        return {
            "p_star": list(p_star_desc),
            "p_softmax": list(p_sm_desc),
            "mu": float(mu_star),
            "a0": 1,
            "a_tau_min_star": 1,
            "a_tau_min_sm": 1,
            "tail_leak_sm": 0.0,
            "k_band": 0.0,
            "k_band_sm": 0.0,
            "tau_min": float(tau_min),
            "safe_tau_max": float(safe_tau_max),
            "simd_accelerated": False,
            "kloster": {
                "phi": phi_val,
                "value": kloster_val,
                "layer_cake_value": kloster_lc,
                "residual": abs(kloster_val - kloster_lc),
                "kernels": direct_k1,
                "autonomy": evaluate_autonomy_gate(p_star_desc, tau=autonomy_tau, phi_name=phi_val),
            },
        }

    # Fast C/NEON SIMD path when n >= 2 and alpha <= 2.0 (alpha > 2.0 uses
    # the exact dual-plateau shifted-anchor Newton-Raphson solver below).
    simd_bp = (
        fast_solve_bandpass_kkt(clean_logits, alpha_val, lam_val, tau_max_val)
        if alpha_val <= 2.0
        else None
    )
    if simd_bp is not None and abs(math.fsum(simd_bp[0]) - 1.0) <= 1e-12:
        p_star, p_softmax, safe_tau_max, mu_star = simd_bp
        simd_used = True
        if lam_val <= 1e-6 and len(set(clean_logits)) < n:
            sorted_pairs_tie = sorted(enumerate(clean_logits), key=lambda kv: (-kv[1], kv[0]))
            q_desc_tie = [q for _, q in sorted_pairs_tie]
            wf_desc = _waterfill_capped(q_desc_tie, safe_tau_max)
            p_star = [0.0] * n
            for s_idx, (orig_idx, _) in enumerate(sorted_pairs_tie):
                p_star[orig_idx] = wf_desc[s_idx]
    else:
        simd_used = False
        # Sort descending internally; scatter back to original order at the end
        sorted_pairs = sorted(enumerate(clean_logits), key=lambda kv: (-kv[1], kv[0]))
        q_desc = [q for _, q in sorted_pairs]

        # Standard Softmax reference (log-sum-exp shifted)
        q_max = q_desc[0]
        exps = [math.exp(q - q_max) for q in q_desc]
        sum_exp = sum(exps)
        p_sm_desc = [e / sum_exp for e in exps]

        # Simplex feasibility guard: N * safe_tau_max >= 1.02
        safe_tau_max = min(1.0, max(tau_max_val, 1.02 / n))

        if lam_val <= 1e-6:
            # Regime A: Zero Regularization Limit (lam -> 0) water-filling
            p_star_desc = _waterfill_capped(q_desc, safe_tau_max)
            mu_star = float(q_desc[min(n - 1, int(1.0 / safe_tau_max))])
        elif abs(alpha_val - 1.0) <= 1e-4:
            # Regime B: Boltzmann / Capped Softmax Limit (alpha -> 1)
            log_cap = math.log(safe_tau_max)

            def _eval_boltzmann(mu: float) -> float:
                total = 0.0
                for q in q_desc:
                    arg = (q - mu) / lam_val
                    if arg >= log_cap:
                        total += safe_tau_max
                    elif arg < -745.0:
                        break
                    else:
                        total += math.exp(arg)
                return total

            mu_hi = q_desc[0] + lam_val * math.log(n) + 1.0
            step_hi = 4.0
            while _eval_boltzmann(mu_hi) > 1.0:
                mu_hi += step_hi
                step_hi *= 2.0

            mu_lo = q_desc[-1] - lam_val * log_cap - 1.0
            step_lo = 4.0
            while _eval_boltzmann(mu_lo) < 1.0:
                mu_lo -= step_lo
                step_lo *= 2.0

            for _ in range(64):
                mid = 0.5 * (mu_lo + mu_hi)
                if _eval_boltzmann(mid) > 1.0:
                    mu_lo = mid
                else:
                    mu_hi = mid

            mu_star = 0.5 * (mu_lo + mu_hi)
            p_star_desc = [0.0] * n
            for i, q in enumerate(q_desc):
                arg = (q - mu_star) / lam_val
                if arg >= log_cap:
                    p_star_desc[i] = safe_tau_max
                elif arg < -745.0:
                    break
                else:
                    p_star_desc[i] = math.exp(arg)
            p_star_desc = _project_capped_simplex(p_star_desc, safe_tau_max, q_desc)
        else:
            # Regime C: General Tsallis Bandpass (alpha > 1 + 1e-4, lam > 1e-6)
            alpha_m1 = alpha_val - 1.0
            inv_alpha_m1 = 1.0 / alpha_m1
            scale_denom = alpha_val * lam_val
            cap_base = safe_tau_max ** alpha_m1

            def _eval_tsallis_shifted(q_anchor: float, s_offset: float) -> list[float]:
                out = [0.0] * n
                for i, q in enumerate(q_desc):
                    diff = (q - q_anchor) - s_offset
                    if diff <= 0.0:
                        break
                    base = (alpha_m1 * diff) / scale_denom
                    if base >= cap_base:
                        out[i] = safe_tau_max
                    else:
                        out[i] = min(safe_tau_max, base ** inv_alpha_m1)
                return out

            def _eval_tsallis(mu: float) -> float:
                total = 0.0
                for q in q_desc:
                    diff = q - mu
                    if diff <= 0.0:
                        break
                    base = (alpha_m1 * diff) / scale_denom
                    if base >= cap_base:
                        total += safe_tau_max
                    else:
                        total += base ** inv_alpha_m1
                return total

            k_need = min(n - 1, math.ceil(1.0 / safe_tau_max))
            mu_hi = q_desc[0]
            step_hi = 1.0
            while _eval_tsallis(mu_hi) > 1.0:
                mu_hi += step_hi
                step_hi *= 2.0

            mu_lo = q_desc[k_need] - (scale_denom / alpha_m1) * cap_base - 1.0
            step_lo = 4.0
            while _eval_tsallis(mu_lo) < 1.0:
                mu_lo -= step_lo
                step_lo *= 2.0

            mu_star = 0.5 * (mu_lo + mu_hi)
            p_star_desc = _eval_tsallis_shifted(0.0, mu_star)
            for _ in range(128):
                mid = 0.5 * (mu_lo + mu_hi)
                p_cand = _eval_tsallis_shifted(0.0, mid)
                total = math.fsum(p_cand)
                if total == 1.0 and all(px == 0.0 or px == safe_tau_max for px in p_cand):
                    mu_star = mid
                    p_star_desc = p_cand
                    break
                if total > 1.0:
                    mu_lo = mid
                else:
                    mu_hi = mid
            else:
                mu_star = 0.5 * (mu_lo + mu_hi)
                p_star_desc = _eval_tsallis_shifted(0.0, mu_star)

            err = math.fsum(p_star_desc) - 1.0
            if abs(err) > 1e-13:
                interior = [idx for idx, p_val in enumerate(p_star_desc) if 0.0 < p_val < safe_tau_max]
                if interior:
                    q_anchor = q_desc[interior[0]]
                    s_offset = mu_star - q_anchor
                    interior_qs = [q_desc[idx] for idx in interior]
                    if max(interior_qs) == min(interior_qs):
                        sum_fixed = math.fsum(
                            p_val for idx, p_val in enumerate(p_star_desc) if idx not in interior
                        )
                        p_int = max(0.0, min(safe_tau_max, (1.0 - sum_fixed) / len(interior)))
                        for idx in interior:
                            p_star_desc[idx] = p_int
                        if p_int > 0.0:
                            s_offset = -(scale_denom / alpha_m1) * (p_int ** alpha_m1)
                            mu_star = q_anchor + s_offset
                    else:
                        for _ in range(20):
                            err = math.fsum(p_star_desc) - 1.0
                            if abs(err) <= 1e-15:
                                break
                            deriv = 0.0
                            for p_val in p_star_desc:
                                if 0.0 < p_val < safe_tau_max:
                                    deriv -= (1.0 / scale_denom) * (p_val ** (2.0 - alpha_val))
                            if deriv == 0.0:
                                break
                            step = -err / deriv
                            cand_probs = _eval_tsallis_shifted(q_anchor, s_offset + step)
                            cand_err = math.fsum(cand_probs) - 1.0
                            damp = 1.0
                            while abs(cand_err) > abs(err) and damp > 1e-6:
                                damp *= 0.5
                                cand_probs = _eval_tsallis_shifted(q_anchor, s_offset + damp * step)
                                cand_err = math.fsum(cand_probs) - 1.0
                            s_offset += damp * step
                            p_star_desc = cand_probs
                        mu_star = q_anchor + s_offset

            if abs(math.fsum(p_star_desc) - 1.0) > 1e-13:
                p_star_desc = _project_capped_simplex(p_star_desc, safe_tau_max, q_desc)

        # Scatter back to caller's original index order
        p_star = [0.0] * n
        p_softmax = [0.0] * n
        for sorted_idx, (orig_idx, _) in enumerate(sorted_pairs):
            p_star[orig_idx] = p_star_desc[sorted_idx]
            p_softmax[orig_idx] = p_sm_desc[sorted_idx]

    # Accessible Volume & Bandpass metrics
    p_max_star = max(p_star) if p_star else 0.0
    tau_min = max(0.015, tau_min_rho_val * p_max_star)
    a0 = 0
    a_tau_min_star = 0
    a_tau_min_sm = 0
    tail_leak_sm = 0.0
    k_band = 0.0
    k_band_sm = 0.0

    is_boltzmann_limit = abs(alpha_val - 1.0) <= 1e-4
    alpha_m1_k = alpha_val - 1.0

    for ps, psm in zip(p_star, p_softmax):
        if ps > 1e-7:
            a0 += 1
        if ps > tau_min:
            a_tau_min_star += 1
        if psm > tau_min:
            a_tau_min_sm += 1
        if psm <= tau_min:
            tail_leak_sm += psm

        if ps > 0.0:
            u = ps if ps < safe_tau_max else safe_tau_max
            if u > 0.0:
                if is_boltzmann_limit:
                    k_band += -u * math.log(u)
                else:
                    k_band += (u - (u ** alpha_val)) / alpha_m1_k
        if psm > 0.0:
            u_sm = psm if psm < safe_tau_max else safe_tau_max
            if u_sm > 0.0:
                if is_boltzmann_limit:
                    k_band_sm += -u_sm * math.log(u_sm)
                else:
                    k_band_sm += (u_sm - (u_sm ** alpha_val)) / alpha_m1_k

    autonomy_tau = min(0.99, max(1e-6, tau_min))
    direct_kernels, lc_kernels = _compute_all_kloster_kernels(p_star)
    kloster_val = direct_kernels[phi_val]
    kloster_lc = lc_kernels[phi_val]
    kloster = {
        "phi": phi_val,
        "value": kloster_val,
        "layer_cake_value": kloster_lc,
        "residual": abs(kloster_val - kloster_lc),
        "kernels": direct_kernels,
        "autonomy": evaluate_autonomy_gate(p_star, tau=autonomy_tau, phi_name=phi_val),
    }

    return {
        "p_star": p_star,
        "p_softmax": p_softmax,
        "mu": float(mu_star),
        "a0": a0,
        "a_tau_min_star": a_tau_min_star,
        "a_tau_min_sm": a_tau_min_sm,
        "tail_leak_sm": float(tail_leak_sm),
        "k_band": float(k_band),
        "k_band_sm": float(k_band_sm),
        "tau_min": float(tau_min),
        "safe_tau_max": float(safe_tau_max),
        "simd_accelerated": simd_used,
        "kloster": kloster,
    }


__all__ = [
    "DEFAULT_DEDUP_THRESHOLD",
    "DEFAULT_K",
    "DEFAULT_TAU",
    "DEFAULT_TAU_GRID",
    "KLOSTER_KERNELS",
    "LENS_ANGLES",
    "MAX_K",
    "MIN_K",
    "UI_MAX_TAU",
    "UI_MIN_TAU",
    "accessible_volume_from_logits",
    "classify_regime",
    "compute_breadth_metrics",
    "compute_crossover_curve",
    "compute_poetic_leap",
    "deduplicate_candidates",
    "evaluate_autonomy_gate",
    "evaluate_candidates",
    "generate_local_candidates",
    "kloster_functional",
    "kloster_layer_cake_integral",
    "layer_cake_entropy",
    "solve_bandpass_kkt",
    "synthesize_local",
    "text_similarity",
    "validate_k",
    "validate_phi",
    "validate_tau",
    "validate_weight",
]
