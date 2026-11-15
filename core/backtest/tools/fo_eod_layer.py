"""T-3238: the REAL_OPTION_EOD layer. The MODELLED layer's day-horizon option trades (a family held overnight, label horizon
``<n>_SESSIONS`` with n > 1, horizon complete) re-priced on REAL NSE daily F&O prices of the SAME contract the rule picked
(underlying, expiry, strike, CE / PE) from the F&O end-of-day store (``backtest.tools.fo_bhavcopy``, T-3449). RESEARCH, a
measurement: no setting changes, no Kite call, no idea, no alert, no order. Labelled ``LABEL``: NSE daily close, not intraday fills.

Fills, from daily data only (no look-ahead: the signal is known by the entry session's close, and every exit is a later price):
  entry          the entry session's option CLOSE (the bhavcopy close; the contract must have traded that day);
  NEXT_OPEN      exit at the next session's option OPEN (buy at close, sell at the next open: the ticket's test);
  HORIZON_CLOSE  exit at the CLOSE of the trade's own horizon end session (the MODELLED row's ``horizon_end``).
A price missing, zero or on a day nobody traded the contract is NOT_EVALUATED with its reason (never a stale price as a fill).
Costs: ``option_charges.trade_net`` on ``backtest_costs`` (the backtest's measured slippage base, ``slippage_source``), the round
trip's dated fee schedule (``schedule_for_trade``), for the row's own quantity.

Development span only (``index_study_common.research_split`` over the store's dates): entry AND exit sessions are development, and
every store read is cut before the embargo start in the query, so no embargo or holdout price is ever read.

Per FAMILY|SIDE row (the key the proof rule and the T-3365 haircut use) and exit rule: n, sessions, mean real net, the MODELLED
rows' own mean net, and, when the engine's model is given (``model``: the MODELLED premium of a contract at an instant,
``fo_model_check.engine_model``), the same fills priced by the model and the per-trade gap model - real with its session-bootstrap
95 % interval: the modelled-premium haircut measured on real daily closes, set beside the pooled figure of backtest.yaml
``modelled_premium_benchmark``. REAL_PRICES and MODELLED figures sit side by side, never pooled.

NSE terms (checked 15 Nov 2026, ``TERMS``): the store's files are NSE's public bhavcopy archives. NSE's pages refused an automated read
that day (timeouts); the search copy of NSE's copyright page says content may be viewed, printed and downloaded for personal,
non-commercial or educational purposes, unaltered and with the source acknowledged. So: personal research use only, the files and the
store are never redistributed or published, and every figure names NSE as its source. Coverage: the store holds 2018-01 onward
(2,196 files loaded 14 Nov 2026); 2016-2017 has no file in the inbox, so those years have no REAL_OPTION_EOD row (``coverage``).

    python -m backtest.tools.fo_eod_layer --trades <trades.jsonl[.gz]> [--db <store>] [--no-model] --out <file.json>

``--trades`` is the backtest's trades.jsonl or the T-3212 close-entry study's ``<work>/development/trades.jsonl``
(``close_entry_pullback_study.layer_row``: entry 15:15, out at the 3rd session's close, so HORIZON_CLOSE is its like-for-like exit;
``row_gap`` is the study's own MODELLED net minus the real net of the same contract, session-bootstrap 95 % interval).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from backtest.core import MODELLED, REAL_PRICES

LAYER = "REAL_OPTION_EOD"
LABEL = "NSE daily close, not intraday fills"
RULE_VERSION = "fo_eod_layer/1"
NEXT_OPEN, HORIZON_CLOSE = "NEXT_OPEN", "HORIZON_CLOSE"
EXIT_RULES = (NEXT_OPEN, HORIZON_CLOSE)
SAME_DAY = "SAME_DAY_PLAN_EXIT"
TERMS = {"checked": "2026-11-15",
         "pages": ["https://www.nseindia.com/nse-terms-of-use", "https://www.nseindia.com/static/nse-copyright"],
         "read": "both pages timed out on an automated read (15 Nov 2026); the copyright page's search copy: view, print and "
                 "download for personal, non-commercial or educational purpose, unaltered, source acknowledged",
         "use": "personal research only; no redistribution or publication of the files, the store or its prices"}
# Missing-price reasons (NOT_EVALUATED counts)
NOT_LISTED, NOT_TRADED, NO_NEXT_SESSION, EXPIRED, OUTSIDE_DEVELOPMENT, NO_COSTS = (
    "CONTRACT_NOT_IN_STORE", "NOT_TRADED_THAT_DAY", "NO_BHAVCOPY_FILE_THAT_DAY", "EXPIRED_BEFORE_EXIT", "OUTSIDE_DEVELOPMENT",
    "COSTS_UNAVAILABLE")
Price = dict      # {"open", "close", "contracts"} of one contract on one trade date
ModelPrice = Callable[[dict, str, datetime, str], "float | None"]   # (row, trade date, instant, "open"/"close") -> modelled premium


def day_horizon(row: dict) -> bool:
    """A MODELLED trade held past its entry session: a label horizon of more than one session, horizon complete, a net."""
    return (row.get("layer") == MODELLED and row.get("label_horizon") not in (None, SAME_DAY)
            and int(row.get("horizon_sessions") or 1) > 1 and bool(row.get("horizon_complete", True))
            and row.get("net_rupees") is not None and bool(row.get("horizon_end")))


def store_symbol(symbol: str) -> str:
    """The F&O store's symbol of a backtest underlying (NIFTY for "NIFTY 50", BANKNIFTY for "NIFTY BANK")."""
    from backtest.research_rules import fo_name
    return fo_name(symbol)


