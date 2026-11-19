"""T-829 paper ledger: a nightly PAPER row for every entered idea of a session (decision support, never an order).

What a row says: had one lot been bought at the idea card's entry, with the card's stop and targets and the idea's own
exit management, this is what it would have made. Nothing is placed, modified or cancelled anywhere; the ledger is
recorded evidence for the scorer (ideas/paper_scores.py, T-830) and the paper-ledger page (T-832).

Source: the session outcomes read model (ideas/session_outcomes.build; idea events + idea_outcomes), read only.
One row per ENTERED idea (outcome != NOT_ENTERED). LIVE rows and non-LIVE rows (REPLAY / SIMULATED / DEMO) are kept
apart by ``provenance``; the scorer counts LIVE rows only. T-831 REPLAY rows of candidate rule versions are written by
ideas/paper_replay.py to their own table (``paper_replay``) of the same file and are never read by this ledger.

Fills (every price says where it came from):
* entry_fill_basis ALERT_QUOTE: the live ask (bid for a short) the inbox recorded when the entry card was first shown
  (T-494 journal, idea_alert_snapshots), when that quote is from at or after the trigger;
* TAPE: the first recorded ask (bid for a short) at or after the trigger (T-827 / quote_tape), within TAPE_WINDOW_S;
  of the two, the earlier. T-3132 (finding 2): a quote from BEFORE the trigger never fills a buy-stop, and a quoted fill is
  floored at the trigger (a stop-entry cannot fill better than its level);
* FALLBACK: the card's entry (candle trigger) with the unquoted side's slippage in the costs.
* OVERNIGHT_GAP_OPEN (T-2802, owner 12 Nov 2026): a multi-day stock idea whose card came on its session's last bar fills
  at the next session's open (the idea's walk records it, lifecycle.note_overnight_gap_entry), labelled an overnight gap
  entry; until that open is recorded the row has no fill (OVERNIGHT_GAP_PENDING), never the close the card came at.
* exit_fill_basis, from session_outcomes.exit_fill (T-3132, findings 7 and 8): TAPE for a stop exit (initial or trailing) priced
  from the first recorded bid at or below its level; TAPE_BID_TOUCH for a target the recorded bid reached; TAPE_BID_AFTER
  for a target the quotes inside its bar never bid (the first bid after that bar); TOUCH_NO_QUOTE for a target with no quote
  in its bar (counted at the level on a candle touch, and labelled so); else CANDLE: the idea's own closing event price.
Costs: option_charges.trade_net, the one net of a trade (option BUY ideas; from paper_costs/4 also written options, and
cash stocks through option_charges.tariff_round_trip; anything else null with cost_basis NOT_MODELLED). A quoted side
already paid the spread, so only the per-unit floor is added there. T-3370 (c): from paper_costs/4 an index option still
open when its contract expired closes at its cash settlement (exit EXPIRY_SETTLEMENT, expiry_settlement()).
T-1593 (owner 24 Oct): the fallback slippage of an unquoted side comes from the session's paper cost basis
(config/paper_ledger.yaml cost_bases; from 26 Oct 2026 paper_costs/2 = the measured 0.9 % per side); a session before
the first base keeps costs.yaml's 0.5 %, so past paper P&L is not rewritten, and the version is in cost_basis.
T-3132: from paper_costs/3 an unquoted side reads the measured friction table (config/friction_table.json). What a run
recomputes: the session asked for and every earlier session (newest REFRESH_OPEN_SESSIONS) still holding an OPEN row, all
of that session's rows, with today's fill rules and that session's own cost base. Nothing else is rewritten.

The owner's take (T-1587): taken / take_basis / position_id from the idea's recorded idea-position link (LINK_COLUMNS).
The held-idea counterfactual track (T-1588) is written by the same run to its own table (ideas/held_track.py).

Idempotent per session: a run replaces that session's rows in one transaction, so a rerun gives the same rows.
Resumable: a run for session S also rebuilds earlier sessions whose rows were still OPEN (carried ideas settle later).
Own SQLite file ``<db stem>-paper-ledger.sqlite3``: next to the trading database, except for the live trading database
when ``MIA_PAPER_LEDGER_DB`` names its place (T-1640, deployed: the jobs-owned volume, which the jobs batches write and
the decisions pages read read-only). Connections through shared.observability.sqlite_pool (WAL + busy_timeout), as
Repository.connect().

Batch job (config/batches.yaml ``paper_ledger``):  python -m ideas.paper_ledger --session YYYY-MM-DD
Exit 2 = configuration / missing input (idea database not found): not retried (T-930).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from quote_tape import first_side_quote
from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.observability.sqlite_pool import pooled_connection
from ideas import clock as clk
from shared.contracts.numeric import to_float
from ideas.clock import parse_aware

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA_VERSION = "paper_ledger/1"
LABEL = "PAPER / SIMULATED"
NOTE = ("PAPER / SIMULATED: what 1 lot at the card's entry, stop and targets would have made under the idea's own exit "
        "rules. Decision support only: no order was or will be placed, modified or cancelled.")
LIVE = "LIVE"
TAPE_WINDOW_S = 60
REFRESH_OPEN_SESSIONS = 20      # how far back a run re-settles rows that were OPEN (batches.yaml recovery_sessions)
DECIDED = ("T1_BEFORE_STOP", "STOP_FIRST", "EXPIRED")
EXIT_CONFIG_ERROR = 2

TABLE = """
CREATE TABLE IF NOT EXISTS paper_ledger (
  idea_id TEXT PRIMARY KEY, session TEXT NOT NULL, provenance TEXT NOT NULL, basis TEXT NOT NULL DEFAULT 'PAPER',
  family TEXT, rule_version TEXT NOT NULL, gate_verdict TEXT NOT NULL, gate_code TEXT,
  kind TEXT, side TEXT, symbol TEXT, tradingsymbol TEXT, horizon TEXT, lot_size REAL, regime_label TEXT,
  entry_at TEXT, card_entry REAL, stop REAL, target_1 REAL, targets_json TEXT NOT NULL, risk_points REAL,
  levels_valid INTEGER NOT NULL,
  entry_fill REAL, entry_fill_basis TEXT, entry_quote_at TEXT,
  outcome TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('OPEN','CLOSED')),
  exit_type TEXT, exit_at TEXT, exit_fill REAL, exit_fill_basis TEXT,
  gross_r REAL, gross_rupees_1_lot REAL, costs_rupees_1_lot REAL, net_rupees_1_lot REAL, net_r REAL, cost_basis TEXT);
