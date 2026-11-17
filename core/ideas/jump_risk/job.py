"""After-close job ``jump_risk`` (config/batches.yaml; jobs container, in the after-close chain): per index and per F&O
stock with enough stored day bars, the measured jump figures (backtest.quant.jump_risk.measure) and, for the names of
config/jump_risk.yaml model_fit_symbols only, the Merton P law (MODELLED), into jobs-state ``jump_risk.sqlite3``.

Data: only what is stored. The names are the indices and F&O stocks of the ideas day store's newest session (the
tomorrow watchlist's universe rule); each name's bars are the backtest's 10-year day store joined with the ideas day
store's later sessions (holding_review.bars_reader). No Kite call, no web fetch, never an alert, a gate or an order.
Exit 0 with a stored run; 2 = config unreadable, idea database missing, or no stored day bars at all.

    python -m ideas.jump_risk.job --session YYYY-MM-DD     # one run (default: today IST)
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from config_cache import load_yaml

from ideas.jump_risk.store import JumpRiskStore

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

CONFIG = Path(__file__).resolve().parents[2] / "config" / "jump_risk.yaml"
EXIT_CONFIG = 2
REQUIRED = ("window_sessions", "min_returns", "jump_k_sd", "rv_sessions", "model_fit_symbols")


class ConfigError(ValueError):
    """jump_risk.yaml is missing or lacks a value the job needs (never a guessed default)."""


def load_config(path: Path | str | None = None) -> dict:
    try:
        block = (load_yaml(path or CONFIG) or {}).get("jump_risk")
    except OSError as exc:
        raise ConfigError(f"config/jump_risk.yaml unreadable ({type(exc).__name__})") from exc
    if not isinstance(block, dict) or any(k not in block for k in REQUIRED):
        raise ConfigError("config/jump_risk.yaml lacks the jump_risk block or one of " + ", ".join(REQUIRED))
    return block


def bar_dicts(bars: Iterable) -> list[dict]:
    """shared.contracts.bar.Bar rows as the dicts backtest.quant reads (session, open, close)."""
    return [{"session": b.session.isoformat(), "open": b.open, "close": b.close} for b in bars]


def build(names: list[tuple[str, str, str]], bars_of: Callable[[str], tuple[list, str]], cfg: dict) -> list[dict]:
    """One row per (key, display symbol, segment): measured figures always, the model only for model_fit_symbols."""
    from backtest.quant import jump_risk as jr
    fit_for = {str(s).upper() for s in cfg.get("model_fit_symbols") or []}
    rows = []
    for key, symbol, segment in names:
        try:
            bars, source = bars_of(key)
        except Exception:  # noqa: BLE001 - one unreadable series: that name says so, the run goes on
            _log.warning("jump_risk_bars_unreadable symbol=%s", key, exc_info=True)
            bars, source = [], "unreadable"
        series = bar_dicts(bars)
        measured = jr.measure(series, window=int(cfg["window_sessions"]), k=float(cfg["jump_k_sd"]),
                              rv_sessions=int(cfg["rv_sessions"]), min_returns=int(cfg["min_returns"]))
        model = jr.merton_p(series) if symbol.upper() in fit_for and measured.get("state") == "OK" else None
        rows.append({"symbol": symbol, "segment": segment, "source": source, "measured": measured, "model": model})
    return rows


def universe(store) -> list[tuple[str, str, str]]:
    """(day-store key, symbol on screen, INDEX | STOCK) of the indices and F&O stocks stored on the newest session."""
    from ideas.tomorrow_watchlist import _stored_keys, fno_names, universe as watch_universe
    from ideas.tomorrow_watchlist_read import KEY_TO_ROOT
    session = store.last_daily_session("NIFTY_50")
    if session is None:
        return []
    out = []
    for key in watch_universe(_stored_keys(store, session), fno_names()):
        root = KEY_TO_ROOT.get(key)
        out.append((key, root or key, "INDEX" if root else "STOCK"))
    return out


def long_name(key: str) -> str:
    """The backtest day store's name of a day-store key: an index under its spot name (NIFTY_50 -> "NIFTY 50")."""
    from ideas.tomorrow_watchlist_read import KEY_TO_ROOT
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    root = KEY_TO_ROOT.get(key)
    return INDEX_SPOT_NAMES.get(root, key) if root else key


def run(session: str, now: datetime, store, cfg: dict, out: JumpRiskStore, bars_of=None) -> dict:
    from ideas.holding_review import bars_reader
    names = universe(store)
    if not names:
        return {"state": "NO_BARS", "names": 0}
    rows = build(names, bars_of or bars_reader(store, long_name), cfg)
    settings = {k: cfg[k] for k in REQUIRED}
    notes = ["Measured from stored day bars; settings UNCALIBRATED (config/jump_risk.yaml).",
             "The Merton model is fitted only where the pricing review of 17 Nov 2026 found it stable "
             f"({', '.join(cfg['model_fit_symbols']) or 'none'})."]
    out.put_run(session=session, built_at=now.isoformat(timespec="seconds"), rows=rows, settings=settings, notes=notes)
    measured = sum(1 for r in rows if r["measured"].get("state") == "OK")
    return {"state": "OK", "names": len(rows), "measured": measured, "not_enough": len(rows) - measured}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ideas.jump_risk.job")
    ap.add_argument("--session", default=None, help="IST session date YYYY-MM-DD (default: today IST)")
    args = ap.parse_args(argv)
    from ideas import clock as clk
    from ideas.clock import IST
    from ideas.config import trading_db_path
    from ideas.ideas.store import IdeaStore
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"Jump risk: {exc}", file=sys.stderr, flush=True)
        return EXIT_CONFIG
    if not cfg.get("enabled", True):
        print("Jump risk: switched off (config/jump_risk.yaml enabled: false)", flush=True)
        return 0
    db = trading_db_path()
    if not db.is_file():
        print(f"Jump risk: idea database not found: {db}", file=sys.stderr, flush=True)
        return EXIT_CONFIG
    now = clk.now()
    session = args.session or now.astimezone(IST).date().isoformat()
    result = run(session, now, IdeaStore(db, "LIVE"), cfg, JumpRiskStore())
    if result["state"] == "NO_BARS":
        print("Jump risk: no stored day bars (the ideas day store has no NIFTY 50 session yet)", file=sys.stderr, flush=True)
        return EXIT_CONFIG
    detail = (f"Jump risk {session}: {result['names']} names, {result['measured']} measured, "
              f"{result['not_enough']} with not enough day bars")
    from shared.contracts.batch_result import report
    report(result["names"], detail=detail)
    print(detail, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
