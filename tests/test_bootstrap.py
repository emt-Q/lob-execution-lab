"""Block bootstrap used for the paired shortfall gaps."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "boot", ROOT / "scripts" / "09_block_bootstrap.py")
boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boot)


def test_block_one_matches_plain_standard_error():
    rng = np.random.default_rng(0)
    x = rng.normal(0, 1, 400)
    means = boot.block_bootstrap_means([x], 1, 4000, np.random.default_rng(1))
    assert abs(means.std() / (x.std(ddof=1) / np.sqrt(len(x))) - 1) < 0.08


def test_longer_blocks_widen_error_for_autocorrelated_gaps():
    rng = np.random.default_rng(2)
    e = rng.normal(0, 1, 600)
    x = np.zeros(600)
    for i in range(1, 600):                      # AR(1), phi = 0.8
        x[i] = 0.8 * x[i - 1] + e[i]
    r = np.random.default_rng(3)
    se1 = boot.block_bootstrap_means([x], 1, 3000, r).std()
    se25 = boot.block_bootstrap_means([x], 25, 3000, r).std()
    assert se25 > 1.8 * se1


def test_analyse_reports_each_gap_and_latency():
    rng = np.random.default_rng(4)
    rows = []
    for seg in ("a", "b"):
        for L in (0, 100):
            take = rng.normal(0.2, 1, 50)
            rows.append(pd.DataFrame({
                "segment": seg, "parent_id": np.arange(50), "latency_ms": L,
                "is_take": take, "is_adaptive": take - 0.3,
                "is_no_signal": take - 0.1}))
    res = boot.analyse(pd.concat(rows), n_boot=200)
    assert len(res) == 4
    assert np.allclose(res.query("gap == 'adaptive vs take'").mean_bps, 0.3)
    assert np.allclose(res.query("gap == 'forecast adds value'").mean_bps, 0.2)


def test_segment_t_uses_one_mean_per_segment():
    rows = []
    for seg, shift in (("a", 0.1), ("b", 0.3), ("c", 0.2)):
        take = np.linspace(-1, 1, 40)
        rows.append(pd.DataFrame({
            "segment": seg, "parent_id": np.arange(40), "latency_ms": 0,
            "is_take": take, "is_adaptive": take - shift, "is_no_signal": take}))
    res = boot.analyse(pd.concat(rows), n_boot=50)
    r = res.query("gap == 'adaptive vs take'").iloc[0]
    assert r.n_segments == 3
    assert np.isclose(r.segment_t, 0.2 / (0.1 / np.sqrt(3)))
