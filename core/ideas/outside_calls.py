"""T-2218 (owner 29 Oct 2026): the OUTSIDE benchmark. The owner pastes a third-party option call (a channel's
"NIFTY 3 NOV 22750 CE above 219, T 250/270/300, SL 180") and MarketMind tracks it on PAPER, with the same fill and cost
rules as its own paper ledger, next to its own ideas. PAPER / SIMULATED, decision support only: an outside call is
never a MarketMind idea, never a recommendation, never an approval and never an order; it is never mixed into the
paper ledger's scores, the HELD track or the backtest. No scraping and no automated reading of any channel: the owner
pastes one call at a time and confirms the parsed result before it is saved.

Three parts, one engine each (owner rule: one purpose, one component):

* ``parse`` (pure, strict): one call text -> {contract, entry trigger, stop, targets, lot} or the reasons it was
  rejected. Nothing is guessed: no direction on the entry, two stops, two contracts, a missing expiry, stop or target,
  a SELL call, or levels in the wrong order are all refused with the reason.
* ``CallStore``: the saved calls, append-only, in their own side file next to the trading database
  (``<db stem>-outside-calls.sqlite3``, ideas.side_stores naming rule), written only by the decisions POST
  (behind the service token, T-1190). UPDATE and DELETE are refused by triggers.
* ``track`` (pure) + ``run``: the nightly paper_ledger batch (jobs) follows every OPEN call on the contract's minute
  bars and the recorded quote tape and writes one row per call to ``paper_outside_calls`` in the paper-ledger file
  (its own table: paper_scores never reads it).

Fill rules (the paper ledger's, ideas/paper_ledger.py):
* levels are touched on the contract's 1-minute bars from the first bar that starts at or after the call time (a bar
  that started before the call is never used: its high may be from before the call);
* entry ABOVE p: the first bar with high >= p; BELOW p: low <= p; RANGE lo-hi: the bar's range meets lo..hi;
* exit: from the bar after the entry bar, low <= stop -> STOP_FIRST, high >= T1 -> T1_BEFORE_STOP; a bar that reaches
  both counts as STOP_FIRST (the order inside one minute is unknown: the conservative side); the call's lot is closed
  at T1 (later targets are reported as reached or not, never added to the P&L); still open after the expiry day's
  last bar -> EXPIRED at that bar's close; never entered by then -> NOT_ENTERED;
* a fill is the recorded ask (entry) / bid (exit) on the quote tape within paper_ledger.TAPE_WINDOW_S of the bar
  (TAPE), else the level (or the bar's open when it gapped through the level) with the cost model's fallback slippage
  (CANDLE);
* costs: paper_ledger.option_costs (config/costs.yaml + the session's paper cost basis), one lot of the contract's own
  lot size from the Kite instrument list. R = (exit - entry fill) / (entry level - stop).

The comparison (``compare_view``) scores outside calls per source and MarketMind's LIVE paper rows and HELD track over
the same weeks with the ONE paper scorer (paper_scores.score_cell: no rate below validation.yaml reporting.min_n), plus
MarketMind's own paper rows on the same contract.
"""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path

from shared.observability.sqlite_pool import pooled_connection
from ideas import clock as clk
from ideas.paper_ledger import (DECIDED, PaperLedger, basis_label, cost_base, option_costs,
                                       tape_entry_quote)

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA_VERSION = "outside_calls/1"
PARSER_VERSION = "outside_call_parser/1"
KIND = "outside-calls"
LABEL = "OUTSIDE CALL / PAPER / SIMULATED"
PROVENANCE = "OUTSIDE_CALL"
NOTE = ("OUTSIDE CALL: a third-party call the owner pasted, followed on paper with MarketMind's paper fill and cost "
        "rules. Not a MarketMind idea, not a recommendation, never an approval; no order was or will be placed, "
        "modified or cancelled. Never counted in MarketMind's own paper scores or the backtest.")
CONTRACT_DUMP_LOOKBACK_DAYS = 7     # the instrument list of the call day, else the newest of the 7 days before it
INSIGHT_CACHE_ENV = "INSIGHT_DATA_CACHE"   # where market-data keeps the daily Kite instrument lists (compose.yaml)
MAX_TEXT = 2000

# ---------------------------------------------------------------------------------------------------------------
# Parser (pure)
# ---------------------------------------------------------------------------------------------------------------
_MONTHS = {"JAN": 1, "JANUARY": 1, "FEB": 2, "FEBRUARY": 2, "MAR": 3, "MARCH": 3, "APR": 4, "APRIL": 4, "MAY": 5,
           "JUN": 6, "JUNE": 6, "JUL": 7, "JULY": 7, "AUG": 8, "AUGUST": 8, "SEP": 9, "SEPT": 9, "SEPTEMBER": 9,
           "OCT": 10, "OCTOBER": 10, "NOV": 11, "NOVEMBER": 11, "DEC": 12, "DECEMBER": 12}
_MON = "(?:" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + ")"
_ORD = r"(?:ST|ND|RD|TH)?"
_NUM = r"\d+(?:\.\d+)?"
_CONTRACT = re.compile(
    r"\b(?P<und>[A-Z][A-Z0-9&\-]{1,19})\s+"
    rf"(?:(?P<d1>\d{{1,2}}){_ORD}[\s\-]*(?P<m1>{_MON})(?:[\s\-]+(?P<y1>20\d\d))?\s+"
    rf"|(?P<m2>{_MON})[\s\-]*(?P<d2>\d{{1,2}}){_ORD}(?:[\s\-]+(?P<y2>20\d\d))?\s+"
    rf"|(?P<m3>{_MON})(?:[\s\-]+(?P<y3>20\d\d))?\s+)?"
    r"(?P<strike>\d{2,6}(?:\.\d{1,2})?)\s*(?P<type>CE|PE|CALL|PUT)\b")
_NOT_UNDERLYING = frozenset({"BUY", "SELL", "CALL", "PUT", "TRADE", "OPTION", "OPTIONS", "INTRADAY", "HERO", "ZERO",
                             "BTST", "STBT", "FOR", "IN", "ABOVE", "BELOW", "NEAR", "AT", "ENTRY", "STRIKE"} | set(_MONTHS))
_TWO_WORD_NAMES = ((r"\bBANK\s+NIFTY\b", "BANKNIFTY"), (r"\bNIFTY\s+BANK\b", "BANKNIFTY"),
                   (r"\bFIN\s+NIFTY\b", "FINNIFTY"), (r"\bMIDCAP\s+NIFTY\b", "MIDCPNIFTY"),
                   (r"\bMIDCP\s+NIFTY\b", "MIDCPNIFTY"), (r"\bNIFTY\s+50\b", "NIFTY"))
