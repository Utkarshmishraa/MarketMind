"""Experimental ideas on Ideas (owner 16 Nov 2026, "make it work now"): hedges for the owner's holdings
(ideas/hedge_ideas.py) and single-leg option SELL ideas (ideas/option_sells.py), two NEW families.

What every produced idea is (``base``): maturity EXPERIMENTAL, Not certified, paper-tracked from its real quotes to its
exit, and NEVER takeable until it is certified AND the owner approves it (config/experimental_ideas.yaml
``common.certified`` and ``common.maturity: APPROVED``; ``takeable``). Each idea carries the Ideas kind fields
(idea_kind, side, underlying, underlying_kind) so the page files it under its kind.

Cadence (``due``): hedges at the configured session anchors (after the open, midday, before the close, after the close:
shared.session anchors such as ``FO.open+15m``); sells every ``every_minutes`` between ``first_run`` and ``last_run``
while the F&O market trades. Off the alert path: the worker (``ExperimentalIdeas.run``) is its own supervised loop in
the ideas service; a failure is logged and kept in its state, never blocks an alert.

Store (the idea store's file, two tables): ``experimental_ideas`` (the newest run's ideas of each producer, replaced per
run) and ``experimental_paper`` (one paper position per produced idea and session: its legs filled at the quote side,
marked at the exit side each run, closed at its exit rule). ``read_view`` is read-only (a GET never creates a table).
Decision support only: nothing here places, modifies or cancels an order, approves or sizes anything.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import shared.session
from config_cache import load_yaml
from shared.contracts.money import rupees
from shared.contracts.numeric import finite_number as _num
from shared.session import IST

_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "experimental_ideas.yaml"
EXPERIMENTAL, APPROVED = "EXPERIMENTAL", "APPROVED"
STATUS = "Experimental · not certified"
LABELS = ("Experimental", "Not certified", "Paper-tracked", "Not takeable")
HEDGES, SELLS = "hedges", "sells"
TABLES = """
CREATE TABLE IF NOT EXISTS experimental_ideas (
  producer TEXT NOT NULL, key TEXT NOT NULL, session TEXT NOT NULL, produced_at TEXT NOT NULL, body_json TEXT NOT NULL,
  PRIMARY KEY (producer, key));
CREATE TABLE IF NOT EXISTS experimental_paper (
  id TEXT PRIMARY KEY, producer TEXT NOT NULL, family TEXT NOT NULL, session TEXT NOT NULL, opened_at TEXT NOT NULL,
  status TEXT NOT NULL, body_json TEXT NOT NULL, closed_at TEXT);
"""


# ── config and labels ────────────────────────────────────────────────────────────────────────────────────────────────
def load_config(path: Path | None = None) -> dict:
    """config/experimental_ideas.yaml; unreadable -> {} (then nothing is produced, said in the state)."""
    try:
        raw = load_yaml(path or CONFIG_PATH) or {}
    except Exception as exc:  # noqa: BLE001 - nothing is produced; the state names it
        _log.warning("experimental_ideas_config_unreadable error=%s", type(exc).__name__)
        return {}
    return raw if isinstance(raw, dict) else {}


def takeable(cfg: dict) -> bool:
    """True only when the family is certified AND the owner approved it (both owner-set in config; code never sets
    them). Today both are off, so no experimental idea is ever takeable."""
    common = cfg.get("common") or {}
    return common.get("certified") is True and str(common.get("maturity") or "").upper() == APPROVED


def base(cfg: dict, *, producer: str, family: str, key: str, idea_kind: str, side: str | None, underlying: str,
         now: datetime) -> dict:
    """The fields every experimental idea carries (labels, kind fields, never takeable today)."""
    from shared.contracts.kite_names import index_root
    common = cfg.get("common") or {}
    root = index_root(underlying)
    return {"producer": producer, "family": family, "key": key, "idea_kind": idea_kind, "side": side,
            "underlying": root or underlying, "underlying_kind": "index" if root else "stock",
            "maturity": str(common.get("maturity") or EXPERIMENTAL).upper(), "certified": common.get("certified") is True,
            "takeable": takeable(cfg), "labels": list(LABELS), "status": STATUS, "at": now.isoformat(),
            "numbers": [], "facts": [], "lines": [], "legs": [], "risks": [], "paper": None}


def money(value: Any) -> str | None:
    v = _num(value)
    return rupees(v) if v is not None else None


def price_words(value: Any) -> str | None:
    v = _num(value)
    return f"{v:,.2f}" if v is not None and v > 0 else None


def fact(name: str, value: Any) -> dict | None:
    return {"name": name, "value": value} if value not in (None, "") else None


def facts(*pairs) -> list[dict]:
    return [f for f in (fact(n, v) for n, v in pairs) if f]


# ── quotes ───────────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Book:
    """One contract's book top: bid, ask and when it was quoted (aware)."""
    bid: float | None
    ask: float | None
    at: datetime | None


