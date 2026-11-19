"""Three small after-close research steps that store what they measured for the ideas service to show (T-3763, T-3761 / T-3762, T-3721).
RESEARCH / UNCALIBRATED, local stored data only (no Kite call, no web fetch), never an alert, a gate or an order.

    python -m backtest.tools.research_night time-profile --session YYYY-MM-DD
    python -m backtest.tools.research_night day-state    --session YYYY-MM-DD
    python -m backtest.tools.research_night coverage     --session YYYY-MM-DD

* ``time-profile`` (T-3763): per index and F&O stock, the 20- and 60-session 50th / 95th / 98th percentile of volume and of range
  for each 5-minute bucket of the day (shared.contracts.time_profile), from the stored 5-minute bars of the sessions before the
  next one. The ideas service judges the live bar against it (ideas.unusual_bars).
* ``day-state`` (T-3761 / T-3762): NIFTY 50's day types over the stored sessions (backtest.research.day_state), the call each
  3-class bucket would make by the first hour, the record of those calls (right / called, next to the base rate) on the
  DEVELOPMENT sessions only (the frozen holdout is never scored), and the typical ranges the live call reads (the last 20
  sessions: descriptive, no outcome is evaluated on them). Counts, not opinions.
* ``coverage`` (T-3721): the market-condition x idea-kind matrix of what the live ideas store alerted over the sessions it
  recorded (backtest.research.coverage), with which empty or thin cells could be calibrated now.

Each step writes one labelled file through shared.contracts.night_results (``backtest/night/<name>.json``) and reports how
many rows it produced. Pure builders (``profile_body``, ``day_state_body``, ``coverage_body``) take the bars and ideas as
arguments; ``main`` only reads the stores and writes. Exit 2 = no data root or no stored bars (configuration, not retried).
"""
from __future__ import annotations

import argparse
import logging
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Callable, Iterable

from shared.contracts import day_features as df
from shared.contracts import night_results
from shared.contracts import time_profile as tp

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

EXIT_CONFIG = 2
PROFILE_SESSIONS = max(tp.WINDOWS)          # sessions kept per instrument for the profile
COVERAGE_LOOKBACK = 250                      # sessions looked back for the coverage matrix (the recorded ones inside count)
MIN_COVERAGE_SESSIONS = 5                    # fewer recorded sessions: the matrix says so instead of showing gaps
DAY_LABELS = {"TREND_UP": "up_trend_day", "TREND_DOWN": "down_trend_day", "REVERSAL": "reversal_day", "RANGE": "range_day"}
GAP_LABELS = {"gap_up": "gap_up_open", "gap_down": "gap_down_open"}
CONDITIONS = [*DAY_LABELS.values(), *GAP_LABELS.values()]
KINDS = ["index_option_calls", "index_option_puts", "stock_option_calls", "stock_option_puts", "stocks"]
KIND_HISTORY = {"index_option_calls": "MODELLED premiums on the index's own bars", "index_option_puts": "MODELLED premiums on the index's own bars",
                "stock_option_calls": "MODELLED premiums on the stock's own bars", "stock_option_puts": "MODELLED premiums on the stock's own bars",
                "stocks": "the stock's own bars (equity layer)"}


def by_day(bars: Iterable) -> dict[date, list]:
    out: dict[date, list] = defaultdict(list)
    for bar in bars:
        out[bar.session].append(bar)
    return out


# ---- T-3763: the time-of-day profile ---------------------------------------------------------------------------------------

def instrument_profile(bars: list, as_of: date, schedule=None) -> dict | None:
    """The profile of one instrument from its 5-minute ``bars`` (every session before ``as_of``, the newest ``PROFILE_SESSIONS``
    used), keeping only buckets with enough sessions; None when no bucket has. JSON-ready (``tp.revive`` reads it back)."""
    days = by_day(bars)
    keep = sorted(d for d in days if d < as_of)[-PROFILE_SESSIONS:]
    sessions = {d.isoformat(): tp.day_buckets(days[d], schedule) for d in keep}
    prof = tp.profile(sessions, as_of)
    windows = {str(w): {str(k): v for k, v in table.items() if v["state"] == "OK"} for w, table in prof["windows"].items()}
    if not any(windows.values()):
        return None
    return {"sessions": len(keep), "through": keep[-1].isoformat() if keep else None, "windows": windows}


