"""T-1342 staged activation study: the current activation rule vs the default-off candidates of
``config/ideas.yaml staged.activation_filters`` on recorded sessions (pre-registration:
docs/reviews/2026-10/t1342-staged-activation-prereg.md).

Research only: reads file caches (never downloads, never writes a database, no Kite call) and changes no config.

    python -m backtest.tools.staged_activation_study --data-dir /dev/shm/t1342data \\
        --sessions 2026-10-16 2026-10-19 2026-10-21 --out dev.json
    python -m backtest.tools.staged_activation_study --data-dir /dev/shm/t1342data --sessions 2026-10-22 --out hold.json
"""
from __future__ import annotations

import argparse
import copy
import json
from datetime import date, datetime
from pathlib import Path

from backtest.baseline import wilson_interval

LABELLED = {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}
# Pre-registered candidate values (t1342-staged-activation-prereg.md); CURRENT = every filter off.
VARIANTS = {
    "CURRENT": {},
    "A_close_beyond_range": {"close_beyond_range_bars": 6},
    "B_compression": {"compression_atr_ratio": 0.10, "compression_range_atr": 0.25},
    "D_underlying_confirm": {"underlying_confirm": True},
    "E_trigger_volume": {"min_trigger_volume_lots": 5},
    "ALL": {"close_beyond_range_bars": 6, "compression_atr_ratio": 0.10, "compression_range_atr": 0.25,
            "underlying_confirm": True, "min_trigger_volume_lots": 5},
}


def summarise(trades: list[dict]) -> dict:
    """n activated / labelled, T1-before-stop rate with its Wilson 95 % interval, net rupees (1 lot) sum and mean."""
    labelled = [t for t in trades if t["outcome"] in LABELLED and t["net"] is not None]
    t1 = sum(t["outcome"] == "T1_BEFORE_STOP" for t in labelled)
    net = round(sum(t["net"] for t in labelled), 2)
    return {"activated": sum(1 for t in trades if t["entered"]), "labelled": len(labelled), "t1": t1,
            "t1_rate": round(t1 / len(labelled), 4) if labelled else None,
            "t1_wilson95": wilson_interval(t1, len(labelled)), "net_rupees": net,
            "net_per_trade": round(net / len(labelled), 2) if labelled else None,
            "small_sample": len(labelled) < 30}


def paired(current: list[dict], candidate: list[dict]) -> dict:
    """Idea-by-idea: activations the candidate drops, defers (later entry) or adds, with both outcomes."""
    cur = {t["id"]: t for t in current if t["entered"]}
    cand = {t["id"]: t for t in candidate if t["entered"]}
    row = lambda t: {k: t.get(k) for k in ("id", "session", "symbol", "outcome", "net", "entry_at")}  # noqa: E731
    dropped = [row(cur[i]) for i in sorted(cur) if i not in cand]
    added = [row(cand[i]) for i in sorted(cand) if i not in cur]
    deferred = [{"current": row(cur[i]), "candidate": row(cand[i])} for i in sorted(cur)
                if i in cand and cand[i]["entry_at"] != cur[i]["entry_at"]]
    lost = lambda rows: round(sum(r["net"] or 0 for r in rows), 2)  # noqa: E731
    return {"dropped": dropped, "dropped_net": lost(dropped),
            "dropped_t1": sum(r["outcome"] == "T1_BEFORE_STOP" for r in dropped),
            "added": added, "deferred": deferred}


# The engine as the T-1342 study registered it: the T-1350 PREMIUM_BELOW_STOP cancel ON (as built when the study was
# registered); it became a default-off candidate afterwards, so the study pins it on for every variant.
T1342_ENGINE = {"cancel_premium_below_stop": True}


def _point_at(data: Path):
    """The replay's stores on ``data``; returns the staged_replay module (reached only here, see run_variant)."""
    from backtest import staged_replay as sr
    from backtest.tools import catalogue
    sr.DATA, sr.HISTORY, sr.UNIVERSE = data, data / "history", data / "universe"
    sr.OPTION_MINUTES = data / "universe" / "options_minute"
    catalogue.CATALOGUE_DIR = data / "catalogue"
    catalogue._by_underlying.cache_clear()
    return sr


def _replay_symbols(sr, session: date) -> list[str]:
    """The stocks with minute bars that had options by the first replayed session's open: a stock added to F&O later has
    no catalogue snapshot for that day, and asking for one stops the whole replay (load_contracts refuses a later
    catalogue, as it must)."""
    import shared.session
    from backtest.tools import catalogue
    held = catalogue.option_underlyings(as_of=shared.session.fetch_start(session))
    return [s for s in sr.minute_symbols() if s in held]


