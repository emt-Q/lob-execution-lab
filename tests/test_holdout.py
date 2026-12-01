"""Pass/fail logic of the pre-registered holdout test."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "holdout", ROOT / "scripts" / "08_holdout_test.py")
holdout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(holdout)


def _per_parent(edge, noise=0.5, n=200, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for L in (0, 100):
        take = rng.normal(0.2, 1.0, n)
        rows.append(pd.DataFrame({
            "parent_id": np.arange(n), "latency_ms": L, "segment": "s1",
            "is_take": take,
            "is_adaptive": take - edge + rng.normal(0, noise, n),
            "is_no_signal": take + rng.normal(0, noise, n)}))
    return pd.concat(rows, ignore_index=True)


def test_clear_edge_passes_every_test():
    res = holdout.evaluate(_per_parent(edge=0.3))
    assert res.passed.all()
    assert list(res.test.str[:2]) == ["H1", "H2", "H3"]


def test_negative_edge_fails():
    res = holdout.evaluate(_per_parent(edge=-0.2))
    assert not res.passed.any()


def test_plan_lists_only_existing_files():
    for p in holdout.HASHED_FILES:
        assert (ROOT / p).exists(), p
