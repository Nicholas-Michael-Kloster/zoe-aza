"""Regression tests for Gate 2 empirical challenge findings."""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import aza_core  # noqa: E402
from aza_core import creative_breadth as cb  # noqa: E402

SWELLMARK_PATH = Path("/home/cowboy/.gemini/config/plugins/zoe-swellmark/scripts/swellmark.py")


def _load_swellmark() -> object:
    spec = importlib.util.spec_from_file_location("zoe_swellmark_gate2_reg", SWELLMARK_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {SWELLMARK_PATH}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestGate2Regressions(unittest.TestCase):
    def test_solve_bandpass_kkt_high_alpha_flat_plateau_parity(self) -> None:
        """
        Regression test for flat dual-plateau bisection singularity at alpha > 2.0:
        When 1/tau_max is integral (e.g., tau_max=0.25) and top logits are separated
        from q_desc[k], bisection must stop on the plateau (sum == 1.0) rather than
        collapsing onto q_desc[k] - eps where eps^(1/(alpha-1)) creates up to 1.5e-2 error.
        """
        if not SWELLMARK_PATH.is_file():
            self.skipTest(f"Swellmark reference script not present at {SWELLMARK_PATH}")

        sw = _load_swellmark()
        q_vec = [4.2, 3.5, 2.9, 2.3, 1.8, 1.1]
        for alpha in (3.0, 4.0, 6.0, 9.5):
            bp = cb.solve_bandpass_kkt(q_vec, alpha=alpha, lam=0.5, tau_max=0.25)
            pol = sw.solve_capped_tsallis(q_vec, alpha=alpha, lam=0.5, tau_max=0.25)
            p_diff = max(abs(a - b) for a, b in zip(bp["p_star"], pol.probs))
            self.assertLess(
                p_diff,
                1e-12,
                f"Bandpass KKT plateau parity failure at alpha={alpha}: p_diff={p_diff:.3e}",
            )

    def test_build_subprocess_env_ignores_whitespace_home(self) -> None:
        """
        build_subprocess_env() should strip/reject whitespace-only HOME values
        just like AZA_WORKSPACE_DIR / AZA_POEMS_DIR overrides.
        """
        orig_home = os.environ.get("HOME")
        try:
            os.environ["HOME"] = "   \t "
            env = aza_core.build_subprocess_env(home_dir="   ")
            self.assertTrue(
                env["HOME"].strip(),
                f"Expected non-empty HOME fallback, got {env['HOME']!r}",
            )
        finally:
            if orig_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = orig_home


if __name__ == "__main__":
    unittest.main()
