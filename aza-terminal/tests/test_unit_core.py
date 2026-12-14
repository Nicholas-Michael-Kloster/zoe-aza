"""
Pure-stdlib unit tests for aza_core modules:
- aza_core.poetry_studio
- aza_core.http_cache
- aza_core.telemetry
- aza_core.zoe_engine
- aza_core.pty_manager
- aza_core.creative_breadth
"""

from __future__ import annotations

import asyncio
import datetime
import gzip
import importlib
import math
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
APP_DIR = TESTS_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def _import_core(name: str) -> Any:
    return importlib.import_module(f"aza_core.{name}")


class TestPoetryStudioUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.ps = _import_core("poetry_studio")
        self.tmp = tempfile.TemporaryDirectory(prefix="aza_unit_poems_")
        self.poems_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_est_syllables_and_slugify(self) -> None:
        est = self.ps.est_syllables
        self.assertEqual(est(""), 0)
        self.assertEqual(est("123"), 0)
        self.assertEqual(est("a"), 1)
        self.assertEqual(est("code"), 1)
        self.assertEqual(est("poetry"), 2)
        self.assertGreaterEqual(est("silicon"), 3)

        if hasattr(self.ps, "slugify"):
            self.assertEqual(self.ps.slugify("Hello, World! 2026"), "hello-world-2026")
            self.assertEqual(self.ps.slugify("!!!"), "untitled")

    def test_parse_poem_and_calc_streak(self) -> None:
        p = self.poems_dir / "2026-12-04-silicon.md"
        p.write_text("# Silicon Dawn\nDate: 2026-12-04\n\nLine one\nLine two\n", encoding="utf-8")
        title, dt, body = self.ps.parse_poem(p)
        self.assertEqual(title, "Silicon Dawn")
        self.assertEqual(dt, "2026-12-04")
        self.assertEqual(body, ["Line one", "Line two"])

        today = datetime.date.today()
        d0 = self.poems_dir / f"{today.isoformat()}-a.md"
        d1 = self.poems_dir / f"{(today - datetime.timedelta(days=1)).isoformat()}-b.md"
        d2 = self.poems_dir / f"{(today - datetime.timedelta(days=2)).isoformat()}-c.md"
        for f in (d0, d1, d2):
            f.write_text("# T\nDate: 2026-01-01\n\nx\n", encoding="utf-8")
        self.assertEqual(self.ps.calc_streak([d0, d1, d2]), 3)

        old = self.poems_dir / f"{(today - datetime.timedelta(days=5)).isoformat()}-old.md"
        old.write_text("# Old\n", encoding="utf-8")
        self.assertEqual(self.ps.calc_streak([old]), 0)
        self.assertEqual(self.ps.calc_streak([]), 0)

    def test_crud_traversal_rejection_and_publish(self) -> None:
        core = importlib.import_module("aza_core")
        # Reject path traversal and unsafe filenames
        validator = getattr(self.ps, "validate_poem_filename", None) or getattr(self.ps, "safe_poem_path", None)
        self.assertIsNotNone(validator, "poetry_studio must expose filename/path validator")
        for bad in ("../x.md", "..", ".hidden.md", "sub/poem.md", "poem\x00.md", "plain.txt"):
            with self.assertRaises((core.BadRequestError, ValueError, PermissionError), msg=f"Should reject {bad}"):
                validator(bad, poems_dir=self.poems_dir)

        # Create, read, publish, delete in isolated dir
        save_fn = self.ps.save_poem
        read_fn = self.ps.read_poem
        list_fn = self.ps.list_poems
        pub_fn = self.ps.publish_zine
        del_fn = self.ps.delete_poem

        created, saved, _ = save_fn(
            title="Pocket <Script>",
            body="First line with five\nSecond line shines bright",
            date="2026-12-04",
            poems_dir=self.poems_dir,
        )
        self.assertTrue(created)
        fname = saved["file"]
        self.assertTrue(fname.endswith(".md"))
        raw = (self.poems_dir / fname).read_text(encoding="utf-8")
        self.assertTrue(raw.startswith("# Pocket <Script>\nDate: 2026-12-04\n\n"))

        listed = list_fn(poems_dir=self.poems_dir)
        self.assertEqual(len(listed["poems"]), 1)
        self.assertGreater(listed["total_words"], 0)

        detail = read_fn(fname, poems_dir=self.poems_dir)
        self.assertEqual(detail["title"], "Pocket <Script>")
        self.assertIn("analysis", detail)

        pub = pub_fn(poems_dir=self.poems_dir)
        self.assertEqual(pub["count"], 1)
        zine_html = (self.poems_dir / "zine" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Daily Chapbook", zine_html)
        self.assertIn("Pocket &lt;Script&gt;", zine_html)
        self.assertNotIn("<Script>", zine_html)

        deleted, _, _ = del_fn(fname, poems_dir=self.poems_dir)
        self.assertTrue(deleted)
        self.assertFalse((self.poems_dir / fname).exists())


class TestHttpCacheUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.hc = _import_core("http_cache")
        self.tmp = tempfile.TemporaryDirectory(prefix="aza_unit_cache_")
        self.static_dir = Path(self.tmp.name)
        (self.static_dir / "vendor").mkdir()
        (self.static_dir / "index.html").write_text("<h1>Hello Zoe</h1>", encoding="utf-8")
        (self.static_dir / "sw.js").write_text("const CORE_ASSETS = [];", encoding="utf-8")
        xterm_src = APP_DIR / "static" / "vendor" / "xterm.min.js"
        (self.static_dir / "vendor" / "xterm.min.js").write_bytes(xterm_src.read_bytes())

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_gzip_etag_invalidation_and_traversal(self) -> None:
        cache = self.hc.StaticAssetCache(self.static_dir)

        # Pre-gzip on xterm.min.js (>50% compression)
        target = cache.resolve_path("/vendor/xterm.min.js")
        self.assertIsNotNone(target)
        asset = cache.get_asset(target)
        self.assertTrue(asset.etag.startswith('W/"'))
        self.assertIsNotNone(asset.gz_body)
        self.assertLess(len(asset.gz_body), len(asset.body) * 0.5)
        self.assertEqual(gzip.decompress(asset.gz_body), asset.body)
        self.assertIn("max-age=86400", asset.extra_headers.get("Cache-Control", ""))

        # Serve with Accept-Encoding: gzip and If-None-Match -> 304
        res_gz = cache.serve("/vendor/xterm.min.js", {"Accept-Encoding": "gzip"})
        self.assertIsNotNone(res_gz)
        status_gz, _, body_gz, _, hdrs_gz = res_gz
        self.assertEqual(status_gz, 200)
        self.assertEqual(hdrs_gz.get("Content-Encoding"), "gzip")
        self.assertEqual(body_gz, asset.gz_body)

        res_304 = cache.serve("/vendor/xterm.min.js", {"If-None-Match": asset.etag})
        self.assertIsNotNone(res_304)
        status_304, _, body_304, _, _ = res_304
        self.assertEqual(status_304, 304)
        self.assertEqual(body_304, b"")

        # Service-Worker-Allowed on sw.js
        sw_target = cache.resolve_path("/sw.js")
        self.assertIsNotNone(sw_target)
        sw_asset = cache.get_asset(sw_target)
        self.assertEqual(sw_asset.extra_headers.get("Service-Worker-Allowed"), "/")

        # Automatic mtime/size invalidation
        idx_path = self.static_dir / "index.html"
        e1 = cache.get_asset(cache.resolve_path("/"))
        etag1 = e1.etag
        idx_path.write_text("<h1>Updated Zoe Studio</h1>", encoding="utf-8")
        e2 = cache.get_asset(cache.resolve_path("/"))
        self.assertNotEqual(e2.etag, etag1)
        self.assertIn(b"Updated Zoe Studio", e2.body)

        # Path traversal rejection
        for bad in ("/../etc/passwd", "/%2e%2e/server.py", "/vendor/../../etc/hosts", "/foo\x00bar"):
            self.assertIsNone(cache.resolve_path(bad), f"Traversal should return None for {bad}")
            self.assertIsNone(cache.serve(bad), f"Traversal serve should return None for {bad}")


class TestTelemetryUnit(unittest.TestCase):
    def test_collect_telemetry_and_ttl_cache(self) -> None:
        tel_mod = _import_core("telemetry")

        async def run_check() -> None:
            t1 = await tel_mod.collect_telemetry(active_sessions=2)
            for key in ("os", "arch", "kernel", "uptime", "load", "ram", "zram", "disk", "tuning", "services", "gui", "top_procs", "timestamp"):
                self.assertIn(key, t1)
            self.assertEqual(t1["active_sessions"], 2)
            t2 = await tel_mod.collect_telemetry(active_sessions=3)
            # Within 1.5s TTL window, snapshot timestamp is coalesced/cached
            self.assertEqual(t1["timestamp"], t2["timestamp"])

        asyncio.run(run_check())


class TestZoeEngineUnit(unittest.TestCase):
    def test_persona_lenses_validators_and_stream_parsing(self) -> None:
        core = importlib.import_module("aza_core")
        zoe = _import_core("zoe_engine")

        self.assertGreaterEqual(len(zoe.ZOE_LENSES), 5)
        lens_ids = {l["id"] for l in zoe.ZOE_LENSES}
        self.assertTrue({"companion", "poet", "alchemist", "demoscene", "storyteller"}.issubset(lens_ids))

        # Flag-injection guard (validate_cli_token raises BadRequestError on unsafe tokens)
        validator = getattr(zoe, "validate_cli_token", None) or core.validate_cli_token
        self.assertEqual(validator("gemini-2.5-pro"), "gemini-2.5-pro")
        self.assertEqual(validator("claude_3.7:sonnet"), "claude_3.7:sonnet")
        for bad in ("-rf", "--help", "has space", "bad\x00null", ""):
            with self.assertRaises(core.BadRequestError, msg=f"Should reject unsafe CLI token: {bad!r}"):
                validator(bad, "model")

        # Effort allowlist
        efforts = getattr(zoe, "VALID_EFFORTS", None) or getattr(zoe, "EFFORT_LEVELS", ())
        self.assertIn("xhigh", efforts)
        self.assertIn("max", efforts)

        # ANSI / CR stripping
        strip_fn = getattr(zoe, "strip_ansi", None) or core.strip_ansi
        cleaned = strip_fn("\r\x1b[32mhello\x1b[0m")
        self.assertNotIn("\x1b", cleaned)
        self.assertIn("hello", cleaned)

        # NDJSON stream-json parser if exposed
        if hasattr(zoe, "parse_stream_json_line"):
            kind, val = zoe.parse_stream_json_line(
                '{"event":"step_update","step_update":{"step_type":"agent_response","text_delta":"abc"}}'
            )
            self.assertEqual(kind, "delta")
            self.assertEqual(val, "abc")
            kind2, val2 = zoe.parse_stream_json_line(
                '{"event":"result","result":{"status":"SUCCESS","response":"abc"}}'
            )
            self.assertEqual(kind2, "result")
            self.assertEqual(val2, "abc")


class TestPtyManagerUnit(unittest.TestCase):
    def test_pty_clean_exit_zero_and_kill_no_zombies(self) -> None:
        pty_mod = _import_core("pty_manager")

        async def run_pty_checks() -> None:
            loop = asyncio.get_running_loop()
            # 1. Clean exit 0 test (verifies waitpid bugfix: no ChildProcessError)
            s_ok = pty_mod.PTYSession(
                session_id="unit-ok",
                title="True",
                preset="custom",
                argv=["/bin/true"],
                cwd="/tmp",
                as_user=None,
            )
            s_ok.start(loop)
            pid_ok = s_ok.pid
            self.assertIsNotNone(pid_ok)
            for _ in range(100):
                if not s_ok.alive:
                    break
                await asyncio.sleep(0.05)
            self.assertFalse(s_ok.alive)
            self.assertEqual(s_ok.exit_code, 0)
            with self.assertRaises(ChildProcessError):
                os.waitpid(pid_ok, os.WNOHANG)

            # 2. Kill running process leaves zero zombies
            s_sleep = pty_mod.PTYSession(
                session_id="unit-kill",
                title="Sleep",
                preset="custom",
                argv=["/bin/sleep", "30"],
                cwd="/tmp",
                as_user=None,
            )
            s_sleep.start(loop)
            pid_kill = s_sleep.pid
            self.assertIsNotNone(pid_kill)
            await asyncio.sleep(0.05)
            s_sleep.kill()
            self.assertFalse(s_sleep.alive)
            # Reaping must already be complete (or proc gone)
            with self.assertRaises(ChildProcessError):
                os.waitpid(pid_kill, os.WNOHANG)

        asyncio.run(run_pty_checks())


class TestCreativeBreadthUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.core = importlib.import_module("aza_core")
        self.cb = _import_core("creative_breadth")

    def test_formula_strict_inequality_ceiling_and_efficiency(self) -> None:
        # Strict inequality: p(x) == tau is pruned, NOT surviving
        m_eq = self.cb.compute_breadth_metrics([0.5, 0.25, 0.25], tau=0.25)
        self.assertEqual(m_eq["a_tau"], 1)
        self.assertEqual(m_eq["theoretical_ceiling"], 4)
        self.assertEqual(m_eq["effective_ceiling"], 3)
        self.assertAlmostEqual(m_eq["breadth_efficiency"], round(1 / 3, 4), places=4)
        self.assertEqual(m_eq["regime"], "mode_collapse")

        # Strict inequality with 0.2 boundary
        m_2 = self.cb.compute_breadth_metrics([0.4, 0.3, 0.2, 0.1], tau=0.2)
        self.assertEqual(m_2["a_tau"], 2)
        self.assertEqual(m_2["theoretical_ceiling"], 5)
        self.assertEqual(m_2["effective_ceiling"], 4)
        self.assertAlmostEqual(m_2["breadth_efficiency"], 0.5, places=4)

        # Decimal exactness for theoretical_ceiling = floor(1 / tau)
        for tau_val, expected_ceil in [(0.1, 10), (0.2, 5), (0.25, 4), (0.15, 6), (0.33, 3)]:
            m_ceil = self.cb.compute_breadth_metrics([1.0], tau=tau_val)
            self.assertEqual(
                m_ceil["theoretical_ceiling"],
                expected_ceil,
                f"Decimal ceiling mismatch for tau={tau_val}",
            )
            self.assertLess(m_ceil["a_tau"], 1.0 / tau_val)

    def test_entropy_layer_cake_and_regimes(self) -> None:
        # Shannon entropy checks
        m_half = self.cb.compute_breadth_metrics([0.5, 0.5], tau=0.15)
        self.assertAlmostEqual(m_half["shannon_entropy"], 1.0, places=9)
        self.assertAlmostEqual(m_half["layer_cake_entropy"], 1.0, places=9)
        self.assertLess(m_half["entropy_residual"], 1e-9)

        m_det = self.cb.compute_breadth_metrics([1.0, 0.0], tau=0.15)
        self.assertAlmostEqual(m_det["shannon_entropy"], 0.0, places=9)
        self.assertAlmostEqual(m_det["layer_cake_entropy"], 0.0, places=9)
        self.assertLess(m_det["entropy_residual"], 1e-9)

        m_u8 = self.cb.compute_breadth_metrics([1.0] * 8, tau=0.10)
        self.assertAlmostEqual(m_u8["shannon_entropy"], 3.0, places=9)
        self.assertAlmostEqual(m_u8["normalized_entropy"], 1.0, places=9)
        self.assertAlmostEqual(m_u8["perplexity"], 8.0, places=9)
        self.assertLess(m_u8["entropy_residual"], 1e-9)

        # Layer-cake identity across diverse distributions
        for dist in ([0.85, 0.08, 0.07], [0.32, 0.28, 0.24, 0.16], [1.0], [0.0, 0.0, 0.0], []):
            m = self.cb.compute_breadth_metrics(dist, tau=0.15)
            lc = self.cb.layer_cake_entropy(dist)
            self.assertAlmostEqual(lc, m["shannon_entropy"], places=9)
            self.assertAlmostEqual(m["layer_cake_entropy"], m["shannon_entropy"], places=9)
            self.assertLess(m["entropy_residual"], 1e-9)

        # Regimes & Poetic three-regime diagnostics
        m_mc = self.cb.compute_breadth_metrics([0.85, 0.08, 0.07], tau=0.15)
        self.assertEqual(m_mc["a_tau"], 1)
        self.assertEqual(m_mc["regime"], "mode_collapse")
        self.assertEqual(m_mc["regime_label"], "Mode Collapse")
        self.assertEqual(m_mc["poetic_regime"], "cliche_locked")

        m_opt = self.cb.compute_breadth_metrics([0.32, 0.28, 0.24, 0.16], tau=0.15)
        self.assertEqual(m_opt["a_tau"], 4)
        self.assertEqual(m_opt["regime"], "optimal_breadth")
        self.assertEqual(m_opt["regime_label"], "Optimal Breadth")
        self.assertEqual(m_opt["poetic_regime"], "poetic_polysemy")

        m_emg = self.cb.compute_breadth_metrics([0.45, 0.40, 0.15], tau=0.15)
        self.assertEqual(m_emg["a_tau"], 2)
        self.assertEqual(m_emg["regime"], "optimal_breadth")
        self.assertEqual(m_emg["poetic_regime"], "emerging_polysemy")

        m_wide = self.cb.compute_breadth_metrics([1.0] * 16, tau=0.05)
        self.assertEqual(m_wide["a_tau"], 16)
        self.assertEqual(m_wide["regime"], "optimal_breadth")
        self.assertEqual(m_wide["poetic_regime"], "wide_dispersion")

        m_nf = self.cb.compute_breadth_metrics([0.10] * 10, tau=0.15)
        self.assertEqual(m_nf["a_tau"], 0)
        self.assertEqual(m_nf["regime"], "noise_floor_zero")
        self.assertEqual(m_nf["regime_label"], "Noise Floor")
        self.assertEqual(m_nf["poetic_regime"], "incoherent_noise")

    def test_poetic_leap_crossover_and_logits(self) -> None:
        weights = [0.50, 0.30, 0.12, 0.06, 0.02]
        leap_0 = self.cb.compute_poetic_leap(weights, 0)
        self.assertEqual(leap_0["poetic_leap"], 0)
        self.assertEqual(leap_0["leap_zone"], "cliche_rail")

        leap_mid = self.cb.compute_poetic_leap(weights, 2)
        self.assertEqual(leap_mid["poetic_leap"], 2)
        self.assertEqual(leap_mid["leap_zone"], "sweet_spot_turn")

        leap_far = self.cb.compute_poetic_leap(weights, 4)
        self.assertEqual(leap_far["poetic_leap"], 4)
        self.assertEqual(leap_far["leap_zone"], "far_leap")

        for bad_idx in (-1, 5, True, "0"):
            with self.assertRaises(self.core.BadRequestError):
                self.cb.compute_poetic_leap(weights, bad_idx)
        with self.assertRaises(self.core.BadRequestError):
            self.cb.compute_poetic_leap([], 0)

        # Fast-Map Crossover Curve
        before = [1.0] * 10
        after = [0.45, 0.35, 0.05, 0.05, 0.02, 0.02, 0.02, 0.02, 0.01, 0.01]
        cross = self.cb.compute_crossover_curve(before, after)
        self.assertTrue(cross["crossover_detected"])
        self.assertIsNotNone(cross["crossover_tau"])
        low_deltas = [
            d for t, d in zip(cross["tau_grid"], cross["delta_curve"]) if t <= 0.25
        ]
        self.assertGreater(max(low_deltas), 0)

        empty_cross = self.cb.compute_crossover_curve([], [])
        self.assertFalse(empty_cross["crossover_detected"])
        self.assertIsNone(empty_cross["crossover_tau"])
        self.assertTrue(all(v == 0 for v in empty_cross["delta_curve"]))

        # Log-space exact A_tau vs probability-space compute_breadth_metrics
        logits = [3.0, 2.0, 1.0, 0.0, -2.0]
        taus = [0.05, 0.15, 0.25, 0.45]
        ls_multi = self.cb.accessible_volume_from_logits(logits, taus)
        self.assertEqual(len(ls_multi["counts"]), len(taus))
        self.assertEqual(ls_multi["a_tau"], ls_multi["counts"])
        max_l = max(logits)
        exp_w = [math.exp(l - max_l) for l in logits]
        for tau_val, count in zip(taus, ls_multi["counts"]):
            self.assertEqual(count, self.cb.compute_breadth_metrics(exp_w, tau_val)["a_tau"])

        ls_single = self.cb.accessible_volume_from_logits(logits, 0.15)
        self.assertIsInstance(ls_single["a_tau"], int)
        self.assertEqual(ls_single["a_tau"], self.cb.compute_breadth_metrics(exp_w, 0.15)["a_tau"])

        # Numerical stability with large logits
        ls_big = self.cb.accessible_volume_from_logits([1000.0, 999.0, 997.0], 0.25)
        self.assertEqual(ls_big["a_tau"], 2)

        # Empty logits handled cleanly
        ls_empty = self.cb.accessible_volume_from_logits([], [0.1, 0.2])
        self.assertIsNone(ls_empty["log_z"])
        self.assertIsNone(ls_empty["max_logit"])
        self.assertEqual(ls_empty["counts"], [0, 0])

    def test_validation_and_math_edge_cases(self) -> None:
        for empty_or_zero in ([], [0.0, 0.0, 0.0]):
            m = self.cb.compute_breadth_metrics(empty_or_zero, tau=0.15)
            self.assertEqual(m["a_tau"], 0)
            self.assertEqual(m["shannon_entropy"], 0.0)
            self.assertEqual(m["breadth_efficiency"], 0.0)
            self.assertEqual(m["regime"], "noise_floor_zero")

        # Invalid weights
        for bad_w in (-0.1, True, False, None, "abc", float("nan"), float("inf")):
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject weight {bad_w!r}"):
                self.cb.validate_weight(bad_w)
            if bad_w is not None:
                with self.assertRaises(self.core.BadRequestError):
                    self.cb.compute_breadth_metrics([0.5, bad_w], tau=0.15)  # type: ignore[list-item]

        # validate_tau strict (0, 1)
        for bad_tau in (0.0, -0.1, 1.0, 1.5, True, False, None, "bad", float("nan"), float("inf")):
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject tau {bad_tau!r}"):
                self.cb.validate_tau(bad_tau)

        # validate_k integer [2, 12]
        for bad_k in (1, 13, 0, -2, True, False, None, 3.5, "5.5"):
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject k {bad_k!r}"):
                self.cb.validate_k(bad_k)
        self.assertEqual(self.cb.validate_k(5), 5)

        # compute_breadth_metrics boundary tau safety (no ZeroDivisionError)
        m_tiny = self.cb.compute_breadth_metrics([0.6, 0.4], tau=1e-12)
        self.assertEqual(m_tiny["a_tau"], 2)
        self.assertGreater(m_tiny["theoretical_ceiling"], 1)

        m_zero_tau = self.cb.compute_breadth_metrics([0.6, 0.4], tau=0.0)
        self.assertEqual(m_zero_tau["a_tau"], 2)
        self.assertEqual(m_zero_tau["theoretical_ceiling"], 2)

        m_one_tau = self.cb.compute_breadth_metrics([1.0], tau=1.0)
        self.assertEqual(m_one_tau["a_tau"], 0)
        self.assertEqual(m_one_tau["theoretical_ceiling"], 0)
        self.assertEqual(m_one_tau["regime"], "noise_floor_zero")

        # Overflow-safe normalization on huge finite weights (e.g. [1e308, 1e308])
        m_huge = self.cb.compute_breadth_metrics([1e308, 1e308], tau=0.25)
        self.assertEqual(m_huge["probabilities"], [0.5, 0.5])
        self.assertEqual(m_huge["a_tau"], 2)
        self.assertEqual(m_huge["regime"], "optimal_breadth")

        ev_huge = self.cb.evaluate_candidates(
            [
                {"id": "a", "raw_weight": 1e308, "text": ""},
                {"id": "b", "raw_weight": 1e308, "text": ""},
            ],
            tau=0.25,
        )
        self.assertEqual(ev_huge["metrics"]["probabilities"], [0.5, 0.5])
        self.assertEqual(ev_huge["metrics"]["a_tau"], 2)
        self.assertEqual(ev_huge["metrics"]["regime"], "optimal_breadth")

    def test_deduplication_weight_precedence_and_evaluate(self) -> None:
        # Identical & near-duplicate texts collapse while keeping highest quality
        cands = [
            {"id": "c1", "title": "A", "text": "Silicon whispers in pocket Linux zram dark night", "quality": 0.60},
            {"id": "c2", "title": "A clone", "text": "Silicon whispers in pocket Linux zram dark night!", "quality": 0.90},
            {"id": "c3", "title": "B", "text": "Cgroup cage memory clamp limits daemon burst safely", "quality": 0.80},
        ]
        deduped, removed = self.cb.deduplicate_candidates(cands)
        self.assertGreaterEqual(removed, 1)
        self.assertEqual(len(deduped), 2)
        kept_ids = {c["id"] for c in deduped}
        self.assertIn("c2", kept_ids)
        self.assertIn("c3", kept_ids)

        # Empty-text guard: textless weighted items must NOT be merged
        textless = [
            {"id": "w1", "weight": 0.6, "text": ""},
            {"id": "w2", "weight": 0.4, "text": ""},
        ]
        dedup_tl, removed_tl = self.cb.deduplicate_candidates(textless)
        self.assertEqual(removed_tl, 0)
        self.assertEqual(len(dedup_tl), 2)

        # Weight precedence: raw_weight > weight > score > p
        res_prec = self.cb.evaluate_candidates(
            candidates=[
                {"id": "a", "raw_weight": 0.8, "weight": 0.1, "score": 0.1, "p": 0.1, "text": ""},
                {"id": "b", "weight": 0.2, "score": 0.9, "p": 0.9, "text": ""},
            ],
            tau=0.25,
            deduplicate=False,
        )
        self.assertEqual(res_prec["candidates"][0]["id"], "a")
        self.assertAlmostEqual(res_prec["candidates"][0]["p"], 0.8, places=6)
        self.assertEqual(res_prec["metrics"]["probabilities"], [c["p"] for c in res_prec["candidates"]])

        # chosen_index references input order before descending sort
        res_leap = self.cb.evaluate_candidates(
            candidates=[
                {"id": "low", "weight": 0.1, "text": ""},
                {"id": "high", "weight": 0.6, "text": ""},
                {"id": "mid", "weight": 0.3, "text": ""},
            ],
            tau=0.15,
            deduplicate=False,
            chosen_index=2,  # "mid"
        )
        self.assertEqual(res_leap["candidates"][0]["id"], "high")
        self.assertIsNotNone(res_leap["n400_leap"])
        self.assertEqual(res_leap["n400_leap"]["chosen_id"], "mid")
        self.assertEqual(res_leap["n400_leap"]["input_index"], 2)
        self.assertEqual(res_leap["n400_leap"]["poetic_leap"], 1)

        # Logits path in evaluate_candidates
        res_logits = self.cb.evaluate_candidates(logits=[2.0, 1.0, 0.0], tau=0.20)
        self.assertEqual(len(res_logits["candidates"]), 3)
        self.assertEqual(res_logits["metrics"]["a_tau"], 2)

    def test_local_generator_and_synthesis(self) -> None:
        for lens in ("companion", "poet", "alchemist", "demoscene", "storyteller"):
            c1 = self.cb.generate_local_candidates("Pocket Linux zram", lens=lens, k=5)
            c2 = self.cb.generate_local_candidates("Pocket Linux zram", lens=lens, k=5)
            self.assertEqual(len(c1), 5)
            self.assertEqual(c1, c2, f"Local generator must be deterministic for lens={lens}")
            ev = self.cb.evaluate_candidates(c1, tau=0.15, seed_prompt="Pocket Linux zram", lens=lens)
            self.assertEqual(ev["dedup_removed"], 0, f"Generated branches collided for lens={lens}")
            self.assertGreaterEqual(len(ev["survivors"]), 1)

        ev_poet = self.cb.evaluate_candidates(
            self.cb.generate_local_candidates("Moonlit kernel telemetry", lens="poet", k=5),
            tau=0.15,
            seed_prompt="Moonlit kernel telemetry",
            lens="poet",
        )
        synth = self.cb.synthesize_local("Moonlit kernel telemetry", ev_poet["survivors"], lens="poet")
        self.assertTrue(synth.get("title"))
        self.assertTrue(synth.get("text"))
        self.assertEqual(len(synth.get("used_ids", [])), len(ev_poet["survivors"]))

        # Survivor-only enforcement: 0 survivors -> BadRequestError
        with self.assertRaises(self.core.BadRequestError):
            self.cb.synthesize_local("Empty survivors", [], lens="poet")

    def test_kloster_kernels_and_exact_layer_cake_integral(self) -> None:
        def direct_phi(kernel: str, u: float) -> float:
            if u <= 0.0 or u >= 1.0:
                return 0.0
            if kernel == "shannon":
                return -u * math.log2(u)
            if kernel == "gini":
                return u * (1.0 - u)
            if kernel == "sqrt":
                return math.sqrt(u) - u
            if kernel == "sharp":
                return u * (1.0 - u * u)
            raise AssertionError(kernel)

        def independent_step_integral(weights: list[float], kernel: str) -> float:
            total = sum(weights)
            if total <= 0.0:
                return 0.0
            probs = [w / total for w in weights]
            bps = sorted({p for p in probs if p > 0.0})
            prev = 0.0
            acc = 0.0
            for b in bps:
                a_j = sum(1 for p in probs if p >= b)
                cur = direct_phi(kernel, b)
                acc += a_j * (cur - prev)
                prev = cur
            return max(0.0, acc)

        self.assertEqual(tuple(self.cb.KLOSTER_KERNELS), ("shannon", "gini", "sqrt", "sharp"))

        distributions = [
            [],
            [0.0, 0.0],
            [1.0],
            [1.0, 0.0, 0.0],
            [2.0, 2.0],
            [0.5, 0.5],
            [0.25, 0.25, 0.25, 0.25],
            [1.0] * 8,
            [0.85, 0.08, 0.07],
            [0.72, 0.14, 0.08, 0.06],
            [0.40, 0.40, 0.10, 0.10],
            [0.50, 0.25, 0.25],
        ]

        for dist in distributions:
            for kernel in ("shannon", "gini", "sqrt", "sharp"):
                k_val = self.cb.kloster_functional(dist, phi_name=kernel)
                lc_val = self.cb.kloster_layer_cake_integral(dist, phi_name=kernel)
                step_val = independent_step_integral(dist, kernel)
                self.assertIsInstance(k_val, float)
                self.assertIsInstance(lc_val, float)
                self.assertLess(
                    abs(k_val - lc_val),
                    1e-12,
                    f"Layer-cake residual too large for kernel={kernel}, dist={dist}: {k_val} vs {lc_val}",
                )
                self.assertLess(
                    abs(lc_val - step_val),
                    1e-12,
                    f"Direct step-integral mismatch for kernel={kernel}, dist={dist}: {lc_val} vs {step_val}",
                )

            # Unnormalized [2.0, 2.0] equals [0.5, 0.5]; zero/empty/deterministic equal 0.0
            if dist in ([], [0.0, 0.0], [1.0], [1.0, 0.0, 0.0]):
                for kernel in ("shannon", "gini", "sqrt", "sharp"):
                    self.assertEqual(self.cb.kloster_functional(dist, phi_name=kernel), 0.0)
                    self.assertEqual(self.cb.kloster_layer_cake_integral(dist, phi_name=kernel), 0.0)

            # Shannon recovers H(p) and Gini recovers 1 - sum(p^2)
            m = self.cb.compute_breadth_metrics(dist, tau=0.15)
            probs = m["probabilities"]
            expected_gini = (1.0 - sum(p * p for p in probs)) if any(p > 0.0 for p in probs) else 0.0
            self.assertAlmostEqual(self.cb.kloster_functional(dist, "shannon"), m["shannon_entropy"], places=12)
            self.assertAlmostEqual(self.cb.kloster_functional(dist, "gini"), expected_gini, places=12)

        # Unnormalized invariance and uniform max checks
        for kernel in ("shannon", "gini", "sqrt", "sharp"):
            self.assertAlmostEqual(
                self.cb.kloster_functional([2.0, 2.0], kernel),
                self.cb.kloster_functional([0.5, 0.5], kernel),
                places=12,
            )
        self.assertAlmostEqual(self.cb.kloster_functional([1.0] * 4, "shannon"), 2.0, places=12)
        self.assertAlmostEqual(self.cb.kloster_functional([1.0] * 4, "gini"), 0.75, places=12)
        self.assertAlmostEqual(self.cb.kloster_functional([1.0] * 4, "sqrt"), 1.0, places=12)
        self.assertAlmostEqual(self.cb.kloster_functional([1.0] * 4, "sharp"), 1.0 - 1.0 / 16.0, places=12)

    def test_validate_phi_and_autonomy_gate_and_evaluate_kloster(self) -> None:
        # validate_phi defaults, case-insensitivity, and error rejection
        self.assertEqual(self.cb.validate_phi(None), "shannon")
        self.assertEqual(self.cb.validate_phi(""), "shannon")
        self.assertEqual(self.cb.validate_phi("   "), "shannon")
        self.assertEqual(self.cb.validate_phi("SHANNON"), "shannon")
        self.assertEqual(self.cb.validate_phi(" Gini "), "gini")
        self.assertEqual(self.cb.validate_phi("Sqrt"), "sqrt")
        self.assertEqual(self.cb.validate_phi("SHARP"), "sharp")

        for bad_phi in ("tsallis", "renyi", 123, True, False, "shannon\x00"):
            with self.assertRaises(self.core.BadRequestError, msg=f"Should reject phi={bad_phi!r}"):
                self.cb.validate_phi(bad_phi)

        # Decision 1: "act"
        act_single = self.cb.evaluate_autonomy_gate([1.0], tau=0.15, phi_name="shannon")
        self.assertEqual(act_single["decision"], "act")
        self.assertEqual(act_single["readiness_pct"], 100.0)
        self.assertEqual(act_single["a_tau"], 1)

        act_sharp = self.cb.evaluate_autonomy_gate([0.85, 0.08, 0.07], tau=0.15, phi_name="shannon")
        self.assertEqual(act_sharp["decision"], "act")
        self.assertTrue(0.0 <= act_sharp["readiness_pct"] <= 100.0)
        self.assertTrue(act_sharp["rationale"])

        # Decision 2: "explore"
        explore_gate = self.cb.evaluate_autonomy_gate([0.32, 0.28, 0.24, 0.16], tau=0.15, phi_name="shannon")
        self.assertEqual(explore_gate["decision"], "explore")
        self.assertEqual(explore_gate["a_tau"], 4)
        self.assertTrue(10.0 <= explore_gate["readiness_pct"] <= 90.0)

        # Decision 3: "recalibrate" (empty/zero, a_tau == 0, diffuse tail a_tau == 1, near-uniform a_tau >= 5)
        for rec_probs, rec_tau in (
            ([], 0.15),
            ([0.0, 0.0], 0.15),
            ([0.10] * 10, 0.15),
            ([0.30, 0.24, 0.19, 0.15, 0.12], 0.25),
            ([0.20] * 5, 0.15),
        ):
            g_rec = self.cb.evaluate_autonomy_gate(rec_probs, tau=rec_tau, phi_name="shannon")
            self.assertEqual(g_rec["decision"], "recalibrate", f"Expected recalibrate for {rec_probs} tau={rec_tau}")
            self.assertTrue(0.0 <= g_rec["readiness_pct"] <= 100.0)

        # tau sensitivity on same probabilities
        probs_tau = [0.65, 0.20, 0.10, 0.05]
        g_low_tau = self.cb.evaluate_autonomy_gate(probs_tau, tau=0.15, phi_name="shannon")
        g_high_tau = self.cb.evaluate_autonomy_gate(probs_tau, tau=0.30, phi_name="shannon")
        self.assertEqual(g_low_tau["a_tau"], 2)
        self.assertEqual(g_low_tau["decision"], "explore")
        self.assertEqual(g_high_tau["a_tau"], 1)
        self.assertEqual(g_high_tau["decision"], "act")

        # phi_name kernel sensitivity: same probs & tau produce different normalized values and decisions
        p_sens1 = [0.72, 0.14, 0.08, 0.06]
        self.assertEqual(self.cb.evaluate_autonomy_gate(p_sens1, tau=0.15, phi_name="shannon")["decision"], "act")
        self.assertEqual(self.cb.evaluate_autonomy_gate(p_sens1, tau=0.15, phi_name="gini")["decision"], "act")
        self.assertEqual(self.cb.evaluate_autonomy_gate(p_sens1, tau=0.15, phi_name="sharp")["decision"], "act")
        self.assertEqual(self.cb.evaluate_autonomy_gate(p_sens1, tau=0.15, phi_name="sqrt")["decision"], "recalibrate")

        p_sens2 = [0.75, 0.18, 0.04, 0.03]
        g_gini = self.cb.evaluate_autonomy_gate(p_sens2, tau=0.15, phi_name="gini")
        g_sqrt = self.cb.evaluate_autonomy_gate(p_sens2, tau=0.15, phi_name="sqrt")
        self.assertEqual(g_gini["decision"], "act")
        self.assertEqual(g_sqrt["decision"], "explore")
        self.assertNotEqual(g_gini["kloster_normalized"], g_sqrt["kloster_normalized"])

        # evaluate_candidates includes "kloster" on non-empty and empty inputs while preserving existing keys
        ev = self.cb.evaluate_candidates(
            [
                {"id": "a", "weight": 0.40, "text": ""},
                {"id": "b", "weight": 0.30, "text": ""},
                {"id": "c", "weight": 0.20, "text": ""},
                {"id": "d", "weight": 0.10, "text": ""},
            ],
            tau=0.15,
            deduplicate=False,
            phi_name="gini",
        )
        for existing_key in ("metrics", "crossover", "candidates", "survivors", "pruned", "dedup_removed", "n400_leap"):
            self.assertIn(existing_key, ev)
        self.assertIn("kloster", ev)
        kl = ev["kloster"]
        self.assertEqual(kl["phi"], "gini")
        self.assertLess(kl["residual"], 1e-12)
        self.assertAlmostEqual(kl["value"], kl["kernels"]["gini"], places=12)
        self.assertEqual(set(kl["kernels"].keys()), {"shannon", "gini", "sqrt", "sharp"})
        self.assertEqual(kl["autonomy"]["phi_kernel"], "gini")
        self.assertIn(kl["autonomy"]["decision"], ("act", "explore", "recalibrate"))

        ev_empty = self.cb.evaluate_candidates([], tau=0.15, phi_name="sharp")
        self.assertIn("kloster", ev_empty)
        self.assertEqual(ev_empty["kloster"]["phi"], "sharp")
        self.assertEqual(ev_empty["kloster"]["value"], 0.0)
        self.assertEqual(ev_empty["kloster"]["layer_cake_value"], 0.0)
        self.assertEqual(ev_empty["kloster"]["residual"], 0.0)
        self.assertEqual(ev_empty["kloster"]["autonomy"]["decision"], "recalibrate")
        self.assertEqual(ev_empty["kloster"]["autonomy"]["readiness_pct"], 0.0)

    def test_solve_bandpass_kkt_regimes_invariants_and_validation(self) -> None:
        solve = self.cb.solve_bandpass_kkt

        # 1. Empty logits edge case
        empty_res = solve([], alpha=2.0, lam=0.80, tau_max=0.25, tau_min_rho=0.08, phi_name="gini")
        self.assertEqual(empty_res["p_star"], [])
        self.assertEqual(empty_res["p_softmax"], [])
        self.assertEqual(empty_res["a0"], 0)
        self.assertEqual(empty_res["k_band"], 0.0)
        self.assertEqual(empty_res["k_band_sm"], 0.0)
        self.assertEqual(empty_res["safe_tau_max"], 0.25)
        self.assertEqual(empty_res["kloster"]["phi"], "gini")
        self.assertEqual(empty_res["kloster"]["value"], 0.0)
        self.assertEqual(empty_res["kloster"]["residual"], 0.0)

        # 2. Single-logit edge case
        one_res = solve([3.5], alpha=2.0, lam=0.80, tau_max=0.25, phi_name="shannon")
        self.assertEqual(one_res["p_star"], [1.0])
        self.assertEqual(one_res["p_softmax"], [1.0])
        self.assertEqual(one_res["safe_tau_max"], 1.0)
        self.assertEqual(one_res["a0"], 1)
        self.assertEqual(one_res["a_tau_min_star"], 1)
        self.assertEqual(one_res["k_band"], 0.0)
        self.assertEqual(one_res["kloster"]["residual"], 0.0)

        # 3. Simplex normalization, non-negativity, upper cap, sparsity, and unsorted scatter-back
        logits_desc = [4.2, 3.6, 3.1, 2.7, 2.2, 1.8, 1.2, 0.5, -0.4, -1.5, -2.8, -4.0]
        bp = solve(logits_desc, alpha=2.0, lam=0.80, tau_max=0.25, tau_min_rho=0.08, phi_name="shannon")
        p_star = bp["p_star"]
        p_sm = bp["p_softmax"]
        self.assertEqual(len(p_star), len(logits_desc))
        self.assertLess(abs(sum(p_star) - 1.0), 1e-9)
        self.assertTrue(all(0.0 <= p <= bp["safe_tau_max"] + 1e-9 for p in p_star))
        self.assertLessEqual(bp["a0"], len(logits_desc))
        a0_sm = sum(1 for p in p_sm if p > 1e-7)
        self.assertLessEqual(bp["a0"], a0_sm)
        self.assertGreaterEqual(bp["tail_leak_sm"], 0.0)
        self.assertLess(bp["kloster"]["residual"], 1e-12)

        # Unsorted scatter-back fidelity
        perm = [5, 0, 9, 2, 11, 1, 7, 3, 10, 4, 8, 6]
        logits_perm = [logits_desc[i] for i in perm]
        bp_perm = solve(logits_perm, alpha=2.0, lam=0.80, tau_max=0.25, tau_min_rho=0.08, phi_name="shannon")
        for out_idx, orig_idx in enumerate(perm):
            self.assertAlmostEqual(bp_perm["p_star"][out_idx], p_star[orig_idx], places=12)
            self.assertAlmostEqual(bp_perm["p_softmax"][out_idx], p_sm[orig_idx], places=12)
        self.assertEqual(bp_perm["a0"], bp["a0"])
        self.assertAlmostEqual(bp_perm["k_band"], bp["k_band"], places=12)
        self.assertAlmostEqual(bp_perm["kloster"]["value"], bp["kloster"]["value"], places=12)

        # 4. Feasibility guard when tau_max < 1 / N
        logits_5 = [4.0, 3.0, 2.0, 1.0, 0.0]
        bp_guard = solve(logits_5, alpha=2.0, lam=0.80, tau_max=0.05)
        self.assertGreaterEqual(bp_guard["safe_tau_max"], 1.0 / len(logits_5))
        self.assertLess(abs(sum(bp_guard["p_star"]) - 1.0), 1e-9)
        self.assertTrue(all(0.0 <= p <= bp_guard["safe_tau_max"] + 1e-9 for p in bp_guard["p_star"]))

        # 5. Regime A: lam -> 0.0 water-filling with exact ties
        bp_wf = solve([5.0, 5.0, 2.0, 1.0, 0.0, -1.0], alpha=2.0, lam=0.0, tau_max=0.30)
        self.assertLess(abs(sum(bp_wf["p_star"]) - 1.0), 1e-9)
        self.assertAlmostEqual(bp_wf["p_star"][0], 0.30, places=9)
        self.assertAlmostEqual(bp_wf["p_star"][1], 0.30, places=9)
        self.assertAlmostEqual(bp_wf["p_star"][2], 0.30, places=9)
        self.assertAlmostEqual(bp_wf["p_star"][3], 0.10, places=9)
        self.assertAlmostEqual(bp_wf["p_star"][4], 0.0, places=9)

        bp_tie = solve([5.0, 5.0, 5.0, 1.0], alpha=2.0, lam=0.0, tau_max=0.40)
        self.assertLess(abs(sum(bp_tie["p_star"]) - 1.0), 1e-9)
        self.assertAlmostEqual(bp_tie["p_star"][0], 1.0 / 3.0, places=9)
        self.assertAlmostEqual(bp_tie["p_star"][1], 1.0 / 3.0, places=9)
        self.assertAlmostEqual(bp_tie["p_star"][2], 1.0 / 3.0, places=9)

        # 6. Regime B: alpha -> 1.0 continuous capped-softmax limit (no ZeroDivisionError)
        bp_a1 = solve(logits_desc, alpha=1.0, lam=0.80, tau_max=0.25)
        bp_a_near = solve(logits_desc, alpha=1.0005, lam=0.80, tau_max=0.25)
        self.assertLess(abs(sum(bp_a1["p_star"]) - 1.0), 1e-9)
        self.assertTrue(all(0.0 <= p <= bp_a1["safe_tau_max"] + 1e-9 for p in bp_a1["p_star"]))
        max_diff = max(abs(a - b) for a, b in zip(bp_a1["p_star"], bp_a_near["p_star"]))
        self.assertLess(max_diff, 1e-2)
        expected_kband_a1 = sum(-min(p, bp_a1["safe_tau_max"]) * math.log(min(p, bp_a1["safe_tau_max"])) for p in bp_a1["p_star"] if p > 0.0)
        self.assertAlmostEqual(bp_a1["k_band"], expected_kband_a1, places=12)

        # 7. Exact layer-cake K_band formula for alpha > 1 & Kloster residual < 1e-12 across all 4 kernels
        for kernel in ("shannon", "gini", "sqrt", "sharp"):
            bp_k = solve(logits_desc, alpha=2.25, lam=0.90, tau_max=0.30, phi_name=kernel)
            u_vals = [min(p, bp_k["safe_tau_max"]) for p in bp_k["p_star"] if p > 0.0]
            expected_kb = sum((u - (u ** 2.25)) / 1.25 for u in u_vals)
            self.assertAlmostEqual(bp_k["k_band"], expected_kb, places=12)
            self.assertEqual(bp_k["kloster"]["phi"], kernel)
            self.assertLess(bp_k["kloster"]["residual"], 1e-12)

        # 8. Extreme logit spans remain numerically finite and simplex-feasible
        for extreme in (
            [1000.0, 999.0, 0.0, -1000.0],
            [-500.0, -501.0, -502.0, -503.0],
            [0.0] * 8,
        ):
            bp_ext = solve(extreme, alpha=2.0, lam=0.80, tau_max=0.35)
            self.assertLess(abs(sum(bp_ext["p_star"]) - 1.0), 1e-9)
            self.assertTrue(all(math.isfinite(p) and 0.0 <= p <= bp_ext["safe_tau_max"] + 1e-9 for p in bp_ext["p_star"]))

        # 9. Monotonicity: lowering tau_max increases/preserves support a0; increasing lam widens support/entropy
        bp_hi_cap = solve(logits_desc, alpha=2.0, lam=0.80, tau_max=0.50)
        bp_mid_cap = solve(logits_desc, alpha=2.0, lam=0.80, tau_max=0.25)
        bp_lo_cap = solve(logits_desc, alpha=2.0, lam=0.80, tau_max=0.15)
        self.assertLessEqual(bp_hi_cap["a0"], bp_mid_cap["a0"])
        self.assertLessEqual(bp_mid_cap["a0"], bp_lo_cap["a0"])

        bp_lo_lam = solve(logits_desc, alpha=2.0, lam=0.20, tau_max=0.30)
        bp_hi_lam = solve(logits_desc, alpha=2.0, lam=2.50, tau_max=0.30)
        self.assertLessEqual(bp_lo_lam["a0"], bp_hi_lam["a0"])
        self.assertLess(bp_lo_lam["kloster"]["value"], bp_hi_lam["kloster"]["value"])

        # 10. Validation errors -> BadRequestError
        for bad_call in (
            lambda: solve("not-a-list"),  # type: ignore[arg-type]
            lambda: solve([0.1] * 10_001),
            lambda: solve([1.0, True]),
            lambda: solve([1.0, None]),
            lambda: solve([1.0, float("nan")]),
            lambda: solve([1.0, float("inf")]),
            lambda: solve([1.0, "bad"]),
            lambda: solve([3.0, 2.0], alpha=0.9),
            lambda: solve([3.0, 2.0], alpha=10.5),
            lambda: solve([3.0, 2.0], lam=-0.1),
            lambda: solve([3.0, 2.0], lam=21.0),
            lambda: solve([3.0, 2.0], tau_max=0.0),
            lambda: solve([3.0, 2.0], tau_max=1.1),
            lambda: solve([3.0, 2.0], tau_min_rho=-0.01),
            lambda: solve([3.0, 2.0], tau_min_rho=1.0),
            lambda: solve([3.0, 2.0], phi_name="renyi"),
        ):
            with self.assertRaises(self.core.BadRequestError):
                bad_call()


class TestResonanceUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.core = importlib.import_module("aza_core")
        self.res = _import_core("resonance")

    def test_lexical_and_phonetic_helpers(self) -> None:
        self.assertEqual(self.res.clean_alpha("Velverings!"), "velverings")
        self.assertEqual(self.res.clean_alpha("'Stone,'"), "stone")
        self.assertEqual(self.res.segment_subwords(""), ["—"])
        self.assertEqual(self.res.segment_subwords("the"), ["the"])
        self.assertEqual(self.res.segment_subwords("velverings"), ["vel", "ver", "ings"])
        self.assertEqual(self.res.segment_subwords("hushbound"), ["hush", "bound"])
        self.assertGreaterEqual(self.res.count_syllables("velverings"), 3)
        self.assertEqual(self.res.count_syllables("stone"), 1)
        self.assertEqual(self.res.rhyme_tail("velverings"), "ings")
        self.assertGreater(self.res.phonetic_texture("skirl", "stone"), self.res.phonetic_texture("a", ""))
        q = self.res.build_synthetic_zipf_logits(7.5, "novel", True, False, n=16)
        self.assertEqual(len(q), 16)
        self.assertTrue(all(q[i] >= q[i + 1] for i in range(len(q) - 1)))

    def test_presets_determinism_and_closed_loop_phases(self) -> None:
        self.assertEqual(set(self.res.RESONANCE_PRESETS.keys()), {"coined", "lyric", "nocturne", "prose"})

        results: dict[str, dict[str, Any]] = {}
        for key, preset in self.res.RESONANCE_PRESETS.items():
            r1 = self.res.analyze_poem_resonance(
                preset["text"],
                title=preset["title"],
                subtitle=preset["subtitle"],
                is_metered=preset["is_metered"],
            )
            r2 = self.res.analyze_poem_resonance(
                preset["text"],
                title=preset["title"],
                subtitle=preset["subtitle"],
                is_metered=preset["is_metered"],
            )
            self.assertEqual(r1, r2, f"Preset {key} analysis must be deterministic")
            self.assertGreater(r1["summary"]["total_tokens"], 0)
            self.assertLess(r1["summary"]["kloster"]["residual"], 1e-12)
            results[key] = r1

        coined = results["coined"]
        prose = results["prose"]

        # Coined preset detects the 4 invented words, triggers chill peaks, and beats prose baseline
        novel_cleans = {t["clean"] for t in coined["tokens"] if t["category"] == "novel"}
        self.assertTrue(
            {"velverings", "glimmeridge", "hushbound", "duskbell"}.issubset(novel_cleans),
            f"Expected coined novel words, got {novel_cleans}",
        )
        self.assertGreaterEqual(coined["summary"]["novel_words_count"], 4)
        self.assertGreaterEqual(coined["summary"]["chill_peaks_count"], 1)
        self.assertGreater(coined["summary"]["mean_resonance"], prose["summary"]["mean_resonance"])

        # Closed-loop emits both diverge & crystallize; closed_loop=False keeps all tokens in diverge
        self.assertGreater(coined["summary"]["phase_counts"]["diverge"], 0)
        self.assertGreater(coined["summary"]["phase_counts"]["crystallize"], 0)

        coined_open = self.res.analyze_poem_resonance(
            self.res.RESONANCE_PRESETS["coined"]["text"],
            is_metered=True,
            closed_loop=False,
        )
        self.assertEqual(coined_open["summary"]["phase_counts"]["crystallize"], 0)
        self.assertEqual(coined_open["summary"]["phase_counts"]["diverge"], coined_open["summary"]["total_tokens"])
        self.assertTrue(all(t["phase_mode"] == "diverge" for t in coined_open["tokens"]))

    def test_analyze_poem_resonance_validation(self) -> None:
        analyze = self.res.analyze_poem_resonance
        for bad_call in (
            lambda: analyze(""),
            lambda: analyze("   \n  \t "),
            lambda: analyze("hello\x00world"),
            lambda: analyze(123),  # type: ignore[arg-type]
            lambda: analyze("a" * (self.res.MAX_POEM_CHARS + 1)),
            lambda: analyze(" ".join(["word"] * (self.res.MAX_POEM_TOKENS + 1))),
            lambda: analyze("valid line", title="bad\x00title"),
            lambda: analyze("valid line", subtitle="bad\x00sub"),
            lambda: analyze("valid line", is_metered="true"),  # type: ignore[arg-type]
            lambda: analyze("valid line", closed_loop=0),  # type: ignore[arg-type]
            lambda: analyze("valid line", sweet_spot=0.5),
            lambda: analyze("valid line", sweet_spot=31.0),
            lambda: analyze("valid line", voice_gain=-0.1),
            lambda: analyze("valid line", voice_gain=2.5),
            lambda: analyze("valid line", alpha=0.9),
            lambda: analyze("valid line", lam=-0.1),
            lambda: analyze("valid line", tau_max=0.0),
            lambda: analyze("valid line", tau_min_rho=1.0),
            lambda: analyze("valid line", phi_name="bogus"),
            lambda: analyze("valid line", live_meter_multiplier=0.0),
        ):
            with self.assertRaises(self.core.BadRequestError):
                bad_call()

    def test_render_fingerprint_svg_and_escaping(self) -> None:
        render_svg = getattr(self.res, "render_fingerprint_svg", None)
        self.assertIsNotNone(render_svg, "aza_core.resonance must export render_fingerprint_svg")

        preset = self.res.RESONANCE_PRESETS["coined"]
        coined = self.res.analyze_poem_resonance(
            preset["text"],
            title=preset["title"],
            subtitle=preset["subtitle"],
            is_metered=preset["is_metered"],
        )

        # 1. Standard preset output: valid XML 1.0, 800x520 dark AMOLED SVG, required visual markers
        svg = render_svg(coined)
        self.assertIsInstance(svg, str)
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertEqual(root.attrib.get("width"), "800")
        self.assertEqual(root.attrib.get("height"), "520")
        self.assertEqual(root.attrib.get("viewBox"), "0 0 800 520")

        self.assertIn("POETIC FINGERPRINT", svg)
        self.assertIn("Coined-Word Ballad", svg)
        # Dark AMOLED background, gold chill peaks, dotted purple novel markers, bandpass cyan/slate
        self.assertTrue("#05080d" in svg.lower() or "#0b1220" in svg.lower())
        self.assertIn("#fbbf24", svg.lower())
        self.assertIn("#c084fc", svg.lower())
        self.assertIn("stroke-dasharray", svg)
        self.assertIn("#38bdf8", svg.lower())
        self.assertIn("#64748b", svg.lower())
        # Kloster & Autonomy Gate verdict + key metrics present
        verdict = coined["summary"]["kloster"]["autonomy"]["decision"].upper()
        self.assertIn(verdict, svg.upper())

        # 2. Strict XML/XSS escaping and XML 1.0 control-character stripping
        adversarial_title = 'Evil <script>alert("xss")</script> & \'single\' \x01\x07\x0b\x0c\x1f'
        adversarial_text = (
            'Line <svg onload="alert(1)"> & \'amp\'\x02\x08\x0e\x1f\n'
            "Second velverings line shines\n"
            "Third hushbound duskbell cadence"
        )
        adv_analysis = self.res.analyze_poem_resonance(
            adversarial_text,
            title=adversarial_title,
            subtitle="Sub <tag> & \"q\" 's'\x03\x1f",
            is_metered=True,
        )
        adv_svg = render_svg(adv_analysis, title=adversarial_title)
        # Must parse cleanly with ElementTree (no unescaped <, >, &, or illegal XML 1.0 control bytes)
        adv_root = ET.fromstring(adv_svg)
        self.assertTrue(adv_root.tag.endswith("svg"))
        self.assertNotIn("<script", adv_svg.lower())
        self.assertNotIn("<svg onload", adv_svg.lower())
        self.assertIn("&lt;script&gt;", adv_svg)
        self.assertIn("&amp;", adv_svg)
        for ctrl in ("\x01", "\x02", "\x03", "\x07", "\x08", "\x0b", "\x0c", "\x0e", "\x1f"):
            self.assertNotIn(ctrl, adv_svg)

        # 3. Error handling on invalid inputs -> BadRequestError
        for bad_call in (
            lambda: render_svg("not-a-dict"),  # type: ignore[arg-type]
            lambda: render_svg({}),
            lambda: render_svg({"tokens": [], "summary": {}}),
            lambda: render_svg({"tokens": coined["tokens"], "summary": "bad"}),
            lambda: render_svg(coined, title="bad\x00title"),
            lambda: render_svg(coined, title=123),  # type: ignore[arg-type]
        ):
            with self.assertRaises(self.core.BadRequestError):
                bad_call()


if __name__ == "__main__":
    unittest.main()
