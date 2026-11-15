"""T-3294 (owner review 10 Nov 2026, regime router hardening): the daily live-vs-replay check of NIFTY's regime.

    python -m backtest.sandbox.regime_live_check --session 2026-11-11     (the after-close job regime_live_check)

For every options-lane trigger of the session that the regime router judged (option_lane_log rows whose facts carry the
regime: the trigger's FIRST decision, the regime at its own candle close), the regime is computed again through the
replay path: the backtest's stored NIFTY 50 1-minute bars (backtest.core.data.Cache, the matrix's data) resampled to 5
minutes, the one preparation and classifier (ideas.ideas.regime_window.regime_at) on the lane's own window
(regime_report.lane_regime_bars, config/ideas.yaml). It is compared with what live logged: the label and the classifier
inputs (closed-bar count, last bar close, close, EMA 20 / 50 / 200). A mismatch is ONE System warning per trigger
(shared.observability: a WARNING line reaches Operations) naming the trigger and what differed.

MM-MVP-023 (T-3299): every scenario trigger too (source ``scenario``, its audit's regime state and scenario id): the
environment (option_lane.scenarios.regime_state.environment, the lane's own) is read again on the replay bars at the
instant live read it, and the state, and whether the logged scenario may run in it, are compared; a difference is one
``option_lane_scenario_mismatch`` warning naming the trigger and the scenario.

Exit 0: every judged trigger agrees, or the router judged none. Exit 1: a mismatch, or the stored bars do not hold the
session (the comparison could not be made; it says so). Read-only: the ideas store and the bar cache are only read.
SIMULATED replay values; nothing here changes a rule, a label or an alert, and nothing places an order.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime
from pathlib import Path

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

COMPARED = ("candles", "bar_close", "close", "ema_20", "ema_50", "ema_200")   # the classifier inputs compared
TOLERANCE = 0.01   # the inputs are logged rounded to 2 decimals (ideas.ideas.regime_window.classify): one rounding step


def judged(store, session: str) -> list[dict]:
    """The session's lane triggers the router judged: the first logged decision of each trigger whose facts carry a
    regime, with that regime and its classifier inputs. Read-only."""
    out: dict[str, dict] = {}
    with store.connect() as conn:
        rows = conn.execute("SELECT trigger_id, symbol, side, bar_close_at, quote_json FROM option_lane_log"
                            " WHERE mode=? AND session=? ORDER BY fired_at, rowid", (store.mode, session)).fetchall()
    for r in rows:
        try:
            facts = json.loads(r["quote_json"] or "{}")
        except ValueError:
            continue
        if not isinstance(facts, dict) or "regime" not in facts or r["trigger_id"] in out:
            continue
        out[r["trigger_id"]] = {"trigger_id": r["trigger_id"], "symbol": r["symbol"], "side": r["side"],
                                "bar_close_at": r["bar_close_at"], "regime": facts.get("regime"),
                                "inputs": facts.get("classifier_inputs") or {}}
    return list(out.values())


def judged_scenarios(store, session: str) -> list[dict]:
    """MM-MVP-023: the session's scenario triggers whose environment was read (the first logged decision of each
    trigger of source ``scenario`` whose audit carries a regime state), with the scenario id, that state and the
    instant it was read (the audit's first label read; else the trigger's close). Read-only."""
    from ideas.ideas.option_lane.record import SCENARIO
    out: dict[str, dict] = {}
    with store.connect() as conn:
        rows = conn.execute("SELECT trigger_id, symbol, side, bar_close_at, failed_check, quote_json FROM option_lane_log"
                            " WHERE mode=? AND session=? AND source=? ORDER BY fired_at, rowid",
                            (store.mode, session, SCENARIO)).fetchall()
    for r in rows:
        try:
            audit = (json.loads(r["quote_json"] or "{}") or {}).get("audit") or {}
        except (ValueError, AttributeError):
            continue
        regime = audit.get("regime") if isinstance(audit.get("regime"), dict) else {}
        scenario = audit.get("scenario") if isinstance(audit.get("scenario"), dict) else {}
        if not regime.get("state") or not scenario.get("id") or r["trigger_id"] in out:
            continue
        labels = (regime.get("evidence") or {}).get("labels") or []
        read_at = (labels[0] or {}).get("read_at") if labels and isinstance(labels[0], dict) else None
        out[r["trigger_id"]] = {"trigger_id": r["trigger_id"], "symbol": r["symbol"], "side": r["side"],
                                "bar_close_at": r["bar_close_at"], "read_at": read_at or r["bar_close_at"],
                                "scenario": scenario["id"], "state": regime["state"], "failed_check": r["failed_check"]}
    return list(out.values())


def scenario_differences(live: dict, replay_state: str, book) -> list[str]:
    """What differs between a scenario trigger's logged environment and the replayed one ([] = they agree): the state,
    and whether the logged scenario may run in each (registry.Book.allowed on today's book, the same for both)."""
    out = []
    if live.get("state") != replay_state:
        out.append(f"state live={live.get('state')} replay={replay_state}")
    s = book.scenarios.get(live.get("scenario")) if book is not None else None
    if s is not None and s.available and "regimes" in s.settings:
        ran, would = book.allowed(s, live.get("state"))[0], book.allowed(s, replay_state)[0]
        if ran != would:
            out.append(f"scenario {s.scenario_id} runs live={'yes' if ran else 'no'} replay={'yes' if would else 'no'}")
    return out


def replayed(five_minute: list, at: datetime, bars: int) -> tuple[str, dict]:
    """The regime at ``at`` through the replay path, in the lane's words (qualify.REGIME_WORDS)."""
    from ideas.ideas.regime_window import regime_at
    from ideas.ideas.option_lane.qualify import REGIME_WORDS
    label, inputs = regime_at(five_minute, at, bars)
    return REGIME_WORDS.get(label, "unknown"), {**inputs, "label": label}


def differences(live: dict, replay_words: str, replay_inputs: dict) -> list[str]:
    """What differs between the logged regime and the replayed one ([] = they agree)."""
    out = []
    if live.get("regime") != replay_words:
        out.append(f"label live={live.get('regime')} replay={replay_words}")
    got = live.get("inputs") or {}
    for key in COMPARED:
        a, b = got.get(key), replay_inputs.get(key)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
            if abs(float(a) - float(b)) > TOLERANCE:
                out.append(f"{key} live={a} replay={b}")
        elif a != b:
            out.append(f"{key} live={a} replay={b}")
    return out


def check(session: str, rows: list[dict], five_minute: list, bars: int, scenario_rows: list[dict] = (),
          book=None) -> dict:
    """{checked, agreed, mismatches: [{trigger_id, what}]}; one System warning per mismatched trigger. ``scenario_rows``
    (judged_scenarios) are replayed through the lane's own environment (regime_state.environment, ``book``'s
    regime_states) at the instant live read it."""
    from ideas.ideas.option_lane.scenarios import regime_state
    mismatches = []
    for row in rows:
        words, inputs = replayed(five_minute, datetime.fromisoformat(row["bar_close_at"]), bars)
        what = differences(row, words, inputs)
        if what:
            mismatches.append({"trigger_id": row["trigger_id"], "what": what})
            _log.warning("option_lane_regime_mismatch session=%s trigger=%s symbol=%s side=%s bar_close=%s %s",
                         session, row["trigger_id"], row["symbol"], row["side"], row["bar_close_at"], "; ".join(what))
    for row in scenario_rows:
        state = regime_state.environment(five_minute, datetime.fromisoformat(row["read_at"]), bars,
                                         book.regime_states).state if book is not None else None
        what = scenario_differences(row, state, book) if book is not None else \
            ["no scenarios block in the config: the state could not be replayed"]
        if what:
            mismatches.append({"trigger_id": row["trigger_id"], "what": what})
            _log.warning("option_lane_scenario_mismatch session=%s trigger=%s scenario=%s symbol=%s side=%s read_at=%s %s",
                         session, row["trigger_id"], row["scenario"], row["symbol"], row["side"], row["read_at"],
                         "; ".join(what))
    checked = len(rows) + len(scenario_rows)
    return {"checked": checked, "agreed": checked - len(mismatches), "mismatches": mismatches}


def stored_five_minute(data_dir: Path | None = None) -> list:
    """NIFTY's 5-minute bars as the replay builds them: the cache's 1-minute bars resampled (lane_matrix.label_regimes)."""
    from backtest.core import data_root, load_config
    from backtest.core.data import Cache, resample
    config = load_config()
    root = Path(data_dir) if data_dir is not None else data_root(config)
    if root is None:
        raise FileNotFoundError("no replay data root (config/backtest.yaml data.roots)")
    benchmark = (config.get("stats") or {}).get("regime_benchmark", "NIFTY 50")
    return resample(Cache(Path(root), config).bars("minute", benchmark), 5)


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--session", required=True, help="trading session (YYYY-MM-DD)")
    parser.add_argument("--ideas-db", help="the ideas store (default: the live one, read-only)")
    parser.add_argument("--data-dir", help="the backtest data root (default: config/backtest.yaml)")
    args = parser.parse_args(argv)
    from backtest.core.regime_report import lane_regime_bars
    from backtest.tools.fetch_session_options import LIVE_DB
    from shared.session import IST
    from ideas.ideas.store import IdeaStore
    from shared.contracts.batch_result import report
    from ideas.ideas.option_lane.scenarios import registry
    from shared.contracts.ideas_params import load_params
    session = date.fromisoformat(args.session).isoformat()
    store = IdeaStore(Path(args.ideas_db or LIVE_DB), "LIVE")
    rows, scenario_rows = judged(store, session), judged_scenarios(store, session)
    if not rows and not scenario_rows:
        report(0, 0, 0, detail=f"{session}: the regime router judged no lane trigger; nothing to compare")
        print(f"{session}: no lane trigger judged by the regime router")
        return 0
    total = len(rows) + len(scenario_rows)
    five = stored_five_minute(Path(args.data_dir) if args.data_dir else None)
    if not any(b.ts.astimezone(IST).date().isoformat() == session for b in five):
        line = f"{session}: the stored NIFTY bars do not hold this session; {total} trigger(s) not compared"
        _log.warning("option_lane_regime_check_no_bars session=%s triggers=%d", session, total)
        report(0, 0, total, detail=line)
        print(line, file=sys.stderr)
        return 1
    book = registry.load(load_params()) if scenario_rows else None
    result = check(session, rows, five, lane_regime_bars(), scenario_rows, book)
    line = (f"{session}: {result['checked']} lane trigger(s) judged by the regime router or a scenario, "
            f"{result['agreed']} agree with the replay, {len(result['mismatches'])} differ"
            + "".join(f"; {m['trigger_id']}: {', '.join(m['what'])}" for m in result["mismatches"]))
    report(result["agreed"], result["agreed"], result["checked"], detail=line)
    print(line, file=sys.stderr if result["mismatches"] else sys.stdout)
    return 1 if result["mismatches"] else 0


if __name__ == "__main__":
    sys.exit(run())
