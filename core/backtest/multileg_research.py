"""T-3529: the runner of the multi-leg strategy research (backtest.core.multileg). RESEARCH ONLY: no Kite call, no
idea, no alert, no order; nothing here is read by the live pipeline.

It wires the stored backtest data into ``multileg.research``:

* signals: each library row named in config/multileg_research.yaml ``signals.rows`` run through the library's own path
  (``research_rules.development_input``: development bars only, a bar at or past the holdout start refused) and its
  own detector; the primary reading's events with an entry session;
* catalogue of a session: the NFO snapshot in force at that open (``engine.listed_at_open``), else the backtest's
  MODELLED contract grid of that day (``engine.modelled_contracts``: NSE strike interval and dated lot of that day);
* path: the underlying's stored 5-minute bars, first and last bar of each session, cut before the research embargo
  (``index_study_common.research_embargo_from``): no embargo or holdout session is ever read;
* modelled IV: ``engine.modelled_iv`` on closes before the session; real candles: ``Cache.option_minutes``.

Output under the replay data root: ``backtest/multileg_research/latest.json``; each research row is one try in the
runtime trial ledger per research version.

    python -m backtest.multileg_research check     # validate the config, pre-registration and signal rows (no data read)
    python -m backtest.multileg_research run [--signal FLAG_POLE]
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from bisect import bisect_left
from datetime import date
from pathlib import Path

from backtest.core import multileg

_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup
OUT = Path("backtest") / "multileg_research"


class World:
    """The stored data one research run reads (read only)."""

    def __init__(self, data, embargo_from: str) -> None:
        from backtest.core.engine import Context
        self.data, self.cache = data, data.cache
        self.ctx = Context(data.config, data.cache)
        self.rate, self.minutes, self.costs = self.ctx.rate, 5, self.ctx.costs
        self.embargo_from = embargo_from
        self._paths: dict[str, dict] = {}
        self._closes: dict[str, dict] = {}
        self.friction = None

    def _symbol(self, underlying: str) -> str:
        from shared.contracts.kite_names import INDEX_SPOT_NAMES
        return INDEX_SPOT_NAMES[underlying]

    def _sessions(self, underlying: str) -> dict:
        if underlying not in self._paths:
            from backtest.core.data import by_session
            bars = by_session(self.cache.bars("5minute", self._symbol(underlying)))
            self._paths[underlying] = {d: rows for d, rows in bars.items() if rows and d.isoformat() < self.embargo_from}
        return self._paths[underlying]

    def sessions(self, underlying: str) -> list[str]:
        return [d.isoformat() for d in self._sessions(underlying)]

    def _day_closes(self, underlying: str) -> dict:
        """T-3550: session -> the index's stored day close (its closing value, the final settlement price basis)."""
        if underlying not in self._closes:
            self._closes[underlying] = {b.session: float(b.close) for b in self.cache.daily(self._symbol(underlying))}
        return self._closes[underlying]

    def path(self, underlying: str, entry_day: date) -> list:
        held, closes = self._sessions(underlying), self._day_closes(underlying)
        return [multileg.Mark(d, rows[0], rows[-1], closes.get(d)) for d, rows in sorted(held.items()) if d >= entry_day]

    def vol(self, underlying: str, session: date):
        from backtest.core.engine import iv_inputs, modelled_iv
        daily = self.cache.daily(self._symbol(underlying))
        before = daily[:bisect_left([b.session for b in daily], session)]
        market, vix = iv_inputs(self.ctx, session)
        got = modelled_iv(before, market, vix, self.ctx.model)
        return got[0] if got else None

    def catalogue(self, underlying: str, session: date) -> list:
        from backtest.core import engine
        listed = engine.listed_at_open(self.ctx, underlying, session)
        if listed:
            return listed
        daily = self.cache.daily(self._symbol(underlying))
        k = bisect_left([b.session for b in daily], session)
        if not k:
            return []
        spot = daily[k - 1].close
        step, _ = engine.strike_step(underlying, session, spot, spot, self.ctx.model, listed=[])
        today = (self.cache.contracts() or {}).get(underlying) or []
        lot = today[0].lot_size if today else None   # T-3607: None = left the catalogue; only a dated lot then
        return engine.modelled_contracts(underlying, session, spot, step, self.ctx.model,
                                         engine.lot_reader(underlying, session, self.ctx.model, lot))

    def real_bars(self, contract) -> list:
        return self.cache.option_minutes(contract.tradingsymbol)


def signal_events(row: dict, data, underlyings: list[str]) -> list[dict]:
    """The library row's primary-reading events with an entry session, on development bars only."""
    from backtest import research_rules as rr
    out = []
    for u in row["universe"]:
        if u not in underlyings:
            continue
        for symbol in data.symbols(u):
            inp = rr.development_input(row, data, symbol)
            for ev in rr.run_events(row, [inp]):
                if ev["reading"] == rr.PRIMARY and ev["entry_day"]:
                    out.append({"underlying": u, "side": ev["side"], "entry_day": ev["entry_day"], "line": ev["line"]})
    return out


def run(root: Path, only: str | None = None) -> dict:
    from backtest import research_rules as rr
    from backtest import trial_ledger
    from backtest.tools.index_study_common import research_embargo_from
    from shared.contracts.session_date import ist_today
    cfg_bytes = multileg.CONFIG.read_bytes()
    cfg = multileg.load_config()
    registry = {r["name"]: r for r in rr.load_registry()["rules"]}
    rows = [registry[name] for name in cfg["signals"]["rows"] if only in (None, name)]
    data = rr.Data.load(root)
    world = World(data, research_embargo_from(data.holdout_from))
    signals = {row["name"]: signal_events(row, data, cfg["unit"]["underlyings"]) for row in rows}
    version = multileg.version(cfg_bytes, {row["name"]: rr.rule_version(row) for row in rows})
    body = multileg.research(cfg, signals, world, data.windows)
    today = ist_today().isoformat()
    added = trial_ledger.register(multileg.trial_rows(cfg, version, today), trial_ledger.ledger_path(root))
    body.update({"version": version, "evaluated_at": today, "holdout_from": data.holdout_from,
                 "embargo_from": world.embargo_from, "tries_added": added})
    out = Path(root) / OUT / "latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(body, indent=1, default=str), encoding="utf-8", newline="\n")
    _log.info("multileg_research rows=%d version=%s tries_added=%d", len(body["rows"]), version, added)
    return body


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; run() and multileg carry the logic
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    r = sub.add_parser("run")
    r.add_argument("--signal")
    args = parser.parse_args(argv)
    cfg = multileg.load_config()
    if args.cmd == "check":
        from backtest import research_rules as rr
        names = {row["name"] for row in rr.load_registry()["rules"]}
        missing = [s for s in cfg["signals"]["rows"] if s not in names]
        if missing or not multileg.PREREGISTRATION.is_file():
            print(f"missing signal rows {missing} or pre-registration {multileg.PREREGISTRATION.name}", file=sys.stderr)
            return 1
        for row in multileg.registered_rows(cfg):
            print(f"{row['name']} (control {row['control']}): {row['status']}")
        return 0
    from backtest.core import data_root, load_config
    root = data_root(load_config())
    if root is None:
        print("no replay data root found", file=sys.stderr)
        return 2
    body = run(root, args.signal)
    print(f"multi-leg research: {len(body['rows'])} rows, {len(body['controls'])} controls, version {body['version']}, "
          f"{body['tries_added']} tries added", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
