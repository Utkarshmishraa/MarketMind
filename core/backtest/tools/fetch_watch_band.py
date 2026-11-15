"""Fetch, after the close, the 1-minute bars of every option contract the options alert lane COULD have picked (T-3291,
owner 10 Nov 2026: "fetch whatever we can, and make sure the data stays with us going forward").

A replay of a day prices a lane trigger from its contract's 1-minute bars. signal_contracts fetches what was named (signals,
ideas, the lane's own picks), but a replay with a changed rule picks other triggers, and Kite stops serving a contract's
bars once it expires. So for every symbol the lane watched that session, this job stores the band of contracts around the
day's move:

* symbols: the evening list's picks for the session, the lane's index roots (ideas.yaml ``option_lane.index_roots``),
  every root the lane decided that day (option_lane_log) and, unless ``--no-my-strategies``, the roots named in a live My
  strategy's ``watchlist`` (a strategy without one, which watches its whole group, is left to signal_contracts);
* expiries: the one the lane's chooser takes that day (options.session_eligible: the nearest with
  ``options.min_sessions_to_expiry`` sessions left) and, for a My strategy root, the one its own rule takes
  (my_strategies.contracts_for);
* strikes: every listed strike inside the underlying's low-high of the session, plus ``--width`` listed strikes each side
  (default 3); CE and PE.

Contracts come from that day's NFO instrument list (read-only), the underlying's range from the recorded 1-minute bars of
the data root (backtest.sandbox.ports.RecordedBars). Contracts already stored for the day are skipped; one that expired
before today is counted ``expired`` (Kite has no history for it) and never asked. Each remaining contract is fetched ONCE
for all its sessions of the run (one read-only historical request span, the shared limiter: fetch_minute_history.fetch),
merged into ``data/universe/options_minute`` labelled ``capture: FETCHED_AFTER_SESSION``. A coverage check then names any
contract Kite could still serve that is not stored: one System warning (fetch_signal_contracts.warn_missing).

    python -m backtest.tools.fetch_watch_band --session 2026-11-10                    # the after-close job
    python -m backtest.tools.fetch_watch_band --from 2026-10-23 --to 2026-11-09 --plan  # count only, no request
    python -m backtest.tools.fetch_watch_band --from 2026-10-23 --to 2026-11-09         # the one-off backfill

T-3303 (owner 11-12 Nov 2026: live ticks cover about 15 % of the F&O list; Kite keeps no history of an expired contract):
``--scope fno`` widens the symbols to EVERY F&O underlying of the day's NFO list and the expiries to the nearest
``--expiries`` listed ones (default 2), same strike band; indices first, then the stocks by the session's traded value
(close x volume of their recorded 1-minute bars), cut at ``--max-requests`` (the rest counted ``over_cap`` and named in
one System warning). The job ``near_atm_band`` runs it after ``watch_band`` in the after-close chain.

    python -m backtest.tools.fetch_watch_band --session 2026-11-12 --scope fno --plan           # count only

No order API, no Kite login (the first 401/403 stops with exit 77).
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from backtest.kite_session import KiteSessionInvalid, exit_session_invalid
from backtest.tools import fetch_session_options, fetch_signal_contracts as fsc

OUT = fetch_session_options.OUT
LIVE_DB = fetch_session_options.LIVE_DB
INSIGHT_STATE = fetch_session_options.INSIGHT_STATE
CAPTURE = fetch_session_options.AFTER_SESSION
DATA_ROOT = OUT.parent.parent                 # the backtest data root (universe/options_minute lives under it)
WIDTH = 3                                     # owner 10 Nov 2026: about 3 strikes each side of the day's range
FNO_EXPIRIES = 2                              # T-3303: --scope fno takes the nearest two listed expiries per underlying
REQUESTS_PER_SECOND = 3.0                     # the plan's estimate only (the shared limiter paces the real run)
MAX_FAILED_SHARE = fetch_session_options.MAX_FAILED_SHARE


@dataclass(frozen=True)
class Listed:
    tradingsymbol: str
    instrument_token: int
    underlying: str
    expiry: date
    strike: float
    option_type: str
    lot_size: int


def listing(session: date, state: Path = INSIGHT_STATE) -> dict[str, list[Listed]]:
    """{underlying root: [its listed options]} from the day's NFO instrument list; {} when the day has none."""
    from shared.contracts.instrument_dump import day_dump, open_dump
    path = day_dump(state, "NFO", session)
    if path is None:
        return {}
    out: dict[str, list[Listed]] = {}
    with open_dump(path) as handle:
        for row in csv.DictReader(handle):
            kind = row.get("instrument_type")
            if kind not in ("CE", "PE") or not row.get("expiry") or not row.get("instrument_token"):
                continue
            try:
                item = Listed(row["tradingsymbol"], int(row["instrument_token"]), str(row.get("name") or "").upper(),
                              date.fromisoformat(row["expiry"][:10]), float(row["strike"]), kind,
                              int(float(row.get("lot_size") or 0)))
            except (KeyError, ValueError):
                continue
            out.setdefault(item.underlying, []).append(item)
    return out


