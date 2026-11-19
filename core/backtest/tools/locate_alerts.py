"""Locate when external alert prices actually traded, using cached 1-minute history (research).

    python -m backtest.tools.locate_alerts
"""
from __future__ import annotations

import json
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

HISTORY = BACKTEST_DATA_DIR / "history"


def minutes(name: str) -> dict[str, dict[str, list]]:
    rows = json.loads((HISTORY / f"{name.replace(' ', '_')}_minute.json").read_text(encoding="utf-8"))["candles"]
    by_day: dict[str, dict[str, list]] = {}
    for row in rows:
        by_day.setdefault(row[0][:10], {})[row[0][11:16]] = row
    return by_day


def crossings(name: str, level: float, after: str = "00:00", direction: str = "up") -> list[tuple[str, str, list]]:
    """First minute per session at/after `after` whose range reaches `level` coming from the other side."""
    found = []
    for day, bars in sorted(minutes(name).items()):
        prev_close = None
        for hm in sorted(bars):
            bar = bars[hm]
            if hm >= after and prev_close is not None:
                hit = bar[2] >= level > prev_close if direction == "up" else bar[3] <= level < prev_close
                if hit:
                    found.append((day, hm, bar))
                    break
            prev_close = bar[4]
    return found


def at(name: str, day: str, hm: str) -> list | None:
    return minutes(name).get(day, {}).get(hm)


def main() -> None:
    checks = [
        ("TMPV26OCT290CE", 8.1, "12:30", "Trade activated 8.1 at 13:01 (watchlist 09:47)"),
        ("APLAPOLLO26OCT2240CE", 65.7, "10:07", "BUY above 65.7 posted 30 Sep 10:07 (watchlist 10:03)"),
        ("NIFTY26O0622700CE", 210, "10:08", "BUY above 210 (SL 170) after 10:08"),
        ("NIFTY26O0622700CE", 212, "12:36", "BUY above 212 (SL 160) posted 12:36"),
        ("SHRIRAMFIN26OCT960PE", 26, "10:50", "BUY above 26 (watchlist 10:50)"),
        ("AXISBANK26OCT1260CE", 22.5, "09:15", "BUY at 22.5"),
    ]
    for name, level, after, label in checks:
        print(f"\n{name} — {label}")
        for day, hm, bar in crossings(name, level, after):
            print(f"  {day} {hm}  o{bar[1]} h{bar[2]} l{bar[3]} c{bar[4]} v{bar[5]}")
    print("\nWatchlist-time snapshots (option close at the posted minute):")
    for name, hm in (("INDHOTEL26OCT740CE", "12:46"), ("UNOMINDA26OCT1200CE", "13:16"), ("TVSMOTOR26OCT4200CE", "13:30"),
                     ("TMPV26OCT290CE", "09:47"), ("APLAPOLLO26OCT2240CE", "10:03"), ("SHRIRAMFIN26OCT960PE", "10:50")):
        print(f"  {name} @ {hm}: " + "  ".join(f"{d[5:]}={(at(name, d, hm) or [0, 0, 0, 0, '-'])[4]}"
                                               for d in ("2026-09-28", "2026-09-29", "2026-09-30", "2026-10-01")))


if __name__ == "__main__":
    main()
