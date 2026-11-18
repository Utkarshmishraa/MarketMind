"""T-3132: build config/friction_table.json, the one measured table of what crossing the spread costs on one side of an
option trade (owner 6 Nov 2026: no assumed values in costs, spreads or fills; measured or from a primary source). RESEARCH
TOOL: reads one after-close copy read-only, writes one data file, no Kite, no live store.

Sources and populations, per class and said in the file:
* TAPE, STOCK: the recorded live quotes (live_sessions/<day>/{option_quotes,desk_quotes}.ndjson) of the contracts the system
  actually made an idea on that session (paper ledger). The tape of every watched stock contract averages about 1.4 %
  half-spread on thin far contracts against 0.77 to 0.88 % quoted at the ideas' own fills, so charging it would be as false
  as an assumed figure; the all-contract mean stays in the file (``all_quotes``) for the record. The lean of this choice is
  stated: these are contracts the system selected, and a backtest may pick a thinner one.
* TAPE, NIFTY and BANKNIFTY: every recorded contract (they are few and near the money; too few idea rows to cut further).
* CHAIN: the chain snapshots of the market-data store (snapshots.db, source KITE_LIVE only): FINNIFTY and MIDCPNIFTY, whose
  contracts the tape does not hold. Only strikes within 3 % of spot, what the strike rule can choose. Never mixed with the tape.

One reading per contract per minute (the first usable quote), so a contract quoted often does not outweigh one quoted
rarely inside its minute. Dropped and counted: a stale quote (over 60 s old), one-sided or crossed, a mid under Re 1.
Half-spread = (ask - bid) / 2 as % of mid.

Cells: class | moneyness | time of day | premium band, and the wider cells a thin one falls to (``*`` = any). A cell below
MIN_N readings or MIN_SESSIONS sessions is kept with its sample so it says so, and never answers a lookup. The figure a
lookup charges is the MEAN (a rupee cost adds up as a mean); median and p90 are kept beside it.

Execution excess: the owner's completed orders against the quotes on both sides of each order (mid interpolated to the
order time): real order cost minus quoted half-spread, class by order type. Aggregates only: no order, price or quantity
goes into the file. A sample of one trader, at his moments, on 30-second quotes; limit orders that did not fill are not
in it, so a limit figure is favourably selected.

    python -m backtest.tools.friction_table --data <copy dir> --out config/friction_table.json
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
from array import array
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import shared.session
from backtest.core import file_name
from option_charges import INDEX_CLASSES, load_costs, moneyness_band, option_class
from jobs.store_move import _read_only
from quote_tape import IST, LIVE_SOURCES, TAPE_FILES
from shared.contracts.capture_coverage import read_coverage, used_coverage_line
from shared.contracts.kite_names import INDEX_SPOT_NAMES

SCHEMA = "friction_table/1"
MIN_N, MIN_SESSIONS = 300, 10
STALE_S = 60
MIN_MID = 1.0
CHAIN_CLASSES = ("FINNIFTY", "MIDCPNIFTY")
CHAIN_WITHIN_PCT = 3.0
POPULATION = {"STOCK": "contracts the system made an idea on that session", "NIFTY": "every recorded contract",
              "BANKNIFTY": "every recorded contract", "FINNIFTY": "chain strikes within 3 % of spot",
              "MIDCPNIFTY": "chain strikes within 3 % of spot"}
ORDER_QUOTE_S = 45   # an order is measured only with a usable quote this close on each side of it
# band edges in minutes after the continuous open: the opening minutes apart, the session's own bars after them. T-4121:
# the open is the session owner's (shared.session.grid_open of the build day's era: 09:15 in every era so far), so the
# written table's minute-of-day bands are 09:15-09:20 ... 15:00-15:30 as before, never a copied 09:15
BAND_EDGES = (0, 5, 15, 45, 135, 255, 345, 375)
PREMIUM_BANDS = [[20, "<20"], [50, "20-50"], [150, "50-150"], [400, "150-400"], [None, ">=400"]]


def _clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def time_bands(day: date | None = None) -> list[list]:
    """[from, to, label] minute-of-day bands on ``day``'s continuous open (default: today's era, IST)."""
    day = day or shared.session.SYSTEM_CLOCK.now().astimezone(shared.session.IST).date()
    opened = shared.session.grid_open(day)
    base = opened.hour * 60 + opened.minute
    return [[base + a, base + b, f"{_clock(base + a)}-{_clock(base + b)}"] for a, b in zip(BAND_EDGES, BAND_EDGES[1:])]


def _time_label(minute: int, bands: list[list]) -> str | None:
    return next((label for start, end, label in bands if start <= minute < end), None)


def _band_label(mid: float) -> str:
    return next(label for ceiling, label in PREMIUM_BANDS if ceiling is None or mid < ceiling)


def half_spread_pct(bid, ask) -> float | None:
    """(ask - bid) / 2 as % of mid; None for a quote this table does not read (one-sided, crossed, mid under Re 1)."""
    if not (isinstance(bid, (int, float)) and isinstance(ask, (int, float))) or not (bid > 0 and ask > bid):
        return None
    mid = (bid + ask) / 2
    return (ask - bid) / 2 / mid * 100 if mid >= MIN_MID else None


class Cells:
    """Readings per key: half-spreads in a compact array, sessions in a set, for the exact cell and its wider cells."""

    def __init__(self) -> None:
        self.values: dict[str, array] = defaultdict(lambda: array("f"))
        self.sessions: dict[str, set] = defaultdict(set)

    def add(self, cls: str, money: str | None, when: str, band: str, half: float, day: str) -> None:
        money = money or "unknown"
        for key in (f"{cls}|{money}|{when}|{band}", f"{cls}|{money}|*|{band}", f"{cls}|*|{when}|{band}", f"{cls}|*|*|{band}",
                    f"{cls}|*|*|*"):
            self.values[key].append(half)
            self.sessions[key].add(day)

    def rows(self) -> dict[str, list]:
        """{key: [n, sessions, mean, median, p90]}, percent of mid to 3 places."""
        out = {}
        for key in sorted(self.values):
            values = sorted(self.values[key])
            n = len(values)
            out[key] = [n, len(self.sessions[key]), round(sum(values) / n, 3), round(values[n // 2], 3),
                        round(values[min(n - 1, int(n * 0.9))], 3)]
        return out


class Spots:
    """Underlying closes per minute from the recorded 1-minute bars, one symbol-day held at a time per symbol."""

    def __init__(self, bars_root: Path) -> None:
        self.root = bars_root
        self.held: dict[tuple[str, str], dict | None] = {}

    def at(self, underlying: str, day: str, epoch: float) -> float | None:
        import pyarrow.parquet as pq
        name = file_name(INDEX_SPOT_NAMES.get(underlying) or underlying)
        key = (name, day)
        if key not in self.held:
            if len(self.held) > 600:
                self.held.clear()
            path = self.root / f"symbol={name}" / f"date={day}" / "part.parquet"
            try:
                rows = pq.read_table(path, columns=["ts_open", "c"]).to_pylist()
                self.held[key] = {int(r["ts_open"].timestamp() // 60): r["c"] for r in rows}
            except (OSError, ValueError):
                self.held[key] = None
        closes = self.held[key]
        if not closes:
            return None
        minute = int(epoch // 60)
        return closes.get(minute) or closes.get(minute - 1) or closes.get(minute - 2)


def _epoch(text) -> float | None:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=IST)).timestamp()


def read_ideas(db: Path) -> dict[str, set]:
    """{session: the option contracts the system made an idea on}, from the paper ledger, read-only."""
    conn = _read_only(Path(db).resolve())
    try:
        out: dict[str, set] = {}
        for day, symbol in conn.execute("select session,tradingsymbol from paper_ledger where kind='OPTION' and tradingsymbol is not null"):
            out.setdefault(day, set()).add(symbol)
        return out
    finally:
        conn.close()


def read_tape(live: Path, spots: Spots, cells: Cells, bands: list[list], quality: dict, sessions: dict,
              ideas: dict, everyone: array, orders: dict | None = None, used: dict | None = None) -> dict:
    """Every session folder of the tape into ``cells``; the quotes of the contracts in ``orders`` ({day: {symbol: [...]}})
    are returned as {day: {symbol: [(epoch, bid, ask)]}} for the execution excess. ``everyone``: every stock reading,
    for the all-contract figure kept beside the table. ``used`` ({day: {symbol}}) collects the contracts whose quotes
    entered a cell (T-3515: the report states their capture coverage)."""
    held: dict = {}
    for day in sorted(p.name for p in live.iterdir() if p.is_dir()):
        wanted = (orders or {}).get(day) or {}
        seen: set[tuple[str, int]] = set()
        for name in TAPE_FILES:
            path = live / day / name
            if not path.is_file():
                continue
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        quality["bad_lines"] += 1
                        continue
                    q = row.get("q") or {}
                    if q.get("source") not in LIVE_SOURCES:
                        continue
                    leg, symbol, epoch = q.get("leg") or {}, q.get("tradingsymbol") or "", _epoch(row.get("r"))
                    if not symbol or epoch is None:
                        continue
                    bid, ask = leg.get("bidprice"), leg.get("askPrice")
                    half = half_spread_pct(bid, ask)
                    if symbol in wanted and half is not None:
                        held.setdefault(day, {}).setdefault(symbol, []).append((epoch, float(bid), float(ask)))
                    cls = option_class(q.get("underlying") or symbol)
                    if cls in CHAIN_CLASSES or cls == "SENSEX" or cls == "BANKEX":
                        quality[f"{cls}|tape_not_used"] += 1
                        continue
                    key = (symbol, int(epoch // 60))
                    if key in seen:
                        continue
                    seen.add(key)
                    quality[f"{cls}|contract_minutes"] += 1
                    quoted = _epoch(q.get("timestamp"))
                    if quoted is not None and epoch - quoted > STALE_S:
                        quality[f"{cls}|stale"] += 1
                        continue
                    if half is None:
                        quality[f"{cls}|unusable"] += 1
                        continue
                    local = datetime.fromtimestamp(epoch, IST)
                    when = _time_label(local.hour * 60 + local.minute, bands)
                    if when is None:
                        quality[f"{cls}|outside_session"] += 1
                        continue
                    if cls == "STOCK":
                        everyone.append(half)
                        if symbol not in (ideas.get(day) or ()):
                            quality["STOCK|not_an_idea_contract"] += 1
                            continue
                    spot = spots.at(q.get("underlying") or "", day, epoch)
                    money = moneyness_band(q.get("option_type"), q.get("strike"), spot)
                    cells.add(cls, money, when, _band_label((bid + ask) / 2), half, day)
                    sessions[cls].add(day)
                    if used is not None:
                        used.setdefault(day, set()).add(symbol)
        seen.clear()
    return held


def read_chain(db: Path, cells: Cells, bands: list[list], quality: dict, sessions: dict) -> None:
    """FINNIFTY and MIDCPNIFTY from the chain store. KITE_LIVE snapshots only, so a stale or closed book never counts."""
    conn = _read_only(Path(db).resolve())
    try:
        marks = ",".join("?" * len(CHAIN_CLASSES))
        for symbol, at, spot, strike, side, bid, ask in conn.execute(
                f"select s.symbol,s.captured_at,s.spot,r.strike,r.side,r.bid,r.ask from chain_snapshots s join chain_rows r "
                f"on r.snapshot_id=s.id where s.source='KITE_LIVE' and s.symbol in ({marks})", CHAIN_CLASSES):
            half = half_spread_pct(bid, ask)
            quality[f"{symbol}|chain_rows"] += 1
            if half is None:
                quality[f"{symbol}|unusable"] += 1
                continue
            epoch = _epoch(at)
            if epoch is None:
                continue
            local = datetime.fromtimestamp(epoch, IST)
            when = _time_label(local.hour * 60 + local.minute, bands)
            if when is None:
                quality[f"{symbol}|outside_session"] += 1
                continue
            day = local.date().isoformat()
            if not spot or abs(strike - spot) / spot * 100 > CHAIN_WITHIN_PCT:
                quality[f"{symbol}|far_strike"] += 1
                continue
            cells.add(symbol, moneyness_band(side, strike, spot), when, _band_label((bid + ask) / 2), half, day)
            sessions[symbol].add(day)
    finally:
        conn.close()


def read_orders(db: Path) -> dict:
    """{session: {symbol: [order]}} of the owner's completed orders, read-only. Nothing from here is written but aggregates."""
    conn = _read_only(Path(db).resolve())
    out: dict = {}
    try:
        for session, symbol, side, kind, price, at_exchange, placed in conn.execute(
                "select session,tradingsymbol,transaction_type,order_type,average_price,exchange_placed_at,placed_at "
                "from broker_orders where status='COMPLETE' and average_price>0"):
            epoch = _epoch(at_exchange or placed)
            if epoch is not None:
                out.setdefault(session, {}).setdefault(symbol, []).append(
                    {"at": epoch, "side": side, "type": kind, "price": price})
    finally:
        conn.close()
    return out


