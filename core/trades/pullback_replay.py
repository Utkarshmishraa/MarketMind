"""Measure the pullback read before going live, step 1 of 2 (owner 7 Nov 2026). Off-market only: refused in session.

Replays the live trigger (shared.contracts.ema_pullback) over the owner's stored positions and their stop events on a
volume backup, opened read-only, minute by minute: how many reads a day, how many at one time, how many of the stops had
one. Then writes a sample of reads, through the same facts as live (build_facts), for step 2, which times them on local
Qwen and reports memory and GPU use (ai: `python -m aiad.intelligence.pullback_measure`).

    python -m trades.pullback_replay --backup <volume-backup/DATE> --out reads.jsonl --sample 30

Live data does not enter it: it reads the backup's tracker database and minute history only, and places nothing. The
upper bound it gives is a real one: live, a position with a read waiting on the model starts no second read.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple

import shared.session
from shared.contracts import ema_pullback as rule
from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.kite_names import index_spot_name
from shared.contracts.session_date import IST
from trades import pullback_read as pr
from trades.storage import TradeRepository

HISTORY_CANDLES = 400   # candles of history behind each line: EMA50 has long forgotten its seed by then


class Row(NamedTuple):
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


def _when(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else None


def load_rows(folder: Path, underlying: str) -> list[Row]:
    name = str(index_spot_name(underlying) or underlying).replace(" ", "_")
    path = folder / f"{name}.json"
    if not path.exists():
        return []
    body = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for row in body.get("candles") or []:
        at = datetime.strptime(row[0], "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc)
        out.append(Row(at, float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5] or 0)))
    return out


class Series:
    """One name's closed candles and the line state at each, so a minute's check is one lookup."""

    def __init__(self, rows: list[Row], s: rule.Settings) -> None:
        self.rows = rows
        self.frames: dict[str, list[rule.Candle]] = {}
        self.states: dict[str, list[dict | None]] = {}
        end = (rows[-1].open_time + timedelta(minutes=1)) if rows else None
        schedule = shared.session.load() if rows else None   # once: a look-up per row stats its files (COMMANDS known problem 22)
        for tf, minutes in rule.TIMEFRAME_MINUTES.items():
            candles = rule.closed_candles(rows, minutes, end, schedule) if rows else []
            self.frames[tf] = candles
            self.states[tf] = [rule.line_state(candles[max(0, i - HISTORY_CANDLES):i + 1], s) for i in range(len(candles))]

    def index_at(self, tf: str, at: datetime) -> int | None:
        """The last candle of ``tf`` closed at ``at``."""
        minutes = rule.TIMEFRAME_MINUTES[tf]
        candles, low, high = self.frames[tf], 0, len(self.frames[tf])
        while low < high:
            mid = (low + high) // 2
            if candles[mid].at + timedelta(minutes=minutes) <= at:
                low = mid + 1
            else:
                high = mid
        return low - 1 if low else None


def legs_of(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    legs = []
    for row in conn.execute("SELECT payload FROM personal_positions WHERE status IN ('OPEN','CLOSED')"):
        leg = json.loads(row["payload"])
        if rule.gains_when_underlying(leg) is not None and leg.get("underlying") and _when(leg.get("opened_at")):
            legs.append(leg)
    return legs


def stops_of(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    kinds = sorted(STOP_HIT_KINDS)
    rows = conn.execute(f"SELECT position_id, type, at FROM personal_events WHERE type IN ({','.join('?' * len(kinds))})", kinds)
    return [{"position_id": r["position_id"], "type": r["type"], "at": _when(r["at"])} for r in rows]


def replay(legs: list[dict], series: dict[str, Series], s: rule.Settings, cfg: dict) -> list[dict[str, Any]]:
    """Every read the trigger would start, per position, level and candle, and one read per position per minute."""
    reads: list[dict[str, Any]] = []
    schedule = shared.session.load()
    for leg in legs:
        name = series.get(str(leg["underlying"]))
        if name is None or not name.rows:
            continue
        direction = rule.gains_when_underlying(leg)
        opened, closed = _when(leg["opened_at"]), _when(leg.get("closed_at")) or datetime.max.replace(tzinfo=timezone.utc)
        seen: set[tuple] = set()
        for row in name.rows:
            at = row.open_time + timedelta(minutes=1)
            if at < opened or at > closed or not schedule.in_continuous(row.open_time, "FO"):
                continue
            for tf in cfg["timeframes"]:
                i = name.index_at(tf, at)
                state = name.states[tf][i] if i is not None else None
                hit = rule.near(state, row.close, direction, s)
                if hit is None or (leg["id"], tf, i) in seen:
                    continue
                seen.add((leg["id"], tf, i))
                reads.append({"leg": leg, "timeframe": tf, "at": at, "hit": hit, "index": i})
                break   # one read per position at a time, as live
    return reads


def summary(reads: list[dict], stops: list[dict], legs: list[dict], series: dict[str, Series], s: rule.Settings, cfg: dict) -> dict:
    by_day = Counter(r["at"].astimezone(IST).date().isoformat() for r in reads)
    by_15 = Counter(r["at"].astimezone(IST).replace(minute=r["at"].astimezone(IST).minute // 15 * 15, second=0) for r in reads)
    per_leg_day = Counter((r["leg"]["id"], r["at"].astimezone(IST).date()) for r in reads)
    leg_by_id = {leg["id"]: leg for leg in legs}
    at_line = known = 0
    for stop in stops:
        leg = leg_by_id.get(stop["position_id"])
        name = series.get(str((leg or {}).get("underlying")))
        if leg is None or name is None or not name.rows or stop["at"] is None:
            continue
        row = next((r for r in reversed(name.rows) if r.open_time + timedelta(minutes=1) <= stop["at"]), None)
        if row is None:
            continue
        known += 1
        direction = rule.gains_when_underlying(leg)
        for tf in cfg["timeframes"]:
            i = name.index_at(tf, stop["at"])
            if i is not None and rule.near(name.states[tf][i], row.close, direction, s):
                at_line += 1
                break
    days = sorted(by_day)
    per_day = [by_day[d] for d in days]
    return {"sessions": len(days), "reads": len(reads), "per_day": dict(sorted(by_day.items())),
            "per_day_mean": round(sum(per_day) / len(per_day), 1) if per_day else 0,
            "per_day_max": max(per_day, default=0), "peak_in_15_minutes": max(by_15.values(), default=0),
            "peak_per_position_day": max(per_leg_day.values(), default=0),
            "by_timeframe": dict(Counter(r["timeframe"] for r in reads)),
            "legs": len({r["leg"]["id"] for r in reads}), "legs_stored": len(legs),
            "stops_with_bars": known, "stops_at_the_line": at_line,
            "note": "every minute while held; live a position with a read waiting starts no second one, so this is an upper bound"}


def context_of(read: dict, conn: sqlite3.Connection, series: dict[str, Series], day_rows: dict[str, list], s: rule.Settings, cfg: dict) -> dict:
    """One read through the same facts as live. The leg's premium at that minute is not in the backup: its stored last
    price stands in only for the add arithmetic's shape, so premium figures in a measured read are not market facts."""
    leg, at, hit = read["leg"], read["at"], read["hit"]
    name = series[str(leg["underlying"])]
    frame = name.frames[read["timeframe"]][:read["index"] + 1]
    leg = {**leg, "ltp": leg.get("ltp") or leg.get("avg_price")}
    today = at.astimezone(IST).date()
    market = pr.day_and_week(day_rows.get(str(leg["underlying"])) or [], hit["direction"], today)
    nifty = series.get("NIFTY")
    i = nifty.index_at("5m", at) if nifty else None
    market["nifty"] = pr.market_fact(nifty.frames["5m"][max(0, i - HISTORY_CANDLES):i + 1] if i is not None else None, s, hit["direction"], "NIFTY")
    book = pr.book_fact([leg], at)
    own = pr.own_record_fact(conn, leg, at, int(cfg["own_record_days"]))
    facts = pr.build_facts(leg, read["timeframe"], hit, frame, s, cfg, at, market=market, own_record=own, book=book)
    inputs = pr.add_inputs(leg, hit, book, at)
    return {"facts": facts, "add_cap_lots": int(cfg["add_cap_lots"]) if inputs else 0,
            "tested_record": str(cfg["tested_record"]), "add_inputs": inputs}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--sample", type=int, default=30)
    parser.add_argument("--since", default="2026-10-15")
    parser.add_argument("--points-out", type=Path, help="also write every trigger as one line of plain numbers, for the model bench")
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    if shared.session.load().in_continuous(now, "FO"):
        print("refused: the market is open; this replay is off-market only", file=sys.stderr)
        return 2
    cfg = pr.load_config()
    s = rule.settings_of(cfg)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:   # a copy, so the backup is never touched
        copy = Path(folder) / "tracker.sqlite3"
        shutil.copyfile(args.backup / "tracker-state" / "data" / "tracker.sqlite3", copy)
        with TradeRepository(copy).connect() as conn:
            report = _run(args, conn, cfg, s)
    print(json.dumps(report, indent=1))
    return 0