CREATE INDEX IF NOT EXISTS paper_ledger_session ON paper_ledger(session);
CREATE INDEX IF NOT EXISTS paper_ledger_cell ON paper_ledger(family, rule_version, gate_verdict);
CREATE TABLE IF NOT EXISTS paper_ledger_runs (
  session TEXT PRIMARY KEY, built_at TEXT NOT NULL, rows INTEGER NOT NULL, live_rows INTEGER NOT NULL,
  open_rows INTEGER NOT NULL, fingerprint TEXT NOT NULL, costs_version TEXT, tape_status TEXT);
CREATE TABLE IF NOT EXISTS paper_ledger_revisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, idea_id TEXT NOT NULL, revised_at TEXT NOT NULL,
  field TEXT NOT NULL, old_value TEXT, new_value TEXT, costs_version TEXT);
CREATE INDEX IF NOT EXISTS paper_ledger_revisions_row ON paper_ledger_revisions(session, idea_id, id);
CREATE TRIGGER IF NOT EXISTS paper_ledger_revisions_no_update BEFORE UPDATE ON paper_ledger_revisions
  BEGIN SELECT RAISE(ABORT, 'paper_ledger_revisions is append-only (T-3554)'); END;
CREATE TRIGGER IF NOT EXISTS paper_ledger_revisions_no_delete BEFORE DELETE ON paper_ledger_revisions
  BEGIN SELECT RAISE(ABORT, 'paper_ledger_revisions is append-only (T-3554)'); END;
