"""T-3623 (owner 15 Nov 2026): the pullback read's fixed test set, drawn from the bench's development touches of the 20 EMA.

RESEARCH ONLY, read-only. The bench (``pullback_model_bench --build``) already cuts every candle at or past the research holdout
while it loads (``development_before``), so each touch's facts are what was known at the close of its own bar and its outcome is
the bench's own score (T-3196: no 5-minute close past line - 0.5 ATR). This tool only samples those rows, refuses any row dated
at or past the development end, and writes one JSON line per touch for ai/ (``aiad.intelligence.pullback_testset``).

Three splits, chronological, fixed here before any model read them (owner 15 Nov 2026):
  train 2018-2021 (LoRA training only), validation 2022-2023 (prompt and model promotion), held_back 2024 to the development end
  (read once, at the final comparison; never for promotion).
Grouped by event: at most one touch per name and session, so one touch's outcome is never counted twice. Embargo: the outcome
window is the touch's session and the next two (held_second), so a touch whose second next session falls past its split's last
day is dropped (shared.session's calendar), and no outcome of one split reads a session of the next.
Each split draws a fixed share of index touches (indices have far fewer touches than stocks) with one fixed seed. ``--exclude``
names touch ids that must not be drawn (the 80 touches of the first 2024 draw, read by two prompt runs before this split rule).

    python -m backtest.tools.pullback_model_bench --data <backup>/replay-data/data/backtest --work <dir> --build --cpus 6
    python -m backtest.tools.pullback_testset --work <dir> --out ../ai/src/aiad/intelligence/pullback_testset.jsonl
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

import shared.session
from backtest.tools.pullback_model_bench import FEATURES, M, OPEN_MIN, Y, _index_names, development_before

TICKET = "T-3623"
SPLITS = (("train", 2018, 2021), ("validation", 2022, 2023), ("held_back", 2024, 2024))
SIZES = {"train": 240, "validation": 160, "held_back": 120}
INDEX_SHARE = 0.3
SEED = 3623


def split_of(year: int) -> str | None:
    return next((name for name, first, last in SPLITS if first <= year <= last), None)


def split_end(split: str) -> date:
    last = next(last for name, _first, last in SPLITS if name == split)
    return min(date(last, 12, 31), date.fromordinal(development_before().toordinal() - 1))


def embargoed(day: date, schedule=None) -> bool:
    """The touch's outcome window (its session and the next two) reaches past its split's last day."""
    split = split_of(day.year)
    second = shared.session.next_session(shared.session.next_session(day, schedule=schedule), schedule=schedule)
    return split is None or second > split_end(split)


def _value(v: float) -> float | None:
    return None if not math.isfinite(float(v)) else round(float(v), 4)


def item_of(name: str, lane: str, x: np.ndarray, y: np.ndarray, meta: np.ndarray) -> dict[str, Any]:
    day = date.fromordinal(int(meta[M["ord"]]))
    close_min = OPEN_MIN + int(meta[M["slot"]]) * 5 + 5   # the touch bar's close: its facts are read then
    side = "rises" if int(meta[M["side"]]) > 0 else "falls"
    second = y[Y["held_second"]]
    return {"id": f"{name}-{day.isoformat()}-{close_min // 60:02d}{close_min % 60:02d}-{side}", "split": split_of(day.year),
            "lane": lane, "underlying": name.replace("_", " "), "date": day.isoformat(),
            "time_ist": f"{close_min // 60:02d}:{close_min % 60:02d}", "side": side, "timeframe": "5m",
            "regime": {1: "up", -1: "down", 0: "sideways"}.get(int(meta[M["regime"]]), "unknown"),
            "features": {f: _value(x[k]) for k, f in enumerate(FEATURES)},
            "outcome": {"held_day": bool(y[Y["held_day"]] > 0.5), "held_second": None if not math.isfinite(float(second)) else bool(second > 0.5)}}


def rows_of(work: Path) -> list[tuple[str, str, np.ndarray, np.ndarray, np.ndarray]]:
    """(name, lane, X, Y, M) of every usable development touch: an outcome known, not a split or bad bar."""
    indices = set(_index_names())
    names = dict((int(i), n) for i, n in json.loads((work / "symbols.json").read_text(encoding="utf-8")))
    end = development_before().toordinal()
    out = []
    for path in sorted((work / "symbols").glob("*.npz")):
        with np.load(path) as body:
            X, Yr, Mr = body["touch_X"], body["touch_Y"], body["touch_M"]
        if not len(X):
            continue
        if (Mr[:, M["ord"]] >= end).any():
            raise SystemExit(f"{path.name}: a touch at or past the development end {date.fromordinal(end)}: refused")
        usable = np.isfinite(Yr[:, Y["held_day"]]) & (np.nan_to_num(Yr[:, Y["bad"]]) == 0)
        name = names.get(int(Mr[0, M["symbol"]]), path.stem)
        lane = "index" if path.stem in indices else "stock"
        for k in np.flatnonzero(usable):
            out.append((name, lane, X[k], Yr[k], Mr[k]))
    return out


def draw(rows: list[tuple], sizes: dict[str, int] = SIZES, seed: int = SEED, exclude: frozenset[str] = frozenset(),
         schedule=None) -> list[dict[str, Any]]:
    """The fixed sample: per split, ``INDEX_SHARE`` index touches and the rest stocks, one touch per name and session, the
    embargoed and the excluded left out, without replacement, one seed."""
    rng = np.random.default_rng(seed)
    out: list[dict[str, Any]] = []
    for split, _first, _last in SPLITS:
        for lane, share in (("index", INDEX_SHARE), ("stock", 1 - INDEX_SHARE)):
            pool = [r for r in rows if r[1] == lane and split_of(date.fromordinal(int(r[4][M["ord"]])).year) == split]
            seen: set[tuple[str, int]] = set()
            kept = []
            for k in rng.permutation(len(pool)):
                name, _lane, x, y, meta = pool[int(k)]
                key = (name, int(meta[M["ord"]]))
                if key in seen or embargoed(date.fromordinal(key[1]), schedule):
                    continue
                item = item_of(*pool[int(k)])
                if item["id"] in exclude:
                    continue
                seen.add(key)
                kept.append(item)
                if len(kept) >= int(round(sizes[split] * share)):
                    break
            out.extend(sorted(kept, key=lambda i: (i["date"], i["id"])))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="the bench's work folder after --build")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--exclude", type=Path, help="touch ids, one a line, never drawn")
    args = parser.parse_args(argv)
    exclude = frozenset(args.exclude.read_text(encoding="utf-8").split()) if args.exclude else frozenset()
    items = draw(rows_of(args.work), exclude=exclude, schedule=shared.session.load())
    args.out.write_text("".join(json.dumps(i, separators=(",", ":")) + "\n" for i in items), encoding="utf-8")
    counts = {s: sum(1 for i in items if i["split"] == s) for s, _a, _b in SPLITS}
    print(json.dumps({"ticket": TICKET, "items": len(items), "splits": counts, "development_before": development_before().isoformat()}))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