_SHORT_SIDE = re.compile(r"\b(?:SELL|SHORT|WRITE)\b")
_STOP = re.compile(rf"\b(?:STOP\s*LOSS|STOPLOSS|SL|STOP)\b\s*[:=\-]?\s*(?:BELOW|BLW|UNDER|<=?|@)?\s*(?P<v>{_NUM})")
_TARGET_N = re.compile(rf"\b(?:TARGET|TGT|TP|T)\s?(?P<i>[1-9])\b\s*[:=\-]?\s*(?P<v>{_NUM})")
_TARGET_LIST = re.compile(rf"\b(?:TARGETS?|TGTS?|TRGTS?|TP|T)\b\s*[:=\-]?\s*(?P<v>{_NUM}(?:\s*(?:/|,|-|&|\bAND\b|\s)\s*{_NUM})*)")
_LOT = re.compile(r"\b(?:LOT\s*SIZE|LOT|QTY|QUANTITY)\b\s*[:=\-]?\s*(?P<v>\d+)\b")
_ABOVE = re.compile(rf"(?:\b(?:ABOVE|ABV|OVER)\b|>=?)\s*[:=\-]?\s*(?:RS\.?\s*)?(?P<v>{_NUM})")
_BELOW = re.compile(rf"(?:\b(?:BELOW|BLW|UNDER)\b|<=?)\s*[:=\-]?\s*(?:RS\.?\s*)?(?P<v>{_NUM})")
_RANGE = re.compile(rf"\b(?:BUY|ENTRY|BETWEEN|RANGE|ZONE)\b\s*[:=\-]?\s*(?:@|AT|AROUND|NEAR)?\s*(?P<lo>{_NUM})\s*(?:-|TO)\s*(?P<hi>{_NUM})")
_UNDIRECTED = re.compile(rf"(?:\b(?:BUY|ENTRY|CMP|AT|AROUND|NEAR)\b\s*[:=\-]?\s*@?\s*|@\s*)(?P<v>{_NUM})")

FORMATS = (
    "NIFTY 3 NOV 22750 CE above 219, target 250/270/300, SL 180, lot 65",
    "BUY BANKNIFTY 25TH NOV 51000 PE ABOVE 320 T1 350 T2 380 SL 290",
    "PERSISTENT NOV 5900 CE buy between 180-185 TGT 200-220 STOP LOSS 165",
    "NIFTY NOV 4 22800 CE below 150 targets 170, 190 sl 130",
)


def _normal(text: str) -> str:
    out = str(text or "").upper()
    out = re.sub(r"[‐-―−]", "-", out)            # unicode dashes / minus
    out = re.sub(r"(?<=\d),(?=\d{3}\b)", "", out)                # 1,250 -> 1250
    out = re.sub(r"[^A-Z0-9&.\-/:@,<>=+ ]", " ", out)            # emojis, newlines, brackets
    for pattern, name in _TWO_WORD_NAMES:
        out = re.sub(pattern, name, out)
    return re.sub(r"\s+", " ", out).strip()