def contract_prices(store, symbol: str, expiry: str, strike: float, option_type: str, before: str) -> dict[str, Price]:
    """{trade date: price} of one contract on trade dates before ``before`` (the cut is in the query: nothing later is read)."""
    with store.connect() as conn:
        rows = conn.execute("SELECT trade_date, open, close, contracts FROM fo_eod WHERE symbol = ? AND expiry = ? AND option_type = ? "
                            "AND abs(strike - ?) < 0.001 AND trade_date < ? ORDER BY trade_date",
                            (symbol, expiry, option_type, float(strike), before)).fetchall()
    return {r[0]: {"open": r[1], "close": r[2], "contracts": r[3]} for r in rows}


def _traded(p: Price | None, field: str) -> float | None:
    if not p or not p.get("contracts") or not p.get(field) or float(p[field]) <= 0:
        return None
    return float(p[field])


def fills(row: dict, prices: dict[str, Price], next_session: Callable[[str], str], files: set[str]) -> dict[str, tuple | str]:
    """{exit rule: (entry date, entry price, exit date, exit price, exit field) or a NOT_EVALUATED reason} of one row. ``files``: the
    store's trade dates (a day with a file but no row of the contract: nobody traded or held it, the store keeps no dead row)."""
    entry_day, expiry = row["session"], row["expiry"]
    def missing(day: str) -> str:
        return NO_NEXT_SESSION if day not in files else NOT_TRADED if prices else NOT_LISTED

    entry = _traded(prices.get(entry_day), "close")
    if entry is None:
        return {rule: missing(entry_day) for rule in EXIT_RULES}
    out: dict[str, tuple | str] = {}
    for rule, day, field in ((NEXT_OPEN, next_session(entry_day), "open"), (HORIZON_CLOSE, row["horizon_end"], "close")):
        price = _traded(prices.get(day), field)
        out[rule] = (EXPIRED if day > expiry else (entry_day, entry, day, price, field) if price is not None else missing(day))
    return out


def net(entry: float, exit_price: float, row: dict, entry_day: str, exit_day: str, costs: dict,
        at_entry: datetime | None, at_exit: datetime | None) -> dict:
    """``option_charges.trade_net`` of the row's quantity on the dated fee schedule of the round trip."""
    import option_charges
    dated, _info = option_charges.schedule_for_trade(costs, date.fromisoformat(entry_day), date.fromisoformat(exit_day))
    name = str(row.get("contract") or "").split("~", 1)[0]
    return option_charges.trade_net(entry, exit_price, int(row["quantity"]), dated or costs, symbol=name or row.get("symbol"),
                                    at_entry=at_entry, at_exit=at_exit)