def profile_body(series: Iterable[tuple[str, list]], as_of: date, schedule=None) -> dict:
    """``series``: (instrument name, its 5-minute bars). The stored body: per instrument its profile, the names without enough
    sessions listed apart (never shown as zero)."""
    got: dict[str, dict] = {}
    short: list[str] = []
    for name, bars in series:
        one = instrument_profile(bars, as_of, schedule)
        if one is None:
            short.append(name)
        else:
            got[name] = one
    return {"label": tp.LABEL, "as_of": as_of.isoformat(), "min_sessions": tp.MIN_SESSIONS, "windows": list(tp.WINDOWS),
            "levels": tp.LEVELS, "instruments": got, "not_enough": sorted(short)}


# ---- T-3761 / T-3762: the day state, the call table and its record -----------------------------------------------------------

def day_records(bars: list, schedule=None) -> list[dict]:
    """One record per session of NIFTY's bars (each session's previous close from the session before), oldest first."""
    from backtest.research import day_state as ds
    records, prev = [], None
    for day, rows in sorted(by_day(bars).items()):
        rec = df.session_record(rows, day, prev, schedule)
        if rec is None:
            continue
        records.append(rec)
        prev = rec["close"]
    return ds.history(records)


def _key(bucket: tuple | None) -> str | None:
    return "|".join(bucket) if bucket else None


def day_state_body(history: list[dict], development: set[str] | None) -> dict:
    """The stored day-state body from ``day_records`` rows. ``development``: the ISO sessions whose outcomes may be scored (the
    holdout is never scored); None scores every session given (tests). The call table and the record read those sessions only."""
    from backtest.research import day_state as ds
    scored = [r for r in history if development is None or r["session"] in development]
    labelled = [r for r in scored if r.get("day_type")]
    table, rows = {}, []
    for i, r in enumerate(scored):
        if not r.get("day_type"):
            continue
        call = ds.call_day_type(r["bucket"], scored[:i]) if r.get("bucket") else None
        rows.append({"call": (call or {}).get("call"), "day_type": r["day_type"]})
    for key in sorted({r["bucket"] for r in scored if r.get("bucket")}):
        table[_key(key)] = {k: v for k, v in ds.call_day_type(key, scored).items() if k != "label"}
    recent = history[-ds.RANGE_HISTORY:]
    ranges = [r["range_pct"] for r in recent if r.get("range_pct")]
    ors = [r["features"]["opening_range_pct"] for r in recent if r.get("features")]
    enough = len(ranges) >= ds.RANGE_HISTORY and len(ors) >= ds.RANGE_HISTORY
    base = {t: round(sum(1 for r in labelled if r["day_type"] == t) / len(labelled), 4) if labelled else None for t in ds.DAY_TYPES}
    last = history[-1] if history else None
    return {"label": ds.LABEL, "sessions": len(history), "scored_sessions": len(labelled),
            "scored_from": scored[0]["session"] if scored else None, "scored_to": scored[-1]["session"] if scored else None,
            "through": last["session"] if last else None, "through_close": last["close"] if last else None,
            "typical_range_pct": round(median(ranges), 4) if enough else None, "typical_opening_range_pct": round(median(ors), 4) if enough else None,
            "base_rates": base, "min_call_n": ds.MIN_CALL_N, "call_table": table, "record": ds.grade_calls(rows),
            "last": None if last is None else {"session": last["session"], "day_type": last.get("day_type"), "bucket": list(last["bucket"]) if last.get("bucket") else None},
            "scoring_note": "Calls are scored on the development sessions only; the frozen holdout is never read for a score, and calls made live are not scored yet."}


# ---- T-3721: the coverage matrix ---------------------------------------------------------------------------------------------

def conditions_of(record: dict) -> set[str]:
    """The conditions that held on one labelled session: its day type and its gap (a flat open is no condition)."""
    held = set()
    if record.get("day_type") in DAY_LABELS:
        held.add(DAY_LABELS[record["day_type"]])
    gap = (record.get("features") or {}).get("gap_pct")
    if gap is not None:
        held |= {GAP_LABELS[k] for k, hit in (("gap_up", gap >= df.GAP_FLAT_PCT), ("gap_down", gap <= -df.GAP_FLAT_PCT)) if hit}
    return held


def kind_of(idea: dict) -> str:
    """The kind of one stored idea payload: its option side on an index or a stock, else a stock idea."""
    contract = idea.get("contract") or {}
    side = str(contract.get("option_type") or "").upper()
    if side not in ("CE", "PE"):
        return "stocks"
    from shared.contracts.kite_names import is_index
    base = "index_option" if is_index(str(contract.get("underlying") or idea.get("underlying") or idea.get("symbol") or "")) else "stock_option"
    return f"{base}_{'calls' if side == 'CE' else 'puts'}"