def watched_roots(session: date, db: Path, params: dict, my_strategies: bool = True) -> dict[str, set[str]]:
    """{root: why} of every symbol the lane watched on ``session`` (see the module docstring); SELECT only."""
    from ideas.ideas import my_strategies as mine
    from ideas.tomorrow_watchlist_read import KEY_TO_ROOT
    out: dict[str, set[str]] = {}
    for root in (params.get("option_lane") or {}).get("index_roots") or []:
        out.setdefault(str(root).upper(), set()).add("index")
    if Path(db).exists():
        from ideas import tomorrow_watchlist_read
        from ideas.ideas.store import IdeaStore
        from ideas.paper_ledger import PaperLedger, ledger_path
        ledger = ledger_path(db)
        row = tomorrow_watchlist_read.read(PaperLedger(ledger), session.isoformat()) if ledger.is_file() else None
        for pick in ((row or {}).get("body") or {}).get("picks") or []:
            if isinstance(pick, dict):
                root = KEY_TO_ROOT.get(str(pick.get("daily_key") or "")) or str(pick.get("symbol") or "").upper()
                if root:
                    out.setdefault(root, set()).add("list")
        store = IdeaStore(Path(db), "LIVE")
        with store.connect() as conn:
            for (symbol,) in conn.execute("SELECT DISTINCT symbol FROM option_lane_log WHERE mode=? AND session=?",
                                          (store.mode, session.isoformat())):
                out.setdefault(str(symbol).upper(), set()).add("lane")
    if my_strategies:
        for strategy in mine.load().live():
            for root in strategy.watchlist or ():
                out.setdefault(str(root).upper(), set()).add("my_strategy")
    return out


def day_range(data_root: Path, session: date, root: str) -> tuple[float, float] | None:
    """(low, high) of the underlying's recorded 1-minute bars of ``session``; None when none are stored."""
    stats = day_stats(data_root, session, root)
    return None if stats is None else stats[:2]


def day_stats(data_root: Path, session: date, root: str) -> tuple[float, float, float] | None:
    """(low, high, traded value = sum of close x volume) of the underlying's recorded 1-minute bars of ``session``."""
    from backtest.sandbox.ports import RecordedBars
    from shared.session import IST
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    bars = [c for c in RecordedBars(data_root, session, lookback_days=0).minute(INDEX_SPOT_NAMES.get(root, root))
            if c.open_time.astimezone(IST).date() == session]
    if not bars:
        return None
    return min(c.low for c in bars), max(c.high for c in bars), sum(float(c.close) * float(c.volume or 0) for c in bars)


def fno_roots(session: date, listed: dict[str, list[Listed]], data_root: Path) -> list[tuple[str, tuple]]:
    """T-3303: every underlying of the day's list with its (low, high, value), indices first, then by traded value
    (the most liquid first); an underlying without recorded bars is left out (its band is unknown)."""
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    rows = []
    for root in sorted(listed):
        stats = day_stats(data_root, session, root)
        if stats is not None:
            rows.append((root, stats))
    return sorted(rows, key=lambda r: (r[0] not in INDEX_SPOT_NAMES, -r[1][2], r[0]))


def nearest_expiries(chain: list[Listed], session: date, n: int) -> set[date]:
    return set(sorted({c.expiry for c in chain if c.expiry >= session})[:max(0, int(n))])


