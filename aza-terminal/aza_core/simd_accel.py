"""
ARMv8.2 / Tensor C/NEON SIMD ctypes bridge (`libnextos_simd.so`) — pure Python 3.13 stdlib.

Provides zero-dependency lazy loading of `/usr/local/lib/nextos/libnextos_simd.so`
(overridable via `NEXTOS_SIMD_SO`), re-checking on call if the shared library has
not yet been compiled on disk, with seamless pure-Python fallbacks when unavailable.

Exported functions:
- get_simd_status() -> dict[str, Any]
- fast_accessible_volume_logits(logits, taus) -> Optional[tuple[list[int], float, float]]
- fast_kloster_all_kernels(weights) -> Optional[tuple[dict[str, float], dict[str, float]]]
- fast_solve_bandpass_kkt(logits, alpha, lam, tau_max) -> Optional[tuple[list[float], list[float], float, float]]
- embed_text_int8(text, dim=64) -> list[int]
- fast_int8_cosine(vec_a, vec_b) -> float
"""

from __future__ import annotations

import ctypes
import hashlib
import math
import os
import re
import threading
import zlib
from dataclasses import dataclass
from typing import Any, Optional, Sequence

DEFAULT_SIMD_SO_PATH = "/usr/local/lib/nextos/libnextos_simd.so"
KLOSTER_KERNEL_ORDER: tuple[str, ...] = ("shannon", "gini", "sqrt", "sharp")

_TOKEN_RE = re.compile(r"[a-z0-9']+")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "a", "an", "and", "or", "of", "to", "in", "on", "for",
        "is", "it", "with", "as", "by", "at", "from", "into",
    }
)


@dataclass
class _SimdHandle:
    path: str
    lib: ctypes.CDLL
    dotprod: bool
    fp16: bool
    crc32: bool
    log_z_includes_max: bool = False
    shannon_scale: float = 1.0
    kkt_needs_desc_sort: bool = False


_load_lock = threading.Lock()
_handle_cache: dict[str, _SimdHandle] = {}


def _target_so_path() -> str:
    raw = os.environ.get("NEXTOS_SIMD_SO")
    if raw is not None and raw.strip():
        return raw.strip()
    return DEFAULT_SIMD_SO_PATH


def _bind_and_probe(path: str) -> Optional[_SimdHandle]:
    if not os.path.isfile(path):
        return None
    try:
        lib = ctypes.CDLL(path)

        lib.nextos_simd_info.argtypes = [
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
        ]
        lib.nextos_simd_info.restype = ctypes.c_int

        lib.nextos_accessible_volume_logits.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
        ]
        lib.nextos_accessible_volume_logits.restype = ctypes.c_int

        lib.nextos_kloster_all_kernels.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
        ]
        lib.nextos_kloster_all_kernels.restype = ctypes.c_int

        lib.nextos_solve_bandpass_kkt.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_int,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
        ]
        lib.nextos_solve_bandpass_kkt.restype = ctypes.c_int

        lib.nextos_int8_dotprod.argtypes = [
            ctypes.POINTER(ctypes.c_int8),
            ctypes.POINTER(ctypes.c_int8),
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int64),
        ]
        lib.nextos_int8_dotprod.restype = ctypes.c_int

        has_dp = ctypes.c_int(0)
        has_fp16 = ctypes.c_int(0)
        has_crc = ctypes.c_int(0)
        rc_info = lib.nextos_simd_info(
            ctypes.byref(has_dp), ctypes.byref(has_fp16), ctypes.byref(has_crc)
        )
        if rc_info < 0:
            return None

        # One-time microsecond ABI convention probes
        log_z_includes_max = False
        p_logits = (ctypes.c_double * 2)(10.0, 10.0)
        p_taus = (ctypes.c_double * 1)(0.25)
        p_counts = (ctypes.c_int * 1)()
        p_max = ctypes.c_double(0.0)
        p_logz = ctypes.c_double(0.0)
        if (
            lib.nextos_accessible_volume_logits(
                p_logits, 2, p_taus, 1, p_counts, ctypes.byref(p_max), ctypes.byref(p_logz)
            )
            == 0
        ):
            if abs(p_logz.value - (10.0 + math.log(2.0))) < 1e-5:
                log_z_includes_max = True

        shannon_scale = 1.0
        p_w = (ctypes.c_double * 2)(1.0, 1.0)
        p_d4 = (ctypes.c_double * 4)()
        p_lc4 = (ctypes.c_double * 4)()
        if lib.nextos_kloster_all_kernels(p_w, 2, p_d4, p_lc4) == 0:
            if abs(p_d4[0] - math.log(2.0)) < 1e-5:
                shannon_scale = 1.0 / math.log(2.0)

        kkt_needs_desc_sort = False
        k_logits = (ctypes.c_double * 2)(0.0, 2.0)
        k_pstar = (ctypes.c_double * 2)()
        k_psm = (ctypes.c_double * 2)()
        k_stau = ctypes.c_double(0.0)
        k_mu = ctypes.c_double(0.0)
        if (
            lib.nextos_solve_bandpass_kkt(
                k_logits, 2, 2.0, 0.8, 0.6, k_pstar, k_psm, ctypes.byref(k_stau), ctypes.byref(k_mu)
            )
            == 0
        ):
            if k_psm[0] > k_psm[1]:
                kkt_needs_desc_sort = True

        return _SimdHandle(
            path=path,
            lib=lib,
            dotprod=bool(has_dp.value),
            fp16=bool(has_fp16.value),
            crc32=bool(has_crc.value),
            log_z_includes_max=log_z_includes_max,
            shannon_scale=shannon_scale,
            kkt_needs_desc_sort=kkt_needs_desc_sort,
        )
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def _get_handle() -> Optional[_SimdHandle]:
    path = _target_so_path()
    cached = _handle_cache.get(path)
    if cached is not None:
        return cached
    if not os.path.isfile(path):
        return None
    with _load_lock:
        cached = _handle_cache.get(path)
        if cached is not None:
            return cached
        handle = _bind_and_probe(path)
        if handle is not None:
            _handle_cache[path] = handle
        return handle


