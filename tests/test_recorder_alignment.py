"""Binance snapshot/diff alignment rules used by the recorder and loader."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.types import DepthEvent  # noqa: E402
from data.loader import align_depths  # noqa: E402


def _d(U, u):
    return DepthEvent(ts=0, first_update_id=U, final_update_id=u, bids=[], asks=[])


def test_drops_stale_diffs_and_accepts_straddling_first_diff():
    snap = {"lastUpdateId": 100, "bids": [], "asks": []}
    kept, problems = align_depths(snap, [_d(90, 95), _d(96, 100), _d(99, 103),
                                         _d(104, 110)])
    assert [d.first_update_id for d in kept] == [99, 104]
    assert problems == []


def test_reports_misaligned_start_and_sequence_gaps():
    snap = {"lastUpdateId": 100, "bids": [], "asks": []}
    kept, problems = align_depths(snap, [_d(105, 110), _d(111, 115), _d(120, 125)])
    assert len(kept) == 3
    assert any("misaligned" in p for p in problems)
    assert any("sequence gap" in p for p in problems)


def test_synthetic_stream_is_binance_consistent(tmp_path):
    from data.loader import load_jsonl
    from data.synthetic import SyntheticLOB
    p = tmp_path / "s.jsonl"
    p.write_text("\n".join(SyntheticLOB(n_events=3000, seed=5).lines()) + "\n")
    snap, depths, _ = load_jsonl(str(p))
    _, problems = align_depths(snap, depths)
    assert problems == []