def band(chain: list[Listed], low: float, high: float, width: int) -> list[Listed]:
    """The options of ``chain`` (one expiry) with a strike inside [low, high] or within ``width`` listed strikes of it."""
    strikes = sorted({c.strike for c in chain})
    inside = [i for i, s in enumerate(strikes) if low <= s <= high]
    if inside:
        first, last = inside[0], inside[-1]
    else:   # the day moved between two strikes: the nearest strike on each side
        first = max((i for i, s in enumerate(strikes) if s < low), default=0)
        last = min((i for i, s in enumerate(strikes) if s > high), default=len(strikes) - 1)
    keep = set(strikes[max(0, first - width):last + width + 1])
    return [c for c in chain if c.strike in keep]


def expiries(root: str, chain: list[Listed], session: date, params: dict, why: set[str]) -> set[date]:
    """The expiries the lane's chooser (and, for a My strategy root, its own rule) takes on ``session``."""
    from ideas.ideas import my_strategies as mine
    from ideas.ideas.options import session_eligible
    from shared.contracts.option_contract import Contract
    contracts = [Contract(c.tradingsymbol, c.instrument_token, c.underlying, c.expiry, c.strike, c.option_type, c.lot_size)
                 for c in chain]
    out = set()
    minimum = int(params["options"]["min_sessions_to_expiry"])
    for side in ("CE", "PE"):
        eligible = session_eligible(contracts, side, session, minimum)
        if eligible:
            out.add(min(c.expiry for c in eligible))
    if "my_strategy" in why:
        for strategy in mine.load().live():
            if strategy.watchlist is not None and root in strategy.watchlist:
                own = mine.contracts_for(strategy, contracts, session)
                if own:
                    out.add(min(c.expiry for c in own))
    return out


def plan(sessions: list[date], db: Path, out: Path, today: date, *, state: Path = INSIGHT_STATE,
         data_root: Path = DATA_ROOT, width: int = WIDTH, my_strategies: bool = True, params: dict | None = None,
         scope: str = "lane", n_expiries: int = FNO_EXPIRIES, max_requests: int | None = None) -> dict:
    """{"todo": {name: {"contract": ..., "sessions": [..]}}, "counts": ..., "notes": [..]}: what to fetch, nothing asked.
    ``scope`` "lane": the roots and expiries the lane watched; "fno" (T-3303): every F&O root, nearest ``n_expiries``,
    in priority order, at most ``max_requests`` contracts (the rest counted ``over_cap``)."""
    params = params or ({} if scope == "fno" else _params())
    todo: dict[str, dict] = {}
    counts = {"sessions": len(sessions), "roots": 0, "contracts": 0, "already": 0, "expired": 0, "over_cap": 0}
    notes: list[str] = []
    over: list[str] = []
    for session in sessions:
        listed = listing(session, state)
        if not listed:
            notes.append(f"{session}: no NFO instrument list")
            continue
        if scope == "fno":
            ranked = fno_roots(session, listed, data_root)
            notes += [f"{session} {r}: no underlying bars stored" for r in sorted(set(listed) - {x for x, _s in ranked})]
            roots = [(root, {"fno"}, stats[:2]) for root, stats in ranked]
        else:
            roots = [(root, why, None) for root, why in sorted(watched_roots(session, db, params, my_strategies).items())]
        counts["roots"] += len(roots)
        for root, why, span in roots:
            chain = listed.get(root) or []
            span = span or (day_range(data_root, session, root) if chain else None)
            if not chain or span is None:
                notes.append(f"{session} {root}: {'no listed option' if not chain else 'no underlying bars stored'}")
                continue
            chosen = (nearest_expiries(chain, session, n_expiries) if scope == "fno"
                      else expiries(root, chain, session, params, why))
            for expiry in sorted(chosen):
                for c in band([x for x in chain if x.expiry == expiry], span[0], span[1], width):
                    counts["contracts"] += 1
                    if c.expiry < today:
                        counts["expired"] += 1
                        continue
                    if fetch_session_options.covers(Path(out) / f"{c.tradingsymbol}.json", session):
                        counts["already"] += 1
                        continue
                    if max_requests is not None and c.tradingsymbol not in todo and len(todo) >= max_requests:
                        counts["over_cap"] += 1
                        over.append(c.tradingsymbol)
                        continue
                    item = todo.setdefault(c.tradingsymbol, {"contract": {"tradingsymbol": c.tradingsymbol,
                                                                          "instrument_token": c.instrument_token,
                                                                          "expiry": c.expiry.isoformat()},
                                                             "sessions": []})
                    item["sessions"].append(session.isoformat())
    counts["to_fetch"] = sum(len(v["sessions"]) for v in todo.values())
    counts["requests"] = len(todo)   # one request span per contract (all its sessions of the run)
    counts["minutes_at_3_per_s"] = round(len(todo) / REQUESTS_PER_SECOND / 60, 1)
    return {"todo": todo, "counts": counts, "notes": notes, "over_cap": over}