def get_simd_status() -> dict[str, Any]:
    """Return current C/NEON SIMD shared-library load status and CPU ISA flags."""
    path = _target_so_path()
    handle = _get_handle()
    if handle is None:
        return {
            "loaded": False,
            "path": path,
            "dotprod": False,
            "fp16": False,
            "crc32": False,
        }
    return {
        "loaded": True,
        "path": handle.path,
        "dotprod": handle.dotprod,
        "fp16": handle.fp16,
        "crc32": handle.crc32,
    }


def fast_accessible_volume_logits(
    logits: list[float],
    taus: list[float],
) -> Optional[tuple[list[int], float, float]]:
    """
    Compute (counts, max_logit, shifted_log_z) via C/NEON `nextos_accessible_volume_logits`.
    Returns None if the shared library is unavailable or inputs are empty.
    """
    n = len(logits)
    m = len(taus)
    if n <= 0 or m <= 0:
        return None
    handle = _get_handle()
    if handle is None:
        return None

    try:
        c_logits = (ctypes.c_double * n)(*logits)
        c_taus = (ctypes.c_double * m)(*taus)
        out_counts = (ctypes.c_int * m)()
        out_max = ctypes.c_double(0.0)
        out_log_z = ctypes.c_double(0.0)

        rc = handle.lib.nextos_accessible_volume_logits(
            c_logits,
            n,
            c_taus,
            m,
            out_counts,
            ctypes.byref(out_max),
            ctypes.byref(out_log_z),
        )
        if rc != 0:
            return None

        max_val = float(out_max.value)
        raw_log_z = float(out_log_z.value)
        log_z_val = (raw_log_z - max_val) if handle.log_z_includes_max else raw_log_z
        if not (math.isfinite(max_val) and math.isfinite(log_z_val)):
            return None
        counts = [int(out_counts[i]) for i in range(m)]
        return counts, max_val, log_z_val
    except (OSError, ValueError, OverflowError, ctypes.ArgumentError):
        return None


def fast_kloster_all_kernels(
    weights: list[float],
) -> Optional[tuple[dict[str, float], dict[str, float]]]:
    """
    Compute all 4 Kloster kernels (`shannon`, `gini`, `sqrt`, `sharp`) — both direct sum
    and exact layer-cake integral — via C/NEON `nextos_kloster_all_kernels`.
    Pre-scales positive weights by `max_w` in Python so extreme values (e.g. `1e308`)
    never overflow IEEE-754 double summation in C.
    """
    handle = _get_handle()
    if handle is None:
        return None

    n = len(weights)
    if n <= 0:
        zeros = {k: 0.0 for k in KLOSTER_KERNEL_ORDER}
        return dict(zeros), dict(zeros)

    max_w = max(weights)
    if max_w <= 0.0:
        zeros = {k: 0.0 for k in KLOSTER_KERNEL_ORDER}
        return dict(zeros), dict(zeros)

    try:
        scaled = [float(w) / max_w for w in weights]
        c_weights = (ctypes.c_double * n)(*scaled)
        out_direct4 = (ctypes.c_double * 4)()
        out_lc4 = (ctypes.c_double * 4)()

        rc = handle.lib.nextos_kloster_all_kernels(c_weights, n, out_direct4, out_lc4)
        if rc != 0:
            return None

        direct_map: dict[str, float] = {}
        lc_map: dict[str, float] = {}
        for idx, kname in enumerate(KLOSTER_KERNEL_ORDER):
            scale = handle.shannon_scale if idx == 0 else 1.0
            d_val = float(out_direct4[idx]) * scale
            l_val = float(out_lc4[idx]) * scale
            if not (math.isfinite(d_val) and math.isfinite(l_val)):
                return None
            direct_map[kname] = 0.0 if d_val <= 0.0 else d_val
            lc_map[kname] = 0.0 if l_val <= 0.0 else l_val
        return direct_map, lc_map
    except (OSError, ValueError, OverflowError, ctypes.ArgumentError):
        return None


