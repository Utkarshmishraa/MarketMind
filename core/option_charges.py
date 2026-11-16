"""Option charges: the ONE formula for index/stock option broker + statutory charges (T-955, audit T-912 row 2).

Every core caller that turns option premium into rupees of charges calls THIS module: the risk budget and the
option guide (planning), the daily budget (one order), the paper ledger, session outcomes and the replay
labeller (:func:`costs_for`, here since T-1250), the signal-engine validation model and the Trade Tracker's
fills-based legs (``trades.fills_basis.charges``). No other module may compute option charges (guard:
``ideas/tests/test_t955_option_charges.py``).

Standalone on purpose (like shared/session.py): standard library and the shared parse-once cache (config_cache) only,
no imports from ideas, backtest, collector, trades or broker. ``load_costs`` is the one reader of config/costs.yaml
(T-1250: moved here from backtest.outcomes, so ideas and trades read it without importing the research code); the
formula works on that loaded dict;
the rates and their primary sources (NSE circulars FA73061 / FATAX73524, BSE notice 20240927-37, NSE stamp page,
SEBI Schedule III, zerodha.com/charges) are cited in costs.yaml itself.

Rules (one answer everywhere):
  * Exchange: exchange BFO/BSE, or no exchange and a SENSEX/BANKEX symbol (tradingsymbol or underlying), takes the
    costs.yaml ``bse_fo`` rate (SENSEX/BANKEX options 0.0325 %, SENSEX 50 and stock options 0.005 %); NFO/NSE or no
    exchange with any other symbol takes the NSE rate; any other exchange is UNAVAILABLE.
  * Missing config: any rate the formula needs that is absent or not a number gives ``None`` (UNAVAILABLE), never 0
    and never the NSE rate in place of the BSE one.
  * Rounding: contract-note style, each part rounded to paise (``rounding.decimals``, default 2) and the total is the
    sum of the rounded parts, so a breakdown always adds up to its total.
  * Charges are charges only. The modelled slippage (a labelled addition; real fills already contain the spread) has
    its own ONE helper here too, ``slippage_per_unit`` (T-1614): half the quoted spread per side, else the measured
    friction table (T-3132, ``friction_for``; a config without the table flag: its fallback percent of premium, which is
    how paper sessions before the table stay as they were stored), never less than one tick of THE CONTRACT (its own Kite
    tick_size when known: stock options on underlyings below Rs 250 tick at 0.01 since 3 Nov 2025, NSE/FAOP/70382), else
    costs.yaml ``min_rupees_per_unit_per_side`` (0.05, the index / Rs 250+ stock option tick).
  * One net figure (T-3132): ``trade_net`` is the only rupees-and-R-after-costs of one option trade; each caller states
    which of its fills came from a quote.
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

CONFIG = Path(__file__).resolve().parent / "config"

BSE_PREFIXES = ("SENSEX", "BANKEX")   # BSE-only index derivatives (SENSEX 50 included): exchange BFO
UNAVAILABLE = None
PARTS = ("brokerage", "stt", "exchange", "ipft", "sebi", "stamp_duty", "gst")


def load_costs(path: Path | None = None) -> dict[str, Any]:
    """config/costs.yaml with its ``config_version`` (content hash). T-2258 / T-2244: read every call (an edit applies on
    the next call) but parsed once per file content (config_cache, an own copy per caller): the Tracker's positions read
    parsed it once per leg (~6 ms each) and its tick check twice per tick."""
    from config_cache import parse_yaml
    source = Path(path or CONFIG / "costs.yaml")
    raw = source.read_bytes()
    cfg = parse_yaml(raw, str(source)) or {}
    cfg["config_version"] = sha256(raw).hexdigest()[:12]
    return cfg


PAPER_COSTS = CONFIG / "paper_ledger.yaml"


def paper_cost_bases(path: Path | None = None) -> list[dict]:
    """T-1593 / T-2735: the paper ledger's dated slippage bases (config/paper_ledger.yaml ``cost_bases``), oldest
    first. The ONE reader of that file: the paper ledger picks the base of a trade's session
    (``ideas.paper_ledger.cost_base``) and the backtest labels every trade with the newest (:func:`backtest_costs`). A
    malformed file raises (callers label the rows COSTS_UNAVAILABLE, never a guess)."""
    from config_cache import parse_yaml
    from datetime import date
    source = Path(path or PAPER_COSTS)
    data = parse_yaml(source.read_bytes(), str(source)) or {}
    return sorted((_paper_base(b, date) for b in data["cost_bases"]), key=lambda b: b["from_session"])


def _paper_base(raw: dict, date_type) -> dict:
    """One dated base: its fallback percent, or (T-3132) ``friction_table: true``, the measured table instead."""
    table = raw.get("friction_table") is True
    return {"version": str(raw["version"]), "from_session": date_type.fromisoformat(str(raw["from_session"])),
            "friction_table": table, "stop_exit": raw.get("stop_exit") is True,   # T-3369: the measured stop exit
            "execution_excess": raw.get("execution_excess") is True,   # T-3370: the owner's measured market-order excess
            # T-3370 (b, c): from paper_costs/4 the paper ledger also prices option-sell and cash-equity rows after costs
            # and settles an index option held into its expiry at the final settlement price
            "option_sell": raw.get("option_sell") is True, "equity": raw.get("equity") is True,
            "expiry_settlement": raw.get("expiry_settlement") is True,
            "fallback_pct_of_premium_per_side": None if table else float(raw["fallback_pct_of_premium_per_side"])}


def costs_on_base(costs: dict, base: dict | None) -> dict:
    """``costs`` under one paper cost base. None (a session before the first base, paper_costs/1): costs.yaml's own
    fallback percent. A percent base: that percent. A friction-table base: the measured table. The ONE place a base is
    applied, so a session keeps its stored basis whichever screen prices it (finding 6: old sessions are never rewritten)."""
    slip = dict((costs or {}).get("slippage") or {})
    slip["stop_exit"] = bool(base is not None and base.get("stop_exit"))   # T-3369: from paper_costs/4 on
    slip["execution_excess"] = bool(base is not None and base.get("execution_excess"))   # T-3370: from paper_costs/4 on
    if base is not None and base.get("friction_table"):
        slip["friction_table"] = True
    else:
        slip["friction_table"] = False
        if base is not None:
            slip["fallback_pct_of_premium_per_side"] = base["fallback_pct_of_premium_per_side"]
    return {**(costs or {}), "slippage": slip}


def backtest_costs(costs: dict, path: Path | None = None) -> dict:
    """T-2735 / T-3132: the costs the backtest labels trades with: costs.yaml under the paper ledger's NEWEST cost base, so
    the backtest and the paper ledger charge ONE thing (from paper_costs/3 the measured friction table: NIFTY and
    BANKNIFTY apart from FINNIFTY, MIDCPNIFTY and stocks). The newest base applies to every replayed date, which is a
    stated limit: it is the only measured spread we have, a few weeks of 2026, not a spread of those years (the paper
    ledger dates its bases only so past paper P&L is never rewritten). ``slippage_source`` names the base and the
    data. Without a base, costs.yaml's own settings stand (labelled)."""
    bases = paper_cost_bases(path)
    if not bases:
        return {**costs, "slippage": dict(costs.get("slippage") or {}),
                "slippage_source": "costs.yaml slippage.fallback_pct_of_premium_per_side"}
    newest = bases[-1]
    out = costs_on_base(costs, newest)
    out["slippage_source"] = (f"paper_ledger.yaml {newest['version']} ({friction_source()})" if newest["friction_table"]
                              else (f"paper_ledger.yaml {newest['version']} "
                                    f"({newest['fallback_pct_of_premium_per_side']:g} % of premium per side)"))
    return out


