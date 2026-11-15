"""The once-only confirmation of a pre-registered research search (T-3442 retune, T-3411 tuning): a row's pre-registered picks of its
selection result (development signals to SELECTION_END) re-read on the development sessions from OOS_FROM (2022-01-01) to the embargo, ONCE
per row. The READ event is written to the holdout ledger first (``holdout_once.record_read``, window ``<WINDOW>|<row>``) and a second
confirm of the row is refused; no pick, nothing read. The confirmation's tries go to the trial ledger. The research holdout is never read.
RESEARCH ONLY, NOT CERTIFIED: no Kite call, no idea, no alert, no order.

A search module passes its own ``Confirmation`` (window, pick rule, purpose, approval, output folder); its detector reads the picked lines
from ``params[CONFIRM_KEY]`` and then emits only those lines' primary readings from OOS_FROM.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from backtest import research_rules as rr
from backtest.tools.index_study_common import OOS_FROM

CONFIRM_KEY = "_confirm"          # params key the confirm run adds: the picked lines
CONFIRM_LAYER = "UNDERLYING_CONFIRMATION"


@dataclass(frozen=True)
class Confirmation:
    window: str        # holdout ledger window prefix, e.g. "T3442_CONFIRM"
    pick_rule: dict    # the pre-registration's "pick": top, min_n, confirmed_when
    purpose: str       # the ledger row's purpose (ticket + command)
    approval: str      # the owner instruction the read rests on
    folder: str        # results folder under the library's out dir
    module: str        # the registry's detector prefix of the search's rows


def picked(inp: rr.RuleInput) -> set | None:
    """The picked lines of a confirmation run, else None."""
    picks = (inp.params or {}).get(CONFIRM_KEY)
    return None if picks is None else set(picks)


def pick(lines: dict, rule: dict) -> list[str]:
    """The pre-registered picks of a row's selection result (``development.lines``): primary n >= min_n, mean > 0, every neighbour
    reading's mean > 0; the ``top`` by t."""
    top, min_n = int(rule["top"]), int(rule["min_n"])
    ranked = []
    for line, readings in (lines or {}).items():
        a = (readings.get(rr.PRIMARY) or {}).get("all") or {}
        others = [(v.get("all") or {}).get("mean") for k, v in readings.items() if k != rr.PRIMARY]
        if (a.get("n") or 0) < min_n or (a.get("mean") or 0) <= 0 or a.get("t") is None:
            continue
        if not others or any(m is None or m <= 0 for m in others):
            continue
        ranked.append((-float(a["t"]), line))
    return [line for _, line in sorted(ranked)[:top]]


def confirmed(line: dict, rule: dict) -> bool:
    a = (line or {}).get("all") or {}
    return (a.get("n") or 0) >= int(rule["min_n"]) and (a.get("mean") or 0) > 0 and (a.get("t") or 0) >= 2


def confirm(c: Confirmation, row: dict, data, costs: dict, selection: dict, session: date, out: Path, ledger: Path,
            holdout_ledger: Path | None = None) -> dict:
    """The row's picks on the confirmation span, once. The READ event is written first; a row already confirmed is refused."""
    from backtest import trial_ledger
    from backtest.core import holdout_once
    window = f"{c.window}|{row['name']}"
    if holdout_once.window_spent(window, OOS_FROM, holdout_ledger):
        reads = holdout_once.window_reads(window, OOS_FROM, holdout_ledger)
        return {"name": row["name"], "state": "REFUSED", "reason": holdout_once.spent_words(reads)}
    picks = pick(selection, c.pick_rule)
    if not picks:
        return {"name": row["name"], "state": "NO_PICK", "reason": "no selection line passed the pre-registered pick rule; nothing was read"}
    holdout_once.record_read(window, OOS_FROM, c.purpose, session.isoformat(), c.approval, f"{row['name']}: {', '.join(picks)}", holdout_ledger)
    run = {**row, "params": {**(row.get("params") or {}), CONFIRM_KEY: picks}}
    events = []
    for s in rr.rule_symbols(row, data):
        events += rr._members(data, s, rr.run_events(run, [rr.development_input(run, data, s)]))
    trades = [t for t in rr.priced(row, events, costs) if t["reading"] == rr.PRIMARY]
    market = rr.market_of([b for b in data.nifty_daily() if rr._iso(b) in data.development])
    lines = {line: rr.score([t for t in trades if t["line"] == line], None, market) for line in picks}
    trial_ledger.register([{**r, "source": "RESEARCH_RULE"} for r in trial_ledger.study_rows_for(
        row["ticket"], f"backtest.research_rules:{row['name']}", [CONFIRM_LAYER], session.isoformat(), rr.rule_version(row), row["name"],
        [f"{line} · {rr.PRIMARY}" for line in picks])], ledger)
    body = {"name": row["name"], "state": "OK", "status": rr.STATUS, "window": [OOS_FROM, max(data.development)], "picks": picks,
            "lines": lines, "confirmed": [line for line in picks if confirmed(lines[line], c.pick_rule)],
            "rule": c.pick_rule["confirmed_when"]}
    rr._write_json(out / c.folder / f"{row['name']}.json", body)
    return body


def cli(c: Confirmation, args: argparse.Namespace, registry: dict) -> int:  # pragma: no cover - process entry; confirm() carries the logic
    """``confirm --rule --session``: the row's newest scored selection result from the library's latest.json, then ``confirm``."""
    from backtest import trial_ledger
    from backtest.core import data_root, load_config
    from option_charges import load_costs
    root = data_root(load_config())
    if root is None:
        print("no replay data root found", file=sys.stderr)
        return 2
    row = next((r for r in registry["rules"] if r["name"] == args.rule), None)
    if row is None or not row["detector"].startswith(c.module + ":"):
        print(f"{args.rule}: not a row of {c.module}", file=sys.stderr)
        return 2
    out = rr.out_dir(root)
    latest = next((r for r in ((rr._read_json(out / "latest.json") or {}).get("rules") or []) if r.get("name") == args.rule), {})
    if latest.get("state") != "OK":
        print(f"{args.rule}: no scored selection result yet (state {latest.get('state')}); nothing was read", file=sys.stderr)
        return 3
    body = confirm(c, row, rr.Data.load(root), load_costs(), (latest.get("development") or {}).get("lines") or {}, args.session, out,
                   trial_ledger.ledger_path(root))
    print(json.dumps(body, default=str)[:4000])
    return 0 if body["state"] in ("OK", "NO_PICK") else 3


def parser(doc: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=doc.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    one = sub.add_parser("confirm")
    one.add_argument("--rule", required=True)
    one.add_argument("--session", required=True, type=date.fromisoformat)
    sub.add_parser("tries")
    return p