def fast_solve_bandpass_kkt(
    logits: list[float],
    alpha: float,
    lam: float,
    tau_max: float,
) -> Optional[tuple[list[float], list[float], float, float]]:
    """
    Solve the Bandpass KKT variational problem via C/NEON `nextos_solve_bandpass_kkt`.
    Returns `(p_star, p_softmax, safe_tau_max, mu_star)` in caller order, or None if unavailable.
    """
    n = len(logits)
    if n < 1:
        return None
    handle = _get_handle()
    if handle is None:
        return None

    try:
        if handle.kkt_needs_desc_sort:
            sorted_pairs = sorted(enumerate(logits), key=lambda kv: (-kv[1], kv[0]))
            call_logits = [q for _, q in sorted_pairs]
        else:
            sorted_pairs = []
            call_logits = logits

        c_logits = (ctypes.c_double * n)(*call_logits)
        out_p_star = (ctypes.c_double * n)()
        out_p_sm = (ctypes.c_double * n)()
        out_safe_tau = ctypes.c_double(0.0)
        out_mu = ctypes.c_double(0.0)

        rc = handle.lib.nextos_solve_bandpass_kkt(
            c_logits,
            n,
            float(alpha),
            float(lam),
            float(tau_max),
            out_p_star,
            out_p_sm,
            ctypes.byref(out_safe_tau),
            ctypes.byref(out_mu),
        )
        if rc != 0:
            return None

        safe_tau_val = float(out_safe_tau.value)
        mu_val = float(out_mu.value)
        if not (math.isfinite(safe_tau_val) and math.isfinite(mu_val) and safe_tau_val > 0.0):
            return None

        raw_star = [0.0 if out_p_star[i] <= 0.0 else float(out_p_star[i]) for i in range(n)]
        raw_sm = [0.0 if out_p_sm[i] <= 0.0 else float(out_p_sm[i]) for i in range(n)]
        if not (all(math.isfinite(x) for x in raw_star) and all(math.isfinite(x) for x in raw_sm)):
            return None
        if abs(sum(raw_star) - 1.0) > 1e-5 or abs(sum(raw_sm) - 1.0) > 1e-5:
            return None

        if handle.kkt_needs_desc_sort:
            p_star = [0.0] * n
            p_sm = [0.0] * n
            for s_idx, (orig_idx, _) in enumerate(sorted_pairs):
                p_star[orig_idx] = raw_star[s_idx]
                p_sm[orig_idx] = raw_sm[s_idx]
        else:
            p_star = raw_star
            p_sm = raw_sm

        return p_star, p_sm, safe_tau_val, mu_val
    except (OSError, ValueError, OverflowError, ctypes.ArgumentError):
        return None


def _hash_feature_64(feature: str) -> int:
    raw = feature.encode("utf-8", errors="ignore")
    lo = zlib.crc32(raw, 0xA5A5_1337) & 0xFFFF_FFFF
    hi = zlib.crc32(raw, 0x5EED_CAFE) & 0xFFFF_FFFF
    return (hi << 32) | lo