def _rate(cfg: dict, block: str, key: str) -> float | None:
    raw = (cfg.get(block) or {}).get(key) if isinstance(cfg.get(block), dict) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return None
    return float(raw)


def _real(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def venue(exchange: str | None = None, symbol: str | None = None) -> str | None:
    """'BSE', 'NSE' or None (unknown exchange) for an option or future order."""
    ex, sym = str(exchange or "").strip().upper(), str(symbol or "").strip().upper()
    if ex in ("BFO", "BSE") or (not ex and sym.startswith(BSE_PREFIXES)):
        return "BSE"
    if ex in ("", "NFO", "NSE"):
        return "NSE"
    return None


def txn_pct(costs: dict | None, exchange: str | None = None, symbol: str | None = None,
            kind: str = "OPTION") -> float | None:
    """Exchange transaction charge in percent of turnover (premium for options) for one OPTION or FUTURE order.

    BSE: costs.yaml ``bse_fo`` (options: SENSEX/BANKEX vs SENSEX 50 and stock options; futures: futures_txn_pct).
    NSE options: ``exchange.nse_txn_pct_of_premium``; NSE futures: ``futures.nse_txn_pct``. None when unknown."""
    if not isinstance(costs, dict) or not costs:
        return None
    where = venue(exchange, symbol)
    sym = str(symbol or "").strip().upper()
    if where == "BSE":
        if kind == "FUTURE":
            return _rate(costs, "bse_fo", "futures_txn_pct")
        if (sym.startswith("SENSEX") and not sym.startswith("SENSEX50")) or sym.startswith("BANKEX"):
            return _rate(costs, "bse_fo", "sensex_bankex_options_txn_pct_of_premium")
        return _rate(costs, "bse_fo", "other_options_txn_pct_of_premium")
    if where == "NSE":
        return _rate(costs, "futures", "nse_txn_pct") if kind == "FUTURE" else \
            _rate(costs, "exchange", "nse_txn_pct_of_premium")
    return None


SCENARIO_CURRENT = "SCENARIO_CURRENT_FEES"


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in (over or {}).items():
        out[key] = _merge(base.get(key) or {}, value) if isinstance(value, dict) and isinstance(base.get(key), dict) \
            else value
    return out


def schedule_for(costs: dict | None, trade_date) -> tuple[dict | None, dict]:
    """T-1157: the fee schedule valid on ``trade_date`` (a ``datetime.date``, the IST trade date).

    costs.yaml ``schedules``: ``current`` (id, effective_from) is the top-level rates; ``history`` lists earlier
    schedules (id, effective_from, until exclusive, ``overrides`` of the changed rates, primary ``sources``). A date in
    a documented window gets that window's rates (DATED); a date on or after ``current.effective_from`` gets the current
    rates (DATED); an earlier date with no documented schedule gets the current rates labelled SCENARIO_CURRENT_FEES,
    never presented as historical. A config without ``schedules`` is returned as is (UNDATED).
    Returns (costs to price with, {"id", "basis"})."""
    if not isinstance(costs, dict) or not costs:
        return costs, {"id": None, "basis": "UNAVAILABLE"}
    sched = costs.get("schedules") if isinstance(costs.get("schedules"), dict) else None
    current = (sched or {}).get("current") or {}
    if sched is None or trade_date is None:
        return costs, {"id": current.get("id"), "basis": "UNDATED"}
    day = trade_date.isoformat() if hasattr(trade_date, "isoformat") else str(trade_date)
    if day >= str(current.get("effective_from") or ""):
        return costs, {"id": current.get("id"), "basis": "DATED"}
    for entry in sched.get("history") or []:
        if str(entry.get("effective_from")) <= day < str(entry.get("until")):
            return _merge(costs, entry.get("overrides") or {}), {"id": entry.get("id"), "basis": "DATED"}
    return costs, {"id": current.get("id"), "basis": SCENARIO_CURRENT}


SALE_TAX_KEYS = (("stt",), ("futures", "stt_sell_pct"))   # the sell-side tax: charged on the sale, at the sale's date


def schedule_for_trade(costs: dict | None, entry_date, exit_date) -> tuple[dict | None, dict]:
    """T-3145 (no assumed values): a round trip's fees. Every rate is the entry date's schedule (``schedule_for``),
    except the securities transaction tax, which is levied on the SALE at the rate of the day it is executed
    (NSE/FATAX/73524: the new rates apply to "transactions executed on the Exchange on or after April 1, 2026"), so a
    trade open across a rate change pays the sale-date STT. ``exit_date`` None: the entry schedule alone. The returned
    info adds ``sale_id`` (the sale date's schedule) when it differs from the entry's."""
    dated, info = schedule_for(costs, entry_date)
    if exit_date is None or not isinstance(dated, dict):
        return dated, info
    sale, sale_info = schedule_for(costs, exit_date)
    if not isinstance(sale, dict) or sale_info.get("id") == info.get("id"):
        return dated, info
    out = dict(dated)
    for path in SALE_TAX_KEYS:
        if len(path) == 1 and isinstance(sale.get(path[0]), dict):
            out[path[0]] = dict(sale[path[0]])
        elif len(path) == 2 and isinstance(sale.get(path[0]), dict) and path[1] in sale[path[0]]:
            out[path[0]] = {**(out.get(path[0]) or {}), path[1]: sale[path[0]][path[1]]}
    return out, {**info, "sale_id": sale_info.get("id"), "sale_basis": sale_info.get("basis")}


def decimals(costs: dict | None) -> int:
    raw = ((costs or {}).get("rounding") or {}).get("decimals") if isinstance((costs or {}).get("rounding"), dict) else None
    return int(raw) if _real(raw) else 2


def charges(buy_value: float, sell_value: float, costs: dict | None, orders: int,
            exchange: str | None = None, symbol: str | None = None) -> dict | None:
    """Broker + statutory charges of option orders with total BUY turnover ``buy_value`` and SELL turnover
    ``sell_value`` (premium x quantity, rupees) over ``orders`` executed orders.

    Brokerage per executed order; STT on the sell side; exchange charge (venue rate), IPFT and SEBI fee on both
    sides; stamp duty on the buy side; GST on ``gst.applies_to`` (default brokerage, exchange, SEBI, IPFT).
    Returns {part: rupees (rounded), "total": sum of rounded parts, "venue": "NSE"|"BSE", "txn_pct": rate} or None
    (UNAVAILABLE) when a rate is missing, the exchange is unknown or an input is not a number."""
    if not isinstance(costs, dict) or not costs:
        return None
    if not (_real(buy_value) and _real(sell_value) and _real(orders)) or buy_value < 0 or sell_value < 0 or orders < 0:
        return None
    txn = txn_pct(costs, exchange, symbol, "OPTION")
    per_order = _rate(costs, "brokerage", "per_executed_order_rupees")
    stt_pct = _rate(costs, "stt", "sell_side_pct_of_premium")
    ipft_cr = _rate(costs, "exchange", "ipft_rupees_per_crore")
    sebi_cr = _rate(costs, "sebi", "turnover_fee_rupees_per_crore")
    stamp_pct = _rate(costs, "stamp_duty", "buy_side_pct")
    gst_pct = _rate(costs, "gst", "pct")
    if None in (txn, per_order, ipft_cr, sebi_cr, gst_pct):
        return None
    if (stt_pct is None and sell_value > 0) or (stamp_pct is None and buy_value > 0):
        return None                      # a side's own statutory rate is needed only when that side trades
    stt_pct, stamp_pct = stt_pct or 0.0, stamp_pct or 0.0
    turnover = buy_value + sell_value
    raw = {"brokerage": per_order * orders, "stt": sell_value * stt_pct / 100.0,
           "exchange": turnover * txn / 100.0, "ipft": turnover * ipft_cr / 1e7, "sebi": turnover * sebi_cr / 1e7,
           "stamp_duty": buy_value * stamp_pct / 100.0}
    applies = (costs.get("gst") or {}).get("applies_to") or ["brokerage", "exchange", "sebi", "ipft"]
    try:
        raw["gst"] = sum(raw[k] for k in applies) * gst_pct / 100.0
    except KeyError:
        return None
    d = decimals(costs)
    parts = {k: round(raw[k], d) for k in PARTS}
    return {**parts, "total": round(sum(parts.values()), d), "venue": venue(exchange, symbol), "txn_pct": txn}


def round_trip(entry: float, exit_price: float, quantity: float, costs: dict | None, exchange: str | None = None,
               symbol: str | None = None) -> float | None:
    """Total charges in rupees of buying ``quantity`` at ``entry`` and selling at ``exit_price`` (premium per unit),
    over ``brokerage.orders_per_round_trip`` orders. A leg sold first uses the same arithmetic. None: UNAVAILABLE."""
    orders = _rate(costs or {}, "brokerage", "orders_per_round_trip")
    if orders is None or not (_real(entry) and _real(exit_price) and _real(quantity)) or quantity < 0:
        return None
    out = charges(max(entry, 0.0) * quantity, max(exit_price, 0.0) * quantity, costs, int(orders), exchange, symbol)
    return None if out is None else out["total"]


def one_order(price: float, quantity: float, costs: dict | None, side: str, exchange: str | None = None,
              symbol: str | None = None) -> float | None:
    """Total charges of ONE executed order of ``quantity`` at ``price`` on ``side`` (BUY: stamp; SELL: STT)."""
    if not (_real(price) and _real(quantity)) or price < 0 or quantity <= 0 or side not in ("BUY", "SELL"):
        return None
    value = price * quantity
    out = charges(value if side == "BUY" else 0.0, value if side == "SELL" else 0.0, costs, 1, exchange, symbol)
    return None if out is None else out["total"]


# -- T-3357: the ONE futures / cash-equity charges formula (moved from trades.fills_basis._nse_tariff) -----------------
TARIFF_BLOCKS = {"FUTURE": "futures", "MIS": "equity_intraday", "CNC": "equity_delivery"}


def tariff_block(kind: str | None, product: str | None) -> str | None:
    """costs.yaml block of a FUTURE leg (any product) or an EQUITY leg (MIS intraday, CNC delivery); None otherwise."""
    if kind == "FUTURE":
        return "futures"
    if kind == "EQUITY":
        return TARIFF_BLOCKS.get(str(product or "").upper()) if str(product or "").upper() in ("MIS", "CNC") else None
    return None


def tariff_charges(kind: str | None, product: str | None, buy_value: float, sell_value: float,
                   order_values: list[float] | None, costs: dict | None, exchange: str | None = None,
                   symbol: str | None = None) -> dict | None:
    """Broker + statutory charges of FUTURE or cash-EQUITY orders (BUY turnover ``buy_value``, SELL turnover
    ``sell_value``, one brokerage per value in ``order_values``) from the costs.yaml ``futures`` / ``equity_intraday`` /
    ``equity_delivery`` block, each part rounded like a contract note. Pass the costs of the trade date
    (``schedule_for`` / ``schedule_for_trade``): the futures STT is dated there.

    A futures leg's exchange charge is the venue's (``txn_pct``: NSE ``futures.nse_txn_pct``, BSE ``bse_fo``); an
    unknown venue is None, never the NSE rate. Cash equity is priced at the NSE rate (core trades NSE cash only).
    A rate the formula needs that is missing is None (UNAVAILABLE), never 0 (T-3357: the old copy read it as 0). Only
    the parts a segment does not charge at all may be absent: buy-side STT (futures), IPFT (inside the equity NSE
    charge) and the DP charge (futures). Returns {segment, part: rupees..., "total"} or None."""
    block = tariff_block(kind, product)
    raw = (costs or {}).get(block) if block and isinstance(costs, dict) else None
    if not isinstance(raw, dict):
        return None
    if not (_real(buy_value) and _real(sell_value)) or buy_value < 0 or sell_value < 0 or not order_values \
            or not all(_real(v) and v >= 0 for v in order_values):
        return None
    brk = {"b": raw.get("brokerage")} if isinstance(raw.get("brokerage"), dict) else {"b": {}}
    pct, cap = _rate(brk, "b", "pct_per_order"), _rate(brk, "b", "cap_rupees_per_order")
    if kind == "FUTURE":
        txn = txn_pct(costs, exchange, symbol, "FUTURE")
        where = venue(exchange, symbol)
    else:
        txn, where = _rate(costs, block, "nse_txn_pct"), "NSE"
    stt_sell, stamp = _rate(costs, block, "stt_sell_pct"), _rate(costs, block, "stamp_buy_pct")
    sebi_cr, gst_pct = _rate(costs, block, "sebi_rupees_per_crore"), _rate(costs, block, "gst_pct")
    if None in (pct, cap, txn, sebi_cr, gst_pct):
        return None
    if (stt_sell is None and sell_value > 0) or (stamp is None and buy_value > 0):
        return None
    optional = {k: (_rate(costs, block, k) or 0.0) if k in raw else 0.0
                for k in ("stt_buy_pct", "ipft_rupees_per_crore", "dp_rupees_per_sell")}
    if any(k in raw and _rate(costs, block, k) is None for k in optional):
        return None                      # present but not a number: unknown, not 0
    turnover = buy_value + sell_value
    brokerage = sum(min(v * pct / 100.0, cap) for v in order_values)
    parts = {"brokerage": brokerage,
             "stt": sell_value * (stt_sell or 0.0) / 100.0 + buy_value * optional["stt_buy_pct"] / 100.0,
             "exchange": turnover * txn / 100.0, "sebi": turnover * sebi_cr / 1e7,
             "ipft": turnover * optional["ipft_rupees_per_crore"] / 1e7,
             "stamp_duty": buy_value * (stamp or 0.0) / 100.0}
    parts["gst"] = (parts["brokerage"] + parts["exchange"] + parts["sebi"] + parts["ipft"]) * gst_pct / 100.0
    parts["dp"] = optional["dp_rupees_per_sell"] if sell_value and optional["dp_rupees_per_sell"] else 0.0
    d = decimals(costs)
    rounded = {k: round(v, d) for k, v in parts.items()}
    segment = ("BSE_FO_FUTURES" if where == "BSE" else "FUTURES") if kind == "FUTURE" else block.upper()
    return {"segment": segment, **rounded, "total": round(sum(rounded.values()), d)}


# -- T-3385: THE round trip of a futures or cash-equity trade on one block (the backtest, research tools, the stock card) --
BLOCK_TARIFF = {"futures": ("FUTURE", None), "equity_intraday": ("EQUITY", "MIS"), "equity_delivery": ("EQUITY", "CNC")}


def tariff_round_trip(entry: float, exit_price: float, quantity: float, side: str, block: dict | None, name: str,
                      *, exchange: str | None = None, symbol: str | None = None) -> dict | None:
    """One round trip of ``quantity`` units on the costs.yaml block ``name`` (futures / equity_intraday /
    equity_delivery) with the rates ``block`` (a dated block of :func:`schedule_for` where the rates are dated): BUY
    buys at ``entry`` and sells at ``exit_price``, SELL sells first and buys back. The charges are :func:`tariff_charges`
    (one brokerage per side's order); on top, the block's ``slippage_pct_per_side`` % of each side's value (cash equity,
    an UNCALIBRATED fallback). The futures block has no slippage line: its slippage is 0, said in ``slippage_basis``.
    None when a rate the formula needs is missing (UNAVAILABLE, never 0): the copies this replaced read it as 0."""
    if name not in BLOCK_TARIFF or not isinstance(block, dict) or side not in ("BUY", "SELL") \
            or not all(_real(v) for v in (entry, exit_price, quantity)):
        return None
    kind, product = BLOCK_TARIFF[name]
    open_v, close_v = entry * quantity, exit_price * quantity
    buy, sell = (open_v, close_v) if side == "BUY" else (close_v, open_v)
    parts = tariff_charges(kind, product, buy, sell, [buy, sell], {name: block}, exchange, symbol)
    if parts is None:
        return None
    if "slippage_pct_per_side" in block:
        pct = _rate({"b": block}, "b", "slippage_pct_per_side")
        if pct is None:
            return None
        slippage, basis = round((buy + sell) * pct / 100.0, 2), f"costs.yaml {name}.slippage_pct_per_side {pct:g} %"
    elif kind == "FUTURE":
        slippage, basis = 0.0, "none: costs.yaml futures has no slippage line"
    else:
        return None
    return {**parts, "quantity": quantity, "buy_value": round(buy, 2), "sell_value": round(sell, 2),
            "slippage": slippage, "slippage_basis": basis, "statutory_and_broker": parts["total"],
            "total": round(parts["total"] + slippage, 2)}


def slippage_floor(costs: dict | None, tick: float | None = None) -> float | None:
    """T-1614: the per-unit, per-side slippage floor: one tick of the contract. ``tick`` = the contract's own tick_size
    (Kite instrument master) when known and positive; else costs.yaml ``slippage.min_rupees_per_unit_per_side``
    (0.05). NSE/FAOP/70382 (23 Sep 2025, "Revision in tick size of Stock Options in F&O Segment",
    https://nsearchives.nseindia.com/content/circulars/FAOP70382.pdf, retrieved 2026-10-24): stock options on
    underlyings below Rs 250 tick at 0.01 from 3 Nov 2025, reviewed monthly on the month's last trading day, so the
    instrument master's tick, not the live underlying price, is the contract's tick. None: UNAVAILABLE."""
    if _real(tick) and tick > 0:
        return float(tick)
    slip = (costs or {}).get("slippage") if isinstance((costs or {}).get("slippage"), dict) else {}
    return _rate({"s": slip}, "s", "min_rupees_per_unit_per_side")


# -- T-3132: the measured friction table (config/friction_table.json, built by backtest.tools.friction_table) ----------
FRICTION = CONFIG / "friction_table.json"
INDEX_CLASSES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX", "NIFTYNXT50")
UNMEASURED = "UNMEASURED"
_friction_held: dict[str, tuple[tuple[int, int], dict]] = {}


def load_friction(path: Path | None = None) -> dict | None:
    """The table, parsed once per file state; None when the file is missing or unreadable (a slippage asked of it is then
    UNAVAILABLE, never a guess)."""
    source = Path(path or FRICTION)
    try:
        stat = source.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        held = _friction_held.get(str(source))
        if held is not None and held[0] == stamp:
            return held[1]
        table = json.loads(source.read_bytes())
    except (OSError, ValueError):
        return None
    _friction_held[str(source)] = (stamp, table)
    return table


def friction_source(table: dict | None = None) -> str:
    """The table's own words for a label: where its numbers come from and how far they go."""
    table = table or load_friction()
    return f"friction table {table['version']}: {table['label']}" if table else "friction table unavailable"


def option_class(symbol: str | None) -> str:
    """The table's class of a tradingsymbol or underlying: the index by name, anything else STOCK. NIFTY's derivatives share
    the prefix with NIFTYNXT50, so the longest name wins."""
    name = str(symbol or "").strip().upper().replace(" ", "")
    if not name:
        return UNMEASURED
    if name in ("NIFTY50", "NIFTYBANK"):
        return "NIFTY" if name == "NIFTY50" else "BANKNIFTY"
    for root in sorted(INDEX_CLASSES, key=len, reverse=True):
        if name.startswith(root):
            return root
    return "STOCK"


def moneyness_band(option_type: str | None, strike, spot) -> str | None:
    """The table's moneyness band of a contract at ``spot``; None when a figure is missing (the lookup then widens)."""
    kind = str(option_type or "").upper()
    if kind not in ("CE", "PE") or not _real(strike) or not _real(spot) or spot <= 0:
        return None
    otm = (strike - spot) / spot * 100 if kind == "CE" else (spot - strike) / spot * 100
    if otm < -1:
        return "ITM>1%"
    return "ATM+-1%" if otm <= 1 else "OTM1-3%" if otm <= 3 else "OTM3-7%" if otm <= 7 else "OTM>7%"


def premium_band(premium: float, table: dict) -> str:
    for ceiling, label in table["premium_bands"]:
        if ceiling is None or premium < ceiling:
            return label
    raise ValueError("premium bands end without an open top")


def time_band(at, table: dict) -> str | None:
    """The table's time-of-day band of ``at`` (aware datetime or ISO text, IST); None when unknown or outside them."""
    if isinstance(at, str):
        try:
            at = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(at, datetime) or at.tzinfo is None:
        return None
    from quote_tape import IST   # the zone home this module may read (standard library only): the table's bands are IST
    local = at.astimezone(IST)
    minute = local.hour * 60 + local.minute
    return next((label for start, end, label in table["time_bands"] if start <= minute < end), None)


def friction_for(symbol: str | None, premium: float, at=None, moneyness: str | None = None,
                 table: dict | None = None) -> dict | None:
    """The measured half-spread of one unquoted side: the narrowest cell of class x moneyness x time x premium band that
    holds the table's minimum sample, else the stated wider cell (no time, then no moneyness, then the class alone).
    {pct: mean % of mid, median, p90, n, sessions, cell, asked, sparse, source}. ``sparse``: even the class alone is
    below the minimum, and it is used because nothing narrower or better exists. None: a class with no quotes at all
    (no symbol) or no table, and the caller's costs are then UNAVAILABLE. An index the quotes do not hold (SENSEX, BANKEX,
    NIFTYNXT50) reads the file's stated ``unmeasured_falls_to`` class and says so (``unmeasured_class``, ``sparse``)."""
    table = table or load_friction()
    if table is None or not _real(premium) or premium <= 0:
        return None
    named = option_class(symbol)
    cls = named if named in table["classes"] else table["unmeasured_falls_to"].get(named)
    if cls is None:
        return None
    measured = _cell_lookup(cls, premium, at, moneyness, table)
    return measured if cls == named else {**measured, "sparse": True, "unmeasured_class": named}


def class_half_spread(symbol: str | None, table: dict | None = None) -> float | None:
    """T-3153: the measured mean half-spread (% of mid) of the symbol's own class, the same figure for every contract of that
    class. None: no table, or a class with no quotes of its own (a stated stand-in is not a measurement of it)."""
    table = table or load_friction()
    named = option_class(symbol)
    if table is None or named not in table["classes"]:
        return None
    return float(table["cells"][f"{named}|*|*|*"][2])


def _cell_lookup(cls: str, premium: float, at, moneyness: str | None, table: dict) -> dict:
    band, when = premium_band(premium, table), time_band(at, table)
    money = moneyness or "*"
    asked = f"{cls}|{money}|{when or '*'}|{band}"
    cells, least_n, least_sessions = table["cells"], table["min_n"], table["min_sessions"]
    for key in (asked, f"{cls}|{money}|*|{band}", f"{cls}|*|{when or '*'}|{band}", f"{cls}|*|*|{band}"):
        cell = cells.get(key)
        if cell and cell[0] >= least_n and cell[1] >= least_sessions:
            return _cell(key, cell, asked, False, table)
    key = f"{cls}|*|*|*"
    cell = cells[key]
    return _cell(key, cell, asked, cell[0] < least_n or cell[1] < least_sessions, table)


def _cell(key: str, cell: list, asked: str, sparse: bool, table: dict) -> dict:
    n, sessions, mean, median, p90 = cell
    return {"pct": mean, "median": median, "p90": p90, "n": n, "sessions": sessions, "cell": key, "asked": asked,
            "wider": key != asked, "sparse": sparse, "source": table["classes"][key.split("|")[0]]["source"],
            "table": table["version"]}


def slippage_per_unit(price: float, spread: float | None, costs: dict | None, tick: float | None = None,
                      symbol: str | None = None, at=None) -> float | None:
    """T-1614 / T-3132: the ONE modelled slippage of one side, rupees per unit: half the quoted ``spread`` when known (and
    ``use_half_spread_when_quoted``), else the measured table for this class, time and premium when the config
    says ``friction_table`` (``friction_for``), else ``fallback_pct_of_premium_per_side`` % of ``price``; never less
    than ``slippage_floor``. None (UNAVAILABLE, never 0) when the floor, the cell or the needed rate is missing."""
    floor = slippage_floor(costs, tick)
    if floor is None or not _real(price):
        return None
    slip = (costs or {}).get("slippage") if isinstance((costs or {}).get("slippage"), dict) else {}
    if _real(spread) and spread >= 0 and slip.get("use_half_spread_when_quoted", True):
        return max(float(spread) / 2.0, floor)
    if slip.get("friction_table"):
        cell = friction_for(symbol, price, at)
        return None if cell is None else max(float(price) * cell["pct"] / 100.0, floor)
    pct = _rate({"s": slip}, "s", "fallback_pct_of_premium_per_side")
    return None if pct is None else max(float(price) * pct / 100.0, floor)


def _slippage_basis(price: float, spread, costs: dict | None, symbol, at) -> dict:
    """Where one side's slippage came from, for the label (a quoted side says so; a table side names its cell)."""
    slip = (costs or {}).get("slippage") if isinstance((costs or {}).get("slippage"), dict) else {}
    if _real(spread) and spread >= 0 and slip.get("use_half_spread_when_quoted", True):
        return {"basis": "QUOTED"}
    if slip.get("friction_table"):
        cell = friction_for(symbol, price, at)
        return {"basis": UNMEASURED} if cell is None else {"basis": "FRICTION_TABLE", **cell}
    return {"basis": "FALLBACK_PCT"}


# -- T-3369 (board review 12 Nov 2026, risk-costs F2): what an exit AT A STOP costs, measured ----------------------------
def execution_excess_pct(is_index: bool, table: dict | None = None) -> float:
    """The friction table's measured excess of the owner's real orders over the quoted half-spread, % of premium per
    side (``execution_excess``: index MARKET orders, stock LIMIT orders), only for a group the table says it ``charged``
    and never below 0. The one reader (the research tools read it here too)."""
    table = table or load_friction() or {}
    excess = table.get("execution_excess") or {}
    group = "INDEX|MARKET" if is_index else "STOCK|LIMIT"
    if group not in (excess.get("charged") or ()):
        return 0.0
    value = ((excess.get("groups") or {}).get(group) or {}).get("excess_mean")
    return max(float(value), 0.0) if _real(value) else 0.0


def stop_overrun(costs: dict | None, kind: str = "STOP_HIT") -> dict | None:
    """costs.yaml ``stop_exit.overrun_r.<kind>`` (mean, max, n: R beyond the stop level, measured), with the block's
    status and source; None (UNAVAILABLE) when the block, the kind or its mean is missing."""
    block = (costs or {}).get("stop_exit")
    row = ((block or {}).get("overrun_r") or {}).get(kind) if isinstance(block, dict) else None
    if not isinstance(row, dict) or not _real(row.get("mean")) or row["mean"] < 0:
        return None
    return {**row, "kind": kind, "status": block.get("status"), "source": block.get("source")}


def stop_exit_per_unit(price: float, half_spread: float | None, risk_per_unit: float | None, costs: dict | None,
                       symbol: str | None = None, kind: str = "STOP_HIT") -> dict | None:
    """The exit side of a stop, rupees per unit: the larger of the side's modelled half-spread (``half_spread``, from
    :func:`slippage_per_unit`) and the measured mean overrun beyond the level (``stop_overrun`` R x ``risk_per_unit``,
    the trade's initial risk in premium: the overrun was measured from the first recorded bid at or below the level,
    so it already holds the spread; no double count), plus the measured execution excess of a real index market order
    (an SL-M exit) on ``price``. {per_unit, overrun_per_unit, excess_per_unit, basis}; None when the overrun or a
    needed input is unknown (UNAVAILABLE, never 0)."""
    over = stop_overrun(costs, kind)
    if over is None or not _real(price) or not _real(half_spread) or not _real(risk_per_unit):
        return None
    overrun = float(over["mean"]) * abs(float(risk_per_unit))
    pct = execution_excess_pct(option_class(symbol) not in ("STOCK", UNMEASURED))
    excess = float(price) * pct / 100.0
    basis = (f"stop exit: the larger of the half-spread and the measured mean overrun {over['mean']:g} R "
             f"({kind}, n {over.get('n')}, worst {over.get('max')} R; {over.get('status') or 'status unknown'})")
    if excess:
        basis += f", plus the measured index market-order excess {pct:g} % of premium"
    return {"per_unit": max(float(half_spread), overrun) + excess, "overrun_per_unit": round(overrun, 4),
            "excess_per_unit": round(excess, 4), "basis": basis}


def _slippage_per_unit(price: float, spread: float | None, cfg: dict, tick: float | None = None, symbol=None,
                       at=None) -> float | None:
    """T-1614: the one helper slippage_per_unit (at least one tick of the contract). A costs config without a slippage
    block (the stock-horizon labeller passes {}) adds no slippage, as before; its charges are UNAVAILABLE anyway (costs_for
    total None, T-955). T-3132: a side the friction table does not measure stays None, so the total is UNAVAILABLE."""
    per_unit = slippage_per_unit(price, spread, cfg, tick, symbol, at)
    if per_unit is None and ((cfg or {}).get("slippage") or {}).get("friction_table"):
        return None
    return 0.0 if per_unit is None else per_unit


def _excess_pct(costs_cfg: dict | None, symbol: str | None) -> float:
    """T-3370 (board review 12 Nov 2026, risk-costs F3): the owner's real index MARKET orders cost the measured excess
    over the quoted half-spread (friction_table.json execution_excess) on top of the spread, on every side priced as a
    market order, when the config's slippage block says ``execution_excess`` (paper_costs/4 on, the backtest); a stop
    exit priced by stop_exit_per_unit already holds it (no double count). Stock LIMIT orders are not charged (the table
    says so: unfilled limits are missing, a favourably selected figure). 0.0 when off."""
    if not ((costs_cfg or {}).get("slippage") or {}).get("execution_excess"):
        return 0.0
    return execution_excess_pct(option_class(symbol) not in ("STOCK", UNMEASURED))


def costs_for(entry: float, exit: float, lot_size: int, lots: int, costs_cfg: dict, spread=None,
              exchange: str | None = None, symbol: str | None = None, *, at_entry=None, at_exit=None,
              stop_exit: str | None = None, risk: float | None = None, side: str = "BUY") -> dict:
    """Round-trip cost breakdown (rupees) for buying ``lots`` lots at ``entry`` and selling at ``exit``.

    T-1250: moved here from backtest.outcomes. Charges come from the one formula :func:`charges` (T-955): exchange-aware (``exchange`` BFO, or a
    SENSEX/BANKEX ``symbol``, takes the BSE rate), contract-note rounding, and a missing rate gives
    ``statutory_and_broker`` and ``total`` None (UNAVAILABLE, never 0). Slippage is added on top here.
    ``spread`` is the quoted bid-ask spread in premium points: a number (same at both sides), a dict
    ``{"entry": x, "exit": y}``, or ``None`` (the measured table or the config's fallback). A side the table does not
    measure gives ``total`` None too: unmeasured is never priced as nothing. ``at_entry`` and ``at_exit`` narrow the table's
    cell by time of day; ``slippage_sides`` says what each side read. T-3369: ``stop_exit`` (STOP_HIT or TRAILING_STOP_HIT, shared.contracts.event_kinds) says the
    exit is a stop; when the config's slippage block says ``stop_exit`` (paper cost base paper_costs/4 on, the backtest)
    and the exit side is unquoted, that side is :func:`stop_exit_per_unit` on ``risk`` (premium per unit to the initial
    stop); unknown is UNAVAILABLE (``total`` None).
    T-3370 (b): ``side`` SELL is an option WRITTEN at ``entry`` and bought back at ``exit``: the sale (STT) is the entry,
    the purchase (stamp duty) the exit; the slippage arithmetic per side is the same.
    """
    qty = int(lot_size) * int(lots)
    buy_value, sell_value = (exit * qty, entry * qty) if side == "SELL" else (entry * qty, exit * qty)
    orders = ((costs_cfg or {}).get("brokerage") or {}).get("orders_per_round_trip")
    parts = (charges(buy_value, sell_value, costs_cfg, int(orders), exchange, symbol)
             if isinstance(orders, (int, float)) and not isinstance(orders, bool) else None)
    if isinstance(spread, dict):
        s_entry, s_exit = spread.get("entry"), spread.get("exit")
    else:
        s_entry = s_exit = spread
    places = decimals(costs_cfg)
    sides = (_slippage_per_unit(entry, s_entry, costs_cfg, None, symbol, at_entry),
             _slippage_per_unit(exit, s_exit, costs_cfg, None, symbol, at_exit))
    basis = {"entry": _slippage_basis(entry, s_entry, costs_cfg, symbol, at_entry),
             "exit": _slippage_basis(exit, s_exit, costs_cfg, symbol, at_exit)}
    if stop_exit and s_exit is None and ((costs_cfg or {}).get("slippage") or {}).get("stop_exit"):
        at_stop = (stop_exit_per_unit(exit, sides[1], risk, costs_cfg, symbol, stop_exit)
                   if sides[1] is not None else None)
        sides = (sides[0], None if at_stop is None else at_stop["per_unit"])
        basis["exit"] = {**basis["exit"], "stop_exit": None if at_stop is None else at_stop["basis"]}
    else:
        at_stop = None
    pct = _excess_pct(costs_cfg, symbol)
    if pct:
        add = (entry * pct / 100.0, 0.0 if at_stop is not None else exit * pct / 100.0)
        sides = tuple(None if s is None else s + a for s, a in zip(sides, add))
        for name, a in zip(("entry", "exit"), add):
            if a:
                basis[name] = {**basis[name], "execution_excess_pct": pct}
    slippage = round(sum(side or 0.0 for side in sides) * qty, places)
    table_side = any(b["basis"] == "FRICTION_TABLE" for b in basis.values())
    out = {"quantity": qty, "buy_value": round(buy_value, places), "sell_value": round(sell_value, places),
           **{k: (parts or {}).get(k) for k in PARTS}, "slippage": slippage,
           "slippage_basis": "friction_table" if table_side else "half_spread" if spread is not None else "fallback_pct",
           "slippage_sides": basis, "venue": (parts or {}).get("venue")}
    out["statutory_and_broker"] = parts["total"] if parts else None
    out["total"] = round(parts["total"] + slippage, places) if parts and None not in sides else None
    return out


def trade_net(entry: float, exit_price: float, lot_size: int, costs: dict, *, risk: float | None = None,
              entry_quoted: bool = False, exit_quoted: bool = False, exchange: str | None = None,
              symbol: str | None = None, at_entry=None, at_exit=None, stop_exit: str | None = None,
              side: str = "BUY") -> dict:
    """T-3132 (finding 5): THE net of one option trade of 1 lot (T-3370: ``side`` SELL = written, then bought back): every screen that shows an after-costs figure calls
    this, so one trade on the same fills shows one figure. ``entry_quoted`` / ``exit_quoted``: that fill already crossed
    a recorded quote, so only the per-unit floor is added (no double count of the spread); an unquoted side pays the
    slippage of ``costs``. ``risk``: premium per unit from entry to the initial stop, for ``net_r``. Figures that cannot
    be computed are None, never 0."""
    qty = int(lot_size)
    gross = round((-1 if side == "SELL" else 1) * (exit_price - entry) * qty, 2)
    spread = {"entry": 0.0 if entry_quoted else None, "exit": 0.0 if exit_quoted else None}
    out = costs_for(entry, exit_price, qty, 1, costs, spread, exchange, symbol, at_entry=at_entry, at_exit=at_exit,
                    stop_exit=stop_exit, risk=risk, side=side)   # T-3369: an unquoted stop exit pays its measured overrun
    total = out["total"]
    if total is None:
        return {"gross_rupees": gross, "charges": None, "slippage": None, "costs_rupees": None, "net_rupees": None,
                "net_r": None, "slippage_sides": out["slippage_sides"]}
    net = round(gross - float(total), 2)
    return {"gross_rupees": gross, "charges": out["statutory_and_broker"], "slippage": out["slippage"],
            "costs_rupees": round(float(total), 2), "net_rupees": net,
            "net_r": round(net / (risk * qty), 4) if risk and qty else None, "slippage_sides": out["slippage_sides"]}


def settlement_net(entry: float, settle_price: float, lot_size: int, costs: dict, *, side: str = "BUY",
                   exercise_stt: float | None = 0.0, risk: float | None = None, entry_quoted: bool = False,
                   exchange: str | None = None, symbol: str | None = None, at_entry=None) -> dict:
    """T-3370 (c): the net of 1 lot of an option HELD INTO its expiry and settled in cash at ``settle_price`` (its
    intrinsic value at the final settlement price; 0 when it expires worthless). Only the entry was a traded order: its
    charges (:func:`charges`, one order; a bought option pays stamp duty, a written one the sale STT) and its slippage
    (the per-side arithmetic of :func:`costs_for`). The settlement is no order: no brokerage, exchange or SEBI charge
    and no slippage; a bought option exercised in the money pays ``exercise_stt`` (fo_settlement.exercise_stt: costs.yaml
    stt.exercised_pct_of_intrinsic of the expiry day on intrinsic x quantity; NSE/FATAX/73524 rate, payable by the
    purchaser; NSE/FATAX/41919 value = settlement price minus strike). ``exercise_stt`` None (rate unknown) or a missing
    rate gives ``net_rupees`` None, never 0."""
    qty = int(lot_size)
    gross = round((-1 if side == "SELL" else 1) * (settle_price - entry) * qty, 2)
    value = entry * qty
    parts = charges(0.0 if side == "SELL" else value, value if side == "SELL" else 0.0, costs, 1, exchange, symbol)
    per_unit = _slippage_per_unit(entry, 0.0 if entry_quoted else None, costs, None, symbol, at_entry)
    out = {"gross_rupees": gross, "charges": None, "slippage": None, "exercise_stt": exercise_stt,
           "costs_rupees": None, "net_rupees": None, "net_r": None}
    if parts is None or per_unit is None or exercise_stt is None:
        return out
    slippage = round((per_unit + entry * _excess_pct(costs, symbol) / 100.0) * qty, decimals(costs))
    total = round(parts["total"] + slippage + float(exercise_stt), 2)
    net = round(gross - total, 2)
    return {**out, "charges": parts["total"], "slippage": slippage, "costs_rupees": total, "net_rupees": net,
            "net_r": round(net / (risk * qty), 4) if risk and qty else None}
