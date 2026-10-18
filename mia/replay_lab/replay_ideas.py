"""Historical replay of the idea engine over the scan universe (TEST / HISTORICAL REPLAY only).

    python -m replay_lab.replay_ideas --sessions 2026-09-29 2026-09-30 2026-10-01

Writes ideas, events and TEST-labelled approval-inbox items to the replay database configured in
replay_lab/settings.yaml, plus a validation report under the reports home (replay_lab.paths.reports_dir).
"""
from __future__ import annotations

import argparse
import asyncio
import errno
import json
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import market_schedule
from orchestrator.ideas.equity import daily_contexts, find_setups
from orchestrator.ideas.params import load_params
from orchestrator.ideas.policy import apply_notification_budget
from orchestrator.ideas.scan import rank_universe
from orchestrator.ideas.series import IST, Bar, bars_from_kite
from orchestrator.ideas.simulate import Note, by_session, prior_context, simulate_equity, simulate_options
from orchestrator.ideas.store import IdeaStore
from orchestrator.test_mode import status as test_mode_status
from replay_lab.paths import reports_dir
from replay_lab.tools.catalogue import _snapshot_as_of, load_contracts, option_underlyings
from insight_data.gateway_client import historical

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
UNIVERSE = DATA / "universe"
REPORTS = reports_dir()   # writable data location, never the read-only code tree (replay_lab.paths)
TERMINAL = {"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"}


def _load(path: Path) -> list[Bar]:
    return bars_from_kite(json.loads(path.read_text(encoding="utf-8"))["candles"]) if path.exists() else []


def members(*, as_of: datetime | None = None) -> dict[str, dict]:
    if as_of is None:
        payload = json.loads((DATA / "catalogue" / "nifty_total_market.json").read_text(encoding="utf-8"))
    else:
        payload = _snapshot_as_of(as_of, DATA / "catalogue", "nifty_total_market")
        if payload is None:
            return {}
    rows = payload["rows"]
    return {r["symbol"]: r for r in rows}


def option_file(name: str) -> tuple[Path | None, bool]:
    """T-1030: where a contract's bars are and whether they are 1-minute. The replay's own 5-minute download
    (universe/options/) first, then the recorded 1-minute bars (universe/options_minute/, the layout the backtest and the
    recorder write; the alert check found 61 OPTION_HISTORY_MISSING on 15-16 Oct because only options/ was read)."""
    from replay_lab.backtest import file_name
    five = UNIVERSE / "options" / f"{name}.json"
    if five.exists():
        return five, False
    minute = UNIVERSE / "options_minute" / f"{file_name(name)}.json"
    return (minute, True) if minute.exists() else (None, False)


def option_bars(tradingsymbols: set[str], contracts) -> dict[int, list[Bar]]:
    from replay_lab.backtest.engine import resample   # one session-aligned resampler (backtest and replay)
    by_symbol = {c.tradingsymbol: c for c in contracts}
    out = {}
    for name in tradingsymbols:
        path, minute = option_file(name)
        bars = _load(path) if path else []
        if bars and minute:
            bars = resample(bars, 5)
        if bars and name in by_symbol:
            out[by_symbol[name].instrument_token] = bars
    return out


async def fetch_option_history(names: list[str], start: date, end: date, contracts) -> None:
    """Download 5m history through the shared Insight data service."""
    import httpx
    tokens = {contract.tradingsymbol: contract.instrument_token for contract in contracts}
    (UNIVERSE / "options").mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=60) as client:
        for name in names:
            candles = await historical(client, tokens[name], "5minute",
                market_schedule.fetch_start(start), market_schedule.fetch_end(end), oi=True)
            (UNIVERSE / "options" / f"{name}.json").write_text(json.dumps(
                {"symbol": name, "interval": "5minute", "instrument_token": tokens[name],
                 "candles": candles}), encoding="utf-8")


