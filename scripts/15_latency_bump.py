"""Step 15: why the gap is larger at 25 ms than at 0 ms (a simulator artifact).

Step 14 found the adaptive-vs-take gap peaking at 25 ms on both symbols.
This splits the gap into its two sides and checks one mechanism.

Strategies decide only on depth updates, which arrive about every 100 ms.
Between two updates the simulated book changes only through trade prints
(Backtester._consume_print), which can remove liquidity but never add it.
An order that arrives 2L after the decision, with 2L under ~100 ms, meets a
book that is never thicker and often thinner than the real one. A market
order for the whole parent walks the most levels, so it suffers most. Once
2L reaches the update interval (L = 50 ms) the order lands after the next
depth update and sees a refreshed book.

The script reports, per symbol and latency, the mean shortfall of each
strategy, and for each latency against 0 ms: the share of parents whose
shortfall changed at all, the mean change among those, and the share of
those that got worse.

Usage:
  python scripts/15_latency_bump.py --btc-dir data/raw/holdout --eth-dir data/raw/eth
  python scripts/15_latency_bump.py --per-parent results/latency/per_parent.csv
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402

LATENCIES = (0, 10, 25, 50, 100)
COLS = {"is_take": "market orders", "is_no_signal": "adaptive, no forecast",
        "is_adaptive": "adaptive"}
OUT = config.RESULTS_DIR / "latency"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def per_parent_from_raw(btc_dir: str, eth_dir: str) -> pd.DataFrame:
    d = _load("14_latency_decay.py")
    h = _load("08_holdout_test.py")
    h.LATENCIES = LATENCIES
    btc = d.run_symbol(h, btc_dir, "btcusdt_*.jsonl", d._ms(h.CUTOFF_UTC))
    eth_cfg = _load("12_second_symbol.py")
    config.PARENT_QTY, config.CHILD_QTY = eth_cfg.PARENT_QTY, eth_cfg.CHILD_QTY
    eth = d.run_symbol(h, eth_dir, "ethusdt_*.jsonl", d._ms(eth_cfg.CUTOFF_UTC))
    return pd.concat([btc.assign(symbol="BTCUSDT"), eth.assign(symbol="ETHUSDT")],
                     ignore_index=True)


def decompose(pp: pd.DataFrame) -> pd.DataFrame:
    rows = []
    key = ["symbol", "segment", "parent_id"]
    for col, label in COLS.items():
        wide = pp.pivot_table(index=key, columns="latency_ms", values=col)
        for L in sorted(pp.latency_ms.unique()):
            for sym in sorted(pp.symbol.unique()):
                w = wide.xs(sym, level="symbol")
                row = {"symbol": sym, "strategy": label, "latency_ms": int(L),
                       "mean_is_bps": float(w[L].mean())}
                if L:
                    x = (w[L] - w[0]).dropna()
                    changed = x.abs() > 1e-9
                    row.update({
                        "share_changed_vs_0ms": float(changed.mean()),
                        "mean_change_if_changed_bps": float(x[changed].mean()),
                        "share_worse_if_changed": float((x[changed] > 0).mean()),
                    })
                rows.append(row)
    return pd.DataFrame(rows).sort_values(["symbol", "strategy", "latency_ms"])


def main() -> None:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--per-parent")
    ap.add_argument("--btc-dir", default=str(config.RAW_DIR / "holdout"))
    ap.add_argument("--eth-dir", default=str(config.RAW_DIR / "eth"))
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    if args.per_parent:
        pp = pd.read_csv(args.per_parent)
    else:
        pp = per_parent_from_raw(args.btc_dir, args.eth_dir)
        pp.to_csv(OUT / "per_parent.csv", index=False)
    res = decompose(pp)
    res.to_csv(OUT / "bump_decomposition.csv", index=False)
    pd.set_option("display.width", 200)
    print(res.to_string(index=False, float_format="%.3f"))


if __name__ == "__main__":
    main()