def _params() -> dict:
    from shared.contracts.ideas_params import load_params
    return load_params()


async def fetch_all(todo: dict[str, dict], out: Path, *, settings=None, client_factory=None, limiter=None,
                    workers: int = 1, served: list | None = None, label: str = "watch band") -> dict:
    """One read-only history request span per contract (first to last of its sessions), merged into ``<out>/<name>.json``.
    Owner decision D2 (14 Nov 2026): ``workers`` contracts are asked at once, so market-data can spread the bulk history
    reads across every logged-in Kite key (each key paced by its own budget there; this job spends no budget of its own);
    ``served`` gets the account ids of the keys that served. A rate-limited ``label: contract n of N`` line goes to the
    jobs log (``shared.observability.progress``)."""
    from backtest.tools.fetch_minute_history import fetch, merge_candles
    from shared.session import IST
    from shared.observability.progress import Progress
    tally = {"written": 0, "empty": 0, "failed": 0}
    progress, done = Progress(label, len(todo), unit="contract"), [0]
    progress.start(f"{max(1, workers)} worker" + ("s" if max(1, workers) != 1 else ""))
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    names = iter(sorted(todo))
    async with factory() as client:
        async def worker():
            for name in names:
                await one(name)
                done[0] += 1
                progress.step(done[0], name, [f"{tally['written']} written, {tally['empty']} empty, {tally['failed']} failed"])

        async def one(name: str) -> None:
            item, path = todo[name], Path(out) / f"{name}.json"
            days = sorted(date.fromisoformat(d) for d in item["sessions"])
            start = datetime.combine(days[0], datetime.min.time(), IST)
            end = datetime.combine(days[-1], datetime.min.time(), IST) + timedelta(hours=16)
            try:
                rows = await fetch(client, settings, None, limiter, int(item["contract"]["instrument_token"]), "minute",
                                   start, end, **({} if served is None else {"served": served}))
            except KiteSessionInvalid:
                raise
            except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
                tally["failed"] += 1
                print(f"{name}: {type(exc).__name__}", flush=True)
                return
            if not rows:
                tally["empty"] += 1
                return
            old = {}
            if path.exists():
                try:
                    old = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    old = {}
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"symbol": name, "kind": "OPTION", "instrument_token": item["contract"]["instrument_token"],
                                       "interval": "minute", "source": "KITE_HISTORICAL", "capture": CAPTURE,
                                       "from": min(old.get("from") or days[0].isoformat(), days[0].isoformat()),
                                       "to": max(old.get("to") or days[-1].isoformat(), days[-1].isoformat()),
                                       "candles": merge_candles(old.get("candles") or [], rows)}), encoding="utf-8")
            tmp.replace(path)
            tally["written"] += 1

        tasks = [asyncio.ensure_future(worker()) for _ in range(max(1, workers))]
        try:
            await asyncio.gather(*tasks)
        finally:                      # a stopped run (KiteSessionInvalid) leaves no worker asking behind it
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    progress.finish(f"{tally['written']} written, {tally['empty']} empty, {tally['failed']} failed")
    return tally


def keys_served(served: list[str]) -> str:
    """Owner decision D2: how many Kite keys served the run's reads, with the read count per key (account ids only)."""
    counts = {a: served.count(a) for a in sorted(set(served))}
    if not counts:
        return "served by 0 Kite keys (no Kite read)"
    return (f"served by {len(counts)} Kite key{'s' if len(counts) != 1 else ''} ("
            + ", ".join(f"{a} {n}" for a, n in counts.items()) + ")")


