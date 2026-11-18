"""T-1228 confirmed-break entries (REPLAY ONLY, report only: nothing here changes a live rule, idea or database; Kite is
never contacted).

Hypothesis (an external service's stated practice, unverified): wait until a level 'breaks and sustains' (an hourly
close beyond it), prefer levels where the daily 100 / 200 EMA sit, and never chase a premium far above the suggested
entry. The live staged engine enters when the premium trades through the IDEA entry after the underlying broke its
previous-day high (CE) / low (PE) on 1-minute bars (ideas/ideas/staged.py).

Pre-registered variants (fixed 25 Oct 2026 before any result was computed; IDEA-time stop and targets of the live
engine, live exits; the multiples marked are descriptive, "to calibrate", not cited):

    B0  live entry (immediate, at the IDEA entry when the premium trades through it)
    H1  hourly-close confirmation: an hourly candle (anchored at the F&O open, 09:15-10:15, ...) closed beyond the
        broken level by the activation -> the live trade; otherwise enter at the premium close of the first later
        hour that closes beyond it (before 15:15), stop / targets unchanged; never confirmed -> no trade
    H2  H1, skipped when the confirmation premium is more than 5 % above the IDEA entry (no chasing)
    H3  H1 with a 10 % cap
    H4  H1 with a 20 % cap
    E1  B0 only where the daily EMA100 or EMA200 (closes up to the previous session) is within 0.5 ATR of the level
    E2  B0 only where neither is (the complement of E1)

Candidates: target_exit_study extract (with the level and hourly closes, T-1228), both layers, never mixed. Daily EMAs:
the backtest cache's daily bars (MIA_BACKTEST_DATA_DIR, read only). Scoring: backtest.tools.study_common
(development only, held-out counted not run, paired differences vs B0 with Holm-adjusted p, walk-forward windows,
and the B0 result of the trades each variant skips).

    python -m backtest.tools.confirmed_break_study cand_real.jsonl.gz cand_model.jsonl.gz --markdown out.md --json out.json
"""
from __future__ import annotations

import argparse
import functools
import json
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from backtest.tools import study_common
from backtest.tools.target_exit_study import session_exit, study_config, trade_row

CONFLUENCE_ATR = 0.5     # to calibrate: "where the daily EMAs sit" read as within this many ATR of the level
EMA_SPANS = (100, 200)
VARIANTS: dict[str, dict] = {
    "B0 live entry": {},
    "H1 hourly-close confirmation": {"confirm": True},
    "H2 H1 + skip if > 5 % above entry": {"confirm": True, "cap": 0.05},
    "H3 H1 + skip if > 10 % above entry": {"confirm": True, "cap": 0.10},
    "H4 H1 + skip if > 20 % above entry": {"confirm": True, "cap": 0.20},
    "E1 EMA100/200 within 0.5 ATR of the level": {"ema": True},
    "E2 no EMA100/200 near the level": {"ema": False},
}


@functools.lru_cache(maxsize=None)
def _daily(symbol: str) -> tuple:
    from backtest.core import data_root, load_config
    from backtest.core.data import Cache, nse_symbol
    config = load_config()
    cache = Cache(Path(data_root(config)), config)
    return tuple((b.session, b.close) for b in cache.daily(nse_symbol(symbol, config)))


def near_ema(c) -> bool | str:
    from shared.contracts.indicators import ema   # the one indicator implementation (owners.yaml indicators)
    closes = [close for session, close in _daily(c.symbol) if session < c.session]
    values = [ema(closes, span)[-1] if closes else None for span in EMA_SPANS]
    if any(v is None for v in values):
        return f"fewer than {max(EMA_SPANS)} daily bars"
    return min(abs(v - c.level) for v in values) <= CONFLUENCE_ATR * c.atr


def confirmed(c):
    """The candidate as entered under H1, or a skip reason. Live trade when an hour closed beyond the level by the
    activation; otherwise the first later hour that closes beyond it (entry = the premium close at that hour end)."""
    beyond = (lambda x: x > c.level) if c.contract.option_type == "CE" else (lambda x: x < c.level)
    end = datetime.combine(c.session, session_exit(c.session), c.activated_at.tzinfo)   # the candidate's own IST stamps; T-4121: the day's INDEX.close
    if any(at <= c.activated_at and beyond(close) for at, close in c.hours):
        return c
    at = next((at for at, close in c.hours if c.activated_at < at <= end and beyond(close)), None)
    if at is None:
        return "never confirmed by an hourly close"
    before = [b for b in c.premium if b.ts + timedelta(minutes=1) <= at]
    after = [b for b in c.premium if b.ts >= at]
    if not before or not after:
        return "no premium at the confirmation"
    return replace(c, entry=before[-1].close, activated_at=at, premium=after)


def variant_functions(params: dict, costs_cfg: dict) -> dict:
    def make(spec: dict):
        def fn(c):
            if not c.premium:
                return "no premium path"
            if c.level is None or not c.hours:
                return "no level / hourly closes"
            trade = c
            if "ema" in spec:
                got = near_ema(c)
                if isinstance(got, str):
                    return got
                if got is not spec["ema"]:
                    return "EMA confluence filter"
            if spec.get("confirm"):
                trade = confirmed(c)
                if isinstance(trade, str):
                    return trade
                if spec.get("cap") is not None and trade.entry > c.entry * (1 + spec["cap"]) + 1e-9:
                    return f"premium more than {spec['cap'] * 100:.0f} % above the entry"
            if not trade.stop < trade.entry < trade.targets[0]:
                return "entry outside stop..T1"
            return trade_row(trade, trade.stop, list(trade.targets), {"manage": "live"}, params, costs_cfg)
        return fn
    return {name: make(spec) for name, spec in VARIANTS.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("candidates", type=Path, nargs="+")
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    params, costs_cfg, config_version = study_config()
    report = {"ticket": "T-1228", "config_version": config_version, "costs_version": costs_cfg["config_version"],
              "variants": VARIANTS, "confluence_atr": CONFLUENCE_ATR, "layers": {}}
    md = []
    for path in args.candidates:
        result = study_common.run_layer(path, variant_functions(params, costs_cfg))
        report["layers"][result["layer"]] = result
        md.append(study_common.markdown(result))
    text = "\n\n".join(md)
    print(text)
    if args.markdown:
        args.markdown.write_text(text + "\n", encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