def build(rows: list[dict], store, costs: dict, *, development: set[str], cut: str, next_session: Callable[[str], str],
          files: set[str],
          instant: Callable[[dict, str, str], datetime | None] = lambda row, day, field: None,
          model: ModelPrice | None = None) -> dict:
    """The layer's rows and NOT_EVALUATED counts for the day-horizon MODELLED ``rows``. ``development``: the development sessions;
    ``cut``: the embargo start (no store read at or after it); ``instant``: (row, trade date, "open" / "close") -> the fill's time."""
    out, skipped, memo = [], defaultdict(int), {}
    for row in rows:
        if not day_horizon(row):
            continue
        if row["session"] not in development or row["horizon_end"] not in development:
            skipped[OUTSIDE_DEVELOPMENT] += 1
            continue
        key = (store_symbol(row["symbol"]), row["expiry"], float(row["strike"]), row["side"])
        if key not in memo:
            memo[key] = contract_prices(store, *key, before=cut)
        for rule, fill in fills(row, memo[key], next_session, files).items():
            if isinstance(fill, str):
                skipped[f"{rule}:{fill}"] += 1
                continue
            entry_day, entry, exit_day, exit_price, field = fill
            at_in, at_out = instant(row, entry_day, "close"), instant(row, exit_day, field)
            real = net(entry, exit_price, row, entry_day, exit_day, costs, at_in, at_out)
            if real["net_rupees"] is None:
                skipped[f"{rule}:{NO_COSTS}"] += 1
                continue
            item = {"layer": LAYER, "premium_basis": REAL_PRICES, "label": LABEL, "exit_rule": rule, "family": row["family"],
                    "side": row["side"], "symbol": row["symbol"], "contract": row.get("contract"), "expiry": row["expiry"],
                    "strike": row["strike"], "quantity": row["quantity"], "session": entry_day, "exit_session": exit_day,
                    "entry": entry, "exit": exit_price, "exit_field": field, "net_rupees": real["net_rupees"],
                    "gross_rupees": real["gross_rupees"], "costs_rupees": real["costs_rupees"],
                    "modelled_row_net_rupees": row["net_rupees"], "model_net_rupees": None, "gap_rupees": None}
            if model is not None and at_in is not None and at_out is not None:
                m_in, m_out = model(row, entry_day, at_in, "close"), model(row, exit_day, at_out, field)
                if m_in is not None and m_out is not None:
                    priced = net(m_in, m_out, row, entry_day, exit_day, costs, at_in, at_out)["net_rupees"]
                    if priced is not None:
                        item.update(model_entry=round(m_in, 2), model_exit=round(m_out, 2), model_net_rupees=priced,
                                    gap_rupees=round(priced - real["net_rupees"], 2))
            out.append(item)
    return {"rows": out, "not_evaluated": dict(sorted(skipped.items()))}


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def compare(layer_rows: list[dict], pooled_haircut: float | None) -> dict:
    """Per exit rule and FAMILY|SIDE: the real daily-close net beside the MODELLED rows' own net, and the model-minus-real gap on the
    same fills (session-bootstrap interval), against the pooled haircut. Never pooled across exit rules."""
    from backtest.tools.study_common import _paired_bootstrap
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in layer_rows:
        groups[(r["exit_rule"], f"{r['family']}|{r['side']}")].append(r)
        groups[(r["exit_rule"], "ALL")].append(r)
    out: dict[str, dict] = defaultdict(dict)
    for (rule, key), rows in sorted(groups.items()):
        by_session, real, row_gap = defaultdict(list), defaultdict(list), defaultdict(list)
        for r in rows:
            real[r["session"]].append(r["net_rupees"])
            row_gap[r["session"]].append(r["modelled_row_net_rupees"] - r["net_rupees"])
            if r["gap_rupees"] is not None:
                by_session[r["session"]].append(r["gap_rupees"])
        mean, ci, _p = _paired_bootstrap(by_session)
        _real, real_ci, _ = _paired_bootstrap(real)
        row_mean, row_ci, _ = _paired_bootstrap(row_gap)
        out[rule][key] = {"trades": len(rows), "sessions": len({r["session"] for r in rows}),
                          "real_eod_net_rs": _mean([r["net_rupees"] for r in rows]), "real_eod_net_ci95_rs": real_ci,
                          "modelled_row_net_rs": _mean([r["modelled_row_net_rupees"] for r in rows]),
                          "row_gap_model_minus_real_rs": row_mean, "row_gap_ci95_rs": row_ci,
                          "model_same_fills_net_rs": _mean([r["model_net_rupees"] for r in rows if r["model_net_rupees"] is not None]),
                          "gap_model_minus_real_rs": mean, "gap_ci95_rs": ci, "gap_trades": sum(len(v) for v in by_session.values()),
                          "pooled_haircut_rs": pooled_haircut,
                          "gap_minus_pooled_rs": None if mean is None or pooled_haircut is None else round(mean - pooled_haircut, 2)}
    return dict(out)