def replay_input(data: Path, session: date) -> dict:
    """T-1342: what a replay of ``session`` would read: F&O symbols with minute bars, and whether the index holds the
    session (the minute_history job writes every symbol in one run)."""
    sr = _point_at(data)
    return {"symbols": len(_replay_symbols(sr, session)),
            "session_bars": any(b.session == session for b in sr.underlying_minutes("NIFTY 50"))}


def run_variant(days: list[date], data: Path, filters: dict, overrides: dict | None = None,
                managed: bool = False) -> list[dict]:
    """The staged engine on recorded ``days`` with ``filters`` (activation_filters) and ``overrides`` (top-level staged
    params, deep-merged one level; default T1342_ENGINE), labelled t1_or_stop. ``managed`` (T-2347): each row also
    carries ``managed_net``, the managed exit (backtest.outcomes.label_managed_exit: half at T1, the rest stop at
    entry and a 2 x T1-distance target, flat by the plan exit), None when it cannot be labelled."""
    # the staged engine is reached only through backtest.staged_replay / tools.promote (their listed import
    # exceptions, docs/architecture/owners.yaml); this tool imports no orchestrator module itself
    from backtest.tools.promote import _payload
    from backtest.tools.scoreboard import PremiumBars, label_trades, load_configs, mia_trades
    sr = _point_at(data)
    params = copy.deepcopy(sr.staged_defaults())
    for key, value in (T1342_ENGINE if overrides is None else overrides).items():
        params[key] = {**params[key], **value} if isinstance(value, dict) and isinstance(params.get(key), dict) \
            else value
    params["activation_filters"] = {**(params.get("activation_filters") or {}), **filters}
    symbols = ["NIFTY 50"] + _replay_symbols(sr, min(days))
    ideas, _ = sr.run(days, symbols, params, sr.OptionMinutes(min(days), max(days), fetch=False))
    sessions = {d.isoformat() for d in days}
    trades = mia_trades([_payload(i) for i in ideas], sessions)
    bars, cfgs = PremiumBars(data), load_configs()
    label_trades(trades, bars, cfgs)
    out = []
    for t in trades:
        row = {"id": t["id"], "session": t["session"], "symbol": t["symbol"], "family": t["family"],
               "entered": t["entered"], "outcome": t["outcome"],
               "entry_at": t["entry_at"].isoformat() if t["entry_at"] else None,
               "net": (t["label"] or {}).get("net_rupees")}
        if managed:
            row["managed_net"] = _managed_net(t, bars, cfgs, (params.get("plan_exit") or {}).get("spec"))
        out.append(row)
    return out


def _managed_net(t: dict, bars, cfgs: dict, spec: str | None) -> float | None:
    """T-2347: the trade's net rupees (1 lot) under the managed exit, flat by its entry session's plan exit."""
    import shared.session
    from backtest.outcomes import MANAGED_EXIT, label_managed_exit
    from backtest.tools.scoreboard import horizon_bars
    if not t["entered"] or not spec or not t.get("tradingsymbol") or not t.get("lot_size") or t.get("stop") is None:
        return None
    series, fine, interval = bars.get(t["tradingsymbol"])
    day = t["entry_at"].astimezone(shared.session.IST).date()
    cut = shared.session.resolve_time(spec, day)
    window, _ = horizon_bars(series, t["entry_at"], 1)
    if cut is None or not window:
        return None
    lab = cfgs["validation"]["labelling"]
    rules = {"ambiguous_bar_rule": lab.get("ambiguous_bar_rule", "stop_first"),
             "fine_bars": fine if interval != "1minute" else [],
             "bar_interval_minutes": {"1minute": 1, "5minute": 5}.get(interval), "symbol": t["tradingsymbol"]}
    label = label_managed_exit(float(t["entry"]), float(t["stop"]), t["targets"], int(t["lot_size"]), window,
                               t["entry_at"], cfgs["costs"], rules, datetime.combine(day, cut, shared.session.IST),
                               lab[MANAGED_EXIT])
    return None if label is None else label["net_rupees"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--sessions", nargs="+", required=True)
    parser.add_argument("--variants", nargs="*", default=list(VARIANTS))
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    days = [date.fromisoformat(s) for s in args.sessions]
    runs = {name: run_variant(days, Path(args.data_dir), VARIANTS[name]) for name in args.variants}
    report = {"sessions": args.sessions, "variants": {k: VARIANTS[k] for k in args.variants},
              "summary": {name: summarise(rows) for name, rows in runs.items()},
              "paired": {name: paired(runs["CURRENT"], rows) for name, rows in runs.items() if name != "CURRENT"},
              "trades": runs}
    Path(args.out).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    for name, s in report["summary"].items():
        print(name, json.dumps(s))


if __name__ == "__main__":
    main()
