"""
Thin compatibility re-export alias wrapping `fok_jol_harness.py` (canonical Section 6
Nelson-Narens FOK/JOL Metacognitive Harness).

Pure Python standard library only (zero torch/triton/faiss/sklearn/numpy runtime imports;
VmRSS <= 45 MiB).
"""

from __future__ import annotations

try:
    from .fok_jol_harness import *  # noqa: F401, F403
    from . import fok_jol_harness as _canonical
except ImportError:
    from fok_jol_harness import *  # type: ignore[no-redef]  # noqa: F401, F403
    import fok_jol_harness as _canonical  # type: ignore[no-redef]

__all__ = list(getattr(_canonical, "__all__", ()))
