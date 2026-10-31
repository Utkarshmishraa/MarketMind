"""Replay our idea engine on the reference symbols and compare with the external alerts.

    python -m backtest.tools.reverse_engineer --start 2026-09-22 --end 2026-10-01
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

from ideas.ideas.messages import render
from ideas.ideas.params import load_params
from ideas.ideas.series import IST, Bar, bars_from_kite
from ideas.ideas.simulate import simulate_equity, simulate_options
from backtest.tools.catalogue import load_contracts

ROOT = Path(__file__).resolve().parents[1]
HISTORY_DIR = BACKTEST_DATA_DIR / "history"


def load_bars(symbol: str, interval: str) -> list[Bar]:
    payload = json.loads((HISTORY_DIR / f"{symbol.replace(' ', '_')}_{interval}.json").read_text(encoding="utf-8"))
    return bars_from_kite(payload["candles"])


def option_history(underlying: str) -> dict[int, list[Bar]]:
    out = {}
    for path in HISTORY_DIR.glob(f"{underlying}[0-9]*_5minute.json"):
        payload = json.loads(path.read_text(encoding="utf-8"))
        out[payload["instrument_token"]] = bars_from_kite(payload["candles"])
    return out


def sessions_between(daily: list[Bar], start: date, end: date) -> list[date]:
    return [b.session for b in daily if start <= b.session <= end]


def show(ideas, messages: bool) -> None:
    for idea in ideas:
        print(f"\n--- {idea.kind} {idea.symbol} {idea.side} {idea.family} [{idea.status}] legs={idea.realised_legs}")
        for event in idea.events:
            detail = {k: v for k, v in event.detail.items() if k != "reasons"}
            print(f"  {event.at.astimezone(IST):%d %b %H:%M}  {event.type:<18} {event.price:>9,.2f}  {detail}")
        if messages:
            for event in idea.events:
                print("\n" + render(idea, event, test=True))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2026-09-22")
    parser.add_argument("--end", default="2026-10-01")
    parser.add_argument("--messages", action="store_true")
    args = parser.parse_args()
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    params = load_params()
    notes = []
    for symbol in ("AZAD", "MARKSANS"):
        daily = load_bars(symbol, "day")
        ideas = simulate_equity(symbol, daily, load_bars(symbol, "15minute"), 15,
                                sessions_between(daily, start, end), params, notes)
        show(ideas, args.messages)
    daily = load_bars("APLAPOLLO", "day")
    ideas = simulate_options("APLAPOLLO", daily, load_bars("APLAPOLLO", "5minute"), sessions_between(daily, start, end),
                             load_contracts("APLAPOLLO"), option_history("APLAPOLLO"), params, notes)
    show(ideas, args.messages)
    print("\nNotes:", *notes, sep="\n  ")
    reference = json.loads((ROOT / "reference_alerts.json").read_text(encoding="utf-8"))
    print("\nExternal reference alerts:")
    for alert in reference["alerts"]:
        print(f"  {alert['session']} {alert['symbol']:<10} {alert['event']:<13} {alert['published']}")


if __name__ == "__main__":
    main()
