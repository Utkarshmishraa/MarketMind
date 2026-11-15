"""The pullback read's fixed test set (T-3623, owner 15 Nov 2026): development-span touches of the 20 EMA with known outcomes.

Written by core ``backtest.tools.pullback_testset`` from the bench's development touches (the research holdout, 2024-04-30 on, is
cut before any fact is computed), one JSON line per touch: its facts as known at the close of the touch bar, and whether the line
held (T-3196's score). Three chronological splits, one touch per name and session, embargoed where an outcome window would
cross a split: train 2018-2021 (LoRA training), validation 2022-2023 (every promotion), held_back 2024 to the development end
(read once, at the final comparison, never for a promotion).

Here each touch becomes a read context in the live shape, from those facts only. The bench keeps no prices (its facts are in ATR
and per cent), so a figure the live read has and the test set does not (absolute prices, the book, the premium, open interest, the
sector, the own record) is named and marked not available, exactly as live marks a fact it does not hold. No stored news is known
for the development span as it was then (the store's older rows were collected in 2026), so news is marked not available too.
"""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

TESTSET_PATH = Path(__file__).with_name("pullback_testset.jsonl")
SPLITS = ("train", "validation", "held_back")
TESTED_RECORD = ("Test-set read: a historical touch of the 20 EMA (development span). This setup has no tested money edge: the "
                 "7 Nov benchmark found the option premium after cost negative in every band.")
NOT_HELD = "not held in the development-span test set"
UNHELD = ("sector", "futures_oi", "premium_change", "own_record", "book", "gift")


@lru_cache(maxsize=2)
def _lines(path: str) -> tuple[dict[str, Any], ...]:
    return tuple(json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip())


def items(split: str = "validation", path: Path = TESTSET_PATH) -> list[dict[str, Any]]:
    if split not in SPLITS:
        raise ValueError(f"split must be one of {', '.join(SPLITS)}")
    return [i for i in _lines(str(path)) if i.get("split") == split]


def testset_sha(path: Path = TESTSET_PATH) -> str:
    """The set's identity: a score counts against another only on the same set."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def _r(value: Any, digits: int = 2) -> float | None:
    return None if value is None or not math.isfinite(float(value)) else round(float(value), digits)


def _na(why: str = NOT_HELD) -> dict[str, Any]:
    return {"available": False, "why": why}


def facts_of(item: dict[str, Any]) -> dict[str, Any]:
    """The read's facts from the touch's own figures, worded as live words them; a figure the bench did not keep is marked."""
    f, name = item["features"], item["underlying"]
    same = lambda v: None if v is None else bool(v > 0.5)   # noqa: E731
    left = None if f.get("minutes_left") is None else int(round(f["minutes_left"] * 375))
    out: dict[str, Any] = {
        "position": {"name": name, "underlying": name, "gains_when_underlying": item["side"],
                     "note": "a historical touch of the 20 EMA, no position held"},
        "clock_and_line": {"timeframe": "5m", "at_ist": item["time_ist"], "close_vs_line_atr": _r(f.get("close_vs_line")),
                           "atr_pct_of_price": _r(None if f.get("atr_bp") is None else math.exp(f["atr_bp"]) / 100, 3)},
        "candle": {"closed_back_over_line": same(f.get("closed_back"))},
        "depth_under_line": {"atr": _r(f.get("depth_atr"))},
        "volume_on_dip": (_na("no volume on this name or too few candles") if (f.get("vol_missing") or 0) > 0.5
                          else {"recent_vs_prior_ratio": _r(math.exp(f["vol_log_ratio"])) if f.get("vol_log_ratio") is not None else None}),
        "trend": {"age_candles": None if f.get("trend_age") is None else int(round(math.expm1(f["trend_age"]))),
                  "ema20_minus_ema50_atr": _r(f.get("trend_gap")), "ema20_slope_atr": _r(f.get("ema_slope")),
                  "rsi_same_side": _r(None if f.get("rsi") is None else f["rsi"] * 100, 1)},
        "daily_trend": {"same_way": same(f.get("daily_same")), "close_vs_daily_ema20_atr": _r(f.get("daily_gap")),
                        "gap_at_open_atr": _r(f.get("gap")), "daily_atr_pct": _r(f.get("day_atr_pct"))},
        "weekly_trend": {"same_way": same(f.get("weekly_same")), "close_vs_weekly_ema20_atr": _r(f.get("weekly_gap"))},
        "nifty": {"same_way": same(f.get("nifty_same")), "vs_its_ema20_atr": _r(f.get("nifty_dist")),
                  "day_move_pct": _r(f.get("nifty_day_pct"))},
        "year_range": {"room_to_year_extreme_atr": _r(None if f.get("to_year_extreme") is None else math.expm1(f["to_year_extreme"])),
                       "from_year_opposite_atr": _r(None if f.get("from_year_opposite") is None else math.expm1(f["from_year_opposite"]))},
        "time_left": {"session_minutes_left": left},
        "proves_it_wrong": {"distance_atr": _r(None if f.get("close_vs_line") is None else f["close_vs_line"] + 0.5),
                            "words": f"A 5m close {'below' if item['side'] == 'rises' else 'above'} the line by 0.5 ATR"},
    }
    out.update({k: _na() for k in UNHELD})
    return out


def context_of(item: dict[str, Any]) -> dict[str, Any]:
    """A ``PullbackContext`` body: the numeric model's facts for a stock (an index gets the base rate, as live), no add."""
    ctx: dict[str, Any] = {"facts": facts_of(item), "tested_record": TESTED_RECORD, "add_cap_lots": 0, "lane": item["lane"],
                           "underlying": item["underlying"], "news": _na("no stored news is known for the development span as it was then")}
    if item["lane"] == "stock":
        names = list(item["features"])
        ctx["model_facts"] = {"lane": "stock", "features": names, "values": [item["features"][n] for n in names]}
    return ctx