def _blank(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        for i in range(start, end):
            chars[i] = " "
    return "".join(chars)


def _distinct(values: list[float]) -> list[float]:
    return list(dict.fromkeys(values))


def _expiry(m: re.Match, called: date) -> tuple[dict | None, str | None]:
    """{expiry, expiry_month, expiry_style} from the contract match, or (None, reason). A year left out is the first
    such date on or after the call day (a 2 JAN call pasted on 30 Dec is next January)."""
    day, mon, year = (m["d1"], m["m1"], m["y1"]) if m["m1"] else (m["d2"], m["m2"], m["y2"]) if m["m2"] else \
        (None, m["m3"], m["y3"])
    if mon is None:
        return None, "the expiry is missing: write it as in 'NIFTY 3 NOV 22750 CE' (day and month, or the month)"
    month = _MONTHS[mon]
    if day is None:
        y = int(year) if year else (called.year if month >= called.month else called.year + 1)
        if (y, month) < (called.year, called.month):
            return None, f"the expiry month {mon} {y} is before the call day {called.isoformat()}"
        return {"expiry": None, "expiry_month": f"{y:04d}-{month:02d}", "expiry_style": "MONTH"}, None
    try:
        when = date(int(year) if year else called.year, month, int(day))
        if not year and when < called:
            when = date(called.year + 1, month, int(day))
    except ValueError:
        return None, f"the expiry {day} {mon}{' ' + year if year else ''} is not a real date"
    if when < called:
        return None, f"the expiry {when.isoformat()} is before the call day {called.isoformat()}"
    return {"expiry": when.isoformat(), "expiry_month": f"{when.year:04d}-{when.month:02d}", "expiry_style": "DAY"}, None


def parse(text: str, called: date) -> dict:
    """One pasted call -> {"ok": True, "call": {...}, "summary": str} or {"ok": False, "reasons": [...]}. Strict: every
    missing or ambiguous part is a reason, nothing is guessed. ``called``: the IST day of the call (expiry year)."""
    raw = str(text or "")
    if not raw.strip():
        return {"ok": False, "reasons": ["nothing was pasted"]}
    if len(raw) > MAX_TEXT:
        return {"ok": False, "reasons": [f"the text is longer than {MAX_TEXT} characters: paste one call at a time"]}
    norm = _normal(raw)
    reasons: list[str] = []
    if _SHORT_SIDE.search(norm):
        reasons.append("only option BUY calls are followed (the paper cost model covers bought premium only)")
    found = list(_CONTRACT.finditer(norm))
    keys = {(m["und"], m["strike"], m["type"], m["d1"] or m["d2"], m["m1"] or m["m2"] or m["m3"]) for m in found}
    if not found:
        reasons.append("no option contract found: write it as 'NIFTY 3 NOV 22750 CE' (name, expiry, strike, CE/PE)")
        return {"ok": False, "reasons": reasons}
    if len(keys) > 1:
        reasons.append("more than one contract in the text: paste one call at a time")
        return {"ok": False, "reasons": reasons}
    m = found[0]
    underlying = m["und"]
    if underlying in _NOT_UNDERLYING:
        reasons.append(f"no underlying name before the contract ('{underlying}' is not a name)")
    expiry, why = _expiry(m, called)
    if why:
        reasons.append(why)
    rest = _blank(norm, [x.span() for x in found])
    stops = [x for x in _STOP.finditer(rest)]
    stop_values = _distinct([float(x["v"]) for x in stops])
    rest = _blank(rest, [x.span() for x in stops])
    numbered = list(_TARGET_N.finditer(rest))
    rest = _blank(rest, [x.span() for x in numbered])
    listed = list(_TARGET_LIST.finditer(rest))
    rest = _blank(rest, [x.span() for x in listed])
    lots = list(_LOT.finditer(rest))
    rest = _blank(rest, [x.span() for x in lots])
    targets: list[float] = []
    by_index: dict[int, set] = {}
    for x in numbered:
        by_index.setdefault(int(x["i"]), set()).add(float(x["v"]))
    if any(len(v) > 1 for v in by_index.values()):
        reasons.append("the same target number has two different prices")
    from_numbers = [min(by_index[i]) for i in sorted(by_index)]
    from_list = _distinct([float(v) for x in listed for v in re.findall(_NUM, x["v"])])
    if from_numbers and from_list and from_numbers != from_list:
        reasons.append("the targets are written twice with different prices")
    targets = from_numbers or from_list
    if not targets:
        reasons.append("no target found (write 'target 250/270' or 'T1 250 T2 270')")
    if not stop_values:
        reasons.append("no stop loss found (write 'SL 180')")
    elif len(stop_values) > 1:
        reasons.append(f"two different stop losses ({', '.join(f'{v:g}' for v in stop_values)})")
    lot_values = _distinct([int(x["v"]) for x in lots])
    if len(lot_values) > 1:
        reasons.append("two different lot sizes")
    ranges = list(_RANGE.finditer(rest))
    rest_no_range = _blank(rest, [x.span() for x in ranges])
    above = _distinct([float(x["v"]) for x in _ABOVE.finditer(rest_no_range)])
    below = _distinct([float(x["v"]) for x in _BELOW.finditer(rest_no_range)])
    spans = _distinct([(float(x["lo"]), float(x["hi"])) for x in ranges])
    kinds = [k for k, v in (("ABOVE", above), ("BELOW", below), ("RANGE", spans)) if v]
    entry = None
    if not kinds:
        if _UNDIRECTED.search(rest_no_range):
            reasons.append("the entry has no direction: write 'above 219', 'below 219' or 'between 210-219'")
        else:
            reasons.append("no entry price found (write 'above 219')")
    elif len(kinds) > 1 or len(above) > 1 or len(below) > 1 or len(spans) > 1:
        reasons.append("more than one entry price: the entry is ambiguous")
    elif kinds[0] == "RANGE":
        lo, hi = spans[0]
        if lo >= hi:
            reasons.append(f"the entry range {lo:g}-{hi:g} is not low-high")
        entry = {"kind": "RANGE", "low": lo, "high": hi, "level": hi}
    else:
        value = (above or below)[0]
        entry = {"kind": kinds[0], "low": value, "high": value, "level": value}
    stop = stop_values[0] if len(stop_values) == 1 else None
    strike = float(m["strike"])
    reasons.extend(order_reasons(entry, stop, targets, strike, parsed=True))
    if reasons:
        return {"ok": False, "reasons": reasons}
    option_type = {"CALL": "CE", "PUT": "PE"}.get(m["type"], m["type"])
    call = {"underlying": underlying, **expiry, "strike": strike, "option_type": option_type, "side": "BUY",
            "entry": entry, "stop": stop, "targets": targets, "lot_size": lot_values[0] if lot_values else None,
            "parser_version": PARSER_VERSION}
    call["contract"] = contract_name(call)
    return {"ok": True, "call": call, "summary": summary(call)}


def order_reasons(entry: dict | None, stop: float | None, targets: list[float], strike: float | None = None,
                  parsed: bool = False) -> list[str]:
    """The level-order rules of a bought option call (one rule for the parser and the search form): the stop below the
    entry, the first target above it, targets rising, no zero price. A missing level is not checked here. ``parsed``:
    the parser checks the first target against the entry only when a stop was read too (its T-2218 rule)."""
    reasons = []
    if entry and stop is not None and not stop < entry["low"]:
        reasons.append(f"the stop {stop:g} is not below the entry {entry['low']:g} (a bought option's stop is lower)")
    if entry and targets and (stop is not None or not parsed) and not targets[0] > entry["level"]:
        reasons.append(f"the first target {targets[0]:g} is not above the entry {entry['level']:g}")
    if targets and any(b <= a for a, b in zip(targets, targets[1:])):
        reasons.append("the targets are not in rising order")
    if not parsed and stop is not None and targets and not stop < targets[0]:
        reasons.append(f"the stop {stop:g} is not below the first target {targets[0]:g}")
    levels = [strike, *(targets or []), stop] + ([] if parsed or not entry else [entry["level"]])
    if any(v is not None and v <= 0 for v in levels):
        reasons.append("a price is zero")
    return reasons


def paper_ready(call: dict) -> bool:
    """T-2435: a call is followed and scored on paper only with an entry, a stop and at least one target. A call saved
    from the search box without them is WATCH ONLY: its price is shown, it is never scored."""
    return bool(call.get("entry")) and call.get("stop") is not None and bool(call.get("targets"))


WATCH_ONLY_NOTE = ("watch only: no entry, stop and target were given, so this call is not followed or scored on paper; "
                   "its price is shown and a level you gave still alerts")


def contract_name(call: dict) -> str:
    """'NIFTY 3 Nov 2026 22750 CE' / 'PERSISTENT Nov 2026 (monthly) 5900 CE'."""
    strike = f"{call['strike']:g}"
    if call.get("expiry"):
        when = date.fromisoformat(call["expiry"])
        expiry = f"{when.day} {when.strftime('%b')} {when.year}"
    else:
        y, mth = (int(p) for p in call["expiry_month"].split("-"))
        expiry = f"{date(y, mth, 1).strftime('%b')} {y} (monthly)"
    return f"{call['underlying']} {expiry} {strike} {call['option_type']}"


def summary(call: dict) -> str:
    entry, targets = call.get("entry"), call.get("targets") or []
    parts = []
    if entry:
        parts.append(f"buy between {entry['low']:g} and {entry['high']:g}" if entry["kind"] == "RANGE"
                     else f"buy {entry['kind'].lower()} {entry['level']:g}")
    if targets:
        parts.append(f"target{'s' if len(targets) > 1 else ''} {' / '.join(f'{t:g}' for t in targets)}")
    if call.get("stop") is not None:
        parts.append(f"stop {call['stop']:g}")
    if not parts:
        parts.append("watch only (no levels given)")
    if call.get("lot_size"):
        parts.append(f"lot {call['lot_size']}")
    return f"{call['contract']}: {', '.join(parts) if parts else 'watch only (no levels given)'}"


# ---------------------------------------------------------------------------------------------------------------
# The saved calls (decisions writes; jobs and GETs read)
# ---------------------------------------------------------------------------------------------------------------
CALLS_SCHEMA = """
CREATE TABLE IF NOT EXISTS outside_calls (
  call_id TEXT PRIMARY KEY, saved_at TEXT NOT NULL, called_at TEXT NOT NULL, session TEXT NOT NULL,
  source TEXT NOT NULL CHECK (length(trim(source)) > 0), raw_text TEXT NOT NULL, parser_version TEXT NOT NULL,
  call_json TEXT NOT NULL, dedupe_key TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS outside_calls_session ON outside_calls(session);
CREATE TRIGGER IF NOT EXISTS outside_calls_no_update BEFORE UPDATE ON outside_calls
  BEGIN SELECT RAISE(ABORT, 'outside calls are append-only (T-2218)'); END;
CREATE TRIGGER IF NOT EXISTS outside_calls_no_delete BEFORE DELETE ON outside_calls
  BEGIN SELECT RAISE(ABORT, 'outside calls are append-only (T-2218)'); END;
CREATE TABLE IF NOT EXISTS outside_call_marks (
  mark_id TEXT PRIMARY KEY, call_id TEXT NOT NULL, at TEXT NOT NULL,
  mark TEXT NOT NULL CHECK (mark IN ('WATCHING','BOUGHT','CLOSED','WITHDRAWN')), note TEXT);
CREATE INDEX IF NOT EXISTS outside_call_marks_call ON outside_call_marks(call_id, at);
CREATE TRIGGER IF NOT EXISTS outside_call_marks_no_update BEFORE UPDATE ON outside_call_marks
  BEGIN SELECT RAISE(ABORT, 'outside call marks are append-only (T-2435)'); END;
CREATE TRIGGER IF NOT EXISTS outside_call_marks_no_delete BEFORE DELETE ON outside_call_marks
  BEGIN SELECT RAISE(ABORT, 'outside call marks are append-only (T-2435)'); END;
"""
# T-2435: the watchlist state of a call is its NEWEST mark (append-only rows; a call with none is WATCHING). CLOSED /
# WITHDRAWN take it off the watchlist; the call row itself never changes.
MARKS = ("WATCHING", "BOUGHT", "CLOSED", "WITHDRAWN")
# T-2425: a call pasted by mistake is WITHDRAWN (one append-only mark; the call row and its history stay)
WITHDRAWN_NOTE = "withdrawn (pasted by mistake): kept in the history, not followed and left out of every score"
OPEN_MARKS = ("WATCHING", "BOUGHT")
DEFAULT_SOURCE = "Liquide"   # owner 30 Oct: the usual source; the field stays free (Telegram, any other name)


class CallError(Exception):
    def __init__(self, status: int, problem) -> None:
        super().__init__(str(problem))
        self.status, self.problem = status, problem


def calls_path(trading_db: "str | Path") -> Path:
    from ideas.side_stores import side_path
    return side_path(trading_db, KIND)


class CallStore:
    """The owner's pasted calls. ``connect`` creates the schema (the POST); ``read`` never creates anything."""

    def __init__(self, database_path: "str | Path") -> None:
        self.database_path = Path(database_path)

    @contextmanager
    def connect(self) -> Iterator:
        with pooled_connection(self.database_path, busy_ms=30000, foreign_keys=False) as conn:
            conn.executescript(CALLS_SCHEMA)
            yield conn

    def calls(self, through: str | None = None) -> list[dict]:
        """Every saved call (oldest first), read only; [] when none was ever saved."""
        if not self.database_path.is_file():
            return []
        with pooled_connection(self.database_path, busy_ms=500, foreign_keys=False) as conn:
            conn.execute("PRAGMA query_only = ON")
            try:
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='outside_calls'").fetchone() is None:
                    return []
                sql, args = "SELECT * FROM outside_calls", ()
                if through:
                    sql, args = sql + " WHERE session<=?", (through,)
                rows = [dict(r) for r in conn.execute(sql + " ORDER BY called_at, saved_at, rowid", args)]
            finally:
                conn.execute("PRAGMA query_only = OFF")
        for row in rows:
            row["call"] = json.loads(row.pop("call_json"))
        return rows

    def marks(self) -> dict[str, list[dict]]:
        """call_id -> its marks, oldest first (read only; {} when none was ever written)."""
        if not self.database_path.is_file():
            return {}
        with pooled_connection(self.database_path, busy_ms=500, foreign_keys=False) as conn:
            conn.execute("PRAGMA query_only = ON")
            try:
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='outside_call_marks'").fetchone() is None:
                    return {}
                rows = [dict(r) for r in conn.execute("SELECT * FROM outside_call_marks ORDER BY at, rowid")]
            finally:
                conn.execute("PRAGMA query_only = OFF")
        out: dict[str, list[dict]] = {}
        for r in rows:
            out.setdefault(r["call_id"], []).append(r)
        return out


def state_of(marks: list[dict] | None) -> str:
    """The watchlist state: the newest mark, WATCHING when there is none."""
    return marks[-1]["mark"] if marks else "WATCHING"


def _insert_mark(conn, call_id: str, mark_name: str, at: datetime, note=None) -> dict:
    row = {"mark_id": f"om-{uuid.uuid4().hex[:16]}", "call_id": call_id, "at": at.isoformat(), "mark": mark_name,
           "note": (str(note).strip()[:200] or None) if note else None}
    conn.execute("INSERT INTO outside_call_marks (mark_id, call_id, at, mark, note) VALUES (?,?,?,?,?)",
                 tuple(row.values()))
    return row


def mark(trading_db: "str | Path", call_id: str, body: dict) -> dict:
    """POST .../{call_id}/mark: one append-only mark (BOUGHT, CLOSED, WITHDRAWN or back to WATCHING). A closed or
    withdrawn call takes no further mark; the same mark twice in a row is refused."""
    wanted = str(body.get("mark") or "").strip().upper()
    if wanted not in MARKS:
        raise CallError(422, f"the mark must be one of {', '.join(MARKS)}")
    now = clk.now(clk.IST)
    with CallStore(calls_path(trading_db)).connect() as conn:
        if conn.execute("SELECT 1 FROM outside_calls WHERE call_id=?", (call_id,)).fetchone() is None:
            raise CallError(404, "no such outside call")
        last = conn.execute("SELECT mark FROM outside_call_marks WHERE call_id=? ORDER BY at DESC, rowid DESC LIMIT 1",
                            (call_id,)).fetchone()
        current = last[0] if last else "WATCHING"
        if current in ("CLOSED", "WITHDRAWN"):
            raise CallError(409, f"this call is already {current.lower()}")
        if current == wanted:
            raise CallError(409, f"this call is already {wanted.lower()}")
        row = _insert_mark(conn, call_id, wanted, now, body.get("note"))
    _log.info("outside_call_marked call_id=%s mark=%s", call_id, wanted)
    return {**row, "label": LABEL}


def _called_at(value, now: datetime) -> datetime:
    """The call's moment (IST): now, an 'HH:MM' of today, or an ISO time; never in the future."""
    if value in (None, ""):
        return now
    text = str(value).strip()
    try:
        if re.fullmatch(r"\d{1,2}:\d{2}", text):
            at = datetime.combine(now.date(), time.fromisoformat(text.zfill(5)), clk.IST)
        else:
            at = datetime.fromisoformat(text.replace("Z", "+00:00"))
            at = at if at.tzinfo else at.replace(tzinfo=clk.IST)
    except ValueError as exc:
        raise CallError(422, "the call time must be HH:MM (today, IST) or an ISO time") from exc
    at = at.astimezone(clk.IST)
    if at > now + timedelta(minutes=1):
        raise CallError(422, "the call time is in the future")
    return at


def _source(body: dict) -> str:
    source = re.sub(r"\s+", " ", str(body.get("source") or "")).strip()[:80]
    return source or DEFAULT_SOURCE


def _level(value, name: str) -> float | None:
    if value in (None, ""):
        return None
    number = _f(value)
    if number is None:
        raise CallError(422, f"the {name} must be a number")
    return number


def call_from_contract(row: dict, levels: dict | None) -> dict:
    """T-2435 search path: the call of one Kite catalogue contract (watch_market.parse_instruments row) with the
    optional levels {entry_kind ABOVE|BELOW, entry, stop, targets}. The level rules are the parser's (order_reasons);
    a call without entry, stop and target is WATCH ONLY."""
    levels = levels or {}
    if row.get("exchange") not in ("NFO", "BFO") or row.get("option_type") not in ("CE", "PE"):
        raise CallError(422, "only an option contract (CE / PE) can be added")
    kind = str(levels.get("entry_kind") or "ABOVE").upper()
    if kind not in ("ABOVE", "BELOW", "RANGE"):
        raise CallError(422, "the entry must be above or below a price, or a range low-high")
    entry = None
    if kind == "RANGE":
        low, high = _level(levels.get("entry_low"), "entry low"), _level(levels.get("entry_high"), "entry high")
        if (low is None) != (high is None):
            raise CallError(422, {"reasons": ["give both ends of the entry range (low and high)"]})
        if low is not None:
            if low >= high:
                raise CallError(422, {"reasons": [f"the entry range {low:g}-{high:g} is not low-high"]})
            entry = {"kind": "RANGE", "low": low, "high": high, "level": high}
    else:
        entry_value = _level(levels.get("entry"), "entry")
        if entry_value is not None:
            entry = {"kind": kind, "low": entry_value, "high": entry_value, "level": entry_value}
    stop = _level(levels.get("stop"), "stop")
    lot = _level(levels.get("lot"), "lot")
    if lot is not None and (lot <= 0 or lot != int(lot)):
        raise CallError(422, {"reasons": ["the lot must be a whole number of units"]})
    raw_targets = levels.get("targets") or []
    if isinstance(raw_targets, str):
        raw_targets = re.findall(_NUM, raw_targets)
    targets = [t for t in (_level(v, "target") for v in list(raw_targets)[:5]) if t is not None]
    reasons = order_reasons(entry, stop, targets, _f(row.get("strike")))
    if reasons:
        raise CallError(422, {"reasons": reasons})
    expiry = str(row.get("expiry") or "")[:10]
    call = {"underlying": str(row.get("underlying") or "").upper(), "expiry": expiry, "expiry_month": expiry[:7],
            "expiry_style": "DAY", "strike": float(row["strike"]), "option_type": row["option_type"], "side": "BUY",
            "entry": entry, "stop": stop, "targets": targets,
            "lot_size": int(lot) if lot is not None else (int(row["lot_size"]) if row.get("lot_size") else None),
            "parser_version": "outside_call_search/1", "tradingsymbol": str(row.get("symbol") or row.get("tradingsymbol")),
            "instrument_token": int(row["instrument_token"]), "exchange": row.get("exchange")}
    call["contract"] = contract_name(call)
    return call


def catalogue_dump_row(row: dict) -> dict:
    """A watch_market catalogue row in the Kite instrument-list shape resolve_contract reads."""
    return {"name": row.get("underlying"), "instrument_type": row.get("option_type"), "strike": row.get("strike"),
            "expiry": row.get("expiry"), "tradingsymbol": row.get("symbol"), "instrument_token": row.get("instrument_token"),
            "lot_size": row.get("lot_size"), "exchange": row.get("exchange")}


def _state(body: dict) -> str:
    state = str(body.get("state") or "WATCHING").strip().upper()
    if state not in OPEN_MARKS:
        raise CallError(422, "add the call as WATCHING or BOUGHT")
    return state


def build_call(body: dict, at: datetime, contract: dict | None = None, catalogue: list[dict] | None = None) -> dict:
    """The parsed call of a request: the search path's catalogue ``contract`` with its levels, else the pasted text.
    A pasted call gets its Kite contract from the in-memory ``catalogue`` when it holds it (never a Kite call)."""
    if contract is not None:
        try:
            call = call_from_contract(contract, body.get("levels"))
        except CallError as exc:
            problem = exc.problem
            return {"ok": False, "reasons": problem["reasons"] if isinstance(problem, dict) else [str(problem)]}
        parsed = {"ok": True, "call": call, "summary": summary(call)}
    else:
        parsed = parse(body.get("text"), at.date())
    if parsed["ok"] and not parsed["call"].get("tradingsymbol") and catalogue:
        found = resolve_contract(parsed["call"], [catalogue_dump_row(r) for r in catalogue
                                                  if r.get("exchange") in ("NFO", "BFO")])
        if found:
            parsed["call"].update(tradingsymbol=found["tradingsymbol"], instrument_token=found["instrument_token"],
                                  exchange=found.get("exchange"))
            parsed["call"]["lot_size"] = parsed["call"].get("lot_size") or found.get("lot_size")
    if parsed["ok"] and not paper_ready(parsed["call"]):
        parsed["paper"] = WATCH_ONLY_NOTE
    return parsed


def preview(body: dict, contract: dict | None = None, catalogue: list[dict] | None = None) -> dict:
    """POST .../parse: what would be saved (nothing is written)."""
    at = _called_at(body.get("called_at"), clk.now(clk.IST))
    parsed = build_call(body, at, contract, catalogue)
    return {**parsed, "label": LABEL, "source": _source(body), "called_at": at.isoformat(),
            "state": _state(body), "saved": False, "note": NOTE}


def save(trading_db: "str | Path", body: dict, contract: dict | None = None, catalogue: list[dict] | None = None) -> dict:
    """POST: save one confirmed call. The text is parsed again here (the confirmed preview is the same parse of the
    same text); ``confirm`` must be true. A call already saved (same source, contract, entry, stop and day) is refused."""
    if body.get("confirm") is not True:
        raise CallError(422, "confirm the parsed call first (confirm: true)")
    now = clk.now(clk.IST)
    at = _called_at(body.get("called_at"), now)
    state = _state(body)
    parsed = build_call(body, at, contract, catalogue)
    if not parsed["ok"]:
        raise CallError(422, {"reasons": parsed["reasons"]})
    call, source = parsed["call"], _source(body)
    key = hashlib.sha256(json.dumps([source.upper(), at.date().isoformat(), call["contract"], call["entry"],
                                     call["stop"]], sort_keys=True).encode()).hexdigest()[:24]
    row = {"call_id": f"oc-{uuid.uuid4().hex[:16]}", "saved_at": now.isoformat(), "called_at": at.isoformat(),
           "session": at.date().isoformat(), "source": source,
           "raw_text": str(body.get("text") or f"search: {call['contract']}")[:MAX_TEXT],
           "parser_version": PARSER_VERSION, "call_json": json.dumps(call, sort_keys=True), "dedupe_key": key}
    with CallStore(calls_path(trading_db)).connect() as conn:
        if conn.execute("SELECT 1 FROM outside_calls WHERE dedupe_key=?", (key,)).fetchone():
            raise CallError(409, "this call is already saved")
        conn.execute(f"INSERT INTO outside_calls ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                     tuple(row.values()))
        _insert_mark(conn, row["call_id"], state, now)
    _log.info("outside_call_saved call_id=%s contract=%s state=%s", row["call_id"], call["contract"], state)
    return {"call_id": row["call_id"], "called_at": row["called_at"], "source": source, "summary": parsed["summary"],
            "state": state, "paper": parsed.get("paper"), "call": call, "label": LABEL, "note": NOTE}


# ---------------------------------------------------------------------------------------------------------------
# Tracking (pure) and the nightly run (jobs, from ideas.paper_ledger.run)
# ---------------------------------------------------------------------------------------------------------------
TRACK_TABLE = """
CREATE TABLE IF NOT EXISTS paper_outside_calls (
  call_id TEXT PRIMARY KEY, session TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL
  CHECK (status IN ('OPEN','CLOSED')), outcome TEXT NOT NULL, tracked_at TEXT NOT NULL, row_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS paper_outside_calls_session ON paper_outside_calls(session);
"""


def _f(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _touch(entry: dict, bar: dict) -> float | None:
    """The entry price a bar reaches (the level, or the open when the bar gapped through it), or None."""
    lo, hi, op = bar["low"], bar["high"], bar["open"]
    if entry["kind"] == "ABOVE":
        return max(entry["level"], op) if hi >= entry["level"] else None
    if entry["kind"] == "BELOW":
        return min(entry["level"], op) if lo <= entry["level"] else None
    if hi >= entry["low"] and lo <= entry["high"]:
        return min(entry["high"], max(entry["low"], op))
    return None


def track(call_row: dict, contract: dict, bars: list[dict], quote_near, *, expired: bool,
          costs_cfg: dict | None) -> dict:
    """One outside call followed on ``bars`` (1-minute, {at, open, high, low, close}, IST, oldest first; only bars that
    start at or after the call time count) and ``quote_near(symbol, at, side) -> {price, at} | None`` (the recorded
    tape: side BUY = ask, SELL = bid). ``expired``: the bars run through the expiry day. Returns the ledger row (the
    paper ledger's column names, so paper_scores.score_cell scores it unchanged)."""
    call = call_row["call"]
    entry, stop, targets = call["entry"], float(call["stop"]), [float(t) for t in call["targets"]]
    symbol, lot = contract["tradingsymbol"], contract.get("lot_size")
    called_at = datetime.fromisoformat(call_row["called_at"])
    usable = [b for b in bars if b["at"] >= called_at]
    risk = entry["level"] - stop
    row = {"call_id": call_row["call_id"], "session": call_row["session"], "source": call_row["source"],
           "provenance": PROVENANCE, "basis": "PAPER", "label": LABEL, "called_at": call_row["called_at"],
           "contract": call["contract"], "tradingsymbol": symbol, "expiry": contract.get("expiry"),
           "lot_size": lot, "lot_basis": contract.get("lot_basis"), "entry_kind": entry["kind"],
           "card_entry": entry["level"], "stop": stop, "target_1": targets[0], "targets_json": json.dumps(targets),
           "risk_points": round(risk, 4), "levels_valid": 1, "kind": "OPTION", "side": "BUY",
           "entry_at": None, "entry_fill": None, "entry_fill_basis": None, "outcome": "OPEN", "status": "OPEN",
           "exit_type": None, "exit_at": None, "exit_fill": None, "exit_fill_basis": None, "targets_reached": 0,
           "gross_r": None, "gross_rupees_1_lot": None, "costs_rupees_1_lot": None, "net_rupees_1_lot": None,
           "net_r": None, "cost_basis": "NOT_MODELLED", "bars": len(usable), "note": None}

    def fill(at: datetime, level: float, side: str) -> tuple[float, str]:
        quote = quote_near(symbol, at, side) if quote_near else None
        if quote and _f(quote.get("price")):
            return float(quote["price"]), "TAPE"
        return level, "CANDLE"

    entered_i = None
    for i, bar in enumerate(usable):
        level = _touch(entry, bar)
        if level is not None:
            entered_i = i
            row["entry_at"] = bar["at"].isoformat()
            row["entry_fill"], row["entry_fill_basis"] = fill(bar["at"], level, "BUY")
            break
    if entered_i is None:
        if expired:
            row.update(outcome="NOT_ENTERED", status="CLOSED",
                       note="the entry level was not reached before expiry" if usable else "no minute bars after the call")
        elif not usable:
            row["note"] = "no minute bars after the call yet"
        return row
    exit_at = exit_level = None
    for bar in usable[entered_i + 1:]:
        if row["exit_type"] is None:
            if bar["low"] <= stop:
                row.update(outcome="STOP_FIRST", exit_type="STOP")
                exit_at, exit_level = bar["at"], min(stop, bar["open"])
                break
            if bar["high"] >= targets[0]:
                row.update(outcome="T1_BEFORE_STOP", exit_type="TARGET")
                exit_at, exit_level = bar["at"], max(targets[0], bar["open"])
                row["targets_reached"] = sum(bar["high"] >= t for t in targets)
                continue
        else:   # after the T1 exit: later targets reached before the stop (reported, never added to the P&L)
            if bar["low"] <= stop:
                break
            row["targets_reached"] = max(row["targets_reached"], sum(bar["high"] >= t for t in targets))
    if row["exit_type"] is None and expired:
        last = usable[-1]
        row.update(outcome="EXPIRED", exit_type="EXPIRY")
        exit_at, exit_level = last["at"], last["close"]
    if row["exit_type"] is None:
        return row
    row["exit_at"] = exit_at.isoformat()
    row["exit_fill"], row["exit_fill_basis"] = fill(exit_at, exit_level, "SELL")
    row["status"] = "CLOSED"
    entry_fill, exit_fill = row["entry_fill"], row["exit_fill"]
    row["gross_r"] = round((exit_fill - entry_fill) / risk, 4)
    if lot and lot > 0 and costs_cfg is not None:
        try:
            spread = {"entry": 0.0 if row["entry_fill_basis"] == "TAPE" else None,
                      "exit": 0.0 if row["exit_fill_basis"] == "TAPE" else None}
            base = cost_base(row["session"])
            costs = round(float(option_costs(entry_fill, exit_fill, lot, costs_cfg, spread, symbol, base)["total"]), 2)
            gross = round((exit_fill - entry_fill) * int(lot), 2)
            row.update(gross_rupees_1_lot=gross, costs_rupees_1_lot=costs, net_rupees_1_lot=round(gross - costs, 2),
                       net_r=round((gross - costs) / (risk * int(lot)), 4),
                       cost_basis=basis_label("costs.yaml " + ("quoted entry" if spread["entry"] == 0.0
                                                               else "fallback slippage"), base))
        except Exception as exc:   # a broken cost file never fakes a rupee figure
            _log.warning("outside_call_costs_unavailable error=%s", type(exc).__name__)
            row["cost_basis"] = "COSTS_UNAVAILABLE"
    elif not lot:
        row["cost_basis"] = "LOT_UNKNOWN"
    return row


def _dump_rows(cache_dir: Path, exchange: str, day: date) -> list[dict] | None:
    from shared.contracts.instrument_dump import day_dump, open_dump
    for back in range(CONTRACT_DUMP_LOOKBACK_DAYS + 1):
        path = day_dump(cache_dir, exchange, day - timedelta(days=back))
        if path is not None:
            with open_dump(path) as handle:
                return list(csv.DictReader(handle))
    return None


def resolve_contract(call: dict, rows: list[dict]) -> dict | None:
    """The Kite contract of a parsed call from an instrument list (name, expiry, strike, CE/PE). A month-only expiry
    is the month's LAST expiry of that name (the monthly contract). None when the list has no such contract."""
    found = []
    for r in rows:
        if (str(r.get("name") or "").upper() != call["underlying"] or str(r.get("instrument_type") or "") !=
                call["option_type"] or _f(r.get("strike")) != call["strike"]):
            continue
        expiry = str(r.get("expiry") or "")[:10]
        if (call.get("expiry") and expiry == call["expiry"]) or (not call.get("expiry")
                                                                   and expiry[:7] == call["expiry_month"]):
            found.append((expiry, r))
    if not found:
        return None
    expiry, r = max(found, key=lambda f: f[0])
    lot = _f(r.get("lot_size"))
    return {"tradingsymbol": r["tradingsymbol"], "instrument_token": int(r["instrument_token"]), "expiry": expiry,
            "exchange": r.get("exchange"), "lot_size": int(lot) if lot else None, "lot_basis": "KITE_INSTRUMENT_LIST"}


def _bar_time(value) -> datetime:
    text = str(value)
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)   # Kite '+0530' (Python 3.10 needs '+05:30')
    at = datetime.fromisoformat(text)
    return (at if at.tzinfo else at.replace(tzinfo=clk.IST)).astimezone(clk.IST)


def minute_bars(token: int, start: datetime, end: datetime) -> list[dict]:
    """The contract's 1-minute candles through market-data (the one Kite gateway; read only, off-market batch)."""
    import asyncio

    from shared.contracts.market_data_client import historical
    from ideas.loopback_url import service_client, within

    async def fetch():
        async with service_client(60.0) as client:   # T-1381: shared TLS context + a total deadline
            return await within(historical(client, token, "minute", start, end), 60.0)
    out = []
    for c in asyncio.run(fetch()):
        if isinstance(c, (list, tuple)) and len(c) >= 5 and all(_f(v) is not None for v in c[1:5]):
            out.append({"at": _bar_time(c[0]), "open": float(c[1]), "high": float(c[2]), "low": float(c[3]),
                        "close": float(c[4])})
    return out


def _tape_quotes(tape_roots=None):
    """quote_near(symbol, at, side): the recorded ask / bid of the session tape of ``at`` (paper_ledger's window)."""
    from ideas import session_outcomes
    tapes: dict[date, object] = {}

    def quote_near(symbol, at, side):
        day = at.astimezone(clk.IST).date()
        if day not in tapes:
            tapes[day] = (session_outcomes.session_tape(day) if tape_roots is None
                          else session_outcomes.session_tape(day, tape_roots))[0]
        return tape_entry_quote(tapes[day], symbol, at, side)
    return quote_near


def tracked(ledger: PaperLedger) -> dict[str, dict]:
    """call_id -> stored row, read only ({} before the first run)."""
    if not ledger.exists():
        return {}
    with ledger.read() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_outside_calls'").fetchone() is None:
            return {}
        return {r["call_id"]: json.loads(r["row_json"]) for r in conn.execute("SELECT call_id, row_json FROM paper_outside_calls")}


def run(trading_db: "str | Path", ledger: PaperLedger, through: date, costs_cfg: dict | None, tape_roots=None, *,
        contracts=None, bars_of=None, quote_near=None) -> dict:
    """Follow every saved call of a session on or before ``through`` that is not CLOSED yet and store its row. A CLOSED
    row is final. T-2425: a WITHDRAWN call (pasted by mistake) is not followed any more; its rows are kept. ``contracts(call, day) -> contract | None``, ``bars_of(contract, start, end)`` and ``quote_near``
    are injected by tests; the defaults read the instrument list, market-data minute candles and the quote tape."""
    import shared.session
    store = CallStore(calls_path(trading_db))
    calls, marks = store.calls(through.isoformat()), store.marks()
    done = tracked(ledger)
    todo = [c for c in calls if (done.get(c["call_id"]) or {}).get("status") != "CLOSED" and paper_ready(c["call"])
            and state_of(marks.get(c["call_id"])) != "WITHDRAWN"]
    if not todo:
        return {"calls": len(calls), "tracked": 0, "closed": 0, "failed": 0}
    if contracts is None:
        cache = os.getenv(INSIGHT_CACHE_ENV, "").strip()

        def contracts(call, day):
            from shared.contracts.kite_names import option_exchange
            rows = _dump_rows(Path(cache), option_exchange(call["underlying"]), day) if cache else None
            return None if rows is None else resolve_contract(call, rows)
    bars_of = bars_of or (lambda contract, start, end: minute_bars(contract["instrument_token"], start, end))
    quote_near = quote_near or _tape_quotes(tape_roots)
    rows, failed, now = [], 0, clk.now(clk.IST).isoformat()
    for c in todo:
        call, day = c["call"], date.fromisoformat(c["session"])
        base = {"call_id": c["call_id"], "session": c["session"], "source": c["source"], "provenance": PROVENANCE,
                "label": LABEL, "called_at": c["called_at"], "contract": call["contract"], "status": "OPEN",
                "outcome": "OPEN"}
        try:
            contract = contracts(call, day)
            if contract is None:
                past = (call.get("expiry") or f"{call['expiry_month']}-31") < through.isoformat()
                rows.append({**base, "outcome": "NO_DATA" if past else "OPEN", "status": "CLOSED" if past else "OPEN",
                             "note": "the contract is not in the Kite instrument list of the call day"})
                continue
            expiry = date.fromisoformat(contract["expiry"])
            end_day = min(through, expiry)
            bars = bars_of(contract, datetime.fromisoformat(c["called_at"]), shared.session.fetch_end(end_day))
            rows.append(track(c, contract, bars, quote_near, expired=through >= expiry, costs_cfg=costs_cfg))
        except Exception as exc:  # noqa: BLE001 - one call's failure is stated in its row and the log, never hidden
            failed += 1
            _log.warning("outside_call_track_failed call_id=%s error=%s", c["call_id"], type(exc).__name__)
            rows.append({**base, "note": f"not followed tonight ({type(exc).__name__}); tried again next run"})
    with ledger.connect() as conn:
        conn.executescript(TRACK_TABLE)
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("INSERT OR REPLACE INTO paper_outside_calls (call_id, session, source, status, outcome, "
                         "tracked_at, row_json) VALUES (?,?,?,?,?,?,?)",
                         [(r["call_id"], r["session"], r["source"], r["status"], r["outcome"], now,
                           json.dumps(r, sort_keys=True, default=str)) for r in rows])
    return {"calls": len(calls), "tracked": len(rows), "closed": sum(r["status"] == "CLOSED" for r in rows),
            "failed": failed}


# ---------------------------------------------------------------------------------------------------------------
# GET views (read only)
# ---------------------------------------------------------------------------------------------------------------
def _envelope(**body) -> dict:
    return {"schema": SCHEMA_VERSION, "label": LABEL, "basis": "PAPER", "simulated": True,
            "decision_support_only": True, "orders": "none: an outside call never places, modifies or cancels an order",
            "mixed_into_marketmind_scores": False, "note": NOTE, "formats": list(FORMATS), **body}


def _ledger_rows(ledger: PaperLedger, table: str, since: str) -> list[dict] | None:
    with ledger.read() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is None:
            return None
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE session>=? ORDER BY session", (since,))]


def _side(rows: list[dict]) -> dict:
    """One side of the comparison: the paper scorer's block on the entered rows plus the counts and rupees."""
    from ideas import paper_scores
    entered = [r for r in rows if r.get("entry_fill") is not None or r.get("outcome") in DECIDED]
    block = paper_scores.score_cell(entered) if entered else None
    net = [float(r["net_rupees_1_lot"]) for r in entered if r.get("net_rupees_1_lot") is not None]
    return {"calls": len(rows), "entered": len(entered),
            "not_entered": sum(r.get("outcome") == "NOT_ENTERED" for r in rows),
            "no_data": sum(r.get("outcome") == "NO_DATA" for r in rows),
            "t1_first": sum(r.get("outcome") == "T1_BEFORE_STOP" for r in rows),
            "stop_first": sum(r.get("outcome") == "STOP_FIRST" for r in rows),
            "expired": sum(r.get("outcome") == "EXPIRED" for r in rows),
            "open": sum(r.get("status") == "OPEN" for r in entered),
            "net_rupees_1_lot_total": round(sum(net), 2) if net else None, "priced": len(net), "score": block}


def month_start(today: date, months: int) -> date:
    """First day of the calendar month ``months - 1`` months before today's (IST) month."""
    index = today.year * 12 + today.month - 1 - (months - 1)
    return date(index // 12, index % 12 + 1, 1)


MONTH_NOTE = ("Per calendar month (IST date of the call). Only calls with an entry, stop and target are scored; "
              "withdrawn calls are left out and watch-only calls are counted as not scored. MarketMind's figures are "
              "its own paper ideas of the same month, scored by the same scorer. A hit rate shows only from "
              "30 decided calls.")


def _month_side(rows: list[dict]) -> dict:
    """One side of one month: ``_side`` plus the average per lot and the hit rate in words (below the scorer's
    minimum it says so instead of showing a rate)."""
    side = _side(rows)
    side["net_rupees_1_lot_average"] = (round(side["net_rupees_1_lot_total"] / side["priced"], 2)
                                        if side["priced"] else None)
    score = side["score"]
    if score is None:
        words = "no decided call yet"
    elif score.get("hit_rate") is None:
        words = f"hit rate not shown: {score['n']} decided, it needs at least {score['min_n']}"
    else:
        words = f"{score['hits']} of {score['n']} decided reached target 1 first ({score['hit_rate']:.0%})"
    side["hit_rate_words"] = words
    return side


def monthly_view(calls: list[dict], marks: dict[str, list[dict]], results: dict[str, dict], live_rows: list[dict] | None,
                 held_rows: list[dict] | None, since: date) -> list[dict]:
    """T-2433: one block per calendar month (newest first), each with one entry per source and MarketMind's own
    same-month figures. Withdrawn calls are excluded (and counted); watch-only calls are counted, never scored."""
    months: dict[str, dict[str, dict]] = {}
    for c in calls:
        if c["session"] < since.isoformat():
            continue
        src = months.setdefault(c["session"][:7], {}).setdefault(
            c["source"], {"rows": [], "withdrawn": 0, "watch_only": 0, "waiting": 0, "syms": []})
        if state_of(marks.get(c["call_id"])) == "WITHDRAWN":
            src["withdrawn"] += 1
        elif not paper_ready(c["call"]):
            src["watch_only"] += 1
        elif results.get(c["call_id"]):
            row = results[c["call_id"]]
            src["rows"].append(row)
            if row.get("tradingsymbol"):
                src["syms"].append((row["tradingsymbol"], c["session"]))
        else:
            src["waiting"] += 1
    out = []
    for month in sorted(months, reverse=True):
        theirs_all = [r for r in (live_rows or []) + (held_rows or []) if r["session"][:7] == month]
        mm = {name: None if rows is None else _month_side([r for r in rows if r["session"][:7] == month])
              for name, rows in (("live", live_rows), ("held", held_rows))}
        sources = []
        for name, src in sorted(months[month].items()):
            overlap = {"same_contract": 0, "same_day": 0}
            for sym, day in src["syms"]:
                theirs = [r for r in theirs_all if r.get("tradingsymbol") == sym and r["session"] >= day]
                overlap["same_contract"] += bool(theirs)
                overlap["same_day"] += any(r["session"] == day for r in theirs)
            sources.append({"source": name, **_month_side(src["rows"]), "withdrawn": src["withdrawn"],
                            "watch_only": src["watch_only"], "not_followed_yet": src["waiting"], "overlap": overlap})
        out.append({"month": month, "sources": sources, "marketmind": mm})
    return out


def compare_view(trading_db: "str | Path", ledger: PaperLedger, weeks: int = 4, months: int | None = None) -> dict:
    """GET body: every outside call of the last ``weeks`` (newest first) with its paper result, the per-source scores
    and MarketMind's own LIVE paper and HELD scores over the same sessions (the same scorer), plus MarketMind's paper
    rows on each call's contract. T-2433: ``months`` (calendar months, this one included) widens the span to the first
    day of the earliest month and adds the per-month view. Never creates a file or a table."""
    since_day = month_start(clk.today(), months) if months else clk.today() - timedelta(days=7 * weeks)
    since = since_day.isoformat()
    store = CallStore(calls_path(trading_db))
    calls, marks = [c for c in store.calls() if c["session"] >= since], store.marks()
    rows = tracked(ledger)
    items = []
    for c in reversed(calls):
        row = rows.get(c["call_id"]) or {}
        # T-2425: a withdrawn call (pasted by mistake) stays listed, labelled, and is left out of every score
        withdrawn = state_of(marks.get(c["call_id"])) == "WITHDRAWN"
        items.append({"call_id": c["call_id"], "source": c["source"], "called_at": c["called_at"],
                      "session": c["session"], "summary": summary(c["call"]), "contract": c["call"]["contract"],
                      "raw_text": c["raw_text"], "tracked": bool(row), "withdrawn": withdrawn,
                      "result": row or None,
                      "waiting": WITHDRAWN_NOTE if withdrawn else None if row else (
                          "followed after tonight's close (nightly paper ledger run)" if paper_ready(c["call"])
                          else WATCH_ONLY_NOTE)})
    by_source: dict[str, list[dict]] = {}
    for item in items:
        if item["result"] and not item["withdrawn"]:
            by_source.setdefault(item["source"], []).append(item["result"])
    live = held = None
    if ledger.exists():
        live = _ledger_rows(ledger, "paper_ledger", since)
        held = _ledger_rows(ledger, "paper_held_track", since)
    live_rows = [r for r in (live or []) if r.get("provenance") == "LIVE"]
    for item in items:
        sym = (item["result"] or {}).get("tradingsymbol")
        item["marketmind_same_contract"] = [
            {"track": track_name, "idea_id": r["idea_id"], "session": r["session"], "entry_at": r.get("entry_at"),
             "outcome": r["outcome"], "net_rupees_1_lot": r.get("net_rupees_1_lot"),
             "gate_verdict": r.get("gate_verdict"), "family": r.get("family")}
            for track_name, src in (("LIVE", live_rows), ("HELD", held or [])) for r in src
            if sym and r.get("tradingsymbol") == sym and r["session"] >= item["session"]]
    monthly = (monthly_view(calls, marks, rows,
                            live_rows if live is not None else None, held, since_day) if months else None)
    return _envelope(status="OK", weeks=weeks, months=months, monthly=monthly,
                     month_note=MONTH_NOTE if months else None, since=since, calls=items,
                     sources=[{"source": s, **_side(r)} for s, r in sorted(by_source.items())],
                     marketmind={"live": _side(live_rows) if live is not None else None,
                                 "held": _side(held) if held is not None else None,
                                 "why_missing": None if live is not None else "the paper ledger has not been built yet"})
