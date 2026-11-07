"""T-3200 (owner, 7 Nov 2026): how far can the alerts be filtered, and what does each filter do to the outcome. RESEARCH ONLY, EXPLORATORY: no Kite, no live store, no
order; read-only on an after-close copy. The live rule is ``ideas.alerts.alert_filter``; this tool runs that one rule (``hard_pass``, checked again on the ladder through ``judge``).

Two samples, NEVER pooled, every figure says which it is:
* RECORDED: every recorded option idea with a real premium outcome (paper ledger, ``alert_filter_lab.load_ideas``). The ideas store holds these from 15 Oct 2026; 31 Aug is only where the
  indicator warm-up bars start.
* MY STRATEGY: the live rows' signals (``my_strategies.scan``, the real rule) on the stored sessions, through the real route (``signal_router``, real contract rule, real levels), priced ONLY on
  recorded 1-minute premiums (recorded bars, else Kite's minute history of that contract). A signal whose contract has no recorded premium has no result and is counted as unpriced.
* MODELLED history (``--history``): same filters on the development sessions only, holdout never read; Black-Scholes premium, an UPPER BOUND. Spread, depth, results and GIFT do not exist there.

"Right", three ways, all reported: T1 = first target reached before the stop (bracket walk); NET R = that bracket's net R above 0 after costs; MANAGED = today's lifecycle (trailing, targets) net
rupees above 0. Costs: the measured friction table and dated charges (``option_charges``). No look-ahead: each feature reads only closed candles and earlier days (``features_of``); a test poisons later bars.

The guard against fooling ourselves: rounds refine on the CHOOSE sessions only; HOLDOUT sessions are read once for the chosen candidates; a walk-forward re-chooses on growing windows from the
unrefined round; the luck test re-runs the whole selection with every switch reading another day's facts (one day map per shuffle), so the best of all tries is compared with the best of all tries.

    python -m backtest.tools.alert_noise_search --data <copy> --work <dir> --out <report.txt> [--cpus 12] [--history] [--record]

Every step keeps its result in --work and is skipped when present; ``--fresh <step>`` redoes one (replay, recorded, search, luck, history, bands). One command, rerun at will: more rounds add to the count.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import gzip
import json
import math
import multiprocessing as mp
import os
import pickle
import random
import re
import shutil
import sqlite3
import tempfile
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

import shared.session
from backtest import alert_filter as af
from backtest.core import file_name
from backtest.core.data import resample
from backtest.tools import alert_filter_lab as lab
from ideas.alerts import alert_filter as live_filter
from ideas.alerts.filter_facts import FEATURES, REGIME_WORDS, SymbolView, features_of
from ideas.ideas.lifecycle import HOLD_TO_NEXT_OPEN, HOLD_UNTIL
from ideas.ideas.series import IST, Bar
from option_charges import backtest_costs, friction_for, load_costs
from shared.contracts import indicators as ind
from shared.contracts.kite_names import INDEX_SPOT_NAMES, index_root
from shared.contracts.session_date import ist_today

try:
    from numba import njit
except ImportError:   # plain Python gives the same answer, slower
    def njit(fn):
        return fn

TICKET = "T-3200"
LABEL = ("RESEARCH, EXPLORATORY, paper, not advice. Recorded data is one rising month (NIFTY about +10 % in 16 sessions). Every value UNCALIBRATED. Filters chosen on earlier sessions; "
         "later sessions held out; modelled history is an upper bound.")
ROOT_NAMES = dict(INDEX_SPOT_NAMES)
INDEX_ROOTS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
CHOOSE_SESSIONS = 10   # the first ten sessions choose; the later ones are held out. Declared before any result.
MIN_TRADES, MIN_DAYS = 30, 6
ALERT_DELAY_S = 120    # the route's clock in the replay: candle close + 2 minutes
QUOTE_MAX_AGE_S = live_filter.QUOTE_MAX_AGE_S
# alerts a day on the choose sessions. Below 3 a day ten sessions cannot reach the minimum sample, so nothing under it can be chosen at all: the report says so.
BANDS = (("gentle", 40, 1e9), ("medium", 15, 40), ("tight", 8, 15), ("strict", 4, 8), ("very strict", 3, 4))
FAR = 2 ** 62
METRICS = ("n", "t1", "w2", "w3", "r2", "r3", "rs3", "long")


# ── data: bars, daily, quotes ───────────────────────────────────────────────────────────────
class Store:
    """Read-only paths of one after-close copy."""

    def __init__(self, data: Path) -> None:
        self.data = Path(data)
        self.paths = lab.paths_of(self.data)
        self.replay = self.paths.replay
        self.minds = self.replay / "market_minds" / "bars_1m"
        self.opt_minute = self.replay / "backtest" / "options_minute"

    def sessions(self) -> list[str]:
        return lab.idea_sessions(self.data, "2026-08-31", "2099-01-01")

    def _candles(self, kind: str, name: str, years: tuple[str, ...]) -> list:
        out: list = []
        for year in years:
            path = self.replay / "backtest" / kind / name / f"{year}.json.gz"
            if path.exists():
                with gzip.open(path, "rt", encoding="utf-8") as handle:
                    out += json.load(handle)["candles"]
        return out

    def daily(self, symbol: str) -> list[tuple[date, float, float, float, float]]:
        name = file_name(ROOT_NAMES.get(symbol) or symbol)
        return [(date.fromisoformat(c[0][:10]), float(c[1]), float(c[2]), float(c[3]), float(c[4])) for c in self._candles("day", name, ("2024", "2025", "2026"))]

    def recorded_minutes(self, symbol: str, day: str) -> list[Bar]:
        path = self.minds / f"symbol={file_name(symbol)}" / f"date={day}" / "part.parquet"
        if not path.exists():
            return []
        import pyarrow.parquet as pq
        rows = pq.read_table(path, columns=["ts_open", "o", "h", "l", "c", "v"]).to_pylist()
        return sorted((Bar(r["ts_open"].astimezone(IST), r["o"], r["h"], r["l"], r["c"], r["v"] or 0) for r in rows), key=lambda b: b.ts)

    def underlying(self, symbol: str, sessions: list[str]) -> list[Bar]:
        """5-minute bars from 31 Aug, recorded 1-minute bars where a session holds them (an index's volume is the near-month future's as recorded)."""
        name = file_name(ROOT_NAMES.get(symbol) or symbol)
        out: list[Bar] = []
        have: set[str] = set()
        for s in sessions:
            minutes = self.recorded_minutes(ROOT_NAMES.get(symbol) or symbol, s)
            if len(minutes) > 100:
                out += minutes
                have.add(s)
        for c in self._candles("5minute", name, ("2026",)):
            if c[0][:10] >= lab.RESEARCH_FROM and c[0][:10] not in have:
                out.append(Bar(datetime.fromisoformat(c[0]).astimezone(IST), c[1], c[2], c[3], c[4], c[5] or 0))
        out.sort(key=lambda b: b.ts)
        return out

    def option_minutes(self, tradingsymbol: str) -> dict[str, list[Bar]]:
        """Real premiums of one contract per session: the recording first, Kite's minute history where the recording has no such session."""
        by: dict[str, list[Bar]] = collections.defaultdict(list)
        path = self.opt_minute / f"{file_name(tradingsymbol)}.json"
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                for c in json.load(handle).get("candles") or []:
                    by[c[0][:10]].append(Bar(datetime.fromisoformat(c[0]).astimezone(IST), c[1], c[2], c[3], c[4], c[5] or 0))
        base = self.minds / f"symbol={file_name(tradingsymbol)}"
        if base.is_dir():
            for folder in base.iterdir():
                day = folder.name[5:]
                if day not in by:
                    bars = self.recorded_minutes(tradingsymbol, day)
                    if bars:
                        by[day] = bars
        return by

    def results_days(self) -> dict[str, list[tuple[date, str]]]:
        """Stock -> (results date, known at) from the market events store: the flag is read only once it was public."""
        out: dict[str, list] = collections.defaultdict(list)
        seen = set()
        for folder in (self.data / "jobs-state" / "data" / "market_events", self.data / "orchestrator-state" / "data" / "market_events"):
            for name in ("nse_board_meetings.json", "nse_event_calendar.json"):
                path = folder / name
                if not path.exists():
                    continue
                for e in json.loads(path.read_text(encoding="utf-8")).get("events") or []:
                    if e.get("event_type") == "RESULTS" and e.get("symbol") and e.get("date"):
                        key = (e["symbol"], e["date"])
                        if key not in seen:
                            seen.add(key)
                            out[e["symbol"]].append((date.fromisoformat(e["date"][:10]), str(e.get("known_at") or "")))
        return out

    def gift_reads(self) -> dict[str, float]:
        """Session -> the pre-open GIFT implied gap %, as read before the open (never its actual columns). ``gift_bars`` (MM_GIFT_BARS, a gift_gap_study fetch folder) scores the sessions the store has no read for, with the live formula."""
        path = self.data / "insight-data-state" / "data" / "gift_nifty.sqlite3"
        held: dict[str, float] = {}
        if path.exists():
            conn = lab._ro(path)
            try:
                held = {r["session"]: r["implied_gap_pct"] for r in conn.execute("select session, implied_gap_pct from gift_slot_scores where slot='preopen' and implied_gap_pct is not null")}
            finally:
                conn.close()
        return {**self.gift_from_bars(set(held)), **held}

    def gift_from_bars(self, held: set[str]) -> dict[str, float]:
        root = os.environ.get("MM_GIFT_BARS")
        if not root:
            return {}
        from backtest.tools import gift_gap_study
        from shared.contracts import gift_nifty as gift
        bars, cfg, slots, out = gift_gap_study.load_minutes(Path(root)), gift.load_config(), gift.read_slots(), {}
        days = self.daily("NIFTY")
        for (before, *_rest), (day, opened, *_more) in zip(days, days[1:]):
            if day.isoformat() in held or day.isoformat() < lab.RESEARCH_FROM:
                continue
            close = next(d[4] for d in days if d[0] == before)
            rows = gift.score_history(bars, before, day, close, opened, cfg, slots)["rows"]
            read = next((r for r in rows if r["slot"] == "preopen" and r["status"] == gift.SCORED), None)
            if read:
                out[day.isoformat()] = read["implied_gap_pct"]
        return out


def tape_read(store: Store, session: str, wanted: set[str]) -> dict[str, list[tuple]]:
    """Contract -> time-ordered quotes of one session: (epoch, bid, ask, volume, oi, bid depth 5 levels, ask depth 5 levels, lot). Only what the tape recorded."""
    out: dict[str, list[tuple]] = collections.defaultdict(list)
    folder = store.replay / "live_sessions" / session
    for name in ("option_quotes.ndjson", "desk_quotes.ndjson"):
        path = folder / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    q = row["q"]
                    ts = q.get("tradingsymbol")
                    if ts not in wanted:
                        continue
                    leg = q.get("leg") or {}
                    bid, ask = leg.get("bidprice"), leg.get("askPrice")
                    depth = q.get("depth") or {}
                    out[ts].append((datetime.fromisoformat(row["r"]).timestamp(), bid or 0.0, ask or 0.0, leg.get("totalTradedVolume") or 0.0, leg.get("openInterest") or 0.0,
                                    sum(x[1] for x in depth.get("buy") or []) if depth else math.nan, sum(x[1] for x in depth.get("sell") or []) if depth else math.nan, q.get("lot_size") or 0))
                except (ValueError, KeyError, TypeError):
                    continue
    return {k: sorted(v) for k, v in out.items()}


def quote_at(quotes: list[tuple] | None, epoch: float, max_age: float = QUOTE_MAX_AGE_S) -> tuple | None:
    """The last usable two-sided quote at or before ``epoch``, not older than ``max_age``: what the live filter would hold when the alert fires."""
    if not quotes:
        return None
    k = bisect_right(quotes, (epoch, math.inf)) - 1
    while k >= 0 and epoch - quotes[k][0] <= max_age:
        q = quotes[k]
        if q[1] > 0 and q[2] > q[1]:
            return q
        k -= 1
    return None


def quote_after(quotes: list[tuple] | None, epoch: float, window: float = 60.0) -> tuple | None:
    if not quotes:
        return None
    k = bisect_left(quotes, (epoch, -math.inf))
    while k < len(quotes) and quotes[k][0] - epoch <= window:
        q = quotes[k]
        if q[1] > 0 and q[2] > q[1]:
            return q
        k += 1
    return None


# ── the recorded sample ────────────────────────────────────────────────────────────────────
def outcome_of(row: dict, costs, params) -> dict | None:
    """T1, net R, managed rupees of one recorded idea, on its own recorded outcome, else re-walked."""
    rec, tod = row.get("recorded"), row.get("todays")
    if not rec:
        return None
    managed = tod or rec
    return {"t1": float((rec.get("hits") or 0) >= 1), "r2": float(rec["net_r"]), "rs2": float(rec["net_rs"]), "r3": float(managed["net_r"]), "rs3": float(managed["net_rs"]),
            "exit_at": _epoch(managed.get("exit_at")), "managed_source": managed.get("source")}