def execution_excess(orders: dict, quotes: dict) -> dict:
    """Real order cost against the mid at the order, minus the quoted half-spread there, % of premium. {class group|order
    type: {n, cost_mean, quoted_half_mean, excess_mean, sessions}}; a group's figures are means over its orders."""
    groups: dict[str, dict] = defaultdict(lambda: {"cost": [], "half": [], "sessions": set()})
    for day, by_symbol in orders.items():
        for symbol, placed in by_symbol.items():
            series = sorted((quotes.get(day) or {}).get(symbol) or [])
            keys = [q[0] for q in series]
            for order in placed:
                i = bisect.bisect_right(keys, order["at"])
                if i == 0 or i == len(series):
                    continue
                before, after = series[i - 1], series[i]
                age_b, age_a = order["at"] - before[0], after[0] - order["at"]
                if age_b > ORDER_QUOTE_S or age_a > ORDER_QUOTE_S:
                    continue
                weight = age_b / (age_b + age_a) if age_b + age_a > 0 else 0.5
                mid_b, mid_a = (before[1] + before[2]) / 2, (after[1] + after[2]) / 2
                mid = mid_b + (mid_a - mid_b) * weight
                sign = 1 if order["side"] == "BUY" else -1
                cls = option_class(symbol)
                group = f"{'INDEX' if cls in INDEX_CLASSES else 'STOCK'}|{order['type']}"
                groups[group]["cost"].append(sign * (order["price"] - mid) / mid * 100)
                groups[group]["half"].append((before[2] - before[1]) / 2 / mid_b * 100)
                groups[group]["sessions"].add(day)
    out = {}
    for group, g in sorted(groups.items()):
        n = len(g["cost"])
        cost, half = sum(g["cost"]) / n, sum(g["half"]) / n
        out[group] = {"n": n, "sessions": len(g["sessions"]), "cost_mean": round(cost, 3), "quoted_half_mean": round(half, 3),
                      "excess_mean": round(cost - half, 3)}
    return out


