"""
Poetic Resonance & Bandpass KKT Trajectory Engine — pure Python 3.13 stdlib.

Provides exact algorithmic parity with Poetic Resonance Live Studio:
- Demonstration presets (coined, lyric, nocturne, prose)
- Subword morphological decomposition, syllable counting, rhyme tail & phonetic texture
- N400 surprisal, prosodic meter locking, fast-mapping ΔH, Goldilocks resonance R_t
- Chill peak detection & 5-node cortical/subcortical engagement (STG, Dorsal, N400, PFC+DMN, NAcc)
- Closed-loop Bandpass KKT trajectory (diverge -> crystallize) + Kloster K_phi evaluation
"""

from __future__ import annotations

import html
import math
import re
from typing import Any, Optional

from . import BadRequestError
from .creative_breadth import _parse_finite_float, solve_bandpass_kkt, validate_phi

MAX_POEM_CHARS = 100_000
MAX_POEM_TOKENS = 5_000

RESONANCE_PRESETS: dict[str, dict[str, Any]] = {
    "coined": {
        "title": "Coined-Word Ballad",
        "subtitle": "Invented portmanteau words · Triggers Dorsal Subword Echo + Contextual Fast-Mapping",
        "is_metered": True,
        "text": "\n".join(
            [
                "Through gloaming mist the velverings",
                "Did skirl and glimmeridge the stone,",
                "All hushbound hung their glassy wings,",
                "Until the duskbell thrummed alone.",
            ]
        ),
    },
    "lyric": {
        "title": "Metered Lyric Stanza",
        "subtitle": "Steady iambic pulse · Builds Nucleus Accumbens anticipation before metaphor resolution",
        "is_metered": True,
        "text": "\n".join(
            [
                "A quiet ember keeps the frost",
                "From locking every shuttered pane,",
                "It asks no coin for what was lost,",
                "Yet turns the bitter ash to grain.",
            ]
        ),
    },
    "nocturne": {
        "title": "Internal-Rhyme Nocturne",
        "subtitle": "Trochaic cadence & dense internal echoes · High prosodic locking and vocal motor texture",
        "is_metered": True,
        "text": "\n".join(
            [
                "Softly drifting, shadow shifting across the silver floor,",
                "Every spoken syllable waking echoes heard before,",
                "While the hollow midnight listens at the latched and silent door.",
            ]
        ),
    },
    "prose": {
        "title": "Flat Prose Baseline (Control)",
        "subtitle": "Informational paraphrase · Irregular rhythm and predictable words suppress aesthetic chills",
        "is_metered": False,
        "text": "\n".join(
            [
                "In the late afternoon some small animals moved quickly across the wet rocks near the field.",
                "They stayed very quiet for a while until a bell rang once in the distance.",
            ]
        ),
    },
}

FUNCTION_WORDS: frozenset[str] = frozenset(
    {
        "a", "an", "the", "and", "or", "but", "if", "in", "on", "at", "to", "for", "of", "with", "by", "from",
        "through", "across", "until", "while", "yet", "so", "as", "is", "are", "was", "were", "be", "been",
        "did", "do", "does", "has", "have", "had", "it", "its", "their", "his", "her", "my", "our", "your",
        "this", "that", "these", "those", "all", "some", "no", "not", "every", "what", "who", "when", "where",
    }
)

COMMON_WORDS: frozenset[str] = frozenset(
    {
        "quiet", "keep", "keeps", "kept", "from", "locking", "pane", "window", "asks", "ask", "coin",
        "lost", "turns", "turn", "bitter", "ash", "grain", "softly", "shadow", "silver", "floor",
        "spoken", "waking", "heard", "before", "midnight", "listens", "silent", "door", "late",
        "afternoon", "small", "animals", "moved", "quickly", "wet", "rocks", "near", "field",
        "stayed", "very", "for", "bell", "rang", "once", "distance", "stone", "wings", "alone",
        "mist", "hung", "hollow", "drifting", "shifting", "syllable", "echoes", "frost", "ember",
    }
)

LITERARY_WORDS: frozenset[str] = frozenset(
    {
        "gloaming", "shuttered", "ember", "frost", "syllable", "echoes", "latched", "thrummed",
        "hollow", "bitter", "grain", "silver", "drifting", "shifting", "midnight", "glassy",
    }
)

PREFIXES: tuple[str, ...] = (
    "through", "over", "under", "out", "hush", "dusk", "vel", "glim", "glass", "un", "re", "in", "be",
)
SUFFIXES: tuple[str, ...] = (
    "ings", "ing", "ridge", "bound", "bell", "ed", "ly", "ish", "ous", "ness", "less", "er", "est", "es", "s", "y",
)

_NON_ALPHA_RE = re.compile(r"[^a-z']")
_SYL_TRIM_RE = re.compile(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]{1,2}")
_RHYME_TAIL_RE = re.compile(r"[aeiouy][a-z]*$")
_CLUSTER_RE = re.compile(r"[bcdfghjklmnpqrstvwxz]{2,}")
_SONORANT_RE = re.compile(r"[lmnrvwy]")
_SIBILANT_RE = re.compile(r"[szfthv]")
_CLAUSE_BREAK_RE = re.compile(r'[,;:—.!?]["\'”’)]*$')
_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xml_escape(val: Any) -> str:
    cleaned = _XML_CTRL_RE.sub("", str(val if val is not None else ""))
    return html.escape(cleaned, quote=True)


