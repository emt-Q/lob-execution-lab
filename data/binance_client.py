"""Record Binance public L2 data (diff depth + trades) to JSONL segments.

File format (one JSON object per line), identical for live and synthetic data:
  {"type": "snapshot", "ts": <fetch wall ms>, "data": {lastUpdateId, bids, asks}}
  {"type": "depth",    "data": {e,E,s,U,u,b,a}}
  {"type": "trade",    "data": {e,E,s,t,p,q,T,m}}

Every segment file is self-contained and follows Binance's book recipe:
open the diff stream first and buffer it, then fetch the REST snapshot, drop
diffs with u <= lastUpdateId, and require the first kept diff to satisfy
U <= lastUpdateId + 1 <= u. After that each diff must have U == previous u + 1.
A sequence gap, a dropped connection or the segment length limit closes the
current file and starts a new one with a fresh snapshot, so no file ever
contains an inconsistent book.

Usage (from the repo root):
  python -m data.binance_client --minutes 30
  python -m data.binance_client --minutes 360 --segment-minutes 60
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402

MAX_SNAPSHOT_TRIES = 5


def fetch_snapshot(rest_base: str, symbol: str, limit: int = 1000) -> dict:
    url = f"{rest_base}/api/v3/depth"
    r = requests.get(url, params={"symbol": symbol, "limit": limit}, timeout=15)
    r.raise_for_status()
    return r.json()


class _Segment:
    """One aligned JSONL file."""

    def __init__(self, path: Path, snapshot: dict):
        self.path = path
        self.f = open(path, "w")
        self.f.write(json.dumps({"type": "snapshot",
                                 "ts": int(time.time() * 1000),
                                 "data": snapshot}) + "\n")
        self.prev_u: int | None = None
        self.n_depth = 0
        self.n_trade = 0

    def write_depth(self, d: dict) -> None:
        self.f.write(json.dumps({"type": "depth", "data": d}) + "\n")
        self.prev_u = d["u"]
        self.n_depth += 1

    def write_trade(self, d: dict) -> None:
        self.f.write(json.dumps({"type": "trade", "data": d}) + "\n")
        self.n_trade += 1

    def close(self, reason: str) -> None:
        self.f.close()
        print(f"[{reason}] {self.n_depth} depth updates, {self.n_trade} trades "
              f"-> {self.path}", flush=True)


def _segment_path(out_dir: Path, symbol: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return out_dir / f"{symbol.lower()}_live_{stamp}.jsonl"


async def _open_aligned(ws, rest_base: str, symbol: str, out_dir: Path):
    """Buffer the stream, fetch a snapshot and return an aligned segment."""
    buffer: list[dict] = []
    while not any(m.get("e") == "depthUpdate" for m in buffer):
        buffer.append(_unwrap(await ws.recv()))

    for _ in range(MAX_SNAPSHOT_TRIES):
        snap = fetch_snapshot(rest_base, symbol)
        last_id = snap["lastUpdateId"]
        # keep reading until the stream has caught up past the snapshot
        while not any(m.get("e") == "depthUpdate" and m["u"] > last_id
                      for m in buffer):
            buffer.append(_unwrap(await ws.recv()))
        depth = [m for m in buffer if m.get("e") == "depthUpdate"]
        first = next(m for m in depth if m["u"] > last_id)
        if first["U"] <= last_id + 1 <= first["u"]:
            break
        # snapshot older than our earliest buffered diff: refetch
        buffer = [m for m in buffer
                  if m.get("e") != "depthUpdate" or m["u"] > last_id]
    else:
        raise RuntimeError("could not align snapshot with the diff stream")

    seg = _Segment(_segment_path(out_dir, symbol), snap)
    # trades in the first kept diff's 100 ms window are part of the book
    # change it carries; earlier trades predate the snapshot
    t0 = first["E"] - 100
    for m in buffer:
        if m.get("e") == "depthUpdate" and m["u"] > last_id:
            seg.write_depth(m)
        elif m.get("e") == "trade" and m["T"] >= t0:
            seg.write_trade(m)
    return seg


def _unwrap(raw) -> dict:
    env = json.loads(raw)
    return env.get("data", env)


async def record(symbol: str, duration_s: float, out_dir: str,
                 endpoint: str | None = None,
                 segment_s: float = 3600.0) -> list[str]:
    ep = config.ENDPOINTS[endpoint or config.DEFAULT_ENDPOINT]
    s = symbol.lower()
    uri = f"{ep['ws']}/stream?streams={s}@depth@100ms/{s}@trade"
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    deadline = time.monotonic() + duration_s
    paths: list[str] = []
    while time.monotonic() < deadline:
        seg = None
        try:
            async with websockets.connect(uri, ping_interval=20,
                                          open_timeout=15) as ws:
                seg = await _open_aligned(ws, ep["rest"], symbol, out)
                paths.append(str(seg.path))
                seg_end = min(deadline, time.monotonic() + segment_s)
                reason = "done"
                while time.monotonic() < seg_end:
                    try:
                        raw = await asyncio.wait_for(
                            ws.recv(), timeout=max(seg_end - time.monotonic(), 0.1))
                    except asyncio.TimeoutError:
                        continue
                    m = _unwrap(raw)
                    if m.get("e") == "depthUpdate":
                        if m["u"] <= seg.prev_u:
                            continue
                        if m["U"] != seg.prev_u + 1:
                            reason = "sequence gap"
                            break
                        seg.write_depth(m)
                    elif m.get("e") == "trade":
                        seg.write_trade(m)
                else:
                    reason = "segment" if time.monotonic() < deadline else "done"
                seg.close(reason)
                seg = None
        except (OSError, websockets.ConnectionClosed, requests.RequestException,
                asyncio.TimeoutError) as exc:
            if seg is not None:
                seg.close(f"connection lost: {exc!r}")
            await asyncio.sleep(5)
    return paths


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default=config.SYMBOL)
    ap.add_argument("--minutes", type=float, default=30.0)
    ap.add_argument("--segment-minutes", type=float, default=60.0,
                    help="start a new file (with a fresh snapshot) this often")
    ap.add_argument("--endpoint", default=config.DEFAULT_ENDPOINT,
                    choices=list(config.ENDPOINTS))
    ap.add_argument("--out-dir", default=str(config.RAW_DIR / "live"))
    args = ap.parse_args()
    asyncio.run(record(args.symbol, args.minutes * 60, args.out_dir,
                       args.endpoint, args.segment_minutes * 60))


if __name__ == "__main__":
    main()