def books_of(answers: dict) -> dict:
    """{TRADINGSYMBOL: Book} from a lane quote read ({ts: (quote | None, why)})."""
    out = {}
    for name, pair in (answers or {}).items():
        quote = pair[0] if isinstance(pair, (tuple, list)) else pair
        if not isinstance(quote, dict):
            continue
        leg = quote.get("leg") if isinstance(quote.get("leg"), dict) else {}
        try:
            at = datetime.fromisoformat(str(leg.get("timestamp") or quote.get("timestamp")))
        except ValueError:
            at = None
        out[str(name).upper()] = Book(_num(leg.get("bidprice")), _num(leg.get("askPrice")), at)
    return out


def leg_price(book: Book | None, side: str, now: datetime, stale_after: float | None,
              schedule=None) -> tuple[float | None, str | None, str | None]:
    """(price, quality, why): a bought leg at the ask, a sold leg at the bid of a two-sided book. In session the quote
    must be LIVE (stale fails closed); off-market the last quote is used and labelled OFF_MARKET."""
    from shared.contracts import strategy_math as sm
    if book is None:
        return None, None, "no quote"
    bid, ask = _num(book.bid), _num(book.ask)
    if not bid or not ask or bid <= 0 or ask <= 0 or ask < bid:
        return None, None, "no two-sided quote"
    quality = sm.quote_quality(sm.Quote((bid + ask) / 2, book.at), now, stale_after_seconds=stale_after,
                               schedule=schedule)
    if quality not in ("LIVE", "OFF_MARKET"):
        return None, quality, f"quote {quality.lower().replace('_', ' ')}"
    return (ask if side == "BUY" else bid), quality, None


def quote_basis(qualities) -> str:
    q = set(qualities)
    return ("live bid / ask (a bought leg at the ask, a sold leg at the bid)" if q == {"LIVE"}
            else "last quotes, market closed (a bought leg at the ask, a sold leg at the bid)")