def still_missing(todo: dict[str, dict], out: Path) -> list[str]:
    """The planned contracts with a session whose bars are still not stored (the coverage check)."""
    return sorted(name for name, item in todo.items()
                  if not all(fetch_session_options.covers(Path(out) / f"{name}.json", date.fromisoformat(d))
                             for d in item["sessions"]))


def sessions_between(first: date, last: date) -> list[date]:
    import shared.session
    out, day = [], first
    while day <= last:
        if shared.session.may_be_session(day):
            out.append(day)
        day += timedelta(days=1)
    return out


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--session", help="one trading session (YYYY-MM-DD): the after-close job")
    parser.add_argument("--from", dest="first", help="first session of a backfill (YYYY-MM-DD)")
    parser.add_argument("--to", dest="last", help="last session of a backfill (YYYY-MM-DD)")
    parser.add_argument("--plan", action="store_true", help="count what would be fetched; no request")
    parser.add_argument("--width", type=int, default=WIDTH)
    parser.add_argument("--no-my-strategies", action="store_true")
    parser.add_argument("--ideas-db", default=str(LIVE_DB))
    parser.add_argument("--scope", choices=("lane", "fno"), default="lane",
                        help="lane: what the options lane watched; fno (T-3303): every F&O underlying, near expiries")
    parser.add_argument("--expiries", type=int, default=FNO_EXPIRIES, help="--scope fno: nearest listed expiries")
    parser.add_argument("--max-requests", type=int, default=None, help="at most this many contracts (priority order)")
    parser.add_argument("--workers", type=int, default=1,
                        help="contracts asked at once (owner decision D2: lets market-data spread them over its keys)")
    args = parser.parse_args(argv)
    if args.session:
        sessions = [date.fromisoformat(args.session)]
    elif args.first and args.last:
        sessions = sessions_between(date.fromisoformat(args.first), date.fromisoformat(args.last))
    else:
        parser.error("--session, or --from and --to")
    from ideas import clock as clk
    planned = plan(sessions, Path(args.ideas_db), OUT, clk.today(), width=args.width,
                   my_strategies=not args.no_my_strategies, scope=args.scope, n_expiries=args.expiries,
                   max_requests=args.max_requests)
    what = "near_atm_band" if args.scope == "fno" else "watch_band"
    counts = planned["counts"]
    line = (f"{counts['sessions']} session(s), {counts['roots']} watched symbol rows, {counts['contracts']} band contracts: "
            f"{counts['already']} already stored, {counts['expired']} expired (Kite has no history), "
            f"{counts['to_fetch']} contract-sessions to fetch in {counts['requests']} request spans, "
            f"{counts['over_cap']} over the request cap "
            f"(about {counts['minutes_at_3_per_s']} min at {REQUESTS_PER_SECOND:g} requests/s)")
    if args.plan:
        print(line)
        for note in planned["notes"][:50]:
            print(f"  {note}")
        return 0
    served: list[str] = []
    try:
        tally = (asyncio.run(fetch_all(planned["todo"], OUT, workers=args.workers, served=served,
                                       label=what.replace("_", " "))) if planned["todo"]
                 else {"written": 0, "empty": 0, "failed": 0})
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    left = still_missing(planned["todo"], OUT)
    for session in sessions:
        fsc.warn_missing(session, [n for n in left if session.isoformat() in planned["todo"][n]["sessions"]]
                         + (planned["over_cap"] if session == sessions[-1] else []), what)
    message = (f"{line}; {tally['written']} written, {tally['empty']} empty, {tally['failed']} failed, "
               f"{len(left)} still missing; {keys_served(served)}")
    asked = tally["written"] + tally["empty"] + tally["failed"]
    code = 1 if asked and tally["failed"] / asked > MAX_FAILED_SHARE else 0
    from shared.contracts.batch_result import report
    report(tally["written"], tally["written"] + counts["already"], counts["contracts"] - counts["expired"],
           detail=message)
    print(message, file=sys.stderr if code else sys.stdout, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(run())