def validate(ideas, notes: list[Note], intraday: dict[str, dict[date, list[Bar]]], params: dict,
             sessions: list[date], all_contexts: dict) -> dict:
    """Deterministic checks: point-in-time entries, duplicates, ordering and missed triggers."""
    problems = []
    seen = Counter((i.symbol, i.kind, i.side, i.opened_session) for i in ideas)
    duplicates = [k for k, n in seen.items() if n > 1]
    event_ids = Counter(e.event_id for i in ideas for e in i.events)
    for idea in ideas:
        times = [e.at for e in idea.events]
        if times != sorted(times):
            problems.append(f"{idea.idea_id}: events out of order")
        closing = [n for n, e in enumerate(idea.events) if e.type in TERMINAL or e.detail.get("final")]
        if closing and closing[0] != len(idea.events) - 1:
            problems.append(f"{idea.idea_id}: events after a closing event")
        if idea.kind == "EQUITY":
            bars = intraday.get(idea.symbol, {}).get(idea.opened_session, [])
            entry_bar = [b for b in bars if b.ts + timedelta(minutes=15) == idea.entry_at]
            if not entry_bar:
                problems.append(f"{idea.idea_id}: entry not aligned to a closed 15m bar")
            elif not entry_bar[0].low - 0.05 <= idea.entry <= entry_bar[0].high + 0.05:
                problems.append(f"{idea.idea_id}: entry {idea.entry} outside trigger bar range")
    missed = []
    opened = {(i.symbol, i.side, i.opened_session) for i in ideas if i.kind == "EQUITY"}
    note_index = {(n.symbol, n.session): n.code for n in notes}
    for symbol, contexts in all_contexts.items():
        for session in sessions:
            prev = prior_context(contexts, session)
            session_bars = intraday.get(symbol, {}).get(session)
            if prev is None or not session_bars:
                continue
            for setup in find_setups(prev, params):
                level = setup.trigger * (1 + (1 if setup.side == "BUY" else -1) * params["equity"]["entry_buffer_pct"] / 100)
                crossed = (max(b.high for b in session_bars) >= level if setup.side == "BUY"
                           else min(b.low for b in session_bars) <= level)
                if crossed and (symbol, setup.side, session) not in opened:
                    reason = note_index.get((symbol, session)) or (
                        "FLASH_BOOK_OCCUPIED" if any(i.symbol == symbol and i.horizon == "FLASH" and i.opened_session < session
                                                     and i.status == "ACTIVE" for i in ideas)
                        else "VOLUME_PACE_BELOW_THRESHOLD_OR_BOOK_OCCUPIED")
                    missed.append({"symbol": symbol, "session": session.isoformat(), "side": setup.side,
                                   "family": setup.family, "trigger": setup.trigger, "reason": reason})
    return {"point_in_time_and_ordering_problems": problems, "duplicate_ideas": [list(map(str, d)) for d in duplicates],
            "duplicate_event_ids": [k for k, n in event_ids.items() if n > 1],
            "missed_triggers": missed, "missed_trigger_reasons": dict(Counter(m["reason"] for m in missed))}


def compare_reference(ideas) -> list[dict]:
    reference = json.loads((ROOT / "reference_alerts.json").read_text(encoding="utf-8"))["alerts"]
    rows = []
    for alert in reference:
        session = date.fromisoformat(alert["session"])
        matches = [(i, e) for i in ideas for e in i.events if i.symbol == alert["symbol"]
                   and e.type == alert["event"] and e.at.astimezone(IST).date() == session]
        found = matches[0] if matches else None
        row = {"reference": alert["id"], "symbol": alert["symbol"], "event": alert["event"], "session": alert["session"],
               "external": alert["published"], "reproduced": bool(found)}
        if found:
            idea, event = found
            row["ours"] = {"at": event.at.astimezone(IST).strftime("%Y-%m-%d %H:%M IST"), "price": event.price,
                           "detail": {k: v for k, v in event.detail.items() if k != "reasons"},
                           "contract": idea.contract["label"] if idea.contract else None,
                           "notified": idea.notify, "idea_opened": idea.entry_at.astimezone(IST).isoformat()}
        rows.append(row)
    return rows


def require_universe_bars(daily: dict, intraday: dict, sessions: list[date]) -> None:
    """F9-6 (T-219): refuse a replay whose universe bars are missing before anything is fetched, cleared or written.

    Raises ``FileNotFoundError`` (the replay route maps it to the named 409 "Replay data is not installed") when no
    symbol has daily bars, or when a requested session has no 15-minute bars for any symbol. Without this a
    catalogue-only install returned 200 with 0 symbols, overwrote the report and cleared the stored replay ideas.
    """
    if not daily:
        raise FileNotFoundError(errno.ENOENT, f"no daily universe bars in {UNIVERSE / 'day'}", "universe day bars")
    covered = {d for days in intraday.values() for d in days}
    missing = [s.isoformat() for s in sessions if s not in covered]
    if missing:
        raise FileNotFoundError(errno.ENOENT, f"no 15minute universe bars for {', '.join(missing)}",
                                f"universe 15minute bars for {', '.join(missing)}")


