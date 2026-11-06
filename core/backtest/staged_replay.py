"""Staged-alert replay (WATCHLIST → IDEA → ACTIVATED → exits) at 1-minute resolution, compared with the
external reference alerts, plus parameter calibration ("training") on those references.

    python -m backtest.staged_replay --sessions 2026-09-30 2026-10-01               # universe replay → TEST inbox
    python -m backtest.staged_replay --calibrate                                     # fit parameters on references
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import time as clock
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

import httpx

import shared.session
from ideas.ideas import index_plan
from ideas.ideas.equity import daily_contexts
from ideas.ideas.messages import render
from ideas.ideas.options import Contract
from ideas.ideas.series import IST, Bar, bars_from_kite
from ideas.ideas.rvol import SessionProfiles
from ideas.ideas.simulate import by_session
from ideas.ideas.staged import index_levels, simulate_staged, staged_defaults
from ideas.test_mode import LABEL
from option_charges import load_costs
from backtest.paths import reports_dir
from backtest.tools.catalogue import load_contracts, option_underlyings

ROOT = Path(__file__).resolve().parent
DATA = BACKTEST_DATA_DIR
HISTORY = DATA / "history"
UNIVERSE = DATA / "universe"
OPTION_MINUTES = UNIVERSE / "options_minute"
REPORTS = reports_dir()   # writable data location, never the read-only code tree (backtest.paths)
REFERENCE_SYMBOLS = ["NIFTY 50", "TMPV", "APLAPOLLO", "INDHOTEL", "UNOMINDA", "TVSMOTOR", "AXISBANK", "SHRIRAMFIN"]


def _load(path: Path) -> list[Bar]:
    return bars_from_kite(json.loads(path.read_text(encoding="utf-8"))["candles"]) if path.exists() else []


def _minute_history(kind: str) -> Path:
    """T-1342: the evening minute_history job's folder (stocks and indices; the sandbox reads the same files). Resolved
    from DATA on each call: the study tools point DATA at their own copy. The folders this replay used to read
    (history/, universe/minute/) exist on no live volume, so every nightly replay silently saw no symbol."""
    return DATA / "minute_history" / kind


def minute_symbols() -> list[str]:
    """Every symbol the minute_history job holds 1-minute bars for."""
    return sorted(p.stem for p in _minute_history("minute").glob("*.json"))


def underlying_minutes(symbol: str) -> list[Bar]:
    return _load(_minute_history("minute") / f"{symbol.replace(' ', '_')}.json")


def underlying_daily(symbol: str) -> list[Bar]:
    return _load(_minute_history("day") / "NIFTY_50.json") if symbol == "NIFTY 50" else _load(UNIVERSE / "day" / f"{symbol}.json")


class OptionMinutes:
    """Option 1-minute history from cache, fetched read-only from Kite when missing."""

    def __init__(self, start: date, end: date, fetch: bool = True) -> None:
        self.start, self.end, self.fetch, self.memory, self.fetched = start, end, fetch, {}, 0

    def __call__(self, contract: Contract) -> list[Bar]:
        name = contract.tradingsymbol
        if name in self.memory:
            return self.memory[name]
        bars = _load(HISTORY / f"{name}_minute.json") or _load(OPTION_MINUTES / f"{name}.json")
        if not bars and self.fetch:
            bars = self._download(contract)
        bars = [b for b in bars if self.start <= b.session <= self.end]
        self.memory[name] = bars
        return bars

    def _download(self, contract: Contract) -> list[Bar]:
        base = os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004").rstrip("/")
        response = httpx.get(f"{base}/api/market/historical/{contract.instrument_token}/minute", timeout=60,
                             params={"from": shared.session.fetch_start(self.start).strftime("%Y-%m-%d %H:%M:%S"),
                                     "to": shared.session.fetch_end(self.end).strftime("%Y-%m-%d %H:%M:%S")},
                             headers={"X-MarketMind-Caller": "replay-lab"})   # T-1313 caller tag
        clock.sleep(0.4)
        if response.status_code != 200:
            return []
        payload = response.json()
        if payload.get("provider") != "KITE" or not isinstance(payload.get("candles"), list):
            return []
        candles = payload["candles"]
        OPTION_MINUTES.mkdir(parents=True, exist_ok=True)
        (OPTION_MINUTES / f"{contract.tradingsymbol}.json").write_text(json.dumps(
            {"symbol": contract.tradingsymbol, "interval": "minute", "candles": candles}), encoding="utf-8")
        self.fetched += 1
        return bars_from_kite(candles)


def run(sessions: list[date], symbols: list[str], params: dict, options: OptionMinutes) -> tuple[list, list]:
    ideas, levels = [], []
    market = underlying_minutes("NIFTY 50")   # T-1006: the loss filters' market index and cost table
    costs = load_costs()
    for symbol in symbols:
        daily, minutes = underlying_daily(symbol), underlying_minutes(symbol)
        if not daily or not minutes:
            continue
        contexts = daily_contexts(symbol, daily)
        profiles = SessionProfiles(by_session(minutes), params)   # T-1753: slot totals once per session, not per ask
        for session in sessions:
            prev = [c for c in contexts if c.session < session]
            bars = [b for b in minutes if b.session == session]
            if not prev or not bars:
                continue
            cutoff = datetime.combine(session, time(9, 15), IST)
            contracts = load_contracts("NIFTY" if symbol == "NIFTY 50" else symbol, as_of=cutoff)
            if not contracts:
                raise ValueError(f"No NFO catalogue snapshot for {symbol} was available by {cutoff.isoformat()}; "
                                 "refusing a replay that would use a later catalogue")
            if symbol == "NIFTY 50":
                opening = [b for b in bars if b.ts.astimezone(IST).time() < index_plan.PLAN_AT]   # T-1528: the live window
                levels.append({"session": session.isoformat(), **index_levels(index_plan.INDEX_PLAN_SYMBOL, prev[-1], opening, params, contracts, session)})
            # T-876: time-of-day relative volume from the last relative_volume.sessions earlier sessions of the same
            # minute series
            profile = profiles.profile(session)
            ideas += simulate_staged(symbol, prev[-1], bars, contracts, options, params, volume_profile=profile,
                                     market_bars=[b for b in market or [] if b.session == session], costs=costs)
    return ideas, levels


def five_minute_bars(minutes: list[Bar]) -> list[Bar]:
    """1-minute bars resampled to 5-minute bars (open time = the IST 5-minute boundary)."""
    buckets: dict[datetime, list[Bar]] = {}
    for bar in minutes:
        local = bar.ts.astimezone(IST)
        start = local.replace(minute=local.minute - local.minute % 5, second=0, microsecond=0)
        buckets.setdefault(start, []).append(bar)
    out = []
    for start in sorted(buckets):
        group = sorted(buckets[start], key=lambda b: b.ts)
        out.append(Bar(start, group[0].open, max(b.high for b in group), min(b.low for b in group), group[-1].close,
                       sum(b.volume for b in group)))
    return out


def intraday_regimes(sessions: list[date], warmup: int = 260,
                     five_minute: list[Bar] | None = None) -> dict[str, list[tuple[datetime, str]]]:
    """T-1354 replay: the live regime classifier (ideas.ideas.regime.classify_regime on ideas.indicators
    compute_snapshot of NIFTY 5-minute candles, as the live pass) at every completed 5-minute bar of ``sessions``.
    ``five_minute``: NIFTY 5-minute bars (T-2272: the backtest passes its own 10-year cache); default the cached NIFTY
    1-minute bars of this module's reference history, resampled. {session: [(bar close time, MarketRegime value)]}.
    Breadth is not recorded in the cache, so it is INSUFFICIENT here (the live snapshot also used breadth): a REPLAY
    approximation."""
    from ideas.candles import Candle
    from ideas.indicators import compute_snapshot
    from ideas.ideas.regime import classify_regime
    bars = five_minute if five_minute is not None else five_minute_bars(underlying_minutes("NIFTY 50"))
    candles = [Candle(b.ts.astimezone(timezone.utc), (b.ts + timedelta(minutes=5)).astimezone(timezone.utc),
                      b.open, b.high, b.low, b.close, int(b.volume), True, "5m")
               for b in sorted(bars, key=lambda b: b.ts)]
    wanted = {d.isoformat() for d in sessions}
    out: dict[str, list[tuple[datetime, str]]] = {d: [] for d in sorted(wanted)}
    for index, candle in enumerate(candles):
        day = candle.open_time.astimezone(IST).date().isoformat()
        if day not in wanted:
            continue
        prefix = candles[max(0, index + 1 - warmup):index + 1]
        session = [c for c in prefix if c.open_time.astimezone(IST).date().isoformat() == day]
        tech = compute_snapshot(prefix, "NIFTY", session_candles=session)
        if tech is None:
            continue
        regime = classify_regime(tech.close, tech.ema_20, tech.ema_50, tech.ema_200, tech.supertrend_direction,
                                 tech.supertrend_crossover, tech.rsi, tech.vwap, tech.atr, tech.atr_pct,
                                 timestamp=candle.close_time)
        out[day].append((candle.close_time, regime.regime.value))
    return out


def regime_alignment(idea: dict, native: str | None) -> tuple[str | None, str]:
    """T-1354 replay: (canonical trend, AGAINST / WITH / NEUTRAL / UNKNOWN) of an idea payload against a live regime
    label, through the same functions the live store uses (regime_vocab, ideas.intraday_regime)."""
    from ideas import regime_vocab
    from ideas.ideas import intraday_regime
    canonical = regime_vocab.to_canonical(native)["canonical"] if native else None
    view = {"direction": intraday_regime.TREND_DIRECTION.get(canonical)}
    return canonical, intraday_regime.alignment(idea.get("kind"), idea.get("side"), idea.get("contract"), view)


def compare(ideas, levels, reference: list[dict]) -> list[dict]:
    rows = []
    for ref in reference:
        row = {"id": ref["id"], "stage": ref["stage"], "symbol": ref["symbol"], "session": ref["session"],
               "theirs_time": ref.get("time"), "matched": False}
        if ref["stage"] == "INDEX_LEVELS":
            ours = next((l for l in levels if l["session"] == ref["session"]), None)
            if ours:
                pub = ref["published"]
                row.update(matched=True, ours=ours, level_error=max(
                    abs(ours["bullish_above"] - pub["bullish_above"]), abs(ours["bearish_below"] - pub["bearish_below"]),
                    *[abs(a - b) for a, b in zip(ours["upside"], pub["upside"])]))
            rows.append(row)
            continue
        c = ref["contract"]
        stage = {"EXIT": "STOP_HIT"}.get(ref["stage"], ref["stage"])
        candidates = []
        for idea in ideas:
            if idea.symbol != ref["symbol"] or idea.contract["option_type"] != c["option_type"]:
                continue
            for event in idea.events:
                if event.type != stage and not (stage == "STOP_HIT" and event.type == "TRAILING_STOP_HIT"):
                    continue
                if event.at.astimezone(IST).date().isoformat() != ref["session"] and stage != "STOP_HIT":
                    continue
                candidates.append((idea, event))
        if not candidates:
            rows.append(row)
            continue
        if ref.get("time"):
            target = datetime.combine(date.fromisoformat(ref["session"]), time.fromisoformat(ref["time"]), IST)
            idea, event = min(candidates, key=lambda ie: abs((ie[1].at - target).total_seconds()))
            row["time_error_min"] = round((event.at - target).total_seconds() / 60)
        else:
            entry = (ref.get("published") or {}).get("entry")
            idea, event = min(candidates, key=lambda ie: abs(ie[0].entry - entry) if entry else 0)
        posted = next((e for e in idea.events if e.type == "IDEA"), None)
        targets = posted.detail["targets"] if posted else []
        stop = posted.detail["stop"] if posted else None
        row.update(idea_id=idea.idea_id, event_id=event.event_id)
        row.update(matched=True, ours_time=event.at.astimezone(IST).strftime("%Y-%m-%d %H:%M"),
                   contract_match=(idea.contract["strike"] == c["strike"] and idea.contract["expiry"] == c["expiry"]),
                   ours_contract=idea.contract["label"], ours_entry=idea.entry or None,
                   ours_targets=targets, ours_stop=stop)
        pub = ref.get("published") or {}
        if pub.get("entry") and idea.entry:
            row["entry_error_pct"] = round((idea.entry - pub["entry"]) / pub["entry"] * 100, 1)
        if pub.get("targets") and targets:
            row["target_error_pct"] = [round((a - b) / b * 100, 1) for a, b in zip(targets, pub["targets"])]
            row["stop_error_pct"] = round((stop - pub["stop"]) / pub["stop"] * 100, 1)
        rows.append(row)
    return rows


def timing_summary(rows: list[dict], tolerance_min: int = 15) -> dict:
    """F9-2: how close the matched reference events really are, not only whether a match exists.

    Median and spread of the signed time error, the share within ``tolerance_min``, and the contract-match rate.
    Untimed references are counted separately; INDEX_LEVELS rows have no event time."""
    staged = [r for r in rows if r["stage"] != "INDEX_LEVELS"]
    matched = [r for r in staged if r["matched"]]
    errors = sorted(r["time_error_min"] for r in matched if r.get("time_error_min") is not None)
    contract = [r for r in matched if "contract_match" in r]
    median = None
    if errors:
        mid = len(errors) // 2
        median = errors[mid] if len(errors) % 2 else (errors[mid - 1] + errors[mid]) / 2
    return {"reference_events": len(staged), "matched": len(matched), "untimed": len(matched) - len(errors),
            "timed": len(errors), "median_time_error_min": median, "min_time_error_min": errors[0] if errors else None,
            "max_time_error_min": errors[-1] if errors else None, "tolerance_min": tolerance_min,
            "within_tolerance": sum(abs(e) <= tolerance_min for e in errors),
            "contract_matched": sum(bool(r["contract_match"]) for r in contract), "contract_checked": len(contract)}


def score(rows: list[dict]) -> float:
    total = 0.0
    for row in rows:
        if row["stage"] in {"INDEX_LEVELS", "EXIT"}:
            continue
        if not row["matched"]:
            total += 4
            continue
        total += 0 if row.get("contract_match", True) else 1.5
        total += min(abs(row.get("time_error_min") or 0), 60) / 30
        total += min(abs(row.get("entry_error_pct") or 0), 25) / 10
        total += sum(min(abs(e), 30) for e in row.get("target_error_pct", [])) / 45
        total += min(abs(row.get("stop_error_pct") or 0), 30) / 15
    return round(total, 3)


GRID = {"watch_hold_minutes": [1, 5, 15], "entry_rule": ["last_5m_high", "recent_minutes_high", "session_high"],
        "pullback_pct": [3.0, 6.0], "strike_rule": ["first_otm", "atr_target"], "gap_level": ["prev_day", "opening_range"],
        "earliest": ["CM_CAS.open+15m", "CM_CAS.open+30m"]}   # T-2496: anchors (09:30 / 09:45), as ideas.yaml (T-2500)


def calibrate(sessions: list[date], reference: list[dict], options: OptionMinutes) -> dict:
    results = []
    for values in itertools.product(*GRID.values()):
        params = {**staged_defaults(), **dict(zip(GRID, values))}
        ideas, levels = run(sessions, REFERENCE_SYMBOLS, params, options)
        rows = compare(ideas, levels, reference)
        results.append((score(rows), dict(zip(GRID, values)), rows))
    results.sort(key=lambda r: r[0])
    best_score, best, rows = results[0]
    held_out = []
    for ref in reference:
        if ref["stage"] in {"INDEX_LEVELS", "EXIT"}:
            continue
        rest = [r for r in reference if r is not ref]
        fitted = min(results, key=lambda r: score([x for x in r[2] if x["id"] != ref["id"]]))
        held_out.append({"held_out": ref["id"], "chosen": fitted[1],
                         "its_row": next(x for x in fitted[2] if x["id"] == ref["id"])})
    return {"best_score": best_score, "best_params": best, "rows": rows, "leave_one_out": held_out,
            "variants_tested": len(results), "top5": [(s, p) for s, p, _ in results[:5]]}


def replay_universe(sessions: list[date], reference: list[dict], options: OptionMinutes,
                    symbols: list[str] | None = None) -> dict:
    """Staged replay across NIFTY + every F&O stock with minute data; a report only (T-1851: no TEST inbox)."""
    from ideas.ideas.params import load_params
    from ideas.ideas.policy import apply_staged_budget
    params = load_params()
    universe = symbols or (["NIFTY 50"] + [s for s in minute_symbols() if s in option_underlyings()])
    started = clock.perf_counter()
    ideas, levels = run(sessions, universe, params["staged"], options)
    sectors = {r["symbol"]: r["industry"] for r in json.loads((DATA / "catalogue" / "nifty_total_market.json")
                                                                .read_text(encoding="utf-8"))["rows"]}
    apply_staged_budget(ideas, params, sectors)
    rows = compare(ideas, levels, reference)
    by_id = {i.idea_id: i for i in ideas}
    for row in rows:
        idea = by_id.get(row.get("idea_id"))
        if not idea:
            continue
        row["selected_by_budget"] = row["event_id"] not in idea.silent_events
        idea.silent_events.discard(row["event_id"])
        if row["stage"] == "IDEA":
            idea.silent_events.difference_update(e.event_id for e in idea.events)
        idea.annotations[row["event_id"]] = (f"matches external {row['stage'].lower()}"
                                             + (f" @ {row['theirs_time']}" if row.get("theirs_time") else ""))
    counts: dict = {}
    for idea in ideas:
        for event in idea.events:
            key = f"{event.at.astimezone(IST).date()} {event.type}"
            counts.setdefault(key, [0, 0])
            counts[key][0] += 1
            counts[key][1] += event.event_id not in idea.silent_events
    report = {"generated_at": datetime.now(timezone.utc).isoformat(), "mode": "REPLAY", "label": LABEL,
              "sessions": [s.isoformat() for s in sessions], "symbols": len(universe),
              "config_version": params["config_version"], "parameters": params["staged"],
              "budget": {k: v for k, v in params["notifications"].items() if k.startswith("staged")},
              "event_counts": {k: {"generated": v[0], "notified": v[1]} for k, v in sorted(counts.items())},
              "option_histories_fetched": options.fetched, "seconds": round(clock.perf_counter() - started, 1),
              "index_levels": levels, "comparison": rows,
              "reference_matched": sum(r["matched"] for r in rows), "reference_total": len(rows),
              "reference_timing": timing_summary(rows)}
    name = f"staged_replay_{min(sessions)}_{max(sessions)}.json"
    (REPORTS / name).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


LEVEL_CASES = [  # (minute file, symbol, session, minute, strike, side, expiry, entry, targets, stop) — published ideas
    ("NIFTY_50", "NIFTY", "2026-09-30", "10:21", 22700, "CE", "2026-10-06", 210, (245, 265, 295), 170),
    ("APLAPOLLO", "APLAPOLLO", "2026-09-30", "10:07", 2240, "CE", "2026-10-27", 65.7, (72, 77, 83), 55),
    ("TMPV", "TMPV", "2026-09-30", "13:01", 290, "CE", "2026-10-27", 8.1, (9.8, 11.2, 13.5), 6.3),
    ("SHRIRAMFIN", "SHRIRAMFIN", "2026-10-01", "10:56", 960, "PE", "2026-10-27", 26, (29, 32, 35), 21.2),
    ("AXISBANK", "AXISBANK", "2026-10-01", "09:59", 1260, "CE", "2026-10-27", 22.5, (27.5, 31, 35), 16.2),
    ("APLAPOLLO", "APLAPOLLO", "2026-10-01", "10:50", 2140, "PE", "2026-10-27", 51, (60, 65, 72), 42)]


def fit_levels() -> dict:
    """Least-error ATR multiples for targets and stop over the published ideas, with leave-one-out error."""
    from ideas.ideas.staged import staged_levels
    from backtest.tools.locate_alerts import minutes
    prepared = []
    for mfile, sym, day, hm, strike, side, expiry, entry, targets, stop in LEVEL_CASES:
        daily = bars_from_kite(json.loads((HISTORY / f"{mfile}_day.json").read_text(encoding="utf-8"))["candles"])
        prev = [c for c in daily_contexts(sym, daily) if c.session.isoformat() < day][-1]
        at = datetime.combine(date.fromisoformat(day), time.fromisoformat(hm), IST)
        prepared.append((sym, entry, minutes(mfile)[day][hm][4], Contract("X", 1, sym, date.fromisoformat(expiry),
                         float(strike), side, 1), at, prev.atr, targets, stop))

    def errors(multiples, cases):
        t1, t2, t3, sl = multiples
        params = {**staged_defaults(), "target_atr": [t1, t2, t3], "stop_atr": sl, "min_risk_pct": 0.0}
        out = []
        for sym, entry, spot, contract, at, atr, targets, stop in cases:
            levels = staged_levels(entry, spot, contract, at, atr, params)
            if levels is None:
                out.append(100.0)
                continue
            ours = list(levels[1]) + [levels[0]]
            out.append(sum(abs(a - b) / b * 100 for a, b in zip(ours, list(targets) + [stop])) / 4)
        return out

    grid = [(t1 / 100, t2 / 100, t3 / 100, sl / 100) for t1 in range(22, 43, 2) for t2 in range(40, 71, 3)
            for t3 in range(60, 111, 4) for sl in range(32, 64, 3) if t1 < t2 < t3]
    scored = sorted(grid, key=lambda m: sum(errors(m, prepared)))
    best = scored[0]
    loo = []
    for i, case in enumerate(prepared):
        rest = prepared[:i] + prepared[i + 1:]
        fitted = min(scored[:400], key=lambda m: sum(errors(m, rest)))
        loo.append({"held_out": case[0], "multiples": fitted, "error_pct": round(errors(fitted, [case])[0], 1)})
    return {"target_atr": list(best[:3]), "stop_atr": best[3],
            "in_sample_mean_error_pct": round(sum(errors(best, prepared)) / len(prepared), 2),
            "per_idea_error_pct": dict(zip([c[0] for c in prepared], [round(e, 1) for e in errors(best, prepared)])),
            "leave_one_out": loo,
            "leave_one_out_mean_error_pct": round(sum(x["error_pct"] for x in loo) / len(loo), 2)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", nargs="+", default=["2026-09-30", "2026-10-01"])
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--symbols", nargs="*")
    args = parser.parse_args()
    sessions = [date.fromisoformat(s) for s in args.sessions]
    reference = json.loads((ROOT / "reference_alerts.json").read_text(encoding="utf-8"))["staged_alerts"]
    reference = [r for r in reference if r["session"] in {s.isoformat() for s in sessions}]
    options = OptionMinutes(min(sessions), max(sessions) + timedelta(days=1))
    REPORTS.mkdir(parents=True, exist_ok=True)
    if args.calibrate:
        result = calibrate(sessions, reference, options)
        result["levels"] = fit_levels()
        result["note"] = ("Grid search over trigger rules and least-error fit of ATR level multiples on the "
                          "reference events; leave-one-out shows how well each held-out event is predicted.")
        (REPORTS / "staged_calibration.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
        print(json.dumps({k: result[k] for k in ("best_score", "best_params", "variants_tested")}, indent=1))
        print(json.dumps({k: v for k, v in result["levels"].items() if k != "leave_one_out"}, indent=1))
        return
    report = replay_universe(sessions, reference, options, symbols=args.symbols)
    print(json.dumps({k: v for k, v in report.items() if k not in {"comparison", "events_by_symbol"}}, indent=1,
                     default=str))
    for row in report["comparison"]:
        print(json.dumps(row, default=str))


if __name__ == "__main__":
    main()