# ── cadence ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def due(producer: str, cfg: dict, now: datetime, schedule=None) -> str | None:
    """The slot key of a due run of ``producer`` at ``now`` (None: not due). Hedges: the newest passed ``runs_at`` anchor
    of a trading day (a run missed is made once, at the next check). Sells: the newest ``every_minutes`` slot from
    ``first_run`` up to ``last_run`` while the F&O market trades. An unverified day runs nothing (fails closed)."""
    block = cfg.get(producer) or {}
    if not block.get("enabled"):
        return None
    sched = schedule or shared.session.load()
    day = now.astimezone(IST).date()
    if sched.is_trading_day(day) is not True:
        return None
    local = now.astimezone(IST)
    if producer == HEDGES:
        passed = []
        for anchor in block.get("runs_at") or []:
            t = shared.session.resolve_time(anchor, day, sched)
            if t is not None and datetime.combine(day, t, IST) <= local:
                passed.append((t, anchor))
        return f"{day.isoformat()}|{max(passed)[1]}" if passed else None
    first = shared.session.resolve_time(block.get("first_run"), day, sched)
    last = shared.session.resolve_time(block.get("last_run"), day, sched)
    every = int(block.get("every_minutes") or 0)
    if first is None or last is None or every <= 0 or not sched.in_continuous(now, "FO"):
        return None
    start, end = datetime.combine(day, first, IST), datetime.combine(day, last, IST)
    if not start <= local <= end:
        return None
    slot = start + timedelta(minutes=every * int((local - start).total_seconds() // (every * 60)))
    return f"{day.isoformat()}|{slot:%H:%M}"


# ── store ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def ensure_tables(conn) -> None:
    conn.executescript(TABLES)


def write_run(conn, producer: str, ideas: list[dict], now: datetime) -> None:
    """Replace ``producer``'s ideas with this run's (one transaction: the caller's connection)."""
    ensure_tables(conn)
    session = now.astimezone(IST).date().isoformat()
    conn.execute("DELETE FROM experimental_ideas WHERE producer=?", (producer,))
    conn.executemany("INSERT OR REPLACE INTO experimental_ideas (producer, key, session, produced_at, body_json) "
                     "VALUES (?,?,?,?,?)",
                     [(producer, i["key"], session, now.isoformat(), json.dumps(i, sort_keys=True, default=str))
                      for i in ideas])


def _has_table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def read_ideas(conn) -> list[dict]:
    """Every producer's newest ideas, with each one's paper position attached (read-only)."""
    if not _has_table(conn, "experimental_ideas"):
        return []
    rows = [json.loads(r[0]) for r in conn.execute("SELECT body_json FROM experimental_ideas ORDER BY producer, key")]
    if _has_table(conn, "experimental_paper"):
        paper = {}
        for r in conn.execute("SELECT id, status, body_json FROM experimental_paper ORDER BY opened_at"):
            paper[r[0]] = {"status": r[1], **json.loads(r[2])}
        for idea in rows:
            pid = paper_id(idea)
            if pid in paper:
                idea["paper_state"] = paper[pid]
    return rows


def read_view(store, ledger_body: dict | None = None) -> dict:
    """The Ideas page's input: {ideas, reviews} (``reviews``: the newest holding review's holdings, holding_review)."""
    out = {"ideas": [], "reviews": []}
    try:
        with store.connect() as conn:
            out["ideas"] = read_ideas(conn)
    except Exception as exc:  # noqa: BLE001 - the part says it could not be read
        out["error"] = f"experimental ideas could not be read ({type(exc).__name__})"
    for account in (ledger_body or {}).get("accounts") or []:
        for review in account.get("holdings") or []:
            if isinstance(review, dict) and review.get("symbol"):
                out["reviews"].append({**review, "account": account.get("account"), "account_label": account.get("label"),
                                       "session": (ledger_body or {}).get("session")})
    return out


# ── paper track ──────────────────────────────────────────────────────────────────────────────────────────────────────
def paper_id(idea: dict) -> str:
    return f"{idea.get('producer')}:{idea.get('key')}:{str(idea.get('at') or '')[:10]}"


def open_paper(conn, idea: dict, now: datetime) -> bool:
    """Open one paper position for an idea with priced legs (``idea['paper']``), once per idea and session."""
    paper = idea.get("paper")
    if not isinstance(paper, dict) or not paper.get("legs"):
        return False
    ensure_tables(conn)
    pid = paper_id(idea)
    if conn.execute("SELECT 1 FROM experimental_paper WHERE id=?", (pid,)).fetchone():
        return False
    body = {"label": idea.get("label"), "family": idea.get("family"), "legs": paper["legs"],
            "exits": paper.get("exits") or {}, "entry_value": paper_value(paper["legs"], "entry_price"),
            "marks": [], "basis": "filled at the quote side when the idea was produced (bought legs at the ask, sold "
                                  "legs at the bid); marked at the exit side (bid for a bought leg, ask for a sold one)"}
    conn.execute("INSERT INTO experimental_paper (id, producer, family, session, opened_at, status, body_json) "
                 "VALUES (?,?,?,?,?,?,?)", (pid, idea["producer"], idea.get("family") or "", now.astimezone(IST).date()
                                            .isoformat(), now.isoformat(), "OPEN", json.dumps(body, default=str)))
    return True


def paper_value(legs: list[dict], key: str) -> float | None:
    """Signed value of the legs at ``key`` prices (a bought leg +, a sold leg -), rupees."""
    total = 0.0
    for leg in legs:
        p = _num(leg.get(key))
        if p is None:
            return None
        total += (1 if leg["side"] == "BUY" else -1) * p * float(leg["quantity"])
    return round(total, 2)


def open_positions(conn) -> list[tuple[str, dict]]:
    if not _has_table(conn, "experimental_paper"):
        return []
    return [(r[0], json.loads(r[1])) for r in conn.execute(
        "SELECT id, body_json FROM experimental_paper WHERE status='OPEN' ORDER BY opened_at")]


def mark_paper(conn, pid: str, body: dict, books: dict, now: datetime, schedule=None) -> str:
    """Mark one open paper position at the exit side of its legs' books and close it at its first exit rule:
    a SELL idea's profit target / stop on the sold option's ask (``exits.target_price`` / ``stop_price``), any idea's
    time exit (``exits.time_exit_at``). A leg with no two-sided quote leaves it unmarked this run (said in the marks).
    Returns OPEN or the close reason."""
    legs, exits = body["legs"], body.get("exits") or {}
    priced = []
    for leg in legs:
        b = books.get(str(leg["tradingsymbol"]).upper())
        bid, ask = (_num(b.bid), _num(b.ask)) if b else (None, None)
        price = (bid if leg["side"] == "BUY" else ask) if bid and ask and ask >= bid else None
        priced.append({**leg, "mark_price": price})
    value = paper_value(priced, "mark_price")
    entry = _num(body.get("entry_value"))
    pnl = None if value is None or entry is None else round(value - entry, 2)
    body.setdefault("marks", []).append({"at": now.isoformat(), "value": value, "pnl": pnl,
                                         "reason": None if value is not None else "a leg had no two-sided quote"})
    body["marks"] = body["marks"][-50:]
    status = "OPEN"
    short = next((p for p in priced if p["side"] == "SELL" and p.get("role") == "SOLD"), None)
    if short is not None and short.get("mark_price") is not None:
        if _num(exits.get("target_price")) is not None and short["mark_price"] <= float(exits["target_price"]):
            status = "TARGET"
        elif _num(exits.get("stop_price")) is not None and short["mark_price"] >= float(exits["stop_price"]):
            status = "STOP"
    if status == "OPEN" and exits.get("time_exit_at"):
        try:
            if now >= datetime.fromisoformat(str(exits["time_exit_at"])):
                status = "TIME_EXIT"
        except ValueError:
            pass
    if status != "OPEN":
        body["closed"] = {"reason": status, "value": value, "pnl": pnl, "at": now.isoformat()}
    conn.execute("UPDATE experimental_paper SET status=?, body_json=?, closed_at=? WHERE id=?",
                 ("OPEN" if status == "OPEN" else "CLOSED", json.dumps(body, default=str),
                  None if status == "OPEN" else now.isoformat(), pid))
    return status


# ── the worker (I/O) ─────────────────────────────────────────────────────────────────────────────────────────────────
class ExperimentalIdeas:
    """The ideas service's slow producer loop: looks every ``check_seconds`` for a due hedge or sell run and makes it.
    Never raises out of a pass: a failure is that producer's state, the next slot carries on."""

    def __init__(self, service, trades_url: Callable[[], str] | None = None) -> None:
        self.service = service
        self.trades_url = trades_url
        self.last: dict[str, str] = {}
        self.state: dict[str, Any] = {}

    async def worker(self, sleep) -> None:
        while True:
            cfg = await asyncio.to_thread(load_config)
            await self.pass_once(cfg, self.service.clock())
            await sleep(float((cfg.get("common") or {}).get("check_seconds") or 60))

    async def pass_once(self, cfg: dict, now: datetime) -> dict:
        schedule = getattr(getattr(self.service, "sessions", None), "schedule", None)
        for producer in (HEDGES, SELLS):
            try:
                slot = due(producer, cfg, now, schedule)
            except Exception as exc:  # noqa: BLE001 - an unreadable schedule runs nothing (fails closed)
                slot, self.state[producer] = None, {"at": now.isoformat(), "state": f"schedule: {type(exc).__name__}"}
            if slot is None or self.last.get(producer) == slot:
                continue
            self.last[producer] = slot
            try:
                self.state[producer] = await self._run(producer, cfg, now, schedule)
            except Exception as exc:  # noqa: BLE001 - this slot produces nothing; alerts never wait on it
                _log.warning("experimental_ideas_run_failed producer=%s error=%s", producer, type(exc).__name__,
                             exc_info=True)
                self.state[producer] = {"at": now.isoformat(), "state": f"failed: {type(exc).__name__}"[:200]}
        self.service.state["experimental_ideas"] = dict(self.state)
        return self.state

    async def _run(self, producer: str, cfg: dict, now: datetime, schedule) -> dict:
        from ideas import experimental_reads
        reads = experimental_reads.LiveReads(self.service, now, schedule, self.trades_url)
        if producer == HEDGES:
            from ideas import hedge_ideas
            ideas, skipped = await hedge_ideas.run(reads, cfg, now, schedule)
        else:
            from ideas import option_sells
            ideas, skipped = await option_sells.run(reads, cfg, now, schedule)
        paper = bool((cfg.get("common") or {}).get("paper"))
        opened = await asyncio.to_thread(self._write, producer, ideas, now, paper)
        marked = await self._mark(now, schedule, reads) if paper else {}
        return {"at": now.isoformat(), "state": "OK", "ideas": len(ideas), "skipped": skipped[:40],
                "paper_opened": opened, "paper_marked": marked}

    def _write(self, producer: str, ideas: list[dict], now: datetime, paper: bool) -> int:
        opened = 0
        with self.service.store.connect() as conn:
            write_run(conn, producer, ideas, now)
            if paper:
                opened = sum(open_paper(conn, i, now) for i in ideas)
        return opened

    async def _mark(self, now: datetime, schedule, reads) -> dict:
        with self.service.store.connect() as conn:
            positions = open_positions(conn)
        if not positions:
            return {}
        books = await reads.books([leg["contract"] for _pid, body in positions for leg in body["legs"]
                                   if isinstance(leg.get("contract"), dict)])
        out: dict[str, int] = {}
        with self.service.store.connect() as conn:
            for pid, body in positions:
                status = mark_paper(conn, pid, body, books, now, schedule)
                out[status] = out.get(status, 0) + 1
        return out


def session_of(now: datetime) -> date:
    return now.astimezone(IST).date()