def fingerprint(trades_digest: str, store_files: list[tuple], costs_version: str | None) -> str:
    """The layer's own input fingerprint: the trades file, the store files read (dates before the cut, sha256), costs and this rule."""
    payload = json.dumps({"trades": trades_digest, "files": store_files, "costs": costs_version, "rule": RULE_VERSION},
                         sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def coverage(store_dates: list[str], history_from: str) -> dict:
    """The store's span and every year from ``history_from`` with no file (2016-2017 today: no NSE file in the inbox)."""
    years = {d[:4] for d in store_dates}
    last = int(store_dates[-1][:4]) if store_dates else int(history_from[:4])
    missing = [str(y) for y in range(int(history_from[:4]), last + 1) if str(y) not in years]
    return {"first": store_dates[0] if store_dates else None, "last": store_dates[-1] if store_dates else None,
            "files": len(store_dates), "years_without_files": missing}


def _read(path: str) -> tuple[list[dict], str]:
    raw = Path(path).read_bytes()
    text = gzip.decompress(raw).decode("utf-8") if path.endswith(".gz") else raw.decode("utf-8")
    return [json.loads(line) for line in text.splitlines() if '"MODELLED"' in line], hashlib.sha256(raw).hexdigest()


def main(argv: list[str] | None = None) -> int:
    import shared.session
    from backtest.core import data_root, load_config
    from backtest.tools.fo_bhavcopy import Store, default_paths
    from backtest.tools.index_study_common import research_history_from, research_split
    from option_charges import backtest_costs, load_costs
    from shared.contracts.kite_names import option_is_index
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trades", required=True)
    parser.add_argument("--db", default=None)
    parser.add_argument("--no-model", action="store_true", help="real closes only (no daily cache for the model)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    config = load_config()
    store = Store(Path(args.db) if args.db else default_paths()[1])
    dates = store.dates()
    split = research_split(dates)
    cut = split["embargo_from"]
    rows, digest = _read(args.trades)
    costs = backtest_costs(load_costs())

    def next_session(day: str) -> str:
        return shared.session.next_session(date.fromisoformat(day)).isoformat()

    def instant(row: dict, day: str, field: str) -> datetime | None:
        d = date.fromisoformat(day)
        if field == "open":
            return shared.session.session_open_at(d, "FO", any_day=True)
        sched = shared.session.load()   # the contract's F&O close that day (an index option's earlier stop on its expiry day)
        close = sched.contract_close_time(d, date.fromisoformat(row["expiry"]), index=option_is_index(row["symbol"]), any_day=True)
        return None if close is None else sched.at(d, close)
    model = None
    if not args.no_model:
        root = data_root(config)
        if root is None:
            print(json.dumps({"error": "no backtest data root (MIA_BACKTEST_DATA_DIR) for the model; run with --no-model"}))
            return 1
        model = _model(root, config)
    result = build(rows, store, costs, development=set(split["development"]), cut=cut, next_session=next_session, files=set(dates),
                   instant=instant, model=model)
    pooled = (config.get("modelled_premium_benchmark") or {}).get("model_gain_rs_per_trade")
    report = {"layer": LAYER, "label": LABEL, "premium_basis": REAL_PRICES, "terms": TERMS, "rule": RULE_VERSION,
              "fingerprint": fingerprint(digest, store.files(cut), costs.get("config_version")),
              "slippage_source": costs.get("slippage_source"), "development": {"from": split["history_from"], "before": cut},
              "coverage": coverage(dates, research_history_from()), "not_evaluated": result["not_evaluated"],
              "by_family": compare(result["rows"], pooled)}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({"rows": len(result["rows"]), "fingerprint": report["fingerprint"], "out": args.out}))
    return 0 if result["rows"] else 1


def _model(root: Path, config: dict) -> ModelPrice:
    """The MODELLED layer's premium of the row's contract at an instant: ``fo_model_check.engine_model`` on the underlying's daily
    close of that trade date (the open for an open fill), years to the contract's expiry instant."""
    import shared.session
    from backtest.core.data import Cache, nse_symbol
    from backtest.tools.fo_model_check import engine_model
    from shared.contracts.kite_names import option_is_index
    cache = Cache(root, config)
    price, bars = engine_model(cache, config), {}

    def premium(row: dict, day: str, at: datetime, field: str) -> float | None:
        symbol = nse_symbol(row["symbol"], config)
        if symbol not in bars:
            bars[symbol] = {b.session.isoformat(): b for b in cache.daily(symbol)}
        bar = bars[symbol].get(day)
        if bar is None:
            return None
        spot = bar.open if field == "open" else bar.close
        expiry_at = shared.session.option_expiry_at(date.fromisoformat(row["expiry"]), index=option_is_index(row["symbol"]))
        years = max((expiry_at - at).total_seconds(), 0.0) / (365.0 * 86400.0)
        found = price({"symbol": row["symbol"], "trade_date": day, "spot": float(spot), "strike": float(row["strike"]),
                       "years": years, "option_type": row["side"]})
        return None if found is None else float(found[0])
    return premium


if __name__ == "__main__":
    raise SystemExit(main())