def _run(args: argparse.Namespace, conn, cfg: dict, s: rule.Settings) -> dict:
    since = datetime.combine(date.fromisoformat(args.since), datetime.min.time(), IST)
    legs = [leg for leg in legs_of(conn) if _when(leg["opened_at"]) >= since]
    history = args.backup / "replay-data" / "data" / "minute_history"
    names = {str(leg["underlying"]) for leg in legs} | {"NIFTY"}
    series = {name: Series(load_rows(history / "minute", name), s) for name in sorted(names)}
    reads = replay(legs, series, s, cfg)
    report = summary(reads, stops_of(conn), legs, series, s, cfg)
    day_rows = {}
    for name in names:
        path = history / "day" / f"{str(index_spot_name(name) or name).replace(' ', '_')}.json"
        day_rows[name] = json.loads(path.read_text(encoding="utf-8")).get("candles") if path.exists() else []
    step = max(1, len(reads) // max(1, args.sample))
    with args.out.open("w", encoding="utf-8") as out:
        for read in reads[::step][:args.sample]:
            out.write(json.dumps(context_of(read, conn, series, day_rows, s, cfg), default=str) + "\n")
    if args.points_out:
        write_points(reads, args.points_out, step, args.sample)
    return report


def point_of(read: dict[str, Any], sampled: bool) -> dict[str, Any]:
    """One trigger as plain numbers for the model bench (backtest.tools.pullback_model_bench): what fired, and nothing about what came after."""
    leg, hit = read["leg"], read["hit"]
    return {"position_id": leg["id"], "underlying": leg["underlying"], "tradingsymbol": leg.get("tradingsymbol"), "kind": leg.get("kind"), "side": leg.get("side"),
            "option_type": leg.get("option_type"), "strike": leg.get("strike"), "expiry": leg.get("expiry"), "lot_size": leg.get("lot_size"),
            "direction": hit["direction"], "timeframe": read["timeframe"], "index": read["index"], "at": read["at"].isoformat(),
            "line": hit["line"], "atr": hit["atr"], "failure_level": hit["failure_level"], "price": hit["price"], "sampled": sampled}


def write_points(reads: list[dict[str, Any]], path: Path, step: int, sample: int) -> None:
    """Every trigger the replay found; ``sampled`` marks the ones step 2 reads, so their answers can be set against the rest."""
    chosen = {id(read) for read in reads[::step][:sample]}
    with path.open("w", encoding="utf-8") as out:
        for read in reads:
            out.write(json.dumps(point_of(read, id(read) in chosen)) + "\n")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