def embed_text_int8(text: str, dim: int = 64) -> list[int]:
    """
    Deterministic character 3-gram + word token/n-gram feature hashing into `dim`
    signed `int8` values in `[-127..127]` (zero external dependencies).
    """
    if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0 or dim > 4096:
        raise ValueError("dim must be an integer in [1, 4096]")
    if text is None:
        return [0] * dim
    if not isinstance(text, str):
        raise TypeError("text must be a string")

    cleaned = " ".join(text.lower().split())
    if not cleaned:
        return [0] * dim

    tokens = _TOKEN_RE.findall(cleaned)
    acc = [0.0] * dim

    def _accumulate(feat: str, weight: float) -> None:
        h = _hash_feature_64(feat)
        idx1 = h % dim
        sign1 = 1.0 if ((h >> 32) & 1) == 0 else -1.0
        acc[idx1] += sign1 * weight

        idx2 = ((h >> 16) ^ (h >> 40)) % dim
        sign2 = 1.0 if ((h >> 48) & 1) == 0 else -1.0
        acc[idx2] += sign2 * (0.5 * weight)

    # 1. Word unigrams, bigrams, and 3-grams
    for i, tok in enumerate(tokens):
        w_uni = 1.0 if tok in _STOPWORDS else 3.0
        _accumulate(f"w1:{tok}", w_uni)
        if i + 1 < len(tokens):
            _accumulate(f"w2:{tok}_{tokens[i + 1]}", 2.4)
        if i + 2 < len(tokens):
            _accumulate(f"w3:{tok}_{tokens[i + 1]}_{tokens[i + 2]}", 1.8)

    # 2. Character 3-grams across normalized text
    norm_chars = " ".join(tokens) if tokens else cleaned
    if len(norm_chars) < 3:
        _accumulate(f"c3:{norm_chars}", 1.5)
    else:
        for i in range(len(norm_chars) - 2):
            _accumulate(f"c3:{norm_chars[i : i + 3]}", 1.0)

    max_abs = max((abs(v) for v in acc), default=0.0)
    if max_abs <= 1e-12:
        digest = hashlib.sha256(cleaned.encode("utf-8", errors="ignore")).digest()
        out = [0] * dim
        out[digest[0] % dim] = 127 if (digest[1] & 1) == 0 else -127
        return out

    scale = 127.0 / max_abs
    quantized = [max(-127, min(127, int(round(v * scale)))) for v in acc]
    if not any(quantized):
        best_i = max(range(dim), key=lambda idx: abs(acc[idx]))
        quantized[best_i] = 127 if acc[best_i] >= 0.0 else -127
    return quantized


def _py_int8_dotprod(vec_a: Sequence[int], vec_b: Sequence[int]) -> int:
    return sum(int(a) * int(b) for a, b in zip(vec_a, vec_b))


def fast_int8_cosine(vec_a: list[int], vec_b: list[int]) -> float:
    """
    Compute exact cosine similarity in `[-1.0, 1.0]` between two signed int8 vectors
    using ARMv8.2 NEON `vdotq_s32` (`nextos_int8_dotprod`) when loaded, with pure-Python
    fallback if `libnextos_simd.so` is absent.
    """
    if not isinstance(vec_a, (list, tuple)) or not isinstance(vec_b, (list, tuple)):
        raise TypeError("vec_a and vec_b must be lists or tuples of int8 integers")
    n = len(vec_a)
    if n != len(vec_b):
        raise ValueError(f"Vector length mismatch: {n} != {len(vec_b)}")
    if n == 0:
        return 0.0

    clean_a: list[int] = []
    clean_b: list[int] = []
    for x, y in zip(vec_a, vec_b):
        if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, int) or not isinstance(y, int):
            raise TypeError("int8 vector elements must be integers")
        clean_a.append(max(-128, min(127, x)))
        clean_b.append(max(-128, min(127, y)))

    dot_ab: Optional[int] = None
    dot_aa: Optional[int] = None
    dot_bb: Optional[int] = None

    handle = _get_handle()
    if handle is not None:
        try:
            c_a = (ctypes.c_int8 * n)(*clean_a)
            c_b = (ctypes.c_int8 * n)(*clean_b)
            out_ab = ctypes.c_int64(0)
            out_aa = ctypes.c_int64(0)
            out_bb = ctypes.c_int64(0)
            rc1 = handle.lib.nextos_int8_dotprod(c_a, c_b, n, ctypes.byref(out_ab))
            rc2 = handle.lib.nextos_int8_dotprod(c_a, c_a, n, ctypes.byref(out_aa))
            rc3 = handle.lib.nextos_int8_dotprod(c_b, c_b, n, ctypes.byref(out_bb))
            if rc1 == 0 and rc2 == 0 and rc3 == 0:
                dot_ab = int(out_ab.value)
                dot_aa = int(out_aa.value)
                dot_bb = int(out_bb.value)
        except (OSError, ValueError, OverflowError, ctypes.ArgumentError):
            dot_ab = None

    if dot_ab is None or dot_aa is None or dot_bb is None:
        dot_ab = _py_int8_dotprod(clean_a, clean_b)
        dot_aa = _py_int8_dotprod(clean_a, clean_a)
        dot_bb = _py_int8_dotprod(clean_b, clean_b)

    if dot_aa <= 0 or dot_bb <= 0:
        return 0.0

    denom = math.sqrt(float(dot_aa) * float(dot_bb))
    if denom <= 0.0:
        return 0.0
    return max(-1.0, min(1.0, float(dot_ab) / denom))


__all__ = [
    "DEFAULT_SIMD_SO_PATH",
    "KLOSTER_KERNEL_ORDER",
    "embed_text_int8",
    "fast_accessible_volume_logits",
    "fast_int8_cosine",
    "fast_kloster_all_kernels",
    "fast_solve_bandpass_kkt",
    "get_simd_status",
]