"""
# T-3554 (alert lifecycle follow-ups, owner 14 Nov 2026: a figure the user saw is never silently replaced): a rebuild
# that changes a figure an earlier run already stored writes one append-only revision row per changed figure (its old
# and new value); the session read labels the row "Revised: net was ..., now ...". A settlement is not a revision: an
# OPEN row's empty exit figures filling in, or its outcome leaving OPEN, is the row finishing, not a change of a figure.
REVISED_FIGURES = {"entry_fill": "entry fill", "exit_fill": "exit fill", "outcome": "outcome", "exit_type": "exit",
                   "gross_r": "gross R", "net_r": "net R", "gross_rupees_1_lot": "gross per lot",
                   "costs_rupees_1_lot": "costs per lot", "net_rupees_1_lot": "net per lot"}
REMOVED = "row"   # a row an earlier run stored that the rebuild no longer has
COLUMNS = ("idea_id", "session", "provenance", "basis", "family", "rule_version", "gate_verdict", "gate_code", "kind",
           "side", "symbol", "tradingsymbol", "horizon", "lot_size", "regime_label", "entry_at", "card_entry", "stop",
           "target_1", "targets_json", "risk_points", "levels_valid", "entry_fill", "entry_fill_basis",
           "entry_quote_at", "outcome", "status", "exit_type", "exit_at", "exit_fill", "exit_fill_basis", "gross_r",
           "gross_rupees_1_lot", "costs_rupees_1_lot", "net_rupees_1_lot", "net_r", "cost_basis")
# T-1587: the owner's own take of the idea from its recorded idea-position link (the Desk approval link or the
# automatic AUTO_ALERT link of a buy made in Kite): taken 1 / 0 / NULL (no link), the link's basis and the Trade
# Tracker position id (the join key to the owner's fill). Only the LIVE ledger table has them (paper_replay keeps
# COLUMNS); older ledger files get them by ALTER TABLE on the next write.
# T-3132: exit_level: the level a stop exit was hit at (initial or trailing), so its overrun reads from the row.
# T-4012: refused_check / refused_reason: a setup the options lane refused and the ledger scores as paper (provenance
# REFUSED_PAPER), the lane's check that refused it (spread, oi, ...) and its words; NULL on every other row.
LINK_COLUMNS = (("taken", "INTEGER"), ("take_basis", "TEXT"), ("position_id", "TEXT"), ("exit_level", "REAL"),
                ("refused_check", "TEXT"), ("refused_reason", "TEXT"))
LEDGER_COLUMNS = COLUMNS + tuple(name for name, _ in LINK_COLUMNS)


LEDGER_ENV = "MIA_PAPER_LEDGER_DB"   # T-1640: the live ledger's place (the jobs-owned volume)


def ledger_path(trading_db: "str | Path") -> Path:
    """The paper-ledger file of ``trading_db``: ``$MIA_PAPER_LEDGER_DB`` when ``trading_db`` is the live trading database
    (``$ORCHESTRATOR_DB_PATH``; T-1640: jobs writes it in its own volume, decisions reads it read-only), otherwise
    ``<folder>/<stem>-paper-ledger.sqlite3`` next to it (ideas.side_stores naming rule: tests, copies, tools)."""
    import os
    from ideas.side_stores import side_path
    moved, live = os.getenv(LEDGER_ENV, "").strip(), os.getenv("ORCHESTRATOR_DB_PATH", "").strip()
    if moved and live and os.path.abspath(os.fspath(trading_db)) == os.path.abspath(live):
        return Path(moved)
    return side_path(trading_db, "paper-ledger")


class PaperLedger:
    """The ledger database. ``connect`` creates the schema (writers); ``read`` never creates anything (GET paths)."""

    def __init__(self, database_path: "str | Path") -> None:
        self.database_path = Path(database_path)

    @contextmanager
    def connect(self, busy_ms: int = 30000) -> Iterator:
        with pooled_connection(self.database_path, busy_ms=busy_ms, foreign_keys=False) as conn:
            conn.executescript(TABLE)
            have = {r[1] for r in conn.execute("PRAGMA table_info(paper_ledger)")}
            for name, kind in LINK_COLUMNS:   # T-1587: additive columns on a ledger built before them
                if name not in have:
                    conn.execute(f"ALTER TABLE paper_ledger ADD COLUMN {name} {kind}")
            yield conn

    def exists(self) -> bool:
        return self.database_path.is_file()

    @contextmanager
    def read(self, busy_ms: int = 500) -> Iterator:
        """SELECT-only use. The caller checks ``exists()`` first: a GET never creates the file or its schema."""
        with pooled_connection(self.database_path, busy_ms=busy_ms, foreign_keys=False) as conn:
            conn.execute("PRAGMA query_only = ON")
            try:
                yield conn
            finally:
                conn.execute("PRAGMA query_only = OFF")   # the pooled connection is reused by this thread


def _entry_card(row: dict) -> dict | None:
    """The journal's entry card (session_outcomes._record keeps the entry card's fields at the top level)."""
    jr = row.get("journal") or {}
    return jr.get("at_alert") if isinstance(jr.get("at_alert"), dict) else None


def floored_at_trigger(price: float, trigger: float | None, side: str) -> float:
    """A stop-entry cannot fill better than its trigger: a buy never below it, a sell never above it."""
    if trigger is None:
        return price
    return max(price, trigger) if side == "BUY" else min(price, trigger)


def entry_fill(row: dict, tape, alert_quote: bool = True) -> tuple[float | None, str | None, str | None]:
    """(price, basis, quote time) of the paper entry: the first quote at or after the trigger, the alert's or the tape's,
    floored at the trigger; else FALLBACK (the card's entry).
    T-831 REPLAY (``alert_quote=False``): the recorded tape alone, else CANDLE (the card's entry, the candle trigger); a
    replayed rule version is filled from the recorded market, not from a card it did not show."""
    side = row.get("side") or "BUY"
    at, entry = parse_aware(row.get("entry_at")), to_float(row.get("entry"))
    from ideas.ideas.lifecycle import OVERNIGHT_GAP_BASIS, OVERNIGHT_GAP_ENTRY, fills_next_open, on_last_bar
    if at is not None and fills_next_open(row.get("kind"), row.get("horizon")) and on_last_bar(at):
        gap = row.get(OVERNIGHT_GAP_ENTRY) if isinstance(row.get(OVERNIGHT_GAP_ENTRY), dict) else {}
        price = to_float(gap.get("price"))
        return (price, OVERNIGHT_GAP_BASIS, gap.get("at")) if price is not None else (None, "OVERNIGHT_GAP_PENDING", None)
    found = []
    if alert_quote:
        card = _entry_card(row) or {}
        price, quoted = to_float(card.get("ask") if side == "BUY" else card.get("bid")), parse_aware(card.get("quote_as_of"))
        if price is not None and price > 0 and quoted is not None and at is not None and quoted >= at:
            found.append((quoted, price, "ALERT_QUOTE", card.get("quote_as_of")))
    quote = first_side_quote(tape, row.get("tradingsymbol"), at, side, TAPE_WINDOW_S)
    if quote is not None:
        found.append((parse_aware(quote["at"]), quote["price"], "TAPE", quote["at"]))
    if found:
        _, price, basis, when = min(found, key=lambda f: f[0])
        return floored_at_trigger(price, entry, side), basis, when
    if alert_quote and entry is not None and row.get("lane_ask"):   # the card's entry is the live ask (lane_ask_entry)
        return entry, LANE_ASK, None
    return entry, (("FALLBACK" if alert_quote else "CANDLE") if entry is not None else None), None


LANE_ASK = "LANE_ASK"   # owner 12 Nov 2026: a lane alert's card entry IS the live ask it was priced from (MM-MVP-018)
QUOTED_ENTRY = ("ALERT_QUOTE", "TAPE", LANE_ASK)


def lane_ask_entry(idea: dict) -> bool:
    """True when the idea is an options-lane alert whose card entry was priced from the live ask (its first event's lane
    facts: audit.execution entry_basis "ask" with a fill estimate). That entry already paid the spread once, so a paper
    result must not charge the unquoted side's spread on it again (the execution model: ask in once, bid out). A replay
    priced from a bar has no ask and keeps the card's unquoted basis."""
    for event in idea.get("events") or []:
        lane = (event.get("detail") or {}).get("option_lane")
        if isinstance(lane, dict):
            ex = (lane.get("audit") or {}).get("execution") or {}
            return ex.get("entry_basis") == "ask" and to_float(ex.get("entry_fill_estimate")) is not None
    return False
QUOTED_EXIT = ("TAPE", "TAPE_BID_TOUCH", "TAPE_BID_AFTER")


PAPER_COSTS_PATH = Path(__file__).resolve().parents[1] / "config" / "paper_ledger.yaml"


def cost_base(session: str | None, path: "str | Path | None" = None) -> dict | None:
    """T-1593: the paper cost basis of ``session`` (YYYY-MM-DD): the newest config/paper_ledger.yaml cost_bases entry
    whose from_session is on or before it, or None (costs.yaml's own fallback, paper_costs/1) for an earlier session.
    An unreadable or malformed file raises, so the caller labels the row COSTS_UNAVAILABLE instead of guessing."""
    from option_charges import paper_cost_bases   # T-2735: the one reader (the backtest uses the newest base)
    bases = paper_cost_bases(Path(path or PAPER_COSTS_PATH))
    day = date.fromisoformat(str(session)[:10]) if session else None
    chosen = [b for b in bases if day is not None and b["from_session"] <= day]
    return chosen[-1] if chosen else None


def basis_label(text: str, base: dict | None) -> str:
    """The row's cost_basis: ``text`` unchanged under paper_costs/1 (rows built before T-1593 read the same), else
    tagged with the version and its fallback, e.g. 'costs.yaml fallback slippage; paper_costs/2 fallback 0.9 %/side'."""
    if base is None:
        return text
    if base.get("friction_table"):
        return f"{text}; {base['version']} measured friction table"
    return f"{text}; {base['version']} fallback {base['fallback_pct_of_premium_per_side']:g} %/side"


def run_costs_version(costs_cfg: dict | None, session: str) -> str | None:
    """The run's costs version: costs.yaml's hash, plus the paper cost basis version from T-1593 on (an unreadable
    paper cost file is said, never hidden: its rows are COSTS_UNAVAILABLE)."""
    version = (costs_cfg or {}).get("config_version")
    if not version:
        return version
    try:
        base = cost_base(session)
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        return f"{version}+PAPER_COSTS_UNAVAILABLE"
    return f"{version}+{base['version']}" if base else version


def option_costs(fill: float, exit_fill: float, lot: float, costs_cfg: dict, spread: dict, symbol: str | None,
                 base: dict | None = None, at_entry=None, at_exit=None) -> dict:
    """The round-trip cost breakdown of 1 lot of a long option (option_charges.costs_for): the cost call of the T-831
    replay and the T-1588 held track, which also need the slippage on its own. ``spread`` {"entry", "exit"}: 0.0 for a
    quoted side (the spread is already in the fill; only the per-unit floor is added), None for an unquoted side, which
    pays the session's base (``base``, cost_base of the session; applied by the one option_charges.costs_on_base)."""
    from option_charges import costs_for, costs_on_base
    return costs_for(fill, exit_fill, int(lot), 1, costs_on_base(costs_cfg, base), spread, symbol=symbol,
                     at_entry=at_entry, at_exit=at_exit)


def net_of(fill: float, exit_fill: float, lot: float, costs_cfg: dict, base: dict | None, entry_quoted: bool,
           exit_quoted: bool, symbol: str | None, risk: float | None = None, at_entry=None, at_exit=None,
           exchange: str | None = None, stop_exit: str | None = None, side: str = "BUY") -> dict:
    """T-3132 (finding 5): the net of one paper trade on its session's base: option_charges.trade_net, the one function.
    Ledger, session outcomes, the day's paper card and the research re-cost all come through here. T-3369:
    ``stop_exit`` = the exit's stop kind (STOP_HIT / TRAILING_STOP_HIT), so an unquoted stop exit pays the measured
    overrun from paper_costs/4 on (earlier sessions keep their stored basis). T-3370: ``side`` SELL = a written option
    (priced only on a base with ``option_sell``, :func:`priced_side`)."""
    from option_charges import costs_on_base, trade_net
    return trade_net(fill, exit_fill, int(lot), costs_on_base(costs_cfg, base), risk=risk, entry_quoted=entry_quoted,
                     exit_quoted=exit_quoted, exchange=exchange, symbol=symbol, at_entry=at_entry, at_exit=at_exit,
                     stop_exit=stop_exit, side=side)


def priced_side(kind: str | None, side: str | None, base: dict | None) -> bool:
    """T-3370 (b): whether a paper OPTION row of ``side`` is priced after costs on the session's ``base``: a bought
    option always; a written one from the base that says ``option_sell`` (paper_costs/4, sessions from 16 Nov 2026), so
    no stored session is rewritten."""
    if kind != "OPTION":
        return False
    return str(side or "BUY").upper() == "BUY" or bool(base and base.get("option_sell"))


# T-3390 (live 12 Nov: 13 BREAKOUT / PULLBACK stock rows closed at target and 56 open with no rupee figure): a paper
# stock trade is sized like the backtest's cash layer (backtest.yaml equity.notional_rupees, UNCALIBRATED) and costed
# with the one cash-equity tariff (option_charges.tariff_charges) plus costs.yaml's slippage per side.
BACKTEST_FILE = Path(__file__).resolve().parents[1] / "config" / "backtest.yaml"
EQUITY_SIZE_BASIS = "UNCALIBRATED: floor(backtest.yaml equity.notional_rupees / entry) shares, the backtest's cash sizing"


def equity_notional(path: Path = BACKTEST_FILE) -> float | None:
    """The rupees one paper stock trade buys (backtest.yaml engine.equity.notional_rupees); None when not configured."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    value = to_float((((raw.get("engine") or {}).get("equity")) or {}).get("notional_rupees"))
    return value if value is not None and value > 0 else None


def equity_quantity(entry: float | None, notional: float | None) -> int | None:
    """Shares of one paper stock trade: floor(notional / entry), at least 1 (the backtest's rule); None when unknown."""
    if entry is None or entry <= 0 or notional is None or notional <= 0:
        return None
    return max(1, int(notional // entry))


def equity_product(horizon: str | None, entry_at, exit_at) -> str:
    """MIS (intraday tariff) for a cash trade closed the day it opened, CNC (delivery) once held overnight: the
    backtest's holding-period rule. An INTRADAY cash short is always MIS."""
    if str(horizon or "").upper() == "INTRADAY":
        return "MIS"
    start, end = parse_aware(entry_at), parse_aware(exit_at)
    if start is None or end is None:
        return "CNC"     # unknown dates: the dearer delivery tariff, never the cheaper guess
    return "MIS" if end.astimezone(clk.IST).date() <= start.astimezone(clk.IST).date() else "CNC"


def equity_net(fill: float, exit_fill: float, quantity: int, side: str, costs_cfg: dict | None, product: str,
               risk: float | None = None) -> dict:
    """The net of one paper cash-equity trade of ``quantity`` shares: gross, charges (option_charges.tariff_charges, the
    one cash tariff), slippage (costs.yaml ``slippage_pct_per_side`` of each side's value, UNCALIBRATED) and the net in
    rupees and R. A rate that is missing leaves costs and net None, never 0."""
    from option_charges import tariff_block, tariff_round_trip   # T-3370: the one cash round trip (T-3385)
    buy = str(side or "BUY").upper() == "BUY"
    gross = round((1 if buy else -1) * (exit_fill - fill) * quantity, 2)
    out = {"gross_rupees": gross, "costs_rupees": None, "net_rupees": None, "net_r": None, "product": product}
    name = tariff_block("EQUITY", product)
    trip = tariff_round_trip(fill, exit_fill, quantity, "BUY" if buy else "SELL", (costs_cfg or {}).get(name), name or "",
                             exchange="NSE")
    if trip is None or "slippage_pct_per_side" not in ((costs_cfg or {}).get(name) or {}):
        return out
    costs = trip["total"]
    net = round(gross - costs, 2)
    out.update(costs_rupees=costs, net_rupees=net, net_r=(net / (risk * quantity) if risk else None))
    return out


def load_costs_config() -> dict:
    from option_charges import load_costs
    return load_costs()


def take_of(row: dict) -> dict:
    """T-1587: {taken, take_basis, position_id} from the session_outcomes item's journal link (ideas.ideas.journal;
    the latest link of the idea). taken is None when no link is recorded: never read as "not taken"."""
    journal = row.get("journal") or {}
    link = journal.get("link") or {}
    from ideas.ideas.journal import taken
    took = taken(journal)
    return {"taken": None if took is None else int(took),
            "take_basis": (f"RECORDED_LINK:{link.get('link_basis') or 'UNKNOWN'}" if link.get("state") else None),
            "position_id": link.get("position_id")}


SETTLED_EXIT = "EXPIRY_SETTLEMENT"            # T-3370 (c): exit_type of an option settled at its expiry
SETTLED_BASIS = "FINAL_SETTLEMENT_PRICE"       # its exit_fill_basis: the intrinsic value at the final settlement price
SHORT_STOP_NOTE = "short stop: the long-option stop overrun stands in (UNMEASURED for a bought-back stop)"


def _expiry_of(row: dict) -> date | None:
    try:
        return date.fromisoformat(str(row.get("expiry") or "")[:10])
    except ValueError:
        return None


def expiry_settlement(row: dict, run_day: date, day_close, costs_cfg: dict | None) -> dict | None:
    """T-3370 (c): the cash settlement of an OPEN paper option row whose contract expired on or before ``run_day``, or
    None when it does not settle here. Rules (primary sources on the settings registry rows rules.fo_*, read through
    shared.contracts.fo_settlement): an INDEX option settles in cash (physical_settlement: index CASH, stock PHYSICAL);
    its final settlement price is the underlying index's close of the expiry day while the dated basis is INDEX_CLOSE
    (NSE until 6 Dec 2026), read by ``day_close(symbol, day)`` from the stored day candles; the option settles at its
    intrinsic value (NSE/FATAX/41919: settlement price minus strike), 0 when out of the money. A bought option exercised
    in the money pays the exercise STT of the expiry day (fo_settlement.exercise_stt; NSE/FATAX/73524: 0.15 % from
    1 Apr 2026, payable by the purchaser); a written one pays none. A stock option (delivery), another basis, an unknown
    close or contract stays OPEN: never settled on a guess.
    {price (intrinsic), final_price, at, exercise_stt (rupees, 0.0, or None = rate unknown)}."""
    from shared.contracts import fo_settlement
    from shared.contracts.kite_names import parse_tradingsymbol
    expiry = _expiry_of(row)
    if row.get("kind") != "OPTION" or expiry is None or expiry > run_day:
        return None
    underlying = row.get("symbol")
    if fo_settlement.settlement(underlying, expiry) != "CASH":
        return None
    symbol = str(row.get("tradingsymbol") or "")
    parsed = parse_tradingsymbol(symbol) or {}
    option_type = str(row.get("option_type") or parsed.get("option_type") or "").upper()
    strike = to_float(row.get("strike")) if to_float(row.get("strike")) is not None else to_float(parsed.get("strike"))
    from option_charges import venue
    if fo_settlement.index_final_settlement(expiry, venue(None, symbol) or "NSE") != fo_settlement.INDEX_CLOSE:
        return None
    close = to_float(day_close(underlying, expiry)) if day_close is not None else None
    money = fo_settlement.moneyness(option_type, strike, close)
    lot = to_float(row.get("lot_size"))
    if money is None or not lot or lot <= 0:
        return None
    intrinsic = float(money["intrinsic"])
    stt = 0.0
    if str(row.get("side") or "BUY").upper() == "BUY" and intrinsic > 0:
        got = fo_settlement.exercise_stt(intrinsic, int(lot), expiry, costs_cfg)
        stt = got["rupees"] if got else None
    from ideas.ideas.simulate import session_close_at
    return {"price": round(intrinsic, 4), "final_price": close, "at": session_close_at(expiry).isoformat(),
            "exercise_stt": stt}


def _option_money(row, side, fill, exit_fill, exit_basis, fill_basis, lot, costs_cfg, base, risk, settled) -> tuple:
    """(money, cost_basis) of a paper option row: the one net (net_of) or, for a settled row, the settlement net."""
    from option_charges import costs_on_base, settlement_net
    quoted_in = fill_basis in QUOTED_ENTRY
    symbol = row.get("tradingsymbol") or row.get("symbol")   # T-955: BSE fee for SENSEX
    if settled is not None:
        money = settlement_net(fill, exit_fill, int(lot), costs_on_base(costs_cfg, base), side=side,
                               exercise_stt=settled["exercise_stt"], risk=risk, entry_quoted=quoted_in, symbol=symbol,
                               at_entry=row.get("entry_at"))
        label = ("cash settled at the final settlement price (index close)"
                 + ("; exercise STT on intrinsic" if settled["exercise_stt"] else ""))
    else:
        stop = row.get("exit_type") if row.get("exit_type") in STOP_HIT_KINDS else None
        money = net_of(fill, exit_fill, lot, costs_cfg, base, quoted_in, exit_basis in QUOTED_EXIT, symbol, risk,
                       row.get("entry_at"), row.get("exit_at"), stop_exit=stop, side=side)
        label = "short" + (f"; {SHORT_STOP_NOTE}" if stop else "") if side == "SELL" else ""
    text = "costs.yaml " + ("quoted entry" if quoted_in else "fallback slippage") + (f"; {label}" if label else "")
    return money, basis_label(text, base)


def _equity_money(row, side, fill, exit_fill, costs_cfg, risk) -> tuple:
    """(money, cost_basis) of a paper cash-equity row: the backtest's cash size through the one cash round trip."""
    qty = equity_quantity(fill, equity_notional())
    if qty is None:
        raise ValueError("the paper stock size is not configured")
    product = equity_product(row.get("horizon"), row.get("entry_at"), row.get("exit_at"))
    money = equity_net(fill, exit_fill, qty, side, costs_cfg, product, risk)
    return money, f"costs.yaml {product} cash tariff; {qty} shares ({EQUITY_SIZE_BASIS})"


def paper_row(row: dict, session: str, costs_cfg: dict | None, tape, alert_quote: bool = True,
              day_close=None, run_day: date | None = None) -> dict:
    """One ledger row from one session_outcomes item (an entered idea). ``alert_quote=False``: T-831 REPLAY fills.
    T-3370: on a base with ``expiry_settlement`` an OPEN index option whose contract expired by ``run_day`` closes at
    its settlement (:func:`expiry_settlement`, ``day_close`` reads the index close); on a base with ``option_sell`` /
    ``equity`` written options and cash stocks are priced after costs too."""
    side = str(row.get("side") or "BUY").upper()
    sign = 1 if side == "BUY" else -1
    card_entry, stop = to_float(row.get("entry")), to_float(row.get("stop"))
    targets = [t for t in (row.get("targets") or []) if to_float(t) is not None]
    valid = bool(row.get("levels_valid")) and card_entry is not None and stop is not None
    risk = abs(card_entry - stop) if valid and card_entry != stop else None
    fill, fill_basis, quote_at = entry_fill(row, tape, alert_quote)
    status = "CLOSED" if row.get("exit_type") and row.get("outcome") != "OPEN" else "OPEN"
    exit_fill = exit_basis = None
    try:
        base = cost_base(session)    # T-1593: the session's paper cost basis
    except Exception as exc:   # an unreadable paper cost file: rows are COSTS_UNAVAILABLE, never priced on a guess
        _log.warning("paper_ledger_cost_base_unavailable error=%s", type(exc).__name__)
        base = False
    settled = None
    if (status == "OPEN" and base and base.get("expiry_settlement") and run_day is not None and fill is not None):
        settled = expiry_settlement(row, run_day, day_close, costs_cfg)
        if settled is not None:   # T-3370 (c): the contract ended; the row closes at its settlement
            status = "CLOSED"
            row = {**row, "outcome": "EXPIRED", "exit_type": SETTLED_EXIT, "exit_at": settled["at"]}
            exit_fill, exit_basis = settled["price"], SETTLED_BASIS
    if status == "CLOSED" and settled is None:
        resolved = row.get("exit_fill") or {}
        exit_fill, exit_basis = to_float(resolved.get("price")), resolved.get("basis")
    gross_r = gross = costs = net = net_r = None
    cost_basis = "NOT_MODELLED"
    lot = to_float(row.get("lot_size"))
    if status == "CLOSED" and risk and fill is not None and exit_fill is not None:
        gross_r = round(sign * (exit_fill - fill) / risk, 4)
        kind = row.get("kind")
        option = (kind == "OPTION" and lot and lot > 0 and (base is False or priced_side(kind, side, base or None)))
        equity = kind == "EQUITY" and bool(base and base.get("equity"))
        if (option or equity) and costs_cfg is not None:
            try:
                if base is False:
                    raise ValueError("the paper cost base is unreadable")
                money, cost_basis = (_option_money(row, side, fill, exit_fill, exit_basis, fill_basis, lot, costs_cfg,
                                                   base, risk, settled) if option
                                     else _equity_money(row, side, fill, exit_fill, costs_cfg, risk))
                if money["net_rupees"] is None:
                    raise ValueError("a rate or a measured cell is missing")
                costs, gross, net, net_r = money["costs_rupees"], money["gross_rupees"], money["net_rupees"], money["net_r"]
            except Exception as exc:   # a broken cost file never fakes a rupee figure
                _log.warning("paper_ledger_costs_unavailable error=%s", type(exc).__name__)
                costs = gross = net = net_r = None
                cost_basis = "COSTS_UNAVAILABLE"
    backtest = (row.get("gates") or {}).get("backtest") or {}
    take = take_of(row)
    return {**take, "refused_check": row.get("refused_check"), "refused_reason": row.get("refused_reason"),
            "exit_level": to_float((row.get("stop_slippage") or {}).get("stop")), "idea_id": row["idea_id"], "session": session, "provenance": row.get("provenance") or "UNKNOWN",
            "basis": "PAPER", "family": row.get("family") or "UNKNOWN",
            "rule_version": row.get("rule_version") or "pre-T-828",
            "gate_verdict": backtest.get("verdict") or "NONE", "gate_code": backtest.get("code"),
            "kind": row.get("kind"), "side": side, "symbol": row.get("symbol"), "tradingsymbol": row.get("tradingsymbol"),
            "horizon": row.get("horizon"), "lot_size": lot, "regime_label": row.get("regime_label"),
            "entry_at": row.get("entry_at"), "card_entry": card_entry, "stop": stop,
            "target_1": to_float(targets[0]) if targets else None, "targets_json": json.dumps(targets),
            "risk_points": round(risk, 4) if risk else None, "levels_valid": 1 if valid else 0,
            "entry_fill": fill, "entry_fill_basis": fill_basis, "entry_quote_at": quote_at,
            "outcome": row.get("outcome"), "status": status, "exit_type": row.get("exit_type"),
            "exit_at": row.get("exit_at"), "exit_fill": exit_fill, "exit_fill_basis": exit_basis,
            "gross_r": gross_r, "gross_rupees_1_lot": gross, "costs_rupees_1_lot": costs,
            "net_rupees_1_lot": net, "net_r": net_r, "cost_basis": cost_basis}


def entered_items(store, session: date, costs_cfg: dict | None, tape_roots=None) -> tuple[list[dict], object, dict]:
    """(entered session_outcomes items, the session's quote tape or None, tape basis), read only. Shared by the LIVE
    ledger (build_rows) and the T-831 REPLAY (ideas/paper_replay.py): one source of the recorded session."""
    from ideas import session_outcomes
    report = session_outcomes.build(store, session, costs_cfg, limit=2000,
                                    **({} if tape_roots is None else {"tape_roots": tape_roots}))
    entered = [r for r in report["items"] if r.get("outcome") != "NOT_ENTERED"]
    if entered:
        tape, tape_basis = (session_outcomes.session_tape(session) if tape_roots is None
                            else session_outcomes.session_tape(session, tape_roots))
    else:
        tape, tape_basis = None, {"status": "NOT_NEEDED", "reason": "no entered idea", "files": 0}
    return entered, tape, tape_basis


def store_day_close(store):
    """T-3370 (c): ``(symbol, day) -> the index's stored day close`` (the ideas store's day candles, keyed by
    kite_names.index_daily_key), None when that day is not stored. Read only."""
    from shared.contracts.kite_names import index_daily_key

    def close(symbol, day: date):
        key = index_daily_key(str(symbol or "")) or symbol
        bars = (store.daily_bars_since([key], day) or {}).get(key) or []
        return next((b.close for b in bars if b.ts.astimezone(clk.IST).date() == day), None)
    return close


def _build(store, session: date, costs_cfg: dict | None, tape_roots=None,
           run_day: date | None = None) -> tuple[list[dict], object, dict]:
    entered, tape, tape_basis = entered_items(store, session, costs_cfg, tape_roots)
    day_close = store_day_close(store) if run_day is not None else None
    rows = [paper_row(r, session.isoformat(), costs_cfg, tape, day_close=day_close, run_day=run_day) for r in entered]
    rows.sort(key=lambda r: (str(r["entry_at"] or ""), r["idea_id"]))
    return rows, tape, tape_basis


def build_rows(store, session: date, costs_cfg: dict | None, tape_roots=None) -> tuple[list[dict], dict]:
    """(ledger rows, tape basis) for one session, from the session outcomes read model (read only)."""
    rows, _, tape_basis = _build(store, session, costs_cfg, tape_roots)
    return rows, tape_basis


def _fingerprint(rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _same(old, new) -> bool:
    if isinstance(old, (int, float)) and isinstance(new, (int, float)):
        return abs(float(old) - float(new)) < 1e-6
    return old == new


def revisions(before: dict[str, dict], rows: list[dict]) -> list[tuple[str, str, object, object]]:
    """(idea_id, field, old, new) of every figure a rebuild changes that an earlier run had already stored (T-3554).
    An empty old figure filling in and an OPEN outcome settling are not revisions; a stored row the rebuild drops is."""
    out = []
    now = {r["idea_id"]: r for r in rows}
    for idea_id, old in before.items():
        new = now.get(idea_id)
        if new is None:
            out.append((idea_id, REMOVED, {k: old.get(k) for k in ("outcome", "net_r", "net_rupees_1_lot")}, None))
            continue
        for name in REVISED_FIGURES:
            was, got = old.get(name), new.get(name)
            if was is None or (name == "outcome" and was == "OPEN") or _same(was, got):
                continue
            out.append((idea_id, name, was, got))
    return out


def write_session(ledger: PaperLedger, session: str, rows: list[dict], costs_version: str | None,
                  tape_status: str | None) -> dict:
    """Replace one session's rows in one transaction (idempotent: a rerun on the same evidence writes the same rows).
    T-3554: every figure the rebuild changes that an earlier run had stored (and the user may have seen) is kept as an
    append-only revision with its old value, so the change is labelled on the row, never silent."""
    with ledger.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        names = ("idea_id", *REVISED_FIGURES)
        before = {r[0]: dict(zip(names, r)) for r in conn.execute(
            f"SELECT {', '.join(names)} FROM paper_ledger WHERE session=?", (session,))}
        revised_at = clk.now().isoformat()
        changed = revisions(before, rows)
        conn.executemany("INSERT INTO paper_ledger_revisions (session, idea_id, revised_at, field, old_value, new_value,"
                         " costs_version) VALUES (?,?,?,?,?,?,?)",
                         [(session, idea_id, revised_at, name, json.dumps(old, default=str), json.dumps(new, default=str),
                           costs_version) for idea_id, name, old, new in changed])
        if changed:
            _log.info("paper_ledger_revised session=%s figures=%d rows=%d", session, len(changed),
                      len({c[0] for c in changed}))
        conn.execute("DELETE FROM paper_ledger WHERE session=?", (session,))
        conn.executemany(f"INSERT OR REPLACE INTO paper_ledger ({', '.join(LEDGER_COLUMNS)}) VALUES "
                         f"({', '.join('?' * len(LEDGER_COLUMNS))})", [tuple(r.get(c) for c in LEDGER_COLUMNS) for r in rows])
        summary = {"session": session, "rows": len(rows), "live_rows": sum(r["provenance"] == LIVE for r in rows),
                   "open_rows": sum(r["status"] == "OPEN" for r in rows), "fingerprint": _fingerprint(rows)}
        conn.execute("INSERT OR REPLACE INTO paper_ledger_runs (session, built_at, rows, live_rows, open_rows, fingerprint,"
                     " costs_version, tape_status) VALUES (?,?,?,?,?,?,?,?)",
                     (session, clk.now().isoformat(), summary["rows"], summary["live_rows"],
                      summary["open_rows"], summary["fingerprint"], costs_version, tape_status))
    summary["revised"] = len(changed)
    return summary


def _shown(name: str, value) -> str:
    if value is None:
        return "none"
    if isinstance(value, dict):   # a removed row: what it said
        r = value.get("net_r")
        return f"{str(value.get('outcome') or 'a row').replace('_', ' ').lower()}" + (f", net {r:+.2f} R" if r is not None else "")
    if isinstance(value, (int, float)):
        if name.endswith("_r"):
            return f"{value:+.2f} R"
        if "rupees" in name:
            from shared.contracts.money import rupees
            return rupees(value)
        return f"{value:g}"
    return str(value).replace("_", " ").lower()


def revision_note(revs: list[dict]) -> str:
    """The row's one plain label of its revisions, oldest first: "Revised 15 Nov: net R was +1.20 R, now +0.95 R"."""
    parts = []
    for r in revs:
        try:
            when = datetime.fromisoformat(str(r["revised_at"])).astimezone(clk.IST).strftime("%d %b").lstrip("0")
        except (TypeError, ValueError):
            when = "?"
        if r["field"] == REMOVED:
            parts.append(f"Removed {when}: was {_shown(REMOVED, r['old'])}")
        else:
            parts.append(f"Revised {when}: {REVISED_FIGURES.get(r['field'], r['field'])} was "
                         f"{_shown(r['field'], r['old'])}, now {_shown(r['field'], r['new'])}")
    return "; ".join(parts)


def session_revisions(conn, session: str) -> dict[str, list[dict]]:
    """{idea_id: [{revised_at, field, old, new, costs_version}]} of one session, oldest first (read only; a ledger built
    before T-3554 has none)."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_ledger_revisions'").fetchone() is None:
        return {}
    out: dict[str, list[dict]] = {}
    for idea_id, at, name, old, new, version in conn.execute(
            "SELECT idea_id, revised_at, field, old_value, new_value, costs_version FROM paper_ledger_revisions"
            " WHERE session=? ORDER BY id", (session,)):
        out.setdefault(str(idea_id), []).append({"revised_at": at, "field": name, "old": json.loads(old or "null"),
                                                 "new": json.loads(new or "null"), "costs_version": version})
    return out


def sessions_to_refresh(ledger: PaperLedger, session: date) -> list[str]:
    """Earlier sessions still holding OPEN rows (newest REFRESH_OPEN_SESSIONS), oldest first."""
    if not ledger.exists():
        return []
    with ledger.connect() as conn:
        found = [r[0] for r in conn.execute("SELECT DISTINCT session FROM paper_ledger WHERE status='OPEN' AND session<?"
                                            " ORDER BY session DESC LIMIT ?", (session.isoformat(), REFRESH_OPEN_SESSIONS))]
    return sorted(found)


def run(store, ledger: PaperLedger, session: date, costs_cfg: dict | None, tape_roots=None,
        refresh_open: bool = True) -> list[dict]:
    """Build and store ``session`` (and re-settle earlier OPEN sessions). Returns one summary per session written."""
    todo = (sessions_to_refresh(ledger, session) if refresh_open else []) + [session.isoformat()]
    out = []
    from ideas import held_track
    for iso in todo:
        rows, tape, tape_basis = _build(store, date.fromisoformat(iso), costs_cfg, tape_roots, run_day=session)
        out.append(write_session(ledger, iso, rows, run_costs_version(costs_cfg, iso), tape_basis.get("status")))
        # T-1588: the HELD counterfactual track of the same session from the same rows and tape. A failure is stated
        # in the run summary and the log (the LIVE ledger above is already stored), never hidden.
        try:
            held = held_track.run_session(store, ledger, iso, rows, tape, tape_basis.get("status"), costs_cfg)
            out[-1]["held_rows"] = held["rows"]
        except Exception as exc:  # noqa: BLE001 - reported, see above
            _log.warning("paper_ledger_held_track_failed session=%s error=%s", iso, type(exc).__name__)
            out[-1]["held_rows"] = None
            out[-1]["held_error"] = type(exc).__name__
        _log.info("paper_ledger_session_written session=%s rows=%d live=%d open=%d held=%s", iso, out[-1]["rows"],
                  out[-1]["live_rows"], out[-1]["open_rows"], out[-1]["held_rows"])
    return out


def _family_standing(ledger: PaperLedger, out: list[dict]) -> None:
    """Owner 19 Nov 2026: after the build, the nightly demotion / promotion rule of ideas/family_standing.py (a family whose
    record is a measured loss goes paper only; one comes back only through the gate). The job only (``main``), never a
    replay or a test of ``run``. A failure is stated in the job line and the log, never hidden; the ledger is already stored."""
    if not out:
        return
    try:
        from ideas import family_standing
        from ideas.ideas import card_readiness
        from shared.contracts.ideas_params import load_params
        moved = family_standing.refresh(ledger, card_readiness.settings(load_params()))
        out[-1]["family_standing"] = [(m["family"], m["state"]) for m in moved]
        for m in moved:
            _log.warning("family_standing_changed family=%s state=%s reason=%s", m["family"], m["state"], m["reason"])
    except Exception as exc:  # noqa: BLE001 - reported, see above
        _log.warning("family_standing_failed error=%s", type(exc).__name__)
        out[-1]["family_standing_error"] = type(exc).__name__


def _keep_day_table(store, ledger: PaperLedger, db: Path, session: date, costs_cfg: dict | None, mine: dict) -> None:
    """Owner 19 Nov 2026 (Trades day review): the session's day table is stored by this after-close step, once its outcomes are in the
    ledger, so the research code reads every finished session's table without anyone opening the page (ideas/day_table.keep_after_close).
    The job only (``main``), never a replay or a test of ``run``. A failure is stated in the job line and the log, never hidden."""
    try:
        from ideas import day_review, day_table
        marks = day_review.FeedbackStore(day_review.feedback_path(db))
        mine["day_table"] = day_table.keep_after_close(store, ledger, marks, session, costs_cfg=costs_cfg)
    except Exception as exc:  # noqa: BLE001 - reported, see above
        _log.warning("paper_ledger_day_table_failed session=%s error=%s", session.isoformat(), type(exc).__name__, exc_info=True)
        mine["day_table"] = {"kept": False, "error": type(exc).__name__}


def day_table_words(got: dict | None) -> str:
    """The job line's part for the stored day table."""
    if not got:
        return ""
    if got.get("error"):
        return f"; day table FAILED ({got['error']})"
    return f"; day table kept ({got['rows']} rows)" if got.get("kept") else f"; day table not kept ({got.get('reason')})"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-829 nightly paper ledger (PAPER / SIMULATED; never an order).")
    parser.add_argument("--session", required=True, help="IST session date YYYY-MM-DD")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH or "
                                                   "orchestrator/data/orchestrator.sqlite3)")
    parser.add_argument("--ledger", default=None, help="default: <db stem>-paper-ledger.sqlite3 next to --db")
    parser.add_argument("--tapes", nargs="*", default=None,
                        help="quote tape roots (<root>/<session>/...); default MIA_QUOTE_TAPE_DIR")
    parser.add_argument("--no-refresh-open", action="store_true", help="do not re-settle earlier OPEN sessions")
    args = parser.parse_args(argv)
    session = date.fromisoformat(args.session)
    from ideas.config import trading_db_path
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    from ideas.ideas.store import IdeaStore
    try:
        costs_cfg = load_costs_config()
    except Exception as exc:   # rows are still written; rupee and net-R fields stay null with COSTS_UNAVAILABLE
        _log.warning("paper_ledger_cost_config_unavailable error=%s", type(exc).__name__)
        costs_cfg = None
    store = IdeaStore(db, "LIVE")   # read use only (never initialised here)
    ledger = PaperLedger(Path(args.ledger) if args.ledger else ledger_path(db))
    written = run(store, ledger, session, costs_cfg, args.tapes, refresh_open=not args.no_refresh_open)
    mine = written[-1]
    _family_standing(ledger, written)
    # Owner 16 Nov 2026: the multi-leg Strategy ideas' paper record (ideas/paper_multileg.py, its own table in this file)
    # and their certification report; the job only (never a replay or a test of run()). A failure is stated in the job
    # line and the log, never hidden: the single-leg rows above are already stored.
    from ideas import paper_multileg
    try:
        mine["multileg"] = paper_multileg.run(store, ledger, session, args.tapes, costs_cfg)
    except Exception as exc:  # noqa: BLE001 - reported, see above
        _log.warning("paper_ledger_multileg_failed session=%s error=%s", session.isoformat(), type(exc).__name__,
                     exc_info=True)
        mine["multileg"] = {"error": type(exc).__name__}
    _keep_day_table(store, ledger, db, session, costs_cfg, mine)
    detail = (f"paper ledger {mine['session']}: {mine['rows']} entered ideas ({mine['live_rows']} LIVE, "
              f"{mine['open_rows']} open)" + (f"; re-settled {len(written) - 1} earlier session(s)" if len(written) > 1 else "")
              + (f"; held track {mine['held_rows']} rows" if mine.get("held_rows") is not None
                 else f"; held track FAILED ({mine.get('held_error')})")
              + multileg_words(mine.get("multileg"))
              + day_table_words(mine.get("day_table"))
              + (f"; now paper only / promoted: {', '.join(f'{f} {st}' for f, st in mine['family_standing'])}"
                 if mine.get("family_standing") else "")
              + (f"; paper only rule FAILED ({mine['family_standing_error']})" if mine.get("family_standing_error") else ""))
    report_job(mine["rows"], mine["rows"], mine["rows"], detail=detail)
    print(detail)
    return 0


def multileg_words(summary: dict | None) -> str:
    """The job line's part for the multi-leg paper record (ideas/paper_multileg.run's summary)."""
    if not summary:
        return ""
    if summary.get("error"):
        return f"; multi-leg paper record FAILED ({summary['error']})"
    tail = ("" if summary.get("report")
            else f", certification report not written ({summary.get('report_error') or 'no data root'})")
    return (f"; multi-leg paper record {summary['rows']} rows ({summary['closed']} closed, {summary['open']} open, "
            f"{summary['not_formed']} not formed){tail}")


def report_job(produced: int, present: int | None = None, expected: int | None = None, detail: str = "",
               deferred: bool = False) -> None:
    """The batch runner's result file for the jobs that write this ledger file: paper_ledger and T-1343 alert_review
    (T-3004: the file contract lives in shared.contracts.batch_result, so ideas no longer imports the jobs package)."""
    from shared.contracts.batch_result import report
    report(produced, present, expected, detail=detail, deferred=deferred)


if __name__ == "__main__":
    sys.exit(main())