def quote_coverage(capture_root: Path, used: dict) -> str:
    """T-3515: one line on how much of the tape's contracts the collector's capture held on those sessions (its stored
    coverage records, capture/coverage-<day>.json, read-only); a session without a record is named as unknown."""
    return used_coverage_line({day: read_coverage(capture_root, day) for day in used}, used)


def build(data: Path) -> dict:
    live = data / "replay-data" / "data" / "live_sessions"
    bands = time_bands()
    cells, quality, sessions = Cells(), defaultdict(int), defaultdict(set)
    orders = read_orders(data / "tracker-state" / "data" / "tracker.sqlite3")
    spots = Spots(data / "replay-data" / "data" / "market_minds" / "bars_1m")
    ideas = read_ideas(data / "jobs-state" / "data" / "orchestrator-paper-ledger.sqlite3")
    everyone = array("f")
    used: dict = {}
    quotes = read_tape(live, spots, cells, bands, quality, sessions, ideas, everyone, orders, used)
    read_chain(data / "insight-data-state" / "data" / "snapshots.db", cells, bands, quality, sessions)
    rows = cells.rows()
    classes = {cls: {"source": "CHAIN" if cls in CHAIN_CLASSES else "TAPE", "population": POPULATION[cls],
                     "sessions": len(days), "first": min(days), "last": max(days), "readings": rows[f"{cls}|*|*|*"][0]}
               for cls, days in sorted(sessions.items())}
    ordered = sorted(everyone)
    classes["STOCK"]["all_quotes"] = {"readings": len(ordered), "mean": round(sum(ordered) / len(ordered), 3),
                                      "median": round(ordered[len(ordered) // 2], 3),
                                      "note": "every watched stock contract; not charged"}
    days = sorted({d for s in sessions.values() for d in s})
    label = (f"Kite quotes, the broker's feed, {len(days)} sessions {days[0]} to {days[-1]}, sampled about every 30 s: "
             "not independent of Kite, one rising market only, watched contracts lean to what the system selected; "
             "no falling or panic market in it. Not a spread of any earlier year.")
    body = {"schema": SCHEMA, "built_by": "backtest.tools.friction_table", "label": label, "statistic": "mean",
            "sessions": days, "min_n": MIN_N, "min_sessions": MIN_SESSIONS,
            "cell_key": "class|moneyness|time of day|premium band; * = any",
            "falls_to": "a cell below min_n or min_sessions: the same without time, then without moneyness, then the class",
            "classes": classes, "unmeasured_falls_to": load_costs()["slippage"]["unmeasured_falls_to"],
            "unmeasured": "these indices have no quotes here: each reads the stated class and every read says so",
            "time_bands": bands, "premium_bands": PREMIUM_BANDS,
            "execution_excess": {"label": ("the owner's completed orders, real cost minus quoted half-spread, % of premium; one "
                                           "trader, his moments, 30 s quotes; unfilled limit orders are missing, so a LIMIT "
                                           "figure is favourably selected and is not charged"),
                                 "charged": ["INDEX|MARKET"],
                                 "groups": execution_excess(orders, quotes)},
            "quality": dict(sorted(quality.items())), "cells": rows,
            "quote_coverage": quote_coverage(data / "replay-data" / "data" / "market_minds", used)}
    import hashlib
    body["version"] = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:12]
    return body


def write(body: dict, out: Path) -> None:
    """One cell per line, so a rebuild's diff reads cell by cell."""
    head = {k: v for k, v in body.items() if k != "cells"}
    text = json.dumps(head, indent=1, sort_keys=True)[:-2]
    cells = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in body["cells"].items())
    tmp = out.with_suffix(".tmp")
    tmp.write_text(f'{text},\n "cells": {{\n{cells}\n }}\n}}\n', encoding="utf-8", newline="\n")
    os.replace(tmp, out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, required=True, help="an after-close copy (read-only)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    body = build(args.data)
    write(body, args.out)
    print(f"wrote {args.out}: {len(body['cells'])} cells, {len(body['sessions'])} sessions, version {body['version']}")


if __name__ == "__main__":
    main()