def _safe_num(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def clean_alpha(raw: str) -> str:
    return _NON_ALPHA_RE.sub("", raw.lower()).strip("'")


def segment_subwords(word_clean: str) -> list[str]:
    if not word_clean:
        return ["—"]
    if word_clean in FUNCTION_WORDS or (word_clean in COMMON_WORDS and len(word_clean) <= 6):
        return [word_clean]
    rem = word_clean
    parts: list[str] = []
    for pre in PREFIXES:
        if rem.startswith(pre) and len(rem) - len(pre) >= 3:
            parts.append(pre)
            rem = rem[len(pre):]
            break
    suffix_found = ""
    for suf in SUFFIXES:
        if rem.endswith(suf) and len(rem) - len(suf) >= 3:
            suffix_found = suf
            rem = rem[: len(rem) - len(suf)]
            break
    if rem:
        parts.append(rem)
    if suffix_found:
        parts.append(suffix_found)
    return parts if parts else [word_clean]


def count_syllables(word_clean: str) -> int:
    if not word_clean:
        return 1
    w = _SYL_TRIM_RE.sub("", word_clean)
    if w.startswith("y"):
        w = w[1:]
    m = _VOWEL_GROUP_RE.findall(w)
    return max(1, len(m)) if m else 1


def rhyme_tail(word_clean: str) -> str:
    if not word_clean:
        return ""
    m = _RHYME_TAIL_RE.search(word_clean)
    return m.group(0)[-4:] if m else word_clean[-3:]


def phonetic_texture(word_clean: str, prev_clean: str = "") -> float:
    if not word_clean:
        return 0.3
    clusters = len(_CLUSTER_RE.findall(word_clean))
    length = max(1, len(word_clean))
    sonorants = len(_SONORANT_RE.findall(word_clean)) / length
    sibilants = len(_SIBILANT_RE.findall(word_clean)) / length
    allit_bonus = (
        0.24
        if (prev_clean and len(prev_clean) > 2 and len(word_clean) > 2 and prev_clean[0] == word_clean[0])
        else 0.0
    )
    raw = 0.28 + min(0.32, clusters * 0.14) + sonorants * 0.35 + sibilants * 0.22 + allit_bonus
    return min(1.0, max(0.18, raw))


def build_synthetic_zipf_logits(
    surprisal: float,
    category: str,
    is_line_end: bool,
    has_clause_break: bool,
    n: int = 32,
) -> list[float]:
    slope = 1.95 if surprisal < 3.4 else (0.88 if category == "novel" else 1.18)
    lead_gap = 0.85 if (is_line_end or has_clause_break) else 0.18
    return [4.2 - slope * math.log(i + 1) - (0.0 if i == 0 else lead_gap) for i in range(n)]


def analyze_poem_resonance(
    text: str,
    *,
    title: str = "Untitled Poem",
    subtitle: Optional[str] = None,
    is_metered: Optional[bool] = None,
    sweet_spot: Any = 6.8,
    voice_gain: Any = 0.50,
    alpha: Any = 2.0,
    lam: Any = 0.80,
    tau_max: Any = 0.25,
    tau_min_rho: Any = 0.08,
    closed_loop: bool = True,
    phi_name: Any = "shannon",
    live_meter_multiplier: Any = 1.0,
) -> dict[str, Any]:
    if not isinstance(text, str) or "\x00" in text:
        raise BadRequestError("text must be a valid string without null bytes")
    if len(text) > MAX_POEM_CHARS:
        raise BadRequestError(f"Poem text exceeds maximum of {MAX_POEM_CHARS} characters")
    if not text.strip():
        raise BadRequestError("Poem text must not be empty")

    if title is None:
        title_val = "Untitled Poem"
    elif not isinstance(title, str) or "\x00" in title:
        raise BadRequestError("Invalid title")
    else:
        title_val = title.strip() or "Untitled Poem"

    if subtitle is not None:
        if not isinstance(subtitle, str) or "\x00" in subtitle:
            raise BadRequestError("Invalid subtitle")
        subtitle_val = subtitle.strip()
    else:
        subtitle_val = ""

    if is_metered is not None and not isinstance(is_metered, bool):
        raise BadRequestError("is_metered must be a boolean or null")
    if not isinstance(closed_loop, bool):
        raise BadRequestError("closed_loop must be a boolean")

    sweet_spot_val = _parse_finite_float(sweet_spot, field="sweet_spot")
    if sweet_spot_val < 1.0 or sweet_spot_val > 30.0:
        raise BadRequestError(f"Invalid sweet_spot {sweet_spot_val!r}: must be in [1.0, 30.0]")

    voice_gain_val = _parse_finite_float(voice_gain, field="voice_gain")
    if voice_gain_val < 0.0 or voice_gain_val > 2.0:
        raise BadRequestError(f"Invalid voice_gain {voice_gain_val!r}: must be in [0.0, 2.0]")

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

    mult_val = _parse_finite_float(live_meter_multiplier, field="live_meter_multiplier")
    if mult_val <= 0.0 or mult_val > 5.0:
        raise BadRequestError(f"Invalid live_meter_multiplier {mult_val!r}: must be in (0.0, 5.0]")

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise BadRequestError("Poem text must contain at least one non-empty line")

    raw_tokens: list[dict[str, Any]] = []
    for line_idx, line in enumerate(lines):
        words = line.split()
        n_words = len(words)
        for word_idx, raw in enumerate(words):
            clean = clean_alpha(raw)
            has_clause_break = bool(_CLAUSE_BREAK_RE.search(raw))
            is_line_end = word_idx == n_words - 1
            raw_tokens.append(
                {
                    "raw": raw,
                    "clean": clean,
                    "line_idx": line_idx,
                    "word_idx_in_line": word_idx,
                    "is_line_end": is_line_end,
                    "has_clause_break": has_clause_break,
                    "subwords": segment_subwords(clean),
                    "syllables": count_syllables(clean),
                    "tail": rhyme_tail(clean),
                }
            )
            if len(raw_tokens) > MAX_POEM_TOKENS:
                raise BadRequestError(f"Poem exceeds maximum of {MAX_POEM_TOKENS} tokens")

    is_metered_val = (len(lines) >= 2) if is_metered is None else is_metered

    seen_counts: dict[str, int] = {}
    line_end_tails: list[tuple[str, str]] = []

    for idx, tok in enumerate(raw_tokens):
        c: str = tok["clean"]
        prev = raw_tokens[idx - 1] if idx > 0 else None
        prev2 = raw_tokens[idx - 2] if idx > 1 else None

        if not c or c in FUNCTION_WORDS:
            category = "ventral"
            base_s = 1.65 + (len(c) * 0.12)
        elif c in COMMON_WORDS and c not in LITERARY_WORDS:
            category = "ventral"
            base_s = 3.6 + min(1.6, len(c) * 0.18)
        elif c in LITERARY_WORDS:
            category = "literary"
            base_s = 5.85 + min(1.45, len(c) * 0.14)
        else:
            category = "novel"
            base_s = 7.35 + min(1.85, len(tok["subwords"]) * 0.45 + (0.45 if len(c) > 7 else 0.15))

        prior = seen_counts.get(c, 0)
        seen_counts[c] = prior + 1
        if prior > 0 and category != "ventral":
            base_s = max(2.4, base_s - prior * 1.15)

        hash_mod = sum(ord(ch) for ch in c)
        jitter = ((hash_mod % 11) - 5) * 0.06
        tok["surprisal"] = round(max(1.1, min(10.2, base_s + jitter)), 2)
        tok["category"] = category

        rhyme_match = False
        if len(c) >= 3:
            start_lookback = max(0, idx - 14)
            for j in range(start_lookback, idx):
                earlier = raw_tokens[j]
                if earlier["clean"] != c and len(earlier["tail"]) >= 2 and earlier["tail"] == tok["tail"]:
                    rhyme_match = True
                    break
            if not rhyme_match and tok["is_line_end"]:
                for prev_word, prev_tail in line_end_tails:
                    if prev_word != c and prev_tail == tok["tail"] and len(tok["tail"]) >= 2:
                        rhyme_match = True
                        break
        if tok["is_line_end"] and tok["tail"]:
            line_end_tails.append((c, tok["tail"]))
        tok["rhyme_match"] = rhyme_match

        pulse_contrast = (
            min(1.0, abs(tok["syllables"] - prev["syllables"]) * 0.35 + 0.55) if prev else 0.72
        )
        base_meter = (
            (0.76 + pulse_contrast * 0.14 + (0.08 if rhyme_match else 0.0))
            if is_metered_val
            else (0.46 + pulse_contrast * 0.12)
        )
        tok["base_meter_lock"] = round(min(0.98, max(0.32, base_meter)), 2)

        primed_by_prev = bool(prev and prev["clean"] in FUNCTION_WORDS)
        primed_by_prev2 = bool(prev2 and prev2["clean"] in FUNCTION_WORDS)
        if category == "novel":
            fast_map = (
                0.78
                + (0.22 if (primed_by_prev or primed_by_prev2) else 0.06)
                + (0.14 if len(tok["subwords"]) > 1 else 0.0)
                + (0.12 if rhyme_match else 0.0)
            )
        elif category == "literary":
            fast_map = (
                0.74
                + (0.22 if (tok["has_clause_break"] or tok["is_line_end"]) else 0.08)
                + (0.16 if rhyme_match else 0.0)
            )
        elif c not in FUNCTION_WORDS:
            fast_map = 0.56 + (0.18 if tok["is_line_end"] else 0.04) + (0.15 if rhyme_match else 0.0)
        else:
            fast_map = 0.28
        tok["fast_map"] = round(min(1.32, fast_map), 2)

        tok["intrinsic_voice"] = round(phonetic_texture(c, prev["clean"] if prev else ""), 2)

    total_tokens = len(raw_tokens)
    rolling_tension = 0.0
    diverge_count = 0
    crystallize_count = 0
    analyzed_tokens: list[dict[str, Any]] = []

    for idx, tok in enumerate(raw_tokens):
        q_vec = build_synthetic_zipf_logits(
            tok["surprisal"],
            tok["category"],
            tok["is_line_end"],
            tok["has_clause_break"],
        )
        q_gap = (q_vec[0] - q_vec[1]) if len(q_vec) >= 2 else 0.0
        progress = idx / max(1, total_tokens)
        is_crystallize = bool(closed_loop) and (
            (tok["is_line_end"] and (tok["has_clause_break"] or idx >= total_tokens - 2))
            or (progress > 0.72 and q_gap > 0.75)
        )
        phase_mode = "crystallize" if is_crystallize else "diverge"
        if is_crystallize:
            crystallize_count += 1
        else:
            diverge_count += 1

        eff_tau_max = max(tau_max_val, 0.78) if is_crystallize else tau_max_val
        eff_lam = max(0.18, lam_val * 0.45) if is_crystallize else lam_val
        bp = solve_bandpass_kkt(
            q_vec,
            alpha=alpha_val,
            lam=eff_lam,
            tau_max=eff_tau_max,
            tau_min_rho=tau_min_rho_val,
            phi_name=phi_val,
        )

        meter_lock = round(min(0.99, max(0.25, tok["base_meter_lock"] * mult_val)), 2)
        ratio = tok["surprisal"] / sweet_spot_val
        goldilocks = round(ratio * math.exp(1.0 - ratio), 3)
        voice_phi = tok["intrinsic_voice"]
        voice_boost = (1.0 + voice_gain_val * voice_phi) / (1.0 + voice_gain_val * 0.65)
        raw_r = 100.0 * meter_lock * goldilocks * (tok["fast_map"] / 1.05) * voice_boost
        resonance = round(min(100.0, max(4.0, raw_r)), 1)

        if tok["surprisal"] >= 0.58 * sweet_spot_val and meter_lock >= 0.68:
            rolling_tension = min(1.0, rolling_tension * 0.72 + 0.34)
        else:
            rolling_tension = max(0.0, rolling_tension * 0.82)
        pre_chill = round(rolling_tension, 2)

        is_chill_peak = (
            resonance >= 68.0
            and meter_lock >= 0.70
            and tok["fast_map"] >= 0.82
            and (tok["is_line_end"] or tok["has_clause_break"] or tok["rhyme_match"] or tok["category"] == "novel")
        )

        stg = round(meter_lock * 75.0 + voice_phi * 25.0)
        dorsal = (
            min(99, round(78.0 + voice_phi * 20.0))
            if tok["category"] == "novel"
            else round(25.0 + voice_phi * 45.0)
        )
        n400 = min(99, round((tok["surprisal"] / 9.5) * 100.0))
        pfc_dmn = min(99, round((tok["fast_map"] / 1.32) * 100.0))
        nacc = (
            min(99, round(85.0 + resonance * 0.14))
            if is_chill_peak
            else min(88, round(pre_chill * 65.0 + resonance * 0.22))
        )

        analyzed_tokens.append(
            {
                "index": idx,
                "raw": tok["raw"],
                "clean": tok["clean"],
                "line_idx": tok["line_idx"],
                "word_idx_in_line": tok["word_idx_in_line"],
                "is_line_end": tok["is_line_end"],
                "has_clause_break": tok["has_clause_break"],
                "subwords": tok["subwords"],
                "syllables": tok["syllables"],
                "tail": tok["tail"],
                "category": tok["category"],
                "surprisal": tok["surprisal"],
                "rhyme_match": tok["rhyme_match"],
                "meter_lock": meter_lock,
                "fast_map": tok["fast_map"],
                "voice_phi": voice_phi,
                "goldilocks": goldilocks,
                "resonance": resonance,
                "pre_chill": pre_chill,
                "is_chill_peak": is_chill_peak,
                "phase_mode": phase_mode,
                "cortical": {
                    "stg": stg,
                    "dorsal": dorsal,
                    "n400": n400,
                    "pfc_dmn": pfc_dmn,
                    "nacc": nacc,
                },
                "bandpass": bp,
            }
        )

    total_syllables = sum(t["syllables"] for t in analyzed_tokens)
    chill_peaks_count = sum(1 for t in analyzed_tokens if t["is_chill_peak"])
    novel_words_count = sum(1 for t in analyzed_tokens if t["category"] == "novel")
    mean_resonance = round(sum(t["resonance"] for t in analyzed_tokens) / total_tokens, 2)
    max_resonance = max(t["resonance"] for t in analyzed_tokens)
    mean_surprisal = round(sum(t["surprisal"] for t in analyzed_tokens) / total_tokens, 2)
    mean_a0 = round(sum(t["bandpass"]["a0"] for t in analyzed_tokens) / total_tokens, 2)
    mean_k_band = round(sum(t["bandpass"]["k_band"] for t in analyzed_tokens) / total_tokens, 4)

    if not subtitle_val:
        subtitle_val = f"{len(lines)} lines · {'metered' if is_metered_val else 'unmetered'}"

    return {
        "title": title_val,
        "subtitle": subtitle_val,
        "is_metered": is_metered_val,
        "params": {
            "sweet_spot": sweet_spot_val,
            "voice_gain": voice_gain_val,
            "alpha": alpha_val,
            "lam": lam_val,
            "tau_max": tau_max_val,
            "tau_min_rho": tau_min_rho_val,
            "closed_loop": closed_loop,
            "phi": phi_val,
            "live_meter_multiplier": mult_val,
        },
        "tokens": analyzed_tokens,
        "summary": {
            "total_tokens": total_tokens,
            "total_lines": len(lines),
            "total_syllables": total_syllables,
            "chill_peaks_count": chill_peaks_count,
            "novel_words_count": novel_words_count,
            "mean_resonance": mean_resonance,
            "max_resonance": max_resonance,
            "mean_surprisal": mean_surprisal,
            "mean_a0": mean_a0,
            "mean_k_band": mean_k_band,
            "phase_counts": {
                "diverge": diverge_count,
                "crystallize": crystallize_count,
            },
            "kloster": analyzed_tokens[-1]["bandpass"]["kloster"],
        },
    }


def render_fingerprint_svg(analysis: dict[str, Any], title: str = "Poetic Fingerprint") -> str:
    if not isinstance(analysis, dict):
        raise BadRequestError("analysis must be a dict")
    tokens = analysis.get("tokens")
    summary = analysis.get("summary")
    if not isinstance(tokens, list) or len(tokens) == 0:
        raise BadRequestError("analysis['tokens'] must be a non-empty list")
    if not isinstance(summary, dict):
        raise BadRequestError("analysis['summary'] must be a dict")

    if title is not None:
        if not isinstance(title, str) or "\x00" in title:
            raise BadRequestError("title must be a valid string without null bytes")
        title_clean = title.strip()
    else:
        title_clean = ""

    if title_clean and title_clean != "Poetic Fingerprint":
        display_title = title_clean
    else:
        raw_analysis_title = analysis.get("title")
        if isinstance(raw_analysis_title, str) and raw_analysis_title.strip():
            display_title = raw_analysis_title.strip()
        else:
            display_title = "Poetic Fingerprint"

    if len(display_title) > 54:
        display_title_short = display_title[:51] + "..."
    else:
        display_title_short = display_title

    raw_subtitle = analysis.get("subtitle")
    subtitle_str = raw_subtitle.strip() if isinstance(raw_subtitle, str) else ""
    if len(subtitle_str) > 64:
        subtitle_str = subtitle_str[:61] + "..."

    total_tokens = int(_safe_num(summary.get("total_tokens"), len(tokens)))
    total_lines = int(_safe_num(summary.get("total_lines"), 1))
    total_syllables = int(_safe_num(summary.get("total_syllables"), 0))
    chill_peaks_count = int(_safe_num(summary.get("chill_peaks_count"), 0))
    novel_words_count = int(_safe_num(summary.get("novel_words_count"), 0))
    mean_resonance = _safe_num(summary.get("mean_resonance"), 0.0)
    max_resonance = _safe_num(summary.get("max_resonance"), 0.0)
    mean_a0 = _safe_num(summary.get("mean_a0"), 0.0)
    mean_k_band = _safe_num(summary.get("mean_k_band"), 0.0)

    kloster = summary.get("kloster") if isinstance(summary.get("kloster"), dict) else {}
    kloster_val = _safe_num(kloster.get("value"), 0.0)
    kloster_phi = str(kloster.get("phi") or "shannon")
    autonomy = kloster.get("autonomy") if isinstance(kloster.get("autonomy"), dict) else {}
    decision_raw = str(autonomy.get("decision") or autonomy.get("label") or "explore")
    decision_upper = decision_raw.strip().upper() or "EXPLORE"
    readiness_pct = _safe_num(autonomy.get("readiness_pct"), 0.0)

    if decision_upper == "ACT":
        gate_color = "#34d399"
    elif decision_upper == "RECALIBRATE":
        gate_color = "#fbbf24"
    else:
        gate_color = "#38bdf8"

    params = analysis.get("params") if isinstance(analysis.get("params"), dict) else {}
    sweet_spot = max(1.0, min(30.0, _safe_num(params.get("sweet_spot"), 6.8)))
    alpha_val = _safe_num(params.get("alpha"), 2.0)
    lam_val = _safe_num(params.get("lam"), 0.80)
    tau_max_val = _safe_num(params.get("tau_max"), 0.25)

    meta_line = f"{total_tokens} tokens · {total_lines} lines · {total_syllables} syl"
    if subtitle_str:
        full_subtitle = f"{subtitle_str} · {meta_line}"
    else:
        full_subtitle = meta_line
    if len(full_subtitle) > 78:
        full_subtitle = full_subtitle[:75] + "..."

    # Group tokens by line_idx for highlighted stanza rendering (max 6 lines)
    lines_map: dict[int, list[dict[str, Any]]] = {}
    for tok in tokens:
        if not isinstance(tok, dict):
            continue
        li = int(_safe_num(tok.get("line_idx"), 0))
        lines_map.setdefault(li, []).append(tok)
    ordered_line_keys = sorted(lines_map.keys())
    shown_line_keys = ordered_line_keys[:6]
    extra_lines = max(0, len(ordered_line_keys) - 6)

    stanza_elems: list[str] = []
    start_y = 136
    line_step = 24
    for row_idx, lkey in enumerate(shown_line_keys):
        cy = start_y + row_idx * line_step
        cx = 40.0
        max_cx = 472.0
        for tok in lines_map[lkey]:
            raw_word = _XML_CTRL_RE.sub("", str(tok.get("raw") or tok.get("clean") or "")).strip()
            if not raw_word:
                continue
            word_disp = raw_word if len(raw_word) <= 20 else (raw_word[:18] + "..")
            chip_w = max(22.0, min(140.0, len(word_disp) * 6.8 + 12.0))
            if cx + chip_w > max_cx:
                if cx + 18.0 <= max_cx + 8.0:
                    stanza_elems.append(
                        f'<text x="{cx:.1f}" y="{cy + 13:.1f}" fill="#64748b" font-size="11" '
                        f'font-family="ui-monospace, Menlo, monospace">…</text>'
                    )
                break
            is_chill = bool(tok.get("is_chill_peak"))
            category = str(tok.get("category") or "")
            res_score = _safe_num(tok.get("resonance"), 0.0)
            if is_chill:
                rect_attrs = 'fill="#fbbf24" fill-opacity="0.18" stroke="#fbbf24" stroke-width="1.2"'
                text_fill = "#fbbf24"
                font_w = ' font-weight="700"'
            elif category == "novel":
                rect_attrs = 'fill="#c084fc" fill-opacity="0.14" stroke="#c084fc" stroke-width="1.1" stroke-dasharray="3 2"'
                text_fill = "#e9d5ff"
                font_w = ' font-weight="600"'
            elif res_score >= 52.0:
                rect_attrs = 'fill="#38bdf8" fill-opacity="0.10" stroke="#38bdf8" stroke-opacity="0.45" stroke-width="0.9"'
                text_fill = "#bae6fd"
                font_w = ""
            else:
                rect_attrs = 'fill="#1e293b" fill-opacity="0.6" stroke="#334155" stroke-width="0.8"'
                text_fill = "#cbd5e1"
                font_w = ""

            stanza_elems.append(
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{chip_w:.1f}" height="18" rx="5" {rect_attrs}/>'
                f'<text x="{cx + chip_w * 0.5:.1f}" y="{cy + 12.5:.1f}" text-anchor="middle" '
                f'fill="{text_fill}" font-size="10.5"{font_w} '
                f'font-family="ui-sans-serif, system-ui, -apple-system, sans-serif">{_xml_escape(word_disp)}</text>'
            )
            cx += chip_w + 5.0

    if extra_lines > 0:
        stanza_elems.append(
            f'<text x="40" y="280" fill="#94a3b8" font-size="10" '
            f'font-family="ui-monospace, Menlo, monospace">+{extra_lines} more line(s)</text>'
        )

    # Goldilocks Inverted-U N400 Curve: g(S) = (S/S*) * exp(1 - S/S*) across [0, 11.5]
    gx0, gx1 = 58.0, 376.0
    gy_top, gy_bot = 342.0, 464.0
    g_h = gy_bot - gy_top
    max_s = 11.5
    curve_pts: list[str] = []
    for i in range(47):
        s_val = (i / 46.0) * max_s
        ratio = s_val / sweet_spot
        g_val = ratio * math.exp(1.0 - ratio)
        px = gx0 + (s_val / max_s) * (gx1 - gx0)
        py = gy_bot - max(0.0, min(1.05, g_val)) * (g_h * 0.90)
        curve_pts.append(f"{'M' if i == 0 else 'L'} {px:.1f} {py:.1f}")
    goldilocks_line = " ".join(curve_pts)
    goldilocks_area = f"M {gx0:.1f} {gy_bot:.1f} L " + " ".join(curve_pts)[2:] + f" L {gx1:.1f} {gy_bot:.1f} Z"
    sweet_x = gx0 + (min(max_s, sweet_spot) / max_s) * (gx1 - gx0)

    token_dots: list[str] = []
    for tok in tokens:
        if not isinstance(tok, dict):
            continue
        s_tok = max(0.0, min(max_s, _safe_num(tok.get("surprisal"), 0.0)))
        ratio = s_tok / sweet_spot
        g_tok = ratio * math.exp(1.0 - ratio)
        tx = gx0 + (s_tok / max_s) * (gx1 - gx0)
        ty = gy_bot - max(0.0, min(1.05, g_tok)) * (g_h * 0.90)
        is_chill = bool(tok.get("is_chill_peak"))
        category = str(tok.get("category") or "")
        if is_chill:
            token_dots.append(
                f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="4.3" fill="#fbbf24" stroke="#05080d" stroke-width="1"/>'
            )
        elif category == "novel":
            token_dots.append(
                f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="3.4" fill="#c084fc" fill-opacity="0.9"/>'
            )
        else:
            token_dots.append(
                f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="2.2" fill="#60a5fa" fill-opacity="0.55"/>'
            )

    # Bandpass Staircase A_tau(p*) vs Softmax using peak-resonance or last token's bandpass
    rep_tok = None
    best_res = -1.0
    for tok in tokens:
        if isinstance(tok, dict) and isinstance(tok.get("bandpass"), dict):
            r_val = _safe_num(tok.get("resonance"), 0.0)
            if rep_tok is None or r_val >= best_res:
                best_res = r_val
                rep_tok = tok
    bp_dict = rep_tok["bandpass"] if rep_tok else {}
    p_star_raw = bp_dict.get("p_star") if isinstance(bp_dict.get("p_star"), list) else []
    p_sm_raw = bp_dict.get("p_softmax") if isinstance(bp_dict.get("p_softmax"), list) else []
    p_star_vals = [max(0.0, _safe_num(v, 0.0)) for v in p_star_raw]
    p_sm_vals = [max(0.0, _safe_num(v, 0.0)) for v in p_sm_raw]

    sx0, sx1 = 440.0, 754.0
    sy_top, sy_bot = 342.0, 464.0
    s_plot_h = sy_bot - sy_top
    nz_star_count = sum(1 for v in p_star_vals if v > 1e-4)
    nz_sm_count = sum(1 for v in p_sm_vals if v > 1e-4)
    max_count = max(6, nz_star_count + 1, nz_sm_count + 1)
    max_prob = max([0.30, tau_max_val] + p_star_vals + p_sm_vals)

    def _staircase_paths(probs: list[float]) -> tuple[str, str]:
        nz = sorted(v for v in probs if v > 1e-4)
        if not nz:
            flat = f"M {sx0:.1f} {sy_bot:.1f} L {sx1:.1f} {sy_bot:.1f}"
            return flat, ""
        cur_count = min(max_count, len(nz))
        cur_y = sy_bot - (cur_count / max_count) * s_plot_h
        parts = [f"M {sx0:.1f} {cur_y:.1f}"]
        for idx_p, tau_v in enumerate(nz):
            tx = min(sx1, sx0 + (tau_v / max_prob) * (sx1 - sx0))
            parts.append(f"L {tx:.1f} {cur_y:.1f}")
            cur_count = min(max_count, len(nz) - 1 - idx_p)
            cur_y = sy_bot - (cur_count / max_count) * s_plot_h
            parts.append(f"L {tx:.1f} {cur_y:.1f}")
        parts.append(f"L {sx1:.1f} {sy_bot:.1f}")
        line_d = " ".join(parts)
        area_d = f"M {sx0:.1f} {sy_bot:.1f} L " + line_d[2:] + " Z"
        return line_d, area_d

    st_star_line, st_star_area = _staircase_paths(p_star_vals)
    st_sm_line, _ = _staircase_paths(p_sm_vals)

    esc_title = _xml_escape(display_title_short)
    esc_subtitle = _xml_escape(full_subtitle)
    esc_decision = _xml_escape(decision_upper)
    esc_phi = _xml_escape(kloster_phi)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 520" width="800" height="520" '
        f'role="img" aria-label="Poetic Fingerprint: {esc_title}">',
        '<defs>',
        '<linearGradient id="bgGrad" x1="0" y1="0" x2="1" y2="1">',
        '<stop offset="0%" stop-color="#05080d"/>',
        '<stop offset="100%" stop-color="#0b1220"/>',
        '</linearGradient>',
        '<linearGradient id="goldCurveFill" x1="0" y1="0" x2="0" y2="1">',
        '<stop offset="0%" stop-color="#38bdf8" stop-opacity="0.22"/>',
        '<stop offset="100%" stop-color="#38bdf8" stop-opacity="0.02"/>',
        '</linearGradient>',
        '</defs>',
        '<rect x="0" y="0" width="800" height="520" fill="#05080d"/>',
        '<rect x="12" y="12" width="776" height="496" rx="16" fill="url(#bgGrad)" stroke="#1e293b" stroke-width="1.5"/>',
        '<text x="28" y="36" fill="#38bdf8" font-size="11" font-weight="700" letter-spacing="2" '
        'font-family="ui-monospace, Menlo, monospace">POETIC FINGERPRINT</text>',
        f'<text x="28" y="59" fill="#f8fafc" font-size="20" font-weight="700" '
        f'font-family="ui-sans-serif, system-ui, -apple-system, sans-serif">{esc_title}</text>',
        f'<text x="28" y="77" fill="#94a3b8" font-size="11" '
        f'font-family="ui-monospace, Menlo, monospace">{esc_subtitle}</text>',
        # Autonomy Gate Badge
        f'<rect x="596" y="26" width="176" height="48" rx="10" fill="#0f172a" stroke="{gate_color}" stroke-opacity="0.55" stroke-width="1.2"/>',
        '<text x="684" y="42" text-anchor="middle" fill="#94a3b8" font-size="9.5" letter-spacing="1.2" '
        'font-family="ui-monospace, Menlo, monospace">AUTONOMY GATE</text>',
        f'<text x="684" y="62" text-anchor="middle" fill="{gate_color}" font-size="15" font-weight="700" '
        f'font-family="ui-monospace, Menlo, monospace">{esc_decision} · {readiness_pct:.0f}%</text>',
        # Stanza Card
        '<rect x="28" y="92" width="456" height="196" rx="12" fill="#0b1220" stroke="#1e293b" stroke-width="1.2"/>',
        '<text x="40" y="113" fill="#cbd5e1" font-size="11" font-weight="700" letter-spacing="1" '
        'font-family="ui-monospace, Menlo, monospace">STANZA RESONANCE</text>',
        '<circle cx="320" cy="109" r="4" fill="#fbbf24"/>',
        '<text x="328" y="113" fill="#fbbf24" font-size="10" font-family="ui-monospace, Menlo, monospace">Chill Peak</text>',
        '<rect x="404" y="103" width="10" height="10" rx="2" fill="none" stroke="#c084fc" stroke-width="1.1" stroke-dasharray="3 2"/>',
        '<text x="419" y="113" fill="#e9d5ff" font-size="10" font-family="ui-monospace, Menlo, monospace">Novel</text>',
        *stanza_elems,
        # 4 Key Metric Cards
        '<rect x="498" y="92" width="131" height="92" rx="10" fill="#0b1220" stroke="#1e293b" stroke-width="1.2"/>',
        '<text x="510" y="112" fill="#94a3b8" font-size="9.5" font-family="ui-monospace, Menlo, monospace">PEAK / MEAN R_t</text>',
        f'<text x="510" y="144" fill="#fbbf24" font-size="22" font-weight="700" font-family="ui-monospace, Menlo, monospace">{max_resonance:.1f}</text>',
        f'<text x="510" y="168" fill="#cbd5e1" font-size="10.5" font-family="ui-monospace, Menlo, monospace">mean {mean_resonance:.1f}</text>',
        '<rect x="641" y="92" width="131" height="92" rx="10" fill="#0b1220" stroke="#1e293b" stroke-width="1.2"/>',
        '<text x="653" y="112" fill="#94a3b8" font-size="9.5" font-family="ui-monospace, Menlo, monospace">AESTHETIC CHILLS</text>',
        f'<text x="653" y="144" fill="#34d399" font-size="22" font-weight="700" font-family="ui-monospace, Menlo, monospace">{chill_peaks_count}</text>',
        f'<text x="653" y="168" fill="#cbd5e1" font-size="10.5" font-family="ui-monospace, Menlo, monospace">{novel_words_count} novel · {total_syllables} syl</text>',
        '<rect x="498" y="196" width="131" height="92" rx="10" fill="#0b1220" stroke="#1e293b" stroke-width="1.2"/>',
        '<text x="510" y="216" fill="#94a3b8" font-size="9.5" font-family="ui-monospace, Menlo, monospace">BANDPASS A0(p*)</text>',
        f'<text x="510" y="248" fill="#38bdf8" font-size="22" font-weight="700" font-family="ui-monospace, Menlo, monospace">{mean_a0:.1f}</text>',
        f'<text x="510" y="272" fill="#cbd5e1" font-size="10.5" font-family="ui-monospace, Menlo, monospace">K_band {mean_k_band:.3f}</text>',
        '<rect x="641" y="196" width="131" height="92" rx="10" fill="#0b1220" stroke="#1e293b" stroke-width="1.2"/>',
        '<text x="653" y="216" fill="#94a3b8" font-size="9.5" font-family="ui-monospace, Menlo, monospace">KLOSTER K_phi(p*)</text>',
        f'<text x="653" y="248" fill="#c084fc" font-size="22" font-weight="700" font-family="ui-monospace, Menlo, monospace">{kloster_val:.3f}</text>',
        f'<text x="653" y="272" fill="#cbd5e1" font-size="10.5" font-family="ui-monospace, Menlo, monospace">phi={esc_phi}</text>',
        # Goldilocks Inverted-U N400 Curve Card
        '<rect x="28" y="300" width="366" height="192" rx="12" fill="#0b1220" stroke="#1e293b" stroke-width="1.2"/>',
        '<text x="42" y="321" fill="#cbd5e1" font-size="10.5" font-weight="700" letter-spacing="0.8" '
        'font-family="ui-monospace, Menlo, monospace">GOLDILOCKS N400 CURVE · g(S)</text>',
        f'<text x="380" y="321" text-anchor="end" fill="#fbbf24" font-size="10" font-family="ui-monospace, Menlo, monospace">S* = {sweet_spot:.1f}b</text>',
        f'<line x1="{gx0:.1f}" y1="{gy_bot:.1f}" x2="{gx1:.1f}" y2="{gy_bot:.1f}" stroke="#334155" stroke-width="1"/>',
        f'<line x1="{gx0:.1f}" y1="{gy_top:.1f}" x2="{gx0:.1f}" y2="{gy_bot:.1f}" stroke="#334155" stroke-width="1"/>',
        f'<line x1="{sweet_x:.1f}" y1="{gy_top:.1f}" x2="{sweet_x:.1f}" y2="{gy_bot:.1f}" stroke="#fbbf24" stroke-width="1.1" stroke-dasharray="4 3"/>',
        f'<path d="{goldilocks_area}" fill="url(#goldCurveFill)"/>',
        f'<path d="{goldilocks_line}" fill="none" stroke="#60a5fa" stroke-width="2"/>',
        *token_dots,
        f'<text x="{gx0:.1f}" y="481" fill="#64748b" font-size="9.5" font-family="ui-monospace, Menlo, monospace">0</text>',
        f'<text x="{sweet_x:.1f}" y="481" text-anchor="middle" fill="#fbbf24" font-size="9.5" font-family="ui-monospace, Menlo, monospace">S*</text>',
        f'<text x="{gx1:.1f}" y="481" text-anchor="end" fill="#64748b" font-size="9.5" font-family="ui-monospace, Menlo, monospace">11.5 bits</text>',
        # Bandpass Staircase Card
        '<rect x="406" y="300" width="366" height="192" rx="12" fill="#0b1220" stroke="#1e293b" stroke-width="1.2"/>',
        '<text x="420" y="321" fill="#cbd5e1" font-size="10.5" font-weight="700" letter-spacing="0.8" '
        'font-family="ui-monospace, Menlo, monospace">BANDPASS STAIRCASE A_tau(p*)</text>',
        '<line x1="628" y1="317" x2="644" y2="317" stroke="#38bdf8" stroke-width="2"/>',
        '<text x="648" y="321" fill="#38bdf8" font-size="9.5" font-family="ui-monospace, Menlo, monospace">p*</text>',
        '<line x1="676" y1="317" x2="694" y2="317" stroke="#64748b" stroke-width="1.5" stroke-dasharray="3 3"/>',
        '<text x="698" y="321" fill="#94a3b8" font-size="9.5" font-family="ui-monospace, Menlo, monospace">Softmax</text>',
        f'<line x1="{sx0:.1f}" y1="{sy_bot:.1f}" x2="{sx1:.1f}" y2="{sy_bot:.1f}" stroke="#334155" stroke-width="1"/>',
        f'<line x1="{sx0:.1f}" y1="{sy_top:.1f}" x2="{sx0:.1f}" y2="{sy_bot:.1f}" stroke="#334155" stroke-width="1"/>',
    ]
    if st_star_area:
        parts.append(f'<path d="{st_star_area}" fill="#38bdf8" fill-opacity="0.16"/>')
    parts.extend([
        f'<path d="{st_sm_line}" fill="none" stroke="#64748b" stroke-width="1.5" stroke-dasharray="3 3"/>',
        f'<path d="{st_star_line}" fill="none" stroke="#38bdf8" stroke-width="2.2"/>',
        f'<text x="{sx0:.1f}" y="481" fill="#64748b" font-size="9.5" font-family="ui-monospace, Menlo, monospace">tau=0</text>',
        f'<text x="{sx1:.1f}" y="481" text-anchor="end" fill="#64748b" font-size="9.5" font-family="ui-monospace, Menlo, monospace">alpha={alpha_val:.1f} lam={lam_val:.2f} tau_max={tau_max_val:.2f}</text>',
        "</svg>",
    ])
    return "".join(parts)


__all__ = [
    "COMMON_WORDS",
    "FUNCTION_WORDS",
    "LITERARY_WORDS",
    "MAX_POEM_CHARS",
    "MAX_POEM_TOKENS",
    "PREFIXES",
    "RESONANCE_PRESETS",
    "SUFFIXES",
    "analyze_poem_resonance",
    "build_synthetic_zipf_logits",
    "clean_alpha",
    "count_syllables",
    "phonetic_texture",
    "render_fingerprint_svg",
    "rhyme_tail",
    "segment_subwords",
]