def coverage_body(history: list[dict], ideas_of: Callable[[str], list[dict]], lookback: int = COVERAGE_LOOKBACK) -> dict:
    """``history``: day_records rows. ``ideas_of(session)``: the stored ideas opened that session. Recorded sessions = the sessions
    from the first one that stored any idea; their conditions come from NIFTY 50's own day (descriptive), the history count of each
    condition from every labelled session."""
    from backtest.research import coverage as cv
    recent = history[-lookback:]
    per_session = {r["session"]: ideas_of(r["session"]) for r in recent}
    first = next((s for s in sorted(per_session) if per_session[s]), None)
    recorded = {r["session"]: conditions_of(r) for r in recent if first is not None and r["session"] >= first and r.get("day_type")}
    alerts = [{"session": s, "kind": kind_of(i), "family": i.get("family"), "conditions": recorded[s]}
              for s in recorded for i in per_session[s]]
    mx = cv.matrix(recorded, alerts, CONDITIONS, KINDS)
    seen = {c: sum(1 for r in history if r.get("day_type") and c in conditions_of(r)) for c in CONDITIONS}
    cal = cv.calibratable(mx, seen, KIND_HISTORY)
    return {"label": cv.LABEL, "first_recorded_session": first, "recorded_sessions": len(recorded), "min_sessions": MIN_COVERAGE_SESSIONS,
            "conditions": CONDITIONS, "kinds": KINDS, "matrix": mx["matrix"], "calibratable": cal, "history_sessions": seen,
            "basis": ("Idea kinds as the live ideas store recorded them (the alert is the idea's card); conditions are NIFTY 50's own day "
                      "(its type and gap), not the hour of the alert; event days are not counted yet.")}


# ---- the entry --------------------------------------------------------------------------------------------------------------

def _cache():
    from backtest.core import data_root, load_config
    from backtest.core.data import Cache
    config = load_config()
    root = data_root(config)
    return (Cache(root, config), root, config) if root is not None else (None, None, config)


def _nifty_bars(cache) -> list:
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    return cache.bars("5minute", INDEX_SPOT_NAMES["NIFTY"])


def _names(cache, root: Path) -> list[str]:
    from backtest.tools import ema_cross_timeframes_study as study
    return [name for name, _root, _group in study.universe(cache, root)]


def _development(cache, bars: list) -> set[str]:
    from backtest.tools import ema_cross_timeframes_study as study
    return set(study.study_windows(bars)["development"])


def run(step: str, session: date) -> tuple[int, str]:
    """Run one step for ``session``: (rows produced, the one-line result), writing its file; raises LookupError (exit 2) when there is no data."""
    import shared.session
    cache, root, _config = _cache()
    if cache is None:
        raise LookupError("no replay data root found")
    schedule = shared.session.load()
    if step == "time-profile":
        names = _names(cache, root)
        as_of = session + timedelta(days=1)
        body = profile_body(((n, cache.bars("5minute", n)) for n in names), as_of, schedule)
        night_results.write(night_results.TIME_PROFILE, body, root)
        return len(body["instruments"]), (f"Time profile as of {as_of}: {len(body['instruments'])} instruments profiled, "
                                          f"{len(body['not_enough'])} with too few sessions")
    nifty = _nifty_bars(cache)
    if not nifty:
        raise LookupError("no stored NIFTY 50 5-minute bars")
    history = day_records(nifty, schedule)
    if step == "day-state":
        body = day_state_body(history, _development(cache, nifty))
        night_results.write(night_results.DAY_STATE, body, root)
        called = sum(v["calls"] for v in body["record"]["by_call"].values())
        return len(body["call_table"]), (f"Day state through {body['through']}: {body['scored_sessions']} scored sessions, "
                                         f"{len(body['call_table'])} buckets, {called} calls scored")
    from backtest.tools.fetch_session_options import LIVE_DB
    from shared.contracts.idea_store_read import session_ideas
    if not Path(LIVE_DB).exists():
        raise LookupError(f"idea database not found: {LIVE_DB}")
    body = coverage_body(history, lambda s: session_ideas(Path(LIVE_DB), s))
    night_results.write(night_results.COVERAGE, body, root)
    return body["recorded_sessions"], f"Coverage: {body['recorded_sessions']} recorded sessions since {body['first_recorded_session']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m backtest.tools.research_night")
    ap.add_argument("step", choices=("time-profile", "day-state", "coverage"))
    ap.add_argument("--session", required=True, type=date.fromisoformat)
    args = ap.parse_args(argv)
    try:
        produced, detail = run(args.step, args.session)
    except LookupError as exc:
        print(f"Research night {args.step}: {exc}", file=sys.stderr, flush=True)
        return EXIT_CONFIG
    from shared.contracts.batch_result import report
    report(produced, detail=detail)
    print(detail, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