def _kite_blackout(now: datetime | None = None) -> bool:
    """True inside the Kite fetch blackout (backtest.yaml fetch.blackout_ist, weekdays): no historical request then."""
    from replay_lab.backtest import load_config
    from replay_lab.backtest.data import in_blackout
    return in_blackout(now or datetime.now(timezone.utc), load_config())


async def run(sessions: list[date], fetch_missing: bool = True, persist: bool = True,
              warmup_sessions: int = 5, database: Path | None = None, report_dir: Path | None = None) -> dict:
    """Simulate warm-up sessions first so ideas already open when the window starts are carried in.

    ``database`` (T-1027): persist into this SQLite file instead of the configured replay database (the alert check
    passes a fresh temporary file so a check never touches a shared store); ``report_dir``: where the replay report
    goes (default the reports home). Both default to the previous behaviour."""
    gate = test_mode_status()
    if persist and not gate["active"]:
        raise SystemExit(f"Test mode is not active ({gate['reason']}); see {gate['settings_file']}")
    params = load_params()
    if not (DATA / "catalogue" / "nifty_total_market.json").is_file():
        raise FileNotFoundError(errno.ENOENT, "NIFTY Total Market catalogue is not installed",
                                "nifty_total_market.json")
    daily = {path.stem: _load(path) for path in (UNIVERSE / "day").glob("*.json")}
    daily = {s: bars for s, bars in daily.items() if bars}
    intraday = {s: by_session(_load(UNIVERSE / "15minute" / f"{s}.json")) for s in daily}
    require_universe_bars(daily, intraday, sessions)
    contexts = {s: daily_contexts(s, bars) for s, bars in daily.items()}
    with_intraday = sorted({d for days in intraday.values() for d in days if d < min(sessions)})
    warm = with_intraday[-warmup_sessions:] if warmup_sessions else []
    simulated = warm + sessions
    universe_by_session = {}
    for session in simulated:
        cutoff = datetime.combine(session, time(9, 15), IST)
        universe_by_session[session] = members(as_of=cutoff)
        if not universe_by_session[session]:
            raise ValueError(f"No NIFTY Total Market catalogue snapshot was available by {cutoff.isoformat()}; "
                             "refusing a replay that would use a later universe")
    universe = {symbol: row for members_on_day in universe_by_session.values()
                for symbol, row in members_on_day.items()}
    daily = {symbol: bars for symbol, bars in daily.items() if symbol in universe}
    intraday = {symbol: intraday[symbol] for symbol in daily}
    contexts = {symbol: contexts[symbol] for symbol in daily}
    fno_by_session = {}
    for session in simulated:
        cutoff = datetime.combine(session, time(9, 15), IST)
        fno_by_session[session] = option_underlyings(as_of=cutoff)
        if not fno_by_session[session]:
            raise ValueError(f"No NFO catalogue snapshot was available by {cutoff.isoformat()}; "
                             "refusing a replay that would use a later catalogue")
    fno = set().union(*fno_by_session.values())
    notes: list[Note] = []
    ideas = []
    for symbol, bars in daily.items():
        flat = [b for day in intraday[symbol].values() for b in day]
        eligible = {session for session, members_on_day in universe_by_session.items() if symbol in members_on_day}
        ideas += simulate_equity(symbol, bars, flat, 15, simulated, params, notes, contexts=contexts[symbol],
                                 eligible_sessions=eligible)

    contracts_by_symbol: dict[str, dict[date, list]] = {}

    def run_options(record: list[Note]):
        found = []
        for symbol in sorted(fno & set(daily)):
            five = _load(UNIVERSE / "5minute" / f"{symbol}.json")
            if not five:
                continue
            dated_contracts = {}
            for session in simulated:
                cutoff = datetime.combine(session, time(9, 15), IST)
                dated_contracts[session] = (load_contracts(symbol, as_of=cutoff)
                                            if symbol in fno_by_session[session] else [])
            contracts_by_symbol[symbol] = dated_contracts
            contracts = {c.tradingsymbol: c for rows in dated_contracts.values() for c in rows}.values()
            contracts = list(contracts)
            cached = {c.tradingsymbol for c in contracts if option_file(c.tradingsymbol)[0] is not None}
            found += simulate_options(symbol, daily[symbol], five, simulated, dated_contracts,
                                      option_bars(cached, contracts), params, record, contexts=contexts[symbol])
        return found

    first: list[Note] = []
    option_ideas = run_options(first)
    missing = sorted({n.detail for n in first if n.code == "OPTION_HISTORY_MISSING"})
    fetch_skipped = None
    if missing and fetch_missing and _kite_blackout():   # F9-8: cached data only inside backtest.yaml fetch.blackout_ist
        fetch_missing, fetch_skipped = False, "KITE_BLACKOUT"
    if missing and fetch_missing:
        contract_rows = [c for by_day in contracts_by_symbol.values() for rows in by_day.values() for c in rows]
        await fetch_option_history(missing, min(simulated), max(sessions), contract_rows)
        first = []
        option_ideas = run_options(first)
    notes += first
    ideas += option_ideas
    apply_notification_budget(ideas, params)
    window = {s.isoformat() for s in sessions}
    ideas = [i for i in ideas if any(e.at.astimezone(IST).date().isoformat() in window for e in i.events)]
    notes = [n for n in notes if n.session in sessions]

    report = {"generated_at": datetime.now(timezone.utc).isoformat(), "mode": "REPLAY", "label": gate["label"],
              "sessions": [s.isoformat() for s in sessions], "warmup_sessions": [s.isoformat() for s in warm],
              "config_version": params["config_version"],
              "algorithm_version": params["algorithm_version"], "universe": "NIFTY TOTAL MARKET",
              "symbols_with_data": len(daily), "fno_symbols": len(fno & set(daily)),
              "ideas_in_window": len(ideas), "ideas_notified": sum(i.notify for i in ideas),
              "notification_budget": params["notifications"]}
    if fetch_skipped:
        report["option_history_fetch"] = f"SKIPPED_{fetch_skipped}"   # options without cached history were not simulated
    by_type = Counter((e.at.astimezone(IST).date().isoformat(), i.kind, e.type) for i in ideas for e in i.events)
    report["event_counts"] = [{"session": s, "kind": k, "event": t, "count": n} for (s, k, t), n in sorted(by_type.items())]
    report["new_ideas_per_session"] = dict(Counter(e.at.astimezone(IST).date().isoformat() for i in ideas for e in i.events
                                                   if e.type == "NEW_IDEA"))
    outcomes = Counter(i.events[-1].type if i.status == "CLOSED" else f"OPEN_{i.horizon}" for i in ideas)
    report["outcomes"] = dict(outcomes)
    report["validation"] = validate(ideas, notes, intraday, params, sessions, contexts)
    report["reference_comparison"] = compare_reference(ideas)
    report["notes"] = dict(Counter(n.code for n in notes))
    report["top_ranked_at_each_close"] = {}
    indexed = {s: {c.session: c for c in rows} for s, rows in contexts.items()}
    for session in sessions:
        at_close = {s: rows[session] for s, rows in indexed.items()
                    if session in rows and s in universe_by_session[session]}
        cutoff = datetime.combine(session, time(9, 15), IST)
        ranked = rank_universe(at_close, universe, params,
                               lambda s: load_contracts(s, as_of=cutoff) if s in fno else [])
        report["top_ranked_at_each_close"][session.isoformat()] = {
            "buy": [f"{r['rank']}. {r['symbol']} ({r['family']}, score {r['score']})" for r in ranked["buy"]],
            "sell": [f"{r['rank']}. {r['symbol']} ({r['family']}, score {r['score']})" for r in ranked["sell"]],
            "candidates": ranked["all_candidates"]}
    if persist:
        store = IdeaStore(Path(database) if database is not None else Path(gate["database"]), "REPLAY")
        store.initialize()
        store.clear_replay({"BREAKOUT", "PULLBACK", "POSITIONAL_FOLLOWUP", "INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"})
        created = store.save_ideas(ideas, label=gate["label"])
        report["inbox_items_created"] = len(created)
    target = Path(report_dir) if report_dir is not None else REPORTS
    target.mkdir(parents=True, exist_ok=True)
    name = f"replay_{min(sessions)}_{max(sessions)}"
    (target / f"{name}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", nargs="+", default=["2026-09-29", "2026-09-30", "2026-10-01"])
    parser.add_argument("--no-fetch", action="store_true")
    args = parser.parse_args()
    result = asyncio.run(run([date.fromisoformat(s) for s in args.sessions], fetch_missing=not args.no_fetch))
    summary = {k: v for k, v in result.items() if k not in {"event_counts", "top_ranked_at_each_close", "validation"}}
    summary["validation"] = {k: v for k, v in result["validation"].items() if k != "missed_triggers"}
    print(json.dumps(summary, indent=1, default=str))