def _epoch(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.timestamp()
    parsed = lab._parse(value)
    return parsed.timestamp() if parsed else None


def recorded_events(store: Store, work: Path) -> list[dict]:
    from ideas.ideas.params import load_params
    sessions = store.sessions()
    bars = lab.RecordedBars(store.paths, sessions)
    rows = lab.load_ideas(store.paths, sessions[0], sessions[-1], bars)
    params = load_params()
    costs = backtest_costs(load_costs())
    events, unpriced = [], collections.Counter()
    for row in rows:
        if row["kind"] != "OPTION":
            unpriced["cash idea, no option"] += 1
            continue
        out = outcome_of(row, costs, params)
        when = row["entry_at"] or row["card_at"]
        if out is None or when is None or not row["tradingsymbol"]:
            unpriced["no recorded outcome (idea never reached entry, or no price)" if out is None else "no time or contract"] += 1
            continue
        risk, card = row["risk"], row["card"]
        t1 = (row["targets"] or [None])[0]
        events.append({"id": row["id"], "session": row["session"], "symbol": row["symbol"], "family": row["family"], "side": row["side"], "direction": row["direction"], "is_index": bool(row["is_index"]),
                       "at": when.timestamp(), "tradingsymbol": row["tradingsymbol"], "lot": row["lot"] or 0, "premium": card or math.nan, "expiry": row.get("expiry"), "risk": risk or math.nan,
                       "t1_r": (t1 - card) / risk if t1 and risk else math.nan, "fallback_spread": row.get("spread_pct"), **out})
    (work / "recorded_unpriced.json").write_text(json.dumps({"ideas": len(rows), "priced": len(events), "not_priced": unpriced, "sessions": sessions}, indent=1), encoding="utf-8")
    return events


# ── the My strategy replay ─────────────────────────────────────────────────────────────────
def _catalogue_for(store: Store, session: str):
    from ideas.ideas.options import Contract
    folder = store.replay / "catalogue" / "snapshots"
    snaps = sorted(f.name for f in folder.iterdir() if f.name.startswith("nfo_options_"))
    tag = session.replace("-", "")
    files = [f for f in snaps if f[12:20] < tag] or snaps[:1]
    rows = json.loads((folder / files[-1]).read_text(encoding="utf-8"))["rows"]
    out: dict[str, list] = collections.defaultdict(list)
    for r in rows:
        out[r["name"]].append(Contract(r["tradingsymbol"], r["instrument_token"], r["name"], date.fromisoformat(r["expiry"]), float(r["strike"]), r["option_type"], int(r["lot_size"])))
    return dict(out)


_SCAN: dict = {}


def _scan_init(data: str, sessions: list[str]) -> None:
    _SCAN.update(store=Store(Path(data)), sessions=sessions)


def _scan_series(symbol: str, spot: str | None, day: date, settings, store: Store):
    """A symbol's series as the live pass holds it on ``day``: closed 15-minute bars of earlier sessions from the 5-minute cache, today's 1-minute bars."""
    from ideas.ideas import my_strategies as my
    name = file_name(spot or symbol)
    cache = _SCAN.setdefault("five", {})
    if name not in cache:
        cache[name] = [(datetime.fromisoformat(c[0]).astimezone(IST), c[1], c[2], c[3], c[4], c[5] or 0) for c in store._candles("5minute", name, ("2026",)) if c[0][:10] >= "2026-09-01"]
    warm = day - timedelta(days=settings.warm_days)
    closed = resample([Bar(*row) for row in cache[name] if warm <= row[0].date() < day], 15)
    today = store.recorded_minutes(spot or symbol, day.isoformat())
    if len(today) <= 100:
        today = []
        for ts, o, h, l, c, v in cache[name]:
            if ts.date() == day:
                today += [Bar(ts + timedelta(minutes=i), o, h, l, c, v / 5) for i in range(5)]
    return my.series_of(closed, today, day)


def _scan_chunk(job: tuple[str, list[str]]) -> tuple[str, list[dict]]:
    from ideas.ideas import my_strategies as my
    session, names = job
    store: Store = _SCAN["store"]
    settings = my.load()
    day = date.fromisoformat(session)
    rows = []
    for symbol in names:
        spot = INDEX_SPOT_NAMES.get(symbol)
        days = [(d[0], d[4]) for d in store.daily(symbol) if d[0] < day] if spot else None
        rows.append(my.Row(symbol, bool(spot), _scan_series(symbol, spot, day, settings, store), None, None, days))
    nifty = store.recorded_minutes(INDEX_SPOT_NAMES["NIFTY"], session)
    seen: dict = {}
    out: list[dict] = []
    opened = shared.session.fetch_start(day).astimezone(IST)
    close = shared.session.option_expiry_at(day).astimezone(IST)
    steps = int((close - opened).total_seconds() // 900)
    for k in range(1, steps + 1):
        at = opened + timedelta(minutes=15 * k + 2)
        signals, _ = my.scan(settings, rows, nifty, at, seen)
        out += signals
    return session, out


def stock_names(store: Store) -> list[str]:
    """The recorded stocks with 5-minute history: not an option, not an index. A recorded index folder is named as the file name of its spot name (``NIFTY_BANK``), so compare that, never the spaced spot name."""
    spots = {file_name(v) for v in INDEX_SPOT_NAMES.values()}
    return sorted(n.name[7:] for n in store.minds.iterdir() if not re.search(r"\d(CE|PE)$", n.name) and n.name[7:] not in spots and (store.replay / "backtest" / "5minute" / n.name[7:]).is_dir())


def replay_signals(store: Store, work: Path, cpus: int) -> list[dict]:
    """Every row's signals over the stored sessions: the real rule on the stored bars."""
    path = work / "signals.jsonl"
    if path.exists():
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    sessions = sorted(d.name[5:] for d in (store.minds / "symbol=RELIANCE").iterdir())
    names = list(INDEX_ROOTS) + stock_names(store)
    size = max(4, len(names) // max(cpus, 1))
    jobs = [(s, names[i:i + size]) for s in sessions for i in range(0, len(names), size)]
    with mp.Pool(cpus, initializer=_scan_init, initargs=(str(store.data), sessions)) as pool, path.open("w", encoding="utf-8") as handle:
        got = 0
        for _session, out in pool.imap_unordered(_scan_chunk, jobs):
            for s in out:
                handle.write(json.dumps(s, default=str) + "\n")
            got += len(out)
    print("signals", got, flush=True)
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def _route_session(job: tuple[str, str, list[dict]]) -> dict:
    """One session's signals through the REAL route in a scratch store, clock at candle close + 2 minutes. Real: contract rule, premium from recorded 1-minute bars, levels, risk gate. Not live: the
    ban list (none banned), holds (settled after, in time order, by ``settle_holds``)."""
    data, session, signals = job
    from ideas import signal_router
    from ideas.ideas.options import Contract  # noqa: F401
    from ideas.ideas.params import load_params
    from ideas.ideas.store import IdeaStore
    store = Store(Path(data))
    contracts = _catalogue_for(store, session)
    minute_cache: dict[str, dict] = {}

    def minutes_of(ts: str) -> dict:
        if ts not in minute_cache:
            minute_cache[ts] = store.option_minutes(ts)
        return minute_cache[ts]

    class Ban:
        is_loaded = True

        def banned_symbols(self, day):
            return frozenset()

        def loaded(self, day):
            return True

    class Svc:
        ban_list = Ban()

        def params(self):
            return load_params()

    async def catalogue(contracts=contracts):
        return {}, contracts

    async def quoted(contract):
        return None

    asked: list = [None]    # the contract the rule chose: a signal with no recorded premium still has one (backtest.tools.alert_filter_read counts it)

    async def premium(contract, at):
        asked[0] = contract
        bars = minutes_of(contract.tradingsymbol).get(session) or []
        k = bisect_right([b.ts for b in bars], at - timedelta(minutes=1)) - 1
        return (bars[k].close, bars[k].ts + timedelta(minutes=1)) if k >= 0 else None

    tmp = tempfile.mkdtemp(prefix="ans-", dir=os.environ.get("TMPDIR"))
    results: list[dict] = []
    try:
        live = IdeaStore(Path(tmp) / "o.sqlite3", "LIVE")
        live.initialize()
        settings_path = Path(tmp) / "signal_engine.yaml"
        day = date.fromisoformat(session)   # the engine's window is not read for a My strategy signal; it only has to parse
        window = f'{{start: "{shared.session.fetch_start(day).astimezone(IST):%H:%M}", end: "{shared.session.option_expiry_at(day).astimezone(IST):%H:%M}"}}'
        settings_path.write_text(f"gateway: {{mode: observe, max_ideas_per_session: 3, max_signal_age_min: 5}}\nrules: {{window: {window}}}\n", encoding="utf-8")
        clock: list = [None]
        router = signal_router.build_router(None, Svc(), live, now=lambda: clock[0], catalogue=catalogue, premium=premium, entry_quote=quoted, settings_path=settings_path, engine_url="http://engine.invalid",
                                            loopback_only=True, rate_per_minute=10 ** 6, submit_allowed=lambda f: (True, "replay"))
        live.family_holds = lambda family, root, day=None: False

        async def go():
            for s in sorted(signals, key=lambda x: (x["trigger_bar"]["ts_open"], x["family"], x["symbol"])):
                close = datetime.fromisoformat(s["trigger_bar"]["ts_open"]) + timedelta(minutes=int(s["trigger_bar"]["tf"][:-1]))
                clock[0] = close + timedelta(seconds=ALERT_DELAY_S)
                answer = await router.accept_my_strategy(s)
                chosen = asked[0]
                results.append({"family": s["family"], "symbol": s["symbol"], "side": s["side"], "close": close.isoformat(), "at": clock[0].timestamp(), "status": answer.get("status"),
                                "reason": str(answer.get("reason") or "").split(":")[0], "idea_id": answer.get("idea_id"),
                                "contract": {"tradingsymbol": chosen.tradingsymbol, "lot": chosen.lot_size, "expiry": str(chosen.expiry)} if chosen is not None else None})
                asked[0] = None
        asyncio.run(go())
        with live.connect() as conn:
            ideas = {r["idea_id"]: r["payload_json"] for r in conn.execute("SELECT idea_id, payload_json FROM ideas")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for r in results:
        r["payload"] = ideas.get(r["idea_id"]) if r["status"] == "accepted" else None
    return {"session": session, "results": results}


def settle_holds(events: list[dict]) -> tuple[list[dict], int]:
    """One position at a time per hold row and stock, as the route's HELD rule: an idea of a hold row is dropped while that row's earlier idea still runs."""
    kept, dropped, until = [], 0, {}
    for ev in sorted(events, key=lambda e: e["at"]):
        if ev.get("holds"):
            key = (ev["family"], ev["symbol"])
            if until.get(key, 0) > ev["at"]:
                dropped += 1
                continue
            until[key] = ev["plan_end"]
        kept.append(ev)
    return kept, dropped


def _walk_chunk(job: tuple[str, list[dict]]) -> list[dict]:
    """The contract's real premiums from entry to the plan's end: the bracket (first target or stop, T1 and net R) and the managed exit (today's lifecycle)."""
    from ideas.ideas import my_strategies as my
    from ideas.ideas.params import load_params
    data, rows = job
    store = Store(Path(data))
    settings = my.load()
    params = load_params()
    bracket_params = {**params, "exits": {}}
    costs = backtest_costs(load_costs())
    out = []
    minutes: dict[str, dict] = {}
    tapes: dict[str, dict] = _WALK.get("tape", {})
    for r in rows:
        p = json.loads(r["payload"])
        contract = p.get("contract") or {}
        ts = contract.get("tradingsymbol")
        session = date.fromisoformat(r["session"])
        strategy = settings.by_family(r["family"])
        if not ts or strategy is None or not p.get("targets"):
            continue
        at = r["at"]
        entry_at = datetime.fromtimestamp(at, IST)
        by = minutes.setdefault(ts, store.option_minutes(ts))
        last = strategy.exit_session(session)
        path: list[Bar] = []
        day, days = session, []
        while day <= last:
            days.append(day)
            path += by.get(day.isoformat()) or []
            day = shared.session.next_session(day)
        path = [b for b in path if b.ts >= entry_at]
        complete = bool(path) and path[-1].session >= last
        if not path:
            continue
        state = {HOLD_TO_NEXT_OPEN: True} if strategy.holds_to_next_open else {HOLD_UNTIL: last.isoformat()} if strategy.hold_sessions else {}
        card, stop = p["entry"], p["stop"]
        q = quote_after((tapes.get(r["session"]) or {}).get(ts), at)
        row = {"id": r["idea_id"], "entry_at": entry_at, "card": card, "stop": stop, "lot": contract.get("lot_size"), "risk": abs(card - stop), "family": r["family"], "symbol": r["symbol"], "side": contract.get("option_type"),
               "tradingsymbol": ts, "fill": q[2] if q else None, "fill_basis": "ALERT_QUOTE" if q else None, "exit_state": state}
        first = lab.walk_option(row, path, [p["targets"][0]], bracket_params, costs)
        managed = lab.walk_option(row, path, p["targets"], params, costs)
        if not first or not managed:
            continue
        direction = 1 if contract.get("option_type") == "CE" else -1
        out.append({"id": r["idea_id"], "session": r["session"], "symbol": r["symbol"], "family": r["family"], "side": contract.get("option_type"), "direction": direction, "is_index": index_root(r["symbol"]) is not None,
                    "at": at, "tradingsymbol": ts, "lot": contract.get("lot_size") or 0, "premium": card, "expiry": contract.get("expiry"), "risk": abs(card - stop), "t1_r": (p["targets"][0] - card) / abs(card - stop),
                    "t1": float((first.get("hits") or 0) >= 1), "r2": float(first["net_r"]), "rs2": float(first["net_rs"]), "r3": float(managed["net_r"]), "rs3": float(managed["net_rs"]),
                    "exit_at": _epoch(managed.get("exit_at")), "complete": complete or managed["exit_type"] != "NO_MORE_BARS", "managed_source": "TODAYS_RULES", "fallback_spread": None,
                    "holds": bool(state), "plan_end": _epoch(managed.get("exit_at")) or at})
    return out


_WALK: dict = {}


def _walk_init(tape: dict) -> None:
    _WALK["tape"] = tape


def _tape_job(job: tuple[str, str, set]) -> tuple[str, dict]:
    data, session, wanted = job
    return session, tape_read(Store(Path(data)), session, wanted)


def mine_events(store: Store, work: Path, cpus: int) -> list[dict]:
    routed_path = work / "routed.pkl"
    if routed_path.exists():
        routed = pickle.loads(routed_path.read_bytes())
    else:
        signals = replay_signals(store, work, cpus)
        by: dict[str, list] = collections.defaultdict(list)
        for s in signals:
            by[s["session"]].append(s)
        with mp.Pool(min(cpus, len(by))) as pool:
            routed = pool.map(_route_session, [(str(store.data), s, by[s]) for s in sorted(by)], 1)
        routed_path.write_bytes(pickle.dumps(routed))
    accepted, why = [], collections.Counter()
    for part in routed:
        for r in part["results"]:
            why[r["status"] if r["status"] != "blocked" else r["reason"]] += 1
            if r["status"] == "accepted" and r["payload"]:
                accepted.append({**r, "session": part["session"]})
    wanted = {json.loads(r["payload"]).get("contract", {}).get("tradingsymbol") for r in accepted}
    tape = load_tapes(store, work, cpus, sorted({r["session"] for r in accepted}), wanted)
    chunks = [(str(store.data), accepted[i::cpus * 4]) for i in range(cpus * 4)]
    with mp.Pool(cpus, initializer=_walk_init, initargs=(tape,)) as pool:
        events = [e for part in pool.imap_unordered(_walk_chunk, chunks) for e in part]
    unfinished = sum(1 for e in events if not e["complete"])
    events, dropped = settle_holds([e for e in events if e["complete"]])
    (work / "mine_counts.json").write_text(json.dumps({"route": why, "accepted": len(accepted), "priced": len(events), "held_dropped": dropped, "plan_not_finished_in_the_data": unfinished}, indent=1), encoding="utf-8")
    return events


def load_tapes(store: Store, work: Path, cpus: int, sessions: list[str], wanted: set) -> dict:
    """Session -> contract -> quotes, every contract of the wanted set; kept in --work."""
    path = work / "tape.pkl"
    held: dict = pickle.loads(path.read_bytes()) if path.exists() else {"wanted": set(), "tape": {}}
    if wanted - held["wanted"] or set(sessions) - set(held["tape"]):
        want = wanted | held["wanted"]
        with mp.Pool(min(cpus, 8)) as pool:
            parts = pool.map(_tape_job, [(str(store.data), s, want) for s in sessions], 1)
        held["tape"].update(dict(parts))
        held["wanted"] = want
        path.write_bytes(pickle.dumps(held))
    return held["tape"]


# ── event table ────────────────────────────────────────────────────────────────────────────
_FEAT: dict = {}


def _feat_init(data: str, sessions: list[str]) -> None:
    store = Store(Path(data))
    nifty = SymbolView(store.underlying("NIFTY", sessions), store.daily("NIFTY"))
    _FEAT.update(store=store, sessions=sessions, nifty=nifty, gift=store.gift_reads(), results=store.results_days())


def _feat_symbol(job: tuple[str, list[dict]]) -> list[tuple[str, dict]]:
    symbol, events = job
    store: Store = _FEAT["store"]
    view = SymbolView(store.underlying(symbol, _FEAT["sessions"]), store.daily(symbol))
    out = []
    for ev in events:
        day = date.fromisoformat(ev["session"])
        minutes = (ev["at"] - shared.session.fetch_start(day).timestamp()) / 60
        out.append((ev["id"], features_of(ev, view, _FEAT["nifty"], _FEAT["gift"], _FEAT["results"], minutes)))
    return out


def friction_class_half(symbol: str, premium: float, at: float) -> float:
    cell = friction_for(symbol, premium, datetime.fromtimestamp(at, IST))
    return cell["pct"] if cell else math.nan


def add_quote_facts(ev: dict, tape: dict) -> None:
    """The quote the filter holds at the alert: the live filter reads one when it decides, so the tape's nearest two-sided line within 2 minutes before or 1 minute after stands for it. Depth from the nearest line that carries depth
    (the signal engine's stream lines do not). No later line reaches any outcome; a contract the tape never quoted reads unknown, and an unknown fails."""
    quotes = (tape.get(ev["session"]) or {}).get(ev["tradingsymbol"])
    q = quote_at(quotes, ev["at"]) or quote_after(quotes, ev["at"])
    lot = ev["lot"] or (q[7] if q else 0) or math.nan
    ev["half_spread"] = (q[2] - q[1]) / (q[2] + q[1]) * 100 if q else (ev["fallback_spread"] / 2 if ev.get("fallback_spread") else math.nan)
    ev["volume_lots"] = q[3] / lot if q else math.nan
    ev["oi_lots"] = q[4] / lot if q else math.nan
    ev["depth_lots"] = math.nan
    if quotes:
        near = [x for x in quotes[max(bisect_left(quotes, (ev["at"] - QUOTE_MAX_AGE_S, -math.inf)), 0):bisect_right(quotes, (ev["at"] + 60, math.inf))] if x[5] == x[5] and x[5] > 0]
        if near:
            best = min(near, key=lambda x: abs(x[0] - ev["at"]))
            ev["depth_lots"] = min(best[5], best[6]) / lot


def build_table(store: Store, events: list[dict], sessions: list[str], cpus: int, tape: dict) -> dict:
    """Numpy table of one sample, in time order; ``n_agree`` counts distinct rows on the stock and side in the last 30 minutes, known at each event."""
    by: dict[str, list] = collections.defaultdict(list)
    for ev in events:
        by[ev["symbol"]].append(ev)
    with mp.Pool(cpus, initializer=_feat_init, initargs=(str(store.data), sessions)) as pool:
        feats = dict(x for part in pool.imap_unordered(_feat_symbol, list(by.items())) for x in part)
    events = sorted(events, key=lambda e: (e["at"], e["id"]))
    recent: dict[tuple, list] = collections.defaultdict(list)
    for ev in events:
        ev.update(feats.get(ev["id"]) or dict.fromkeys(FEATURES, math.nan))
        add_quote_facts(ev, tape)
        key = (ev["symbol"], ev["side"])
        recent[key] = [x for x in recent[key] if ev["at"] - x[0] <= 1800] + [(ev["at"], ev["family"])]
        ev["agree"] = float(len({f for _, f in recent[key]}))
        ev["premium_lot"] = ev["premium"] * ev["lot"] if ev["lot"] else math.nan
        ev["dte"] = (date.fromisoformat(str(ev["expiry"])[:10]) - date.fromisoformat(ev["session"])).days if ev.get("expiry") else math.nan
        half = friction_class_half(ev["symbol"], ev["premium"], ev["at"])
        ev["cheap"] = float(half <= 0.5) if half == half else 0.0
        ev["is_index"] = float(ev["is_index"])
        ev["is_long"] = float(ev["direction"] > 0)
    return table_of(events)


def table_of(events: list[dict]) -> dict:
    """Plain arrays over one sample's events, in time order."""
    n = len(events)
    days = sorted({e["session"] for e in events})
    day_no = {d: i for i, d in enumerate(days)}
    pairs = {k: i for i, k in enumerate(sorted({(e["symbol"], e["side"]) for e in events}))}
    contracts = {k: i for i, k in enumerate(sorted({e["tradingsymbol"] for e in events}))}
    t = {"n": n, "days": days, "families": sorted({e["family"] for e in events}), "ids": [e["id"] for e in events], "labels": [e["tradingsymbol"] for e in events], "symbols": [e["symbol"] for e in events],
         "family": np.array([e["family"] for e in events]), "day": np.array([day_no[e["session"]] for e in events], dtype=np.int32), "pair": np.array([pairs[(e["symbol"], e["side"])] for e in events], dtype=np.int32),
         "contract": np.array([contracts[e["tradingsymbol"]] for e in events], dtype=np.int32), "n_pairs": len(pairs), "n_contracts": len(contracts),
         "at": np.array([e["at"] for e in events]), "lot": np.array([e["lot"] or 0 for e in events], dtype=float)}
    t["exit"] = np.array([e["exit_at"] if e.get("exit_at") else FAR for e in events], dtype=float)
    for key in ("t1", "r2", "rs2", "r3", "rs3", "t1_r", "risk", *FEATURES):
        t[key] = np.array([float(e.get(key) if e.get(key) is not None else math.nan) for e in events], dtype=float)
    return t


# ── the search ─────────────────────────────────────────────────────────────────────────────
def switch_values(t: dict) -> dict[str, dict]:
    """Every named switch and its values: name -> value -> mask, from the live rule table (one definition). An unknown fact fails its switch (NaN compares False)."""
    masks: dict[str, dict] = {}
    with np.errstate(invalid="ignore"):
        for name, values in live_filter.SWITCHES.items():
            masks[name] = {}
            for value, conditions in values.items():
                keep = np.ones(t["n"], dtype=bool)
                for fact, op, want in conditions:
                    keep &= live_filter.OPS[op](t[fact], want)
                masks[name][value] = keep
    fams = collections.Counter(t["family"].tolist())
    rows = {f"row {f}": t["family"] == f for f, k in fams.items() if k >= 40}
    rows.update({f"not row {f}": t["family"] != f for f, k in fams.items() if k >= 40})
    if rows:
        masks["row"] = rows
    return masks

HARD_SWITCHES = ("spread", "depth", "volume", "oi")     # the owner's liquidity: always one spread value on
PICK_RULES = ("first", "tightest")
SIDE_CAPS = (0, 1, 2, 3, 5, 10)  # 0 = no market-wide cap; N = at most N open alerts on one side across the whole market


@njit
def hard_pass(order, at, exits, pair, contract, day, is_long, n_pairs, n_contracts, cap):
    """The owner's filters, in time order. ``order``: the events a candidate's switches kept, in the rule's order. One contract once a session; one open alert per stock and side (a side held stops the next
    until it ends); optionally at most ``cap`` open alerts on a side across the market. Same rule as ``ideas.alerts.alert_filter.judge``; a test holds them together."""
    held = np.zeros(n_pairs)
    seen = np.full(n_contracts, -1, dtype=np.int64)
    out = np.empty(len(order), dtype=np.int64)
    opens = np.zeros((2, max(cap, 1) + 1))
    got = 0
    for i in order:
        if seen[contract[i]] == day[i] or held[pair[i]] > at[i]:
            continue
        if cap > 0:
            side = int(is_long[i])
            slot = -1
            for k in range(cap):
                if opens[side, k] <= at[i]:
                    slot = k
                    break
            if slot < 0:
                continue
            opens[side, slot] = exits[i]
        seen[contract[i]] = day[i]
        held[pair[i]] = exits[i]
        out[got] = i
        got += 1
    return out[:got]


def orders_of(t: dict) -> dict[str, np.ndarray]:
    """The two declared rules among events of one minute: first in (time, then id), or tightest quoted spread first."""
    minute = np.floor(t["at"] / 60)
    spread = np.nan_to_num(t["half_spread"], nan=1e9)
    return {"first": np.arange(t["n"]), "tightest": np.lexsort((np.arange(t["n"]), spread, minute))}


def exempt_mask(t: dict, mask: np.ndarray, name: str, cand: dict) -> np.ndarray:
    """A switch the candidate's ``index_exempt`` names passes every index event: the live rule's ``alert_filter.judge`` skips it for an index (the one fact ``is_index``)."""
    return mask | (t["is_index"] > 0) if name in cand.get("index_exempt", ()) else mask


def run_candidate(t: dict, masks: dict, orders: dict, cand: dict) -> np.ndarray:
    """The events a candidate lets through, in time order of decision."""
    keep = np.ones(t["n"], dtype=bool)
    for name, value in cand["switches"].items():
        keep &= exempt_mask(t, masks[name][value], name, cand)
    order = orders[cand["pick"]]
    return hard_pass(order[keep[order]], t["at"], t["exit"], t["pair"], t["contract"], t["day"], t["is_long"], t["n_pairs"], t["n_contracts"], int(cand["cap"]))


def per_day(t: dict, chosen: np.ndarray, n_days: int) -> np.ndarray:
    """metrics x days: n, T1 wins, net R wins, managed wins, net R sum, managed R sum, managed rupees sum, longs."""
    out = np.zeros((len(METRICS), n_days))
    d = t["day"][chosen]
    np.add.at(out[0], d, 1.0)
    np.add.at(out[1], d, t["t1"][chosen])
    np.add.at(out[2], d, (t["r2"][chosen] > 0).astype(float))
    np.add.at(out[3], d, (t["rs3"][chosen] > 0).astype(float))
    np.add.at(out[4], d, t["r2"][chosen])
    np.add.at(out[5], d, t["r3"][chosen])
    np.add.at(out[6], d, t["rs3"][chosen])
    np.add.at(out[7], d, t["is_long"][chosen])
    return out


_S: dict = {}


def _search_init(table_path: str, choose: int) -> None:
    t = pickle.loads(Path(table_path).read_bytes())
    _S.update(t=t, masks=switch_values(t), orders=orders_of(t), choose=choose)


def random_candidate(rng: random.Random, masks: dict, weights: dict | None = None, base: dict | None = None, max_extra: int = 6) -> dict:
    """A random point of the space: always one spread value (the owner's liquidity is always on), a pick rule, a side cap, and some switches. ``weights``: favoured values from an earlier round's choose sessions."""
    def pick_value(name: str) -> str:
        values = list(masks[name])
        if weights and weights.get(name):
            return rng.choices(values, [weights[name].get(v, 0.2) for v in values])[0]
        return rng.choice(values)

    names = [n for n in masks if n != "spread"]
    extra = rng.randint(0, max_extra)
    chosen = rng.sample(names, min(extra, len(names)))
    switches = {"spread": pick_value("spread")}
    for name in chosen:
        switches[name] = pick_value(name)
    if weights and weights.get("__names__"):
        for name, share in weights["__names__"].items():
            if rng.random() < share * 0.8:
                switches[name] = pick_value(name)
    return {"switches": switches, "pick": rng.choice(PICK_RULES), "cap": rng.choice(SIDE_CAPS)}


def mutate(rng: random.Random, cand: dict, masks: dict) -> dict:
    """One neighbour: add, drop or change one switch, or change the pick rule or the side cap."""
    s = dict(cand["switches"])
    roll = rng.random()
    if roll < 0.35:
        name = rng.choice([n for n in masks if n not in s] or ["spread"])
        s[name] = rng.choice(list(masks[name]))
    elif roll < 0.6 and len(s) > 1:
        droppable = [n for n in s if n != "spread"]
        if droppable:
            del s[rng.choice(droppable)]
    elif roll < 0.9:
        name = rng.choice(list(s))
        s[name] = rng.choice(list(masks[name]))
    out = {"switches": s, "pick": cand["pick"], "cap": cand["cap"]}
    if roll >= 0.9:
        out["cap"] = rng.choice(SIDE_CAPS)
        out["pick"] = rng.choice(PICK_RULES)
    return out


def cand_key(c: dict) -> str:
    return json.dumps([sorted(c["switches"].items()), c["pick"], c["cap"]])


def _eval_chunk(cands: list[dict]) -> tuple[list[dict], np.ndarray]:
    t, masks, orders = _S["t"], _S["masks"], _S["orders"]
    n_days = len(t["days"])
    kept, tables = [], []
    for c in cands:
        got = run_candidate(t, masks, orders, c)
        if len(got) < 10:
            continue
        kept.append(c)
        tables.append(per_day(t, got, n_days).astype(np.float32))
    return kept, np.array(tables, dtype=np.float32) if tables else np.zeros((0, len(METRICS), n_days), dtype=np.float32)


def score_rows(table: np.ndarray, days: slice, regimes: np.ndarray | None = None) -> dict[str, np.ndarray]:
    part = table[:, :, days]
    n = part[:, 0].sum(1)
    safe = np.maximum(n, 1)
    alive = (part[:, 0] > 0).sum(1)
    r3 = part[:, 5].sum(1) / safe
    daily_mean = part[:, 5] / np.maximum(part[:, 0], 1)
    per = part[:, 5]
    se = np.sqrt(((per - per.mean(1, keepdims=True)) ** 2).sum(1)) / safe
    worst = None
    if regimes is not None:
        held = regimes[days]
        reads = []
        for value in (1.0, 0.0, -1.0):
            where = held == value
            if where.any():
                count = part[:, 0, where].sum(1)
                reads.append(np.where(count >= 10, part[:, 5, where].sum(1) / np.maximum(count, 1), np.inf))
        worst = np.min(reads, axis=0) if reads else None
        if worst is not None:
            worst = np.where(np.isinf(worst), -np.inf, worst)
    return {"n": n, "days": alive, "alerts": n / part.shape[2], "worst": worst if worst is not None else r3, "t1": part[:, 1].sum(1) / safe, "w2": part[:, 2].sum(1) / safe, "w3": part[:, 3].sum(1) / safe, "r2": part[:, 4].sum(1) / safe, "r3": r3,
            "lower": r3 - se, "daily": daily_mean, "rs3": part[:, 6].sum(1) / safe, "share_long": part[:, 7].sum(1) / safe}


def best_by_band(s: dict, key: str) -> dict[str, int | None]:
    """In each alert band the candidate that scores best on ``key``, among those with the minimum sample."""
    out = {}
    for name, low, high in BANDS:
        ok = (s["alerts"] >= low) & (s["alerts"] < high) & (s["n"] >= MIN_TRADES) & (s["days"] >= MIN_DAYS)
        out[name] = int(np.argmax(np.where(ok, s[key], -np.inf))) if ok.any() else None
    return out


def search_sample(name: str, t: dict, work: Path, cpus: int, choose: int, per_round: int, max_rounds: int, seed: int = 20261107) -> dict:
    """Rounds refine on the first ``choose`` sessions only. Round 1 is random and is kept apart for the walk-forward. Stops when a round's best no longer improves."""
    table_path = work / f"table_{name}.pkl"
    table_path.write_bytes(pickle.dumps(t))
    masks = switch_values(t)
    rng = random.Random(seed)
    seen: set[str] = set()
    cands: list[dict] = []
    tables: list[np.ndarray] = []
    rounds, last = [], None
    window = slice(0, choose)
    with mp.Pool(cpus, initializer=_search_init, initargs=(str(table_path), choose)) as pool:
        for no in range(1, max_rounds + 1):
            batch: list[dict] = []
            if no == 1:   # singles first (one switch over each spread value), then the random space
                for spread in masks["spread"]:
                    batch.append({"switches": {"spread": spread}, "pick": "first", "cap": 0})
                    for sw, values in masks.items():
                        if sw != "spread":
                            batch += [{"switches": {"spread": spread, sw: v}, "pick": "first", "cap": 0} for v in values]
                while len(batch) < per_round:
                    batch.append(random_candidate(rng, masks))
            else:
                table = np.concatenate(tables)
                s = score_rows(table, window)
                top = set()
                for key in ("lower", "t1", "r3"):
                    for bname, low, high in BANDS:
                        ok = (s["alerts"] >= low) & (s["alerts"] < high) & (s["n"] >= MIN_TRADES) & (s["days"] >= MIN_DAYS)
                        where = np.flatnonzero(ok)
                        top.update(where[np.argsort(-s[key][where])[:150]].tolist())
                pool_top = [cands[i] for i in top]
                weights = _weights(pool_top, masks)
                while len(batch) < per_round and pool_top:
                    roll = rng.random()
                    batch.append(mutate(rng, rng.choice(pool_top), masks) if roll < 0.7 else random_candidate(rng, masks, weights, max_extra=3))
            batch = [c for c in batch if cand_key(c) not in seen and not seen.add(cand_key(c))]
            size = max(200, len(batch) // (cpus * 6))
            chunks = [batch[i:i + size] for i in range(0, len(batch), size)]
            got = 0
            for kept, part in pool.imap_unordered(_eval_chunk, chunks):
                cands += kept
                got += len(kept)
                if len(kept):
                    tables.append(part)
            table = np.concatenate(tables)
            s = score_rows(table, window)
            best = {k: {b: (round(float(s[k][i]), 4) if i is not None else None) for b, i in best_by_band(s, k).items()} for k in ("lower", "t1")}
            rounds.append({"round": no, "tried": len(batch), "kept": got, "best": best})
            print(name, "round", no, "tried", len(batch), best, flush=True)
            flat = [v for g in best.values() for v in g.values() if v is not None]
            value = sum(flat)
            if no == 1:
                first_round_count = len(cands)
            if last is not None and no >= 3 and value - last < 0.005:   # no longer useful
                break
            last = value
    result = {"cands": cands, "table": np.concatenate(tables), "rounds": rounds, "tried": len(seen), "first_round": first_round_count, "choose": choose}
    (work / f"search_{name}.pkl").write_bytes(pickle.dumps(result))
    return result


def _weights(top: list[dict], masks: dict) -> dict:
    counts: dict = collections.defaultdict(collections.Counter)
    for c in top:
        for k, v in c["switches"].items():
            counts[k][v] += 1
    total = max(len(top), 1)
    out: dict = {k: {v: n / total + 0.05 for v, n in vals.items()} for k, vals in counts.items()}
    out["__names__"] = {k: sum(vals.values()) / total for k, vals in counts.items() if k != "spread"}
    return out


# ── luck, walk-forward ─────────────────────────────────────────────────────────────────────
def shuffled_masks(t: dict, masks: dict, rng: np.random.Generator) -> dict:
    """Every switch reads the facts of another day: one day map (no day stays), and each event takes a same-side event of the mapped day. The market's drift stays in the outcomes; only the filters' knowledge is broken."""
    n_days = len(t["days"])
    while True:
        day_map = rng.permutation(n_days)
        if (day_map != np.arange(n_days)).all():
            break
    donors = np.arange(t["n"])
    for d in range(n_days):
        for long in (0.0, 1.0):
            own = np.flatnonzero((t["day"] == d) & (t["is_long"] == long))
            pool = np.flatnonzero((t["day"] == day_map[d]) & (t["is_long"] == long))
            if len(own):
                donors[own] = rng.choice(pool, len(own)) if len(pool) else own
    return {name: {v: m[donors] for v, m in values.items()} for name, values in masks.items()}


def _luck_one(job: tuple[int, list[dict]]) -> dict:
    seed, cands = job
    t, masks, orders = _S["t"], _S["masks"], _S["orders"]
    fake = shuffled_masks(t, masks, np.random.default_rng(seed))
    rows = [per_day(t, run_candidate(t, fake, orders, c), len(t["days"])).astype(np.float32) for c in cands]
    s = score_rows(np.array(rows), slice(0, _S["choose"]))
    return {k: {b: (float(s[k][i]) if i is not None else None) for b, i in best_by_band(s, k).items()} for k in ("lower", "t1")}


def luck_test(name: str, work: Path, result: dict, cpus: int, shuffles: int, sample: int = 2500, seed: int = 7) -> dict:
    """The selection re-run on every shuffle over the same candidates as a sample of the search. Real best on those candidates against the best on each shuffle."""
    rng = random.Random(seed)
    pick = rng.sample(range(result["first_round"]), min(sample, result["first_round"]))
    cands = [result["cands"][i] for i in pick]
    table = result["table"][pick]
    window = slice(0, result["choose"])
    real = score_rows(table, window)
    real_best = {k: {b: (float(real[k][i]) if i is not None else None) for b, i in best_by_band(real, k).items()} for k in ("lower", "t1")}
    with mp.Pool(cpus, initializer=_search_init, initargs=(str(work / f"table_{name}.pkl"), result["choose"])) as pool:
        runs = pool.map(_luck_one, [(seed * 1000 + i, cands) for i in range(shuffles)], 1)
    out: dict = {"shuffles": shuffles, "candidates": len(cands), "bands": {}}
    for key in ("lower", "t1"):
        for band, _, _ in BANDS:
            values = sorted(r[key][band] for r in runs if r[key][band] is not None)
            mine = real_best[key][band]
            out["bands"][f"{band}|{key}"] = {"real_best": mine, "luck_median": values[len(values) // 2] if values else None, "luck_95": values[int(0.95 * len(values))] if values else None,
                                             "p": (sum(v >= mine for v in values) + 1) / (len(values) + 1) if values and mine is not None else None}
    return out


def walk_forward(result: dict, key: str, start: int = 6, step: int = 2) -> dict:
    """Choose on all sessions so far from the unrefined first round, score on the next ``step``, stitch. Rounds 2+ saw the choose sessions, so they stay out of this."""
    table = result["table"][: result["first_round"]]
    n_days = table.shape[2]
    out = {}
    for band, *_ in BANDS:
        stitched = np.zeros(len(METRICS))
        picked = 0
        for edge in range(start, n_days, step):
            s = score_rows(table, slice(0, edge))
            i = best_by_band(s, key)[band]
            if i is None:
                continue
            stitched += table[i][:, edge:edge + step].sum(1)
            picked += 1
        n = stitched[0]
        out[band] = {"windows": picked, "n": int(n), "t1": _pct(stitched[1], n), "w2": _pct(stitched[2], n), "w3": _pct(stitched[3], n), "r3": round(stitched[5] / n, 3) if n else None, "rs3": round(stitched[6] / n) if n else None}
    return out


def _pct(x, n) -> float | None:
    return round(float(x) / float(n) * 100, 1) if n else None


# ── reading one candidate in full ──────────────────────────────────────────────────────────
def session_interval(t: dict, chosen: np.ndarray, key: str, seed: int = 11, draws: int = 1000, flag: bool = False) -> tuple[float, float] | None:
    days = np.unique(t["day"][chosen])
    if len(days) < 2:
        return None
    values = (t[key][chosen] > 0).astype(float) if flag else t[key][chosen]
    groups = [values[t["day"][chosen] == d] for d in days]
    sums, counts = np.array([g.sum() for g in groups]), np.array([len(g) for g in groups])
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(days), (draws, len(days)))
    means = sums[picks].sum(1) / np.maximum(counts[picks].sum(1), 1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def read_candidate(t: dict, chosen: np.ndarray, window: tuple[int, int] | None = None) -> dict:
    """Every figure the owner asked for, on the chosen events inside the session window. Removed = against every priced alert of the same sessions."""
    n_days = len(t["days"])
    lo, hi = window or (0, n_days)
    chosen = chosen[(t["day"][chosen] >= lo) & (t["day"][chosen] < hi)]
    span = hi - lo
    n = len(chosen)
    base = int(((t["day"] >= lo) & (t["day"] < hi)).sum())
    if not n:
        return {"n": 0, "sessions": span, "alerts_day": 0.0, "days_none_pct": 100.0}
    r3, rs3, r2 = t["r3"][chosen], t["rs3"][chosen], t["r2"][chosen]
    wins, losses = rs3[rs3 > 0], rs3[rs3 <= 0]
    by_day = collections.defaultdict(float)
    for d, v in zip(t["day"][chosen].tolist(), rs3.tolist()):
        by_day[d] += v
    best_day = max(by_day, key=by_day.get)
    ex = t["day"][chosen] != best_day
    longs = t["is_long"][chosen] > 0
    ci_t1 = session_interval(t, chosen, "t1")
    ci_r3 = session_interval(t, chosen, "r3")
    return {"n": n, "sessions": span, "alerts_day": round(n / span, 2), "removed_pct": round((1 - n / max(base, 1)) * 100, 1), "t1_pct": _pct(t["t1"][chosen].sum(), n), "t1_ci": ci_t1,
            "net_r_win_pct": _pct((r2 > 0).sum(), n), "managed_win_pct": _pct((rs3 > 0).sum(), n), "avg_win_rs": round(float(wins.mean())) if len(wins) else None, "avg_loss_rs": round(float(losses.mean())) if len(losses) else None,
            "bracket_r": round(float(r2.mean()), 3), "managed_r": round(float(r3.mean()), 3), "managed_r_ci": ci_r3, "rs_a_lot": round(float(rs3.mean())), "rs_total": round(float(rs3.sum())),
            "without_best_day_r": round(float(r3[ex].mean()), 3) if ex.any() else None, "without_best_day_rs": round(float(rs3[ex].sum())), "days_covered": len(by_day), "days_none_pct": round((1 - len(by_day) / span) * 100, 1),
            "long": int(longs.sum()), "short": int((~longs).sum()), "long_r": round(float(r3[longs].mean()), 3) if longs.any() else None, "short_r": round(float(r3[~longs].mean()), 3) if (~longs).any() else None,
            "t1_distance_r": round(float(np.nanmean(t["t1_r"][chosen])), 2) if np.isfinite(t["t1_r"][chosen]).any() else None}


def missed_moves(t: dict, chosen: np.ndarray, top: int = 12) -> list[dict]:
    """The biggest managed winners of the sample this candidate did not let through, and M&M's."""
    keep = set(chosen.tolist())
    order = np.argsort(-np.nan_to_num(t["rs3"]))
    out = []
    for i in order[:400].tolist():
        if i not in keep:
            out.append({"contract": t["labels"][i], "session": t["days"][t["day"][i]], "rs": round(float(t["rs3"][i]))})
        if len(out) >= top:
            break
    return out


def named_catch(t: dict, chosen: np.ndarray, symbol: str = "M&M", start: str = "2026-11-02", end: str = "2026-11-06") -> dict:
    """Did the owner's named move reach him: this stock's calls in that span, in the sample and through the filter."""
    sym = np.array(t["symbols"])
    days = np.array([t["days"][d] for d in t["day"]])
    where = np.flatnonzero((sym == symbol) & (t["is_long"] > 0) & (days >= start) & (days <= end))
    let = sorted(set(where.tolist()) & set(chosen.tolist()))
    return {"in_sample": len(where), "through": len(let), "rs_through": round(float(t["rs3"][let].sum())) if let else 0, "rs_all": round(float(t["rs3"][where].sum())) if len(where) else 0}


def describe(c: dict) -> str:
    words = "; ".join(v for _, v in sorted(c["switches"].items()))
    cap = f"; at most {c['cap']} open on a side across the market" if c["cap"] else ""
    return f"{words}; pick {c['pick']}{cap}"


def to_live_config(c: dict) -> dict:
    """A candidate in alerts.yaml alert_filter terms, the values the owner's pick switches on."""
    return {"pick": c["pick"], "max_open_per_side": c["cap"], "switches": dict(c["switches"])}


# ── the longest history: MODELLED, development sessions only ───────────────────────────────
# The four rows that make almost all stock alerts. (family, average, fast, slow, candle minutes, direction). Liquidity, GIFT, results and the cheap class do not exist back then: those switches are left out, stated.
HISTORY_ROWS = (("MY_EMA_9_20_30_BREAKOUT", "EMA", 9, 20, 30, 1), ("MY_EMA_9_20_45_BREAKOUT", "EMA", 9, 20, 45, 1), ("MY_DEMA_10_20_60_BREAKOUT", "DEMA", 10, 20, 60, 1), ("MY_DEMA_10_20_15_BREAKDOWN", "DEMA", 10, 20, 15, -1))
HISTORY_ABSENT = frozenset({"spread", "depth", "volume", "oi", "gift", "results", "cheap"})
HISTORY_COLUMNS = ("at", "exit", "day_no", "row", "direction", "strike", "expiry_no", "lot", "t1", "r2", "rs2", "r3", "rs3", "t1_r", "risk", *FEATURES)
_H: dict = {}


def _history_walk(path: list, start: int, spot: float, direction: int, atr: float) -> tuple[bool, int, float, int, float]:
    """On the underlying's 5-minute bars of the day: (first target before the stop, bracket exit index, bracket exit spot, managed exit index, managed exit spot). The stop and the targets are the route's R on the premium, read
    on the underlying at the same distance (a delta approximation, stated). Stop first when one bar holds both."""
    stop, t1, t2, t3 = spot - direction * atr, spot + direction * atr, spot + direction * 1.5 * atr, spot + direction * 2.33 * atr
    bracket: tuple | None = None
    hit1 = False
    trail, hits = stop, 0
    for k in range(start, len(path)):
        bar = path[k]
        worst, best = (bar.low, bar.high) if direction > 0 else (bar.high, bar.low)
        if bracket is None:
            if direction * (worst - stop) <= 0:
                bracket = (k, stop)
            elif direction * (best - t1) >= 0:
                bracket, hit1 = (k, t1), True
        if direction * (worst - trail) <= 0:
            return hit1, *(bracket or (k, trail)), k, trail
        while hits < 3 and direction * (best - (t1, t2, t3)[hits]) >= 0:
            hits += 1
            if hits == 3:
                return hit1, *(bracket or (k, t3)), k, t3
            trail = spot if hits == 1 else t1
    last = len(path) - 1
    return hit1, *(bracket or (last, path[last].close)), last, path[last].close


def _history_stock(job: tuple[str, str, Path]) -> str:
    """One stock's modelled events, every feature read as at the signal, one file. Development sessions only: the bars are cut before any candle exists."""
    from backtest import ema_cross_cuts as ec
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import owner_method_study as o
    from backtest.tools import stock_ema45_hold_study as h
    from backtest.core import engine
    from shared.contracts.option_facts import bs_price
    symbol, root, target = job
    ctx, cache, windows, calendar, nifty = _H["ctx"], _H["cache"], _H["windows"], _H["calendar"], _H["nifty"]
    bars = study.development_bars(cache.bars("5minute", symbol), windows["development"], windows["holdout_from"])
    if len(bars) < 2000:
        return "too few"
    base, facts = ec.build_base(bars), ec.build_days(bars)
    day_no = facts.days
    days = [ec.from_day(int(d)) for d in day_no]
    first = np.searchsorted(base.day, day_no, "left")
    last = np.append(first[1:], len(base.day)) - 1
    tables = o.signal_tables(bars, day_no, facts.open_minute, {f"{a}{f}/{s}": (a, f, s) for _, a, f, s, _, _ in HISTORY_ROWS}, tuple(sorted({r[4] for r in HISTORY_ROWS})))
    entry = o.entry_table(base, day_no, facts.open_minute)
    holdout = date.fromisoformat(windows["holdout_from"])
    daily_bars = [b for b in cache.daily(symbol) if b.session < holdout]
    daily_days = [b.session for b in daily_bars]
    ivs, expiries, steps, pricing, lot_of = o.model_inputs(ctx, cache, root, 1, days, daily_bars, daily_days, base.o[first])
    view = SymbolView(bars, [(b.session, b.open, b.high, b.low, b.close) for b in daily_bars])
    minimum = int(engine.load_params()["options"]["min_sessions_to_expiry"])
    left = lambda day, expiry: h.sessions_left(calendar, day, expiry)
    atr_by: dict[int, dict] = {}
    for _, _, _, _, tf, _ in HISTORY_ROWS:
        candles = resample(list(bars), tf)
        atr_line = ind.atr(*af._hlc(candles), 14)
        atr_by[tf] = {c.ts.timestamp() + tf * 60: a for c, a in zip(candles, atr_line) if a}
    per_day_bars: dict[int, list] = {i: bars[int(first[i]):int(last[i]) + 1] for i in range(len(days))}
    rows: list[tuple] = []
    for r, (family, avg, fast, slow, tf, direction) in enumerate(HISTORY_ROWS):
        cfg = {"line": f"{avg}{fast}/{slow}", "tf": tf, "rule": ("within", 1), "st": False, "rsi": None, "window": (0, 400)}
        mask = o.side_mask(tables, cfg, direction)
        for di, si in zip(*np.nonzero(mask)):
            di, si = int(di), int(si)
            day, minutes = days[di], o.SLOTS[si]
            spot = entry[di, si]
            if not np.isfinite(spot) or ivs[di] is None or steps[di] is None:
                continue
            spot = float(spot)
            at_close = o.at_clock(day, minutes)
            atr = atr_by[tf].get(at_close.timestamp())
            plan = h.same_day_plan(days, di, expiries[di], left, minimum)
            if not atr or plan is None:
                continue
            expiry = plan[0]
            step = float(steps[di])
            strike = (math.floor(spot / step) + 1) * step if direction > 0 else (math.ceil(spot / step) - 1) * step
            kind = "CE" if direction > 0 else "PE"
            expiry_at = shared.session.option_expiry_at(expiry).astimezone(IST)
            sigma = o.sigma_at(ivs[di], spot)
            p_in = bs_price(spot, strike, o.years_between(expiry_at, at_close), sigma, pricing.rate, kind)
            if p_in < o.MIN_ENTRY_PREMIUM:
                continue
            p_stop = bs_price(spot - direction * atr, strike, o.years_between(expiry_at, at_close), sigma, pricing.rate, kind)
            risk = p_in - p_stop
            if risk <= 0:
                continue
            path = per_day_bars[di]
            start = bisect_left([b.ts for b in path], at_close)
            if start >= len(path):
                continue
            hit1, kb, sb, km, sm = _history_walk(path, start, spot, direction, atr)
            lot = lot_of(expiry)
            outs = []
            for k, level in ((kb, sb), (km, sm)):
                when = path[k].ts + timedelta(minutes=5)
                p_out = bs_price(float(level), strike, o.years_between(expiry_at, when), o.sigma_at(ivs[di], float(level)), pricing.rate, kind)
                outs.append((pricing.net(p_in, p_out, day, at_close, when, strike, spot, float(level), kind, lot), when))
            if outs[0][0] is None or outs[1][0] is None:
                continue
            f = features_of({"at": at_close.timestamp(), "direction": direction, "session": day.isoformat(), "is_index": False, "symbol": root}, view, nifty, {}, {}, float(minutes))
            f.update(premium=p_in, premium_lot=p_in * lot, dte=(expiry - day).days, half_spread=math.nan, depth_lots=math.nan, volume_lots=math.nan, oi_lots=math.nan, cheap=math.nan, results=math.nan, gift=math.nan,
                     agree=1.0, is_index=0.0, is_long=float(direction > 0))
            rs2, rs3 = float(outs[0][0][1]), float(outs[1][0][1])
            base_row = (at_close.timestamp(), outs[1][1].timestamp(), day.toordinal(), r, direction, strike, expiry.toordinal(), lot, float(hit1), rs2 / (risk * lot), rs2, rs3 / (risk * lot), rs3, 1.0, risk)
            rows.append(base_row + tuple(float(f[k]) for k in FEATURES))
    np.save(target, np.array(rows, dtype=np.float64) if rows else np.zeros((0, len(HISTORY_COLUMNS))))
    return str(len(rows))


def _history_init(data: str) -> None:
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import owner_method_study as o
    ctx, cache, windows, root = o.load_context(Path(data))
    nifty_bars = study.development_bars(cache.bars("5minute", INDEX_SPOT_NAMES["NIFTY"]), windows["development"], windows["holdout_from"])
    holdout = date.fromisoformat(windows["holdout_from"])
    daily = [(b.session, b.open, b.high, b.low, b.close) for b in cache.daily(INDEX_SPOT_NAMES["NIFTY"]) if b.session < holdout]
    _H.update(ctx=ctx, cache=cache, windows=windows, nifty=SymbolView(nifty_bars, daily), calendar=sorted({b.session for b in nifty_bars}))


def build_history(data: Path, work: Path, cpus: int) -> dict:
    """The modelled events of today's F&O stocks, development sessions only. A killed run resumes."""
    from backtest.core import file_name
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import owner_method_study as o
    folder = work / "history"
    folder.mkdir(parents=True, exist_ok=True)
    ctx, cache, windows, root = o.load_context(data)
    names = [(n[0], n[1], folder / f"{file_name(n[0])}.npy") for n in study.universe(cache, root) if n[2] == 1]
    todo = [n for n in names if not n[2].exists()]
    if todo:
        with mp.Pool(cpus, initializer=_history_init, initargs=(str(data),)) as pool:
            for done, _job in zip(pool.imap_unordered(_history_stock, todo), todo):
                pass
    return history_table(names, windows)


def history_table(names: list[tuple], windows: dict) -> dict:
    """All stocks in time order, in the search's table shape."""
    parts, labels = [], []
    for k, (symbol, _root, path) in enumerate(names):
        if path.exists():
            part = np.load(path)
            if len(part):
                parts.append(part)
                labels += [k] * len(part)
    arr = np.concatenate(parts)
    stock = np.array(labels, dtype=np.int64)
    order = np.argsort(arr[:, 0], kind="stable")
    arr, stock = arr[order], stock[order]
    col = {c: arr[:, i] for i, c in enumerate(HISTORY_COLUMNS)}
    ordinal = col["day_no"].astype(np.int64)
    uniq = np.unique(ordinal)
    day = np.searchsorted(uniq, ordinal).astype(np.int32)
    t: dict = {"n": len(arr), "days": [date.fromordinal(int(d)).isoformat() for d in uniq], "family": np.array([HISTORY_ROWS[int(r)][0] for r in col["row"]]), "day": day,
               "pair": (stock * 2 + (col["direction"] > 0)).astype(np.int32), "at": col["at"], "exit": col["exit"], "lot": col["lot"], "symbols": [names[int(k)][0] for k in stock], "labels": ["modelled"] * len(arr),
               "holdout_from": windows["holdout_from"]}
    t["n_pairs"] = int(t["pair"].max()) + 1
    _, contract = np.unique(np.stack([stock.astype(float), col["strike"], col["expiry_no"], col["direction"]], axis=1), axis=0, return_inverse=True)
    t["contract"] = contract.reshape(-1).astype(np.int32)
    t["n_contracts"] = int(t["contract"].max()) + 1
    for key in ("t1", "r2", "rs2", "r3", "rs3", "t1_r", "risk", *FEATURES):
        t[key] = col[key]
    recent: dict = collections.defaultdict(list)
    agree = np.ones(len(arr))
    for i in range(len(arr)):
        key = int(t["pair"][i])
        recent[key] = [x for x in recent[key] if t["at"][i] - x[0] <= 1800] + [(t["at"][i], int(col["row"][i]))]
        agree[i] = len({f for _, f in recent[key]})
    t["agree"] = agree
    return t


def history_read(t: dict, cand: dict, masks: dict, orders: dict) -> dict:
    """A candidate on the modelled history, the switches history cannot read left out and named."""
    usable = {k: v for k, v in cand["switches"].items() if k not in HISTORY_ABSENT and k in masks and v in masks[k]}
    absent = sorted(k for k in cand["switches"] if k not in usable)
    chosen = run_candidate(t, masks, orders, {"switches": usable, "pick": "first", "cap": cand["cap"]})
    return {"absent": absent, "full": read_candidate(t, chosen), "chosen": chosen}


def falling_periods(t: dict, chosen: np.ndarray, nifty_daily: list[tuple]) -> list[dict]:
    """The worst NIFTY quarters of the window (reported only, never chosen on) and what the candidate did in each."""
    by: dict[str, list] = collections.defaultdict(list)
    for d in nifty_daily:
        by[f"{d[0].year}Q{(d[0].month - 1) // 3 + 1}"].append(d[4])
    moves = {q: (v[-1] / v[0] - 1) * 100 for q, v in by.items() if len(v) > 20}
    worst = sorted(moves, key=moves.get)[:3]
    out = []
    dates = np.array(t["days"])[t["day"][chosen]]
    quarter = np.array([f"{d[:4]}Q{(int(d[5:7]) - 1) // 3 + 1}" for d in dates])
    for q in worst:
        part = chosen[quarter == q]
        n = len(part)
        out.append({"quarter": q, "nifty_pct": round(moves[q], 1), "n": n, "t1": _pct(t["t1"][part].sum(), n), "r3": round(float(t["r3"][part].mean()), 3) if n else None, "rs": round(float(t["rs3"][part].mean())) if n else None})
    return out


# ── the command ────────────────────────────────────────────────────────────────────────────
def build_samples(store: Store, work: Path, cpus: int, fresh: set[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    path = work / "tables.pkl"
    if path.exists() and not fresh & {"replay", "recorded"}:
        return pickle.loads(path.read_bytes())
    if "recorded" in fresh or not (work / "events_recorded.pkl").exists():
        (work / "events_recorded.pkl").write_bytes(pickle.dumps(recorded_events(store, work)))
    if "replay" in fresh or not (work / "events_mine.pkl").exists():
        (work / "events_mine.pkl").write_bytes(pickle.dumps(mine_events(store, work, cpus)))
    recorded = pickle.loads((work / "events_recorded.pkl").read_bytes())
    mine = pickle.loads((work / "events_mine.pkl").read_bytes())
    sessions = sorted({e["session"] for e in recorded} | {e["session"] for e in mine})
    wanted = {e["tradingsymbol"] for e in recorded} | {e["tradingsymbol"] for e in mine}
    tape = load_tapes(store, work, cpus, sessions, wanted)
    out["recorded"] = build_table(store, recorded, sessions, cpus, tape)
    out["my_strategy"] = build_table(store, mine, sessions, cpus, tape)
    out["both"] = merged_table(out["recorded"], out["my_strategy"])
    path.write_bytes(pickle.dumps(out))
    return out


def regime_by_day(t: dict) -> np.ndarray:
    """The regime of each session of a table (it is one value a day)."""
    out = np.full(len(t["days"]), np.nan)
    known = np.isfinite(t["regime"])
    out[t["day"][known]] = t["regime"][known]
    return out


def regime_counts(t: dict) -> dict:
    by = regime_by_day(t)
    return {w: int((by == v).sum()) for v, w in REGIME_WORDS.items()} | {"unknown": int(np.isnan(by).sum())}


def by_regime(t: dict, chosen: np.ndarray, min_n: int = 10) -> dict:
    """Every ladder figure per regime, the spread between regimes as a score, and whether the result leans on one regime. A regime under ``min_n`` alerts or with no session says so."""
    by = regime_by_day(t)
    rows: dict = {}
    for value, word in REGIME_WORDS.items():
        days = np.flatnonzero(by == value)
        if not len(days):
            rows[word] = {"sessions": 0}
            continue
        part = chosen[np.isin(t["day"][chosen], days)]
        n = len(part)
        alive = len(np.unique(t["day"][part]))
        rows[word] = {"sessions": len(days), "n": n, "alerts_day": round(n / len(days), 2), "days_none_pct": round((1 - alive / len(days)) * 100), "t1_pct": _pct(t["t1"][part].sum(), n), "net_r_win_pct": _pct((t["r2"][part] > 0).sum(), n),
                      "managed_win_pct": _pct((t["rs3"][part] > 0).sum(), n), "managed_r": round(float(t["r3"][part].mean()), 3) if n else None, "rs_a_lot": round(float(t["rs3"][part].mean())) if n else None}
    usable = {w: r for w, r in rows.items() if r.get("n", 0) >= min_n}
    out: dict = {"rows": rows}
    if len(usable) >= 2:
        t1s, rs = [r["t1_pct"] for r in usable.values()], [r["managed_r"] for r in usable.values()]
        out.update(spread_t1=round(max(t1s) - min(t1s), 1), spread_r=round(max(rs) - min(rs), 3), worst_r=min(rs), worst_t1=min(t1s))
        positive = [w for w, r in usable.items() if r["managed_r"] > 0]
        out["leans"] = positive[0] if len(positive) == 1 else "none" if not positive else "no"
    else:
        out.update(spread_t1=None, spread_r=None, worst_r=next(iter(usable.values()))["managed_r"] if usable else None, worst_t1=next(iter(usable.values()))["t1_pct"] if usable else None, leans=f"one regime only: {next(iter(usable), 'none')}")
    return out


def regime_line(name: str, read: dict) -> list[str]:
    out = [f"    {name} by regime: spread T1 {read['spread_t1']}, spread managed R {read['spread_r']}, worst regime R {read['worst_r']}, leans on one regime: {read['leans']}"]
    for word, r in read["rows"].items():
        if not r.get("sessions"):
            out.append(f"      {word:9} no session of this regime in this sample: nothing to read")
        elif not r.get("n"):
            out.append(f"      {word:9} {r['sessions']} sessions, no alert reached you")
        else:
            out.append(f"      {word:9} {r['sessions']:>4} sessions {r['n']:>6} alerts {r['alerts_day']:>6.1f} a day; T1 {_fmt_pct(r['t1_pct'])} %, R>0 {_fmt_pct(r['net_r_win_pct'])} %, managed {_fmt_pct(r['managed_win_pct'])} %; R {r['managed_r']:+.3f}, Rs {r['rs_a_lot']:+,} a lot; no-alert days {r['days_none_pct']} %")
    return out


ARRAY_KEYS = ("family", "at", "lot", "exit", "t1", "r2", "rs2", "r3", "rs3", "t1_r", "risk", *FEATURES)


def merged_table(a: dict, b: dict) -> dict:
    """Both streams as they would run together live: only for counting what reaches the owner and for choosing one ladder. Figures stay per sample."""
    days = sorted(set(a["days"]) | set(b["days"]))
    at = np.concatenate([a["at"], b["at"]])
    order = np.argsort(at, kind="stable")
    keys = sorted(set(zip(a["symbols"], a["is_long"].tolist())) | set(zip(b["symbols"], b["is_long"].tolist())))
    pair_no = {k: i for i, k in enumerate(keys)}
    labels = a["labels"] + b["labels"]
    contract_no = {k: i for i, k in enumerate(sorted(set(labels)))}
    symbols = a["symbols"] + b["symbols"]
    is_long = np.concatenate([a["is_long"], b["is_long"]])
    t: dict = {"n": len(at), "days": days, "ids": [(a["ids"] + b["ids"])[i] for i in order], "labels": [labels[i] for i in order], "symbols": [symbols[i] for i in order],
               "day": np.array([days.index(d) for d in ([a["days"][x] for x in a["day"]] + [b["days"][x] for x in b["day"]])], dtype=np.int32)[order],
               "pair": np.array([pair_no[(s, float(x))] for s, x in zip(symbols, is_long)], dtype=np.int32)[order], "contract": np.array([contract_no[x] for x in labels], dtype=np.int32)[order],
               "n_pairs": len(keys), "n_contracts": len(contract_no), "sample": np.array(["recorded"] * a["n"] + ["my_strategy"] * b["n"])[order]}
    for key in ARRAY_KEYS:
        t[key] = np.concatenate([a[key], b[key]])[order]
    return t


# ── the ladder and the report ──────────────────────────────────────────────────────────────
def worst_ladder(result: dict, regimes: np.ndarray) -> list[dict]:
    """The same bands ranked by the worst regime's managed R on the choose sessions (regimes with at least 10 alerts), beside the ladder ranked on the average."""
    s = score_rows(result["table"], slice(0, result["choose"]), regimes)
    return [{"name": f"{band} ranked by worst regime", "index": i, "candidate": result["cands"][i]} for band, i in best_by_band(s, "worst").items() if i is not None]


def hard_only(c: dict) -> bool:
    return not (set(c["switches"]) - set(live_filter.LIQUIDITY)) and not c["cap"]


def pick_ladder(result: dict) -> list[dict]:
    """Five options, gentle to strict, chosen on the CHOOSE sessions only: first the owner's hard filters alone (best of the liquidity values), then in each alert band the best managed R less one standard error."""
    table, cands, window = result["table"], result["cands"], slice(0, result["choose"])
    s = score_rows(table, window)
    ladder = []
    only = np.array([hard_only(c) for c in cands])
    ok = only & (s["n"] >= MIN_TRADES) & (s["days"] >= MIN_DAYS)
    if ok.any():
        i = int(np.argmax(np.where(ok, s["lower"], -np.inf)))
        ladder.append({"name": "A hard filters only", "index": i, "candidate": cands[i]})
    best = best_by_band(s, "lower")
    letters = iter("BCDE")
    for band, *_ in BANDS[1:]:
        i = best[band]
        if i is not None:
            ladder.append({"name": f"{next(letters)} {band}", "index": i, "candidate": cands[i]})
    return ladder


def _fmt_pct(v) -> str:
    return "-" if v is None else f"{v:.0f}"


def _fmt_r(v) -> str:
    return "-" if v is None else f"{v:+.2f}"


def _fmt_rs(v) -> str:
    return "-" if v is None else f"{v:+,.0f}"


def ladder_line(name: str, r: dict) -> str:
    if not r.get("n"):
        return f"  {name:26}{0:>6} alerts: nothing reaches you ({r.get('days_none_pct', 100):.0f} % of days silent)"
    ci = r.get("t1_ci")
    band = f"[{ci[0] * 100:.0f}-{ci[1] * 100:.0f}]" if ci else "-"
    return (f"  {name:26}{r['n']:>6}{r['alerts_day']:>7.1f}{r.get('removed_pct', 0):>6.0f}%{_fmt_pct(r['t1_pct']):>5}{band:>9}{_fmt_pct(r['net_r_win_pct']):>5}{_fmt_pct(r['managed_win_pct']):>5}{_fmt_rs(r['avg_win_rs']):>9}{_fmt_rs(r['avg_loss_rs']):>9}"
            f"{_fmt_r(r['bracket_r']):>7}{_fmt_r(r['managed_r']):>7}{_fmt_rs(r['rs_a_lot']):>8}{_fmt_r(r['without_best_day_r']):>7}{r['days_covered']:>4}/{r['sessions']:<3}{r['days_none_pct']:>5.0f}%{r['long']:>5}/{r['short']:<5}{(r['t1_distance_r'] or 0):>6.2f}")


LADDER_HEAD = (f"  {'':26}{'n':>6}{'a day':>7}{'cut':>7}{'T1%':>5}{'[95%]':>9}{'R>0':>5}{'mgd':>5}{'avg win':>9}{'avg loss':>9}{'brk R':>7}{'mgd R':>7}{'Rs lot':>8}{'exBest':>7}{'days':>8}{'none':>6}{'long/short':>11}{'T1 at':>6}")


def split_read(t: dict, cand: dict, masks: dict, orders: dict, choose: int) -> dict:
    chosen = run_candidate(t, masks, orders, cand)
    return {"chosen": chosen, "choose": read_candidate(t, chosen, (0, choose)), "holdout": read_candidate(t, chosen, (choose, len(t["days"]))), "all": read_candidate(t, chosen)}


def random_control(t: dict, chosen: np.ndarray, window: tuple[int, int], draws: int = 2000, seed: int = 5) -> dict | None:
    """Against picking the same number at random from the same session and side: does the filter pick better inside the day, or only ride the day? Managed R and T1 %. Small p: better than chance before counting tries."""
    part = chosen[(t["day"][chosen] >= window[0]) & (t["day"][chosen] < window[1])]
    if not len(part):
        return None
    rng = np.random.default_rng(seed)
    r_sum, t_sum = np.zeros(draws), np.zeros(draws)
    for (day, long), count in collections.Counter(zip(t["day"][part].tolist(), t["is_long"][part].tolist())).items():
        pool = np.flatnonzero((t["day"] == day) & (t["is_long"] == long))
        picks = np.argsort(rng.random((draws, len(pool))), axis=1)[:, :count]
        r_sum += t["r3"][pool[picks]].sum(1)
        t_sum += t["t1"][pool[picks]].sum(1)
    n = len(part)
    real_r, real_t = float(t["r3"][part].mean()), float(t["t1"][part].mean())
    return {"random_r": round(float(r_sum.mean() / n), 3), "real_r": round(real_r, 3), "p_r": round(float((r_sum / n >= real_r).mean()), 3), "random_t1": round(float(t_sum.mean() / n * 100), 1), "real_t1": round(real_t * 100, 1), "p_t1": round(float((t_sum / n >= real_t).mean()), 3)}


def market_by_regime(store: Store, days: list[str]) -> dict:
    """What NIFTY actually did on the sessions each morning's regime named: the label lags, and this shows by how much."""
    daily = store.daily("NIFTY")
    closes = [d[4] for d in daily]
    when = [d[0] for d in daily]
    view = list(zip(when, closes))
    out: dict = {}
    for s in days:
        day = date.fromisoformat(s)
        k = bisect_left(when, day)
        if 0 < k < len(when) and when[k] == day:
            from ideas.alerts.filter_facts import market_regime
            word = REGIME_WORDS.get(market_regime(view, day), "unknown")
            cell = out.setdefault(word, {"sessions": 0, "nifty_pct": 0.0})
            cell["sessions"] += 1
            cell["nifty_pct"] = round(cell["nifty_pct"] + (closes[k] / closes[k - 1] - 1) * 100, 2)
    return out


def can_read(t: dict, cand: dict, masks: dict) -> bool:
    return all(k in masks and v in masks[k] for k, v in cand["switches"].items())


def live_rule_check(t: dict, cand: dict, chosen: np.ndarray) -> bool:
    """The search's numbers come from the live rule: the stateful part replayed through ``judge`` gives the same events."""
    cfg = live_filter.load({"enabled": True, "pick": cand["pick"], "max_open_per_side": cand["cap"], "switches": cand["switches"]})
    order = orders_of(t)[cand["pick"]]
    open_pairs: dict = {}
    open_sides: dict = {"CE": [], "PE": []}
    contracts: dict = {}
    got = []
    for i in order.tolist():
        at, side = t["at"][i], "CE" if t["is_long"][i] > 0 else "PE"
        day = int(t["day"][i])
        facts = {k: float(t[k][i]) for k in FEATURES}
        facts.update(symbol=t["symbols"][i], side=side, tradingsymbol=t["labels"][i], family=str(t["family"][i]))
        state = {"contracts": {c for c, d in contracts.items() if d == day}, "open_pairs": {p for p, e in open_pairs.items() if e > at},
                 "open_sides": {s: sum(1 for e in v if e > at) for s, v in open_sides.items()}}
        if live_filter.judge(facts, state, cfg) is None:
            got.append(i)
            contracts[t["labels"][i]] = day
            open_pairs[(t["symbols"][i], side)] = t["exit"][i]
            open_sides[side].append(t["exit"][i])
    return got == chosen.tolist()


def buckets_of(t: dict, chosen: np.ndarray, tier: str, sessions_from: int = 0, sessions_to: int | None = None) -> dict:
    """{bucket: {session: [n, wins, rupees]}} of the chosen events inside the session window, per ``alert_confidence``."""
    from ideas.alerts import alert_confidence as ac
    hi = sessions_to if sessions_to is not None else len(t["days"])
    rows = [{"session": t["days"][int(t["day"][i])], "group": ac.family_group(str(t["family"][i])), "tier": tier, "is_index": bool(t["is_index"][i]), "side": "CE" if t["is_long"][i] > 0 else "PE", "t1": t["t1"][i], "net_rs": t["rs3"][i],
             "regime": REGIME_WORDS.get(float(t["regime"][i]))}
            for i in chosen.tolist() if sessions_from <= t["day"][i] < hi]
    return ac.accumulate(rows)


def calibration_rows(train: dict, test: dict, widen: float) -> list[dict]:
    """Bucket by bucket: the band built on the earlier sessions against what the later sessions did."""
    from ideas.alerts import alert_confidence as ac
    out = []
    for key, days in train.items():
        made = ac.summarise(days, widen=widen)
        later = test.get(key)
        if not made.get("enough") or not later:
            continue
        n = sum(c[0] for c in later.values())
        if n < 20:
            continue
        got = sum(c[1] for c in later.values()) / n * 100
        low, high = made["band"]
        out.append({"bucket": key, "band": (low, high), "train_n": made["alerts"], "train_pct": made["win_pct"], "test_n": n, "test_pct": round(got, 1), "inside": low <= got <= high, "rs_test": round(sum(c[2] for c in later.values()) / n)})
    return out


def calibrate(t: dict, chosen_by_tier: dict[str, np.ndarray], choose: int) -> dict:
    """Set the widening on the CHOOSE sessions only (earlier half builds, later half checks), then read the holdout once. Target: at least 4 in 5 buckets inside their band."""
    half = choose // 2
    factors = (1.0, 1.25, 1.5, 2.0, 3.0)
    tries = []
    for f in factors:
        rows = [r for tier, chosen in chosen_by_tier.items() for r in calibration_rows(buckets_of(t, chosen, tier, 0, half), buckets_of(t, chosen, tier, half, choose), f)]
        tries.append({"widen": f, "buckets": len(rows), "inside": sum(r["inside"] for r in rows)})
    good = next((x["widen"] for x in tries if x["buckets"] and x["inside"] / x["buckets"] >= 0.8), factors[-1])
    held = [r for tier, chosen in chosen_by_tier.items() for r in calibration_rows(buckets_of(t, chosen, tier, 0, choose), buckets_of(t, chosen, tier, choose), good)]
    plain = [r for tier, chosen in chosen_by_tier.items() for r in calibration_rows(buckets_of(t, chosen, tier, 0, choose), buckets_of(t, chosen, tier, choose), 1.0)]
    return {"tries": tries, "widen": good, "holdout": held, "holdout_unwidened_inside": sum(r["inside"] for r in plain), "holdout_unwidened_buckets": len(plain), "blocks": leave_block_out(t, chosen_by_tier)}


def leave_block_out(t: dict, chosen_by_tier: dict[str, np.ndarray], size: int = 4) -> dict:
    """The holdout showed the bands from the first sessions miss (the month's parts differ). The widening for the label is therefore set leaving out each block of sessions in turn: the band from the other sessions against the block. No data is left untouched by this: the forward record is its check."""
    n_days = len(t["days"])
    factors = (1.0, 1.5, 2.0, 3.0, 4.0, 6.0)
    rows = []
    for f in factors:
        inside = total = 0
        for start in range(0, n_days, size):
            keep = np.array([d for d in range(n_days) if not start <= d < start + size])
            for tier, chosen in chosen_by_tier.items():
                train = buckets_of(t, chosen[np.isin(t["day"][chosen], keep)], tier)
                test = buckets_of(t, chosen[~np.isin(t["day"][chosen], keep)], tier)
                for r in calibration_rows(train, test, f):
                    inside += int(r["inside"])
                    total += 1
        rows.append({"widen": f, "buckets": total, "inside": inside})
    good = next((x["widen"] for x in rows if x["buckets"] and x["inside"] / x["buckets"] >= 0.8), factors[-1])
    return {"tries": rows, "widen": good}


def write_record(tried: dict, shuffles: int, history: bool, prior: int = 0) -> None:
    """One row per full run, in the search ledger, never the study register (T-3123)."""
    from backtest import trial_ledger
    path = Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl"
    trial_ledger.append_jsonl(path, [{"ticket": TICKET, "study": "backtest.tools.alert_noise_search", "exploratory": True, "evaluated_at": ist_today().isoformat(), "combinations_tried": sum(tried.values()) + prior, "by_sample": tried, "earlier_runs_tried": prior,
                                      "shuffles": shuffles, "history_read": history, "note": "the alert filter search; any filter promoted later carries this total; on top of the earlier totals"}])



def seventy_five(result: dict) -> dict:
    """Can 75 % be reached honestly: every candidate at T1 >= 75 % with the minimum sample on the choose sessions, and what those same candidates did later."""
    table, window = result["table"], slice(0, result["choose"])
    s = score_rows(table, window)
    later = score_rows(table, slice(result["choose"], table.shape[2]))
    ok = np.flatnonzero((s["t1"] >= 0.75) & (s["n"] >= MIN_TRADES) & (s["days"] >= MIN_DAYS))
    out: dict = {"kept": len(s["n"]), "at_75_on_choose": len(ok)}
    if len(ok):
        seen = later["n"][ok] > 0
        out.update(choose_n_median=float(np.median(s["n"][ok])), choose_alerts_day_median=round(float(np.median(s["alerts"][ok])), 2), with_later_alerts=int(seen.sum()),
                   later_t1_median=round(float(np.median(later["t1"][ok][seen])) * 100, 1) if seen.any() else None, later_managed_r_median=round(float(np.median(later["r3"][ok][seen])), 3) if seen.any() else None,
                   later_n_median=float(np.median(later["n"][ok][seen])) if seen.any() else 0, later_still_75_share=round(float((later["t1"][ok][seen] >= 0.75).mean()) * 100, 1) if seen.any() else None,
                   by_size={k: int((s["n"][ok] >= k).sum()) for k in (30, 50, 100, 200, 400)})
        best = ok[np.argmax(s["t1"][ok])]
        out["top"] = {"switches": describe(result["cands"][int(best)]), "choose_t1": round(float(s["t1"][best]) * 100, 1), "choose_n": int(s["n"][best]), "choose_managed_r": round(float(s["r3"][best]), 3),
                      "later_t1": round(float(later["t1"][best]) * 100, 1), "later_n": int(later["n"][best]), "later_managed_r": round(float(later["r3"][best]), 3)}
    return out


def t1_chase(result: dict) -> list[dict]:
    """In each band the candidate with the highest T1 % on the choose sessions, and what it did on the later ones: chasing the score against reading it."""
    table = result["table"]
    s = score_rows(table, slice(0, result["choose"]))
    later = score_rows(table, slice(result["choose"], table.shape[2]))
    out = []
    for band, i in best_by_band(s, "t1").items():
        if i is not None:
            out.append({"band": band, "words": describe(result["cands"][i]), "choose_n": int(s["n"][i]), "choose_t1": round(float(s["t1"][i]) * 100, 1), "choose_r": round(float(s["r3"][i]), 3),
                        "later_n": int(later["n"][i]), "later_t1": round(float(later["t1"][i]) * 100, 1), "later_r": round(float(later["r3"][i]), 3), "later_rs": round(float(later["rs3"][i]))})
    return out


def regime_switch_reads(tables: dict, masks: dict, orders: dict, choose: int, spread: str = "half-spread <= 1.5 %") -> list[dict]:
    """Does a regime switch help: each rule alone on the hard filters at one spread value, against the hard filters alone, per sample and per regime. All sessions, labelled; the rule has a few values and was fixed before any result."""
    out = []
    for sample in ("recorded", "my_strategy"):
        t = tables[sample]
        base = run_candidate(t, masks[sample], orders[sample], {"switches": {"spread": spread}, "pick": "first", "cap": 0})
        out.append({"sample": sample, "rule": "(hard filters alone)", "all": read_candidate(t, base), "held": read_candidate(t, base, (choose, len(t["days"]))), "regime": by_regime(t, base)})
        for rule in masks[sample]["regime_rule"]:
            got = run_candidate(t, masks[sample], orders[sample], {"switches": {"spread": spread, "regime_rule": rule}, "pick": "first", "cap": 0})
            out.append({"sample": sample, "rule": rule, "all": read_candidate(t, got), "held": read_candidate(t, got, (choose, len(t["days"]))), "regime": by_regime(t, got)})
    return out


def single_switch_table(t: dict, masks: dict, orders: dict, base_spread: str, choose: int) -> list[dict]:
    """Each switch value alone on the hard filters at one spread value; choose sessions only, so it can guide without reading the holdout."""
    start = run_candidate(t, masks, orders, {"switches": {"spread": base_spread}, "pick": "first", "cap": 0})
    keys = ("n", "alerts_day", "t1_pct", "managed_win_pct", "managed_r", "rs_a_lot")
    base_read = read_candidate(t, start, (0, choose))
    out = [{"switch": "(hard filters alone)", **{k: base_read.get(k) for k in keys}}]
    for name, values in masks.items():
        if name == "spread":
            continue
        for value in values:
            got = run_candidate(t, masks, orders, {"switches": {"spread": base_spread, name: value}, "pick": "first", "cap": 0})
            r = read_candidate(t, got, (0, choose))
            out.append({"switch": value, **{k: r.get(k) for k in keys}})
    return out


def run_all(args) -> str:
    work, data, cpus = args.work, args.data, args.cpus
    work.mkdir(parents=True, exist_ok=True)
    fresh = set(args.fresh or ())
    store = Store(data)
    tables = build_samples(store, work, cpus, fresh)
    results, luck = {}, {}
    for name, t in tables.items():
        path = work / f"search_{name}.pkl"
        if path.exists() and "search" not in fresh:
            results[name] = pickle.loads(path.read_bytes())
        else:
            results[name] = search_sample(name, t, work, cpus, CHOOSE_SESSIONS, args.per_round, args.max_rounds)
        lpath = work / f"luck_{name}.json"
        if lpath.exists() and "luck" not in fresh and "search" not in fresh:
            luck[name] = json.loads(lpath.read_text(encoding="utf-8"))
        else:
            luck[name] = luck_test(name, work, results[name], cpus, args.shuffles)
            lpath.write_text(json.dumps(luck[name]), encoding="utf-8")
    report = make_report(args, tables, results, luck)
    if args.record:
        write_record({k: v["tried"] for k, v in results.items()}, args.shuffles, bool(args.history), args.prior_tries)
    return report


EMPTY_READ = {"n": 0, "alerts_day": 0.0, "days_none_pct": 100.0}


def make_report(args, tables: dict, results: dict, luck: dict) -> str:
    choose = CHOOSE_SESSIONS
    days = tables["both"]["days"]
    masks = {k: switch_values(t) for k, t in tables.items()}
    orders = {k: orders_of(t) for k, t in tables.items()}
    ladder = pick_ladder(results["both"])
    routes = json.loads((args.work / "mine_counts.json").read_text(encoding="utf-8"))
    unpriced = json.loads((args.work / "recorded_unpriced.json").read_text(encoding="utf-8"))
    reads: list[dict] = []
    checks = []
    for rung in ladder:
        cand = rung["candidate"]
        row: dict = {"name": rung["name"], "words": describe(cand), "live": to_live_config(cand), "cand": cand}
        for sample in ("recorded", "my_strategy"):
            t = tables[sample]
            usable = {k: v for k, v in cand["switches"].items() if k in masks[sample] and v in masks[sample][k]}
            only_other_row = str(cand["switches"].get("row", "")).startswith("row ") and "row" not in usable
            if only_other_row:   # a row of the other stream: nothing of this sample passes
                row[sample] = {"chosen": np.array([], dtype=np.int64), "choose": EMPTY_READ, "holdout": EMPTY_READ, "all": EMPTY_READ}
                continue
            use = {**cand, "switches": usable}
            row[sample] = split_read(t, use, masks[sample], orders[sample], choose)
            checks.append(live_rule_check(t, use, row[sample]["chosen"]))
            row[sample + "_regime"] = by_regime(t, row[sample]["chosen"])
            row[sample + "_control"] = random_control(t, row[sample]["chosen"], (choose, len(days)))
            row[sample + "_mm"] = named_catch(t, row[sample]["chosen"])
            row[sample + "_missed"] = missed_moves(t, row[sample]["chosen"], 6)
        both = run_candidate(tables["both"], masks["both"], orders["both"], cand)
        row["both_alerts_day"] = round(len(both) / len(days), 1)
        row["both_holdout_day"] = round(int((tables["both"]["day"][both] >= choose).sum()) / (len(days) - choose), 1)
        reads.append(row)
    worst = []
    for rung in worst_ladder(results["both"], regime_by_day(tables["both"])):
        row = {"name": rung["name"], "words": describe(rung["candidate"])}
        for sample in ("recorded", "my_strategy"):
            use = {**rung["candidate"], "switches": {k: v for k, v in rung["candidate"]["switches"].items() if k in masks[sample] and v in masks[sample][k]}}
            row[sample] = split_read(tables[sample], use, masks[sample], orders[sample], choose)
            row[sample + "_regime"] = by_regime(tables[sample], row[sample]["chosen"])
        worst.append(row)
    regime_tries = {k: sum(1 for c in results[k]["cands"] if "regime_rule" in c["switches"]) for k in results}
    switch_rows = regime_switch_reads(tables, masks, orders, choose)
    wf = {k: {"lower": walk_forward(results[k], "lower"), "t1": walk_forward(results[k], "t1")} for k in results}
    eg = {k: seventy_five(results[k]) for k in ("recorded", "my_strategy", "both")}
    singles = {k: single_switch_table(tables[k], masks[k], orders[k], "half-spread <= 1.5 %", choose) for k in ("recorded", "my_strategy")}
    conf = confidence_part(args, tables, reads)
    hist = history_part(args, reads) if args.history else None
    chase = {k: t1_chase(results[k]) for k in ("recorded", "my_strategy", "both")}
    realised = market_by_regime(Store(args.data), days)
    text = report_text(tables, results, luck, reads, wf, eg, chase, singles, conf, hist, routes, unpriced, checks, worst, regime_tries, switch_rows, realised)
    if args.summary and args.summary.exists():
        text = text.replace("SUMMARY_HERE", args.summary.read_text(encoding="utf-8").rstrip())
    args.out.write_text(text, encoding="utf-8")
    (args.work / "ladder.json").write_text(json.dumps([{k: r[k] for k in ("name", "words", "live")} for r in reads], indent=1), encoding="utf-8")
    return text


def confidence_part(args, tables: dict, reads: list[dict]) -> dict:
    """Calibration on the held-out sessions per sample, and the seed: per bucket, per session, recorded premiums only."""
    from ideas.alerts import alert_confidence as ac
    out: dict = {"samples": {}}
    cells: dict = {}
    for sample in ("recorded", "my_strategy"):
        t = tables[sample]
        tiers = {ac.ALL_TIERS: np.arange(t["n"]), **{r["name"]: r[sample]["chosen"] for r in reads if len(r[sample]["chosen"])}}
        out["samples"][sample] = calibrate(t, tiers, CHOOSE_SESSIONS)
        for tier, chosen in tiers.items():
            for key, day_cells in buckets_of(t, chosen, tier).items():
                cells.setdefault(key, {}).update(day_cells)
    widen = max(v["blocks"]["widen"] for v in out["samples"].values())
    out["widen"] = widen
    out["table"] = ac.build(cells, "2026-11-06", widen=widen)
    if args.seed_out:
        args.seed_out.write_text(json.dumps({"schema": "alert_confidence_seed/1", "built_by": "backtest.tools.alert_noise_search", "as_of": "2026-11-06", "widen": widen, "modelled": False,
                                             "label": "paper, real recorded premiums, one rising month; replayed My strategy signals and the recorded ideas, never pooled", "cells": cells}, indent=0, sort_keys=True), encoding="utf-8")
    return out


def history_part(args, reads: list[dict]) -> dict:
    from backtest.tools import owner_method_study as o
    t_path = args.work / "history_table.pkl"
    if t_path.exists() and "history" not in set(args.fresh or ()):
        t = pickle.loads(t_path.read_bytes())
    else:
        t = build_history(args.data, args.work, args.cpus)
        t_path.write_bytes(pickle.dumps(t))
    _, cache, windows, _ = o.load_context(args.data)
    holdout = date.fromisoformat(windows["holdout_from"])
    nifty_daily = [(b.session, b.open, b.high, b.low, b.close) for b in cache.daily(INDEX_SPOT_NAMES["NIFTY"]) if b.session < holdout]
    masks, orders = switch_values(t), orders_of(t)
    rows = []
    every = np.arange(t["n"])
    rows.append({"name": "every signal, no filter", "regime": by_regime(t, every, 100), "read": read_candidate(t, every), "falling": falling_periods(t, every, nifty_daily), "years": history_years(t, every), "absent": []})
    base = run_candidate(t, masks, orders, {"switches": {}, "pick": "first", "cap": 0})
    rows.append({"name": "hard filters, no liquidity data", "regime": by_regime(t, base, 100), "read": read_candidate(t, base), "falling": falling_periods(t, base, nifty_daily), "years": history_years(t, base), "absent": ["liquidity"]})
    for r in reads:
        got = history_read(t, r["cand"], masks, orders)
        rows.append({"name": r["name"], "regime": by_regime(t, got["chosen"], 100), "read": got["full"], "falling": falling_periods(t, got["chosen"], nifty_daily), "years": history_years(t, got["chosen"]), "absent": got["absent"]})
    for rule in masks["regime_rule"]:
        got = run_candidate(t, masks, orders, {"switches": {"regime_rule": rule}, "pick": "first", "cap": 0})
        rows.append({"name": f"regime rule: {rule}"[:32], "regime": by_regime(t, got, 100), "read": read_candidate(t, got), "falling": falling_periods(t, got, nifty_daily), "years": history_years(t, got), "absent": ["liquidity"]})
    return {"window": (t["days"][0], t["days"][-1]), "holdout_from": windows["holdout_from"], "events": t["n"], "rows": rows, "regimes": regime_counts(t)}


def history_years(t: dict, chosen: np.ndarray) -> dict:
    years = np.array([t["days"][d][:4] for d in t["day"][chosen]])
    out = {}
    for y in sorted(set(years.tolist())):
        part = chosen[years == y]
        out[y] = {"n": len(part), "t1": _pct(t["t1"][part].sum(), len(part)), "r3": round(float(t["r3"][part].mean()), 3), "rs": round(float(t["rs3"][part].mean()))}
    return out


def _hist_line(r: dict) -> str:
    x = r["read"]
    if not x.get("n"):
        return f"  {r['name']:32} no alerts"
    return (f"  {r['name']:32}{x['n']:>8}{x['alerts_day']:>7.1f}{x['t1_pct']:>6.0f}{_fmt_pct(x['managed_win_pct']):>5}{_fmt_r(x['bracket_r']):>7}{_fmt_r(x['managed_r']):>7}{_fmt_rs(x['rs_a_lot']):>8}{_fmt_r(x['without_best_day_r']):>7}"
            f"{x['days_none_pct']:>6.0f}%   left out, not there: {','.join(r['absent']) or '-'}")


def report_text(tables, results, luck, reads, wf, eg, chase, singles, conf, hist, routes, unpriced, checks, worst, regime_tries, switch_rows, realised) -> str:
    days = tables["both"]["days"]
    L = [f"ALERT NOISE SEARCH ({TICKET}), run {ist_today().isoformat()}. PRIVATE. {LABEL}", "SUMMARY_HERE", "",
         "1. SAMPLES, NEVER POOLED",
         f"  RECORDED: {unpriced['ideas']} stored ideas, {unpriced['priced']} with a real premium outcome; not priced {unpriced['not_priced']}. {days[0]} to {days[-1]}: {len(days)} sessions. The ideas store starts 15 Oct; 31 Aug is only the warm-up of the bars.",
         f"  MY STRATEGY: the live rows replayed through the real rule and route on the same sessions; route answers {routes['route']}; {routes['priced']} walked on real 1-minute premiums; {routes['held_dropped']} dropped by the one-position rule of hold rows. NO_PREMIUM = the contract the rule chose has no recorded minute: its result does not exist, so it is out of every figure, and the live alert count would be higher by about that share.",
         f"  Choosing: first {CHOOSE_SESSIONS} sessions ({days[0]} to {days[CHOOSE_SESSIONS - 1]}). Held out: {days[CHOOSE_SESSIONS]} to {days[-1]}, read only for the chosen. Minimum sample {MIN_TRADES} alerts on {MIN_DAYS} sessions.",
         f"  Facts held: half-spread on {_coverage(tables['recorded'], 'half_spread')} of recorded, {_coverage(tables['my_strategy'], 'half_spread')} of My strategy; depth {_coverage(tables['recorded'], 'depth_lots')} / {_coverage(tables['my_strategy'], 'depth_lots')}; an unknown fails (fail closed). The rule used here is the live rule: replay through judge() matched on {sum(checks)} of {len(checks)} ladder reads.",
         "  Tries: " + ", ".join(f"{k} {v['tried']:,} in {len(v['rounds'])} rounds" for k, v in results.items()) + f"; total {sum(v['tried'] for v in results.values()):,}. Each round mutates the best of the choose sessions; it stops when the round's best stops improving.", "",
         f"  Market regime as read each morning, NIFTY's closed day and week EMA 9/20 (ideas.alerts.filter_facts.market_regime, declared first): sessions recorded {regime_counts(tables['recorded'])}, My strategy {regime_counts(tables['my_strategy'])}. What NIFTY actually did on those sessions, each day's close to close added up: {realised}. The label lags: a rising month read as down. No recorded session reads up. Modelled history below.", "",
         "2. THE LADDER, gentle to strict (one filter set, chosen on the choose sessions with both streams running; each sample read alone)",
         "  T1 = first target before the stop; R>0 = bracket net R above 0; mgd = managed exit net rupees above 0. Rupees and win shares on the managed exit. HELD OUT is the figure to read."]
    for r in reads:
        L += ["", f"  {r['name']}: {r['words']}", f"  Both streams together: {r['both_alerts_day']} alerts a day (held out {r['both_holdout_day']})", LADDER_HEAD]
        for sample in ("recorded", "my_strategy"):
            L.append(ladder_line(f"{sample}, choose", r[sample]["choose"]))
            L.append(ladder_line(f"{sample}, HELD OUT", r[sample]["holdout"]))
            if r.get(sample + "_control"):
                L.append(f"    Held out against random picks, same session and side: {r[sample + '_control']}")
            if r.get(sample + "_regime"):
                L += regime_line(sample, r[sample + "_regime"])
            mm = r.get(sample + "_mm")
            if mm:
                L.append(f"    M&M calls 2-6 Nov: {mm['through']} of {mm['in_sample']} reach you, Rs {mm['rs_through']:+,} of Rs {mm['rs_all']:+,} a lot; missed biggest: " + "; ".join(f"{x['contract']} {x['session'][5:]} {x['rs']:+,}" for x in r.get(sample + "_missed", [])[:4]))
        L.append(f"    Confidence on this option: {_ladder_band(conf['table'], r['name'])}")
    L += ["", f"2b. THE SAME BANDS RANKED BY THE WORST REGIME (chosen on the choose sessions; each regime needs 10 alerts to count, so a band whose choose sessions hold one regime ranks on that one). Tries holding a regime rule: {regime_tries}"]
    for r in worst:
        L += [f"  {r['name']}: {r['words']}", LADDER_HEAD]
        for sample in ("recorded", "my_strategy"):
            L.append(ladder_line(f"{sample}, HELD OUT", r[sample]["holdout"]))
            L += regime_line(sample, r[sample + "_regime"])
    L += ["", "2c. DOES A REGIME SWITCH HELP? Each rule alone on the hard filters at half-spread <= 1.5 %, all sessions, then held out", LADDER_HEAD]
    for x in switch_rows:
        L.append(ladder_line(f"{x['sample'][:8]} {x['rule'][:17]}", x["all"]))
        L.append(ladder_line("    held out", x["held"]))
        L.append(f"      by regime: spread T1 {x['regime']['spread_t1']}, spread R {x['regime']['spread_r']}, worst R {x['regime']['worst_r']}, leans {x['regime']['leans']}; rule: {x['rule']}")
    L += ["", "3. CAN 75 % BE REACHED (first target before the stop)"]
    for k, e in eg.items():
        L.append(f"  {k}: {e}")
    L.append("  Chasing the score: the highest T1 % per band on the choose sessions, then the same filter on the later sessions.")
    for k, rows in chase.items():
        for x in rows:
            L.append(f"    {k:12}{x['band']:12} choose {x['choose_t1']:>5} % on {x['choose_n']:>4}, R {x['choose_r']:+.2f}; later {x['later_t1']:>5} % on {x['later_n']:>4}, R {x['later_r']:+.2f}, Rs {x['later_rs']:+,} a lot: {x['words']}")
    L += ["", "4. WALK-FORWARD (rechoose on growing windows from the unrefined first round, next 2 sessions scored, stitched; rounds 2+ saw the choose sessions so they stay out)"]
    for k, per in wf.items():
        for key, bands in per.items():
            L.append(f"  {k} best on {key}: " + "; ".join(f"{b} n {x['n']} T1 {x['t1']} % mgd R {x['r3']}" for b, x in bands.items()))
    L += ["", "5. LUCK TEST: the whole selection re-run with every filter reading another day's facts; the market's drift stays in. p = share of shuffles whose best is as good"]
    for k, x in luck.items():
        L.append(f"  {k}, {x['shuffles']} shuffles over {x['candidates']} candidates:")
        for key, b in x["bands"].items():
            L.append(f"    {key:24} real best {b['real_best']}, luck median {b['luck_median']}, luck 95 % {b['luck_95']}, p {b['p']}")
    L += ["", "6. EACH SWITCH ALONE on the hard filters at half-spread <= 1.5 %, CHOOSE SESSIONS ONLY"]
    for k, rows in singles.items():
        L.append(f"  {k}: switch, n, a day, T1 %, managed win %, managed R, Rs a lot")
        for x in rows:
            L.append(f"    {x['switch'][:48]:48}{x['n']:>6}{(x['alerts_day'] or 0):>7.1f}{_fmt_pct(x['t1_pct']):>5}{_fmt_pct(x['managed_win_pct']):>5}{_fmt_r(x['managed_r']):>7}{_fmt_rs(x['rs_a_lot']):>8}")
    L += ["", f"7. CONFIDENCE LABEL CALIBRATION (band built on the choose sessions, checked on the held-out ones). The label ships with the half-width multiplied by {conf['widen']}, set leaving out each block of 4 sessions in turn (target 4 in 5 buckets inside)"]
    for sample, cal in conf["samples"].items():
        L.append(f"  {sample}: first check, built on the choose sessions: widening from those sessions alone {cal['widen']}; held out inside {cal['holdout_unwidened_inside']} of {cal['holdout_unwidened_buckets']} unwidened, {sum(r['inside'] for r in cal['holdout'])} of {len(cal['holdout'])} at that widening: NOT calibrated if far below 4 in 5")
        L.append(f"    leaving out each block in turn: {cal['blocks']['tries']}; widen {cal['blocks']['widen']}")
        L.append(f"    {'bucket':52}{'band':>10}{'built on':>9}{'held-out n':>11}{'won %':>7}  inside  Rs a lot")
        for r in cal["holdout"]:
            L.append(f"    {r['bucket']:52}{str(r['band'][0]) + '-' + str(r['band'][1]):>10}{r['train_n']:>9}{r['test_n']:>11}{r['test_pct']:>7}  {'yes' if r['inside'] else 'NO':6}{r['rs_test']:>8}")
    if hist:
        L += ["", f"8. THE LONGEST HISTORY: MODELLED, UPPER BOUND. Development sessions only ({hist['window'][0]} to {hist['window'][1]}), holdout from {hist['holdout_from']} unread. {hist['events']:,} signals of the four biggest stock rows, today's F&O stocks (survivors), Black-Scholes premium, same day, stops and targets read on the underlying at the same distance (delta approximation), measured friction table of one rising month. Spread, depth, GIFT, results, cheap class do not exist there.",
              f"  {'':32}{'n':>8}{'a day':>7}{'T1%':>6}{'mgd':>5}{'brk R':>7}{'mgd R':>7}{'Rs lot':>8}{'exBest':>7}{'none':>7}"]
        L += [_hist_line(r) for r in hist["rows"]]
        L.append(f"  Regimes of the history, as read each morning: {hist['regimes']}. This is the only place a long down or sideways market can be read, and it is modelled.")
        for r in hist["rows"]:
            L += regime_line(r["name"], r["regime"])
        L.append("  Falling quarters (worst three of NIFTY in the window, for reading only, nothing chosen on them):")
        for r in hist["rows"]:
            L.append(f"    {r['name']:32} " + "; ".join(f"{q['quarter']} NIFTY {q['nifty_pct']:+.0f} %: n {q['n']} T1 {q['t1']} % mgd R {q['r3']} Rs {q['rs']}" for q in r["falling"]))
        L.append("  By year (T1 %, managed R):")
        for r in hist["rows"]:
            L.append(f"    {r['name']:32} " + " ".join(f"{y} {v['t1']:.0f}/{v['r3']:+.2f}" for y, v in r["years"].items()))
    return "\n".join(L) + "\n"


def _coverage(t: dict, key: str) -> str:
    return f"{float(np.isfinite(t[key]).mean()) * 100:.0f} %"


def _ladder_band(table: dict, tier: str) -> str:
    shown = []
    for key, b in sorted(table["buckets"].items()):
        part = key.split("|")
        if part[1] == tier and part[0].endswith("*") and len(part) == 4:
            shown.append(f"{part[0]} {part[2]} {part[3]}: " + (f"{b['band'][0]}-{b['band'][1]} % on {b['alerts']} ({b['sessions']} sessions, net Rs {b['net_rs']:+,} a lot)" if b.get("enough") else f"too few to say ({b['alerts']})"))
    return "; ".join(shown) or "too few to say"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed-out", type=Path)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--prior-tries", type=int, default=0, help="tries of earlier runs whose results were read, added to the ledger row")
    parser.add_argument("--cpus", type=int, default=12)
    parser.add_argument("--per-round", type=int, default=200_000)
    parser.add_argument("--max-rounds", type=int, default=6)
    parser.add_argument("--shuffles", type=int, default=200)
    parser.add_argument("--history", action="store_true")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--fresh", nargs="*", choices=("replay", "recorded", "search", "luck", "history"))
    args = parser.parse_args(argv)
    run_all(args)
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
