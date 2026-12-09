"""Step 16: the pre-registered multi-day test (holdout/MULTIDAY_PLAN.md).

Runs the frozen holdout procedure on every qualifying BTCUSDT and ETHUSDT
segment recorded 2026-12-08 to 2026-12-14 UTC and reports, per symbol, the
three tests (M1 to M3), the per-day check, and the Asian / US-open windows.

Segments can sit anywhere under --raw-dir (for example one folder per
downloaded workflow artifact); the file name gives the symbol and the
segment's start time.

Usage:
  python scripts/16_multiday_test.py --raw-dir data/raw/multiday
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402

START_UTC = "2026-12-08T00:00:00Z"
END_UTC = "2026-12-15T00:00:00Z"
SIZES = {"BTCUSDT": (0.5, 0.1), "ETHUSDT": (18.0, 3.6)}   # parent, child
T_BONFERRONI = 2.64       # one-sided 5% over six tests
MIN_POSITIVE_DAYS = 5
OUT = config.RESULTS_DIR / "multiday"
NAME = re.compile(r"^(?P<sym>[a-z]+)_live_(?P<ts>\d{8}T\d{6}Z)\.jsonl$")


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def _holdout_module():
    spec = importlib.util.spec_from_file_location(
        "holdout_test", ROOT / "scripts" / "08_holdout_test.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _last_event_ms(path: Path) -> int:
    """Exchange time of the last record in a segment file (reads only its tail)."""
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        fh.seek(max(0, fh.tell() - 1_000_000))
        last = fh.read().rstrip(b"\n").rsplit(b"\n", 1)[-1]
    rec = json.loads(last)
    return int(rec.get("ts") or rec["data"]["E"])


def segment_files(raw_dir: Path, symbol: str) -> list[tuple[Path, datetime]]:
    """Files for `symbol` whose name says they start inside the window.

    If two recordings cover the same time (for example a late scheduled run
    on top of the relay), a segment that starts before the previous kept
    segment ends is dropped, so no stretch of market time is counted twice.
    """
    lo = datetime.fromisoformat(START_UTC.replace("Z", "+00:00"))
    hi = datetime.fromisoformat(END_UTC.replace("Z", "+00:00"))
    found = {}
    for f in raw_dir.rglob("*.jsonl"):
        m = NAME.match(f.name)
        if not m or m["sym"].upper() != symbol:
            continue
        start = datetime.strptime(m["ts"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if lo <= start < hi:
            found.setdefault(f.name, (f, start))    # same segment in two folders: once
    kept, last_end_ms = [], 0
    for f, start in sorted(found.values(), key=lambda x: x[1]):
        if start.timestamp() * 1000 < last_end_ms:
            print(f"skip {f.name}: overlaps an earlier segment")
            continue
        kept.append((f, start))
        last_end_ms = _last_event_ms(f)
    return kept


def window(start: datetime) -> str:
    """Descriptive label only: 00:00-11:59 UTC "asia", 12:00-23:59 "us_open"."""
    return "asia" if start.hour < 12 else "us_open"


def _t(x: pd.Series) -> float:
    x = x.dropna()
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 1 else np.nan


def breakdown(pp: pd.DataFrame, by: str) -> pd.DataFrame:
    rows = []
    for key, d in pp.groupby(by):
        for name, L, base in (("M1", 0, "is_take"), ("M2", 100, "is_take"),
                              ("M3", 0, "is_no_signal")):
            x = d[d.latency_ms == L]
            diff = x[base] - x.is_adaptive
            rows.append({by: key, "test": name, "n_parents": int(diff.notna().sum()),
                         "n_segments": x.segment.nunique(),
                         "mean_bps": float(diff.mean()), "t_stat": _t(diff)})
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "multiday"))
    args = ap.parse_args()

    h = _holdout_module()
    h.check_plan()                         # frozen code and parameters, or stop
    OUT.mkdir(parents=True, exist_ok=True)
    results, by_day, by_window = [], [], []
    for symbol, (parent, child) in SIZES.items():
        config.PARENT_QTY, config.CHILD_QTY = parent, child
        parts = []
        for f, start in segment_files(Path(args.raw_dir), symbol):
            r = h.run_segment(f, _ms(START_UTC))
            if isinstance(r, str):
                print(f"skip {f.name}: {r}")
                continue
            print(f"used {f.name} ({r.minutes.iloc[0]:.1f} min)")
            parts.append(r.assign(segment=f.stem, day=start.date().isoformat(),
                                  window=window(start)))
        if not parts:
            print(f"no usable {symbol} segments")
            continue
        pp = pd.concat(parts, ignore_index=True)
        pp.to_csv(OUT / f"{symbol.lower()}_per_parent.csv", index=False)

        res = h.evaluate(pp)
        res["test"] = res.test.str.replace("H", "M", n=1)
        res.insert(0, "symbol", symbol)
        res["passes_bonferroni"] = (res.mean_bps > 0) & (res.t_stat >= T_BONFERRONI)
        results.append(res)

        day = breakdown(pp, "day").assign(symbol=symbol)
        m1 = day[day.test == "M1"]
        n_pos = int((m1.mean_bps > 0).sum())
        print(f"{symbol}: M1 positive on {n_pos} of {len(m1)} days "
              f"(secondary check needs {MIN_POSITIVE_DAYS} of 7)")
        by_day.append(day)
        by_window.append(breakdown(pp, "window").assign(symbol=symbol))

    if not results:
        raise SystemExit(f"no usable segments in {args.raw_dir}")
    result = pd.concat(results, ignore_index=True)
    result.to_csv(OUT / "result.csv", index=False)
    pd.concat(by_day).to_csv(OUT / "by_day.csv", index=False)
    pd.concat(by_window).to_csv(OUT / "by_window.csv", index=False)
    pd.set_option("display.width", 200)
    print(result.to_string(index=False, float_format="%.4f"))
    print("\nall pre-registered tests passed" if result.passed.all()
          else "\nnot all pre-registered tests passed")


if __name__ == "__main__":
    main()
