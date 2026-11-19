"""Owner 16 Nov 2026 (Ideas redesign by alert kind): every Ideas row says which kind of idea it is, which side, what it
is about and the facts that kind's trader needs, worked out once here so the page stays a thin reader.

Kinds, in the page's order: Index options, Stock options, Stocks, Strategies and hedges (``KINDS``). Per row
(``classify``, called by ideas/desk_view.py on every row it builds; every key is new, so the rail and Home that read
the same view keep working):

* ``idea_kind``: index_options | stock_options | stocks | strategies (None: an alert or a row with no instrument of its
  own, shown under All only);
* ``side``: call | put (a bought call / put), buy (a stock), debit | credit (a multi-leg setup), sell; None when the row
  watches both sides (an index level) or names none;
* ``underlying`` and ``underlying_kind`` (index | stock);
* ``facts``: [{name, value}] the kind's fact row (options: contract, entry, stop, targets, now, R:R, risk per lot,
  spread, OI, what cancels it; stocks: buy zone, stop, targets, now, hold time, risk per share; strategies: net, max
  profit, max loss, margin, what it hedges, and its family's certification in plain words, owner 16 Nov 2026: "Paper
  record: 6 of 20 sessions, 9 trades, net -₹1,240 after costs: not yet certifiable");
* ``hold``: a stock idea's tentative hold time in words, from its horizon's time stop in config/ideas.yaml and the
  tenure label of config/equity_tenure.yaml (never a typed number); ``legs``: a Strategy idea's legs in words.

``catalogue()`` is the page's switcher: each kind, what it watches (from config) and its side chips; a side MarketMind
does not produce says so (``NOT_YET``) instead of being hidden. Pure apart from the cached config reads. Decision
support only: nothing here approves, sizes or orders anything.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable

from ideas.ideas import desk_action
from shared.contracts.kite_names import INDEX_LABELS, is_index, index_root
from shared.contracts.numeric import finite_number as _num

_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup
INDEX_OPTIONS, STOCK_OPTIONS, STOCKS, STRATEGIES = "index_options", "stock_options", "stocks", "strategies"
KINDS = (INDEX_OPTIONS, STOCK_OPTIONS, STOCKS, STRATEGIES)
NOT_YET = "MarketMind does not produce these yet."
CALL, PUT, BUY, SELL, DEBIT, CREDIT, HEDGE = "call", "put", "buy", "sell", "debit", "credit", "hedge"

# the Desk group of a row -> its kind (a pick is a stock (or index) option setup on a level; see _kind_of)
_GROUP_KIND = {"index_option": INDEX_OPTIONS, "index_level": INDEX_OPTIONS, "stock_option": STOCK_OPTIONS,
               "stock": STOCKS, "strategy": STRATEGIES}
_OPTION_TYPE = re.compile(r"(?:\d|\b)(CE|PE)\b")


def _pay(item: dict) -> dict:
    return item.get("payload") if isinstance(item.get("payload"), dict) else {}


def _detail(item: dict) -> dict:
    d = _pay(item).get("detail")
    return d if isinstance(d, dict) else {}


def _contract(item: dict) -> dict:
    c = _pay(item).get("contract")
    return c if isinstance(c, dict) else {}


def option_type(item: dict) -> str | None:
    """CE / PE of an option idea: the contract's own field, else the trading symbol's or display name's suffix."""
    c = _contract(item)
    ot = str(c.get("option_type") or "").upper()
    if ot in ("CE", "PE"):
        return ot
    for text in (c.get("tradingsymbol"), c.get("display_name"), c.get("name")):
        m = _OPTION_TYPE.search(str(text or "").upper())
        if m:
            return m.group(1)
    return None


def _side_of_option(ot: str | None, trade_side: Any) -> str | None:
    if str(trade_side or "").upper() in ("SELL", "SHORT"):
        return SELL
    return CALL if ot == "CE" else PUT if ot == "PE" else None


def side_of_label(label: Any, kind: str | None) -> str | None:
    """A row's side from its served label ("Buy NIFTY NOV 25300 CE", "Buy PNB", "Sell X"), for rows built without the
    idea (a lane or lifecycle row)."""
    text = str(label or "").upper()
    if text.startswith("SELL "):
        return SELL
    m = _OPTION_TYPE.search(text)
    if m:
        return CALL if m.group(1) == "CE" else PUT
    return BUY if text.startswith("BUY ") and kind == STOCKS else None


def _kind_of(group: str, underlying: str) -> str | None:
    if group == "pick":
        return INDEX_OPTIONS if is_index(underlying) else STOCK_OPTIONS if underlying else None
    return _GROUP_KIND.get(group)


def _price(value: Any) -> str | None:
    v = _num(value)
    return f"{v:,.2f}" if v is not None and v > 0 else None


def _facts(*pairs) -> list[dict]:
    return [{"name": n, "value": v} for n, v in pairs if v not in (None, "")]


def _number(row: dict, name: str) -> str | None:
    return next((n.get("value") for n in row.get("numbers") or [] if isinstance(n, dict) and n.get("name") == name), None)


def _targets(item: dict) -> str | None:
    ts = [_price(t) for t in _detail(item).get("targets") or []]
    ts = [t for t in ts if t]
    return " · ".join(ts) or None


# ------------------------------------------------------------------------------------------------ hold time (stocks)
def _horizon(item: dict) -> str | None:
    d, pay = _detail(item), _pay(item)
    tenure = d.get("tenure") if isinstance(d.get("tenure"), dict) else {}
    for value in (d.get("horizon"), tenure.get("horizon"), pay.get("horizon"), item.get("horizon")):
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
    return None


def hold_words(item: dict, params: dict | None = None, tenures: list[dict] | None = None) -> str | None:
    """'About 2-10 sessions (swing)': a stock idea's tentative hold time, the tenure range its time stop falls in
    (config/equity_tenure.yaml) up to the time stop itself (config/ideas.yaml equity.<horizon>.max_sessions through
    lifecycle.time_limit_sessions); 'Same session (intraday)' for one session. None when the idea names no horizon or
    the config does not cover it (nothing invented)."""
    horizon = _horizon(item)
    if not horizon or horizon == "OPTION":
        return None
    from ideas.ideas.equity_tenure import load_tenures, tenure_for
    from ideas.ideas.lifecycle import time_limit_sessions
    try:
        if params is None:
            from shared.contracts.ideas_params import load_params
            params = load_params()
        sessions = time_limit_sessions(horizon, params)
    except (KeyError, TypeError, ValueError, OSError):
        return None
    row = tenure_for(sessions, tenures if tenures is not None else load_tenures())
    label = str((row or {}).get("label") or "").lower()
    low = (row or {}).get("min_sessions")
    if sessions <= 1:
        return f"Same session{f' ({label})' if label else ''}"
    span = f"{low}-{sessions}" if isinstance(low, int) and 0 < low < sessions else f"up to {sessions}"
    return f"About {span} sessions{f' ({label})' if label else ''}"


# ------------------------------------------------------------------------------------------------ fact rows per kind
def _stop_text(item: dict) -> str | None:
    """The stop fact: the stop in force now with where it started (desk_action.stop_shown), plain words."""
    return desk_action.stop_shown(item)[1] or None


def option_facts(row: dict, item: dict, plain: Callable[..., str]) -> list[dict]:
    """Contract, entry, stop, targets, now, R:R, risk per lot, spread, OI and what cancels the setup, in plain words."""
    from ideas.desk_view_case import lean_of, underlying_of
    c, d = _contract(item), _detail(item)
    lv = desk_action.levels_of(item)
    risk = item.get("risk_1_lot") if isinstance(item.get("risk_1_lot"), dict) else {}
    per_lot = None
    entry, stop, lot = _num(lv["entry"]), _num(lv["stop"]), _num(lv.get("lot"))
    if entry and stop and lot and entry > stop:
        from shared.contracts.money import rupees
        per_lot = rupees(round((entry - stop) * lot))
    under = underlying_of(item)
    lean = lean_of(option_type(item), _pay(item).get("side"))
    inval = _price(d.get("underlying_invalidation"))
    cancel = (plain(f"{under} {'below' if lean == 'up' else 'above'} {inval}") if inval and lean and under else None)
    return _facts(("Contract", plain(c.get("display_name") or c.get("name") or c.get("tradingsymbol")) or None),
                  ("Entry", _price(lv["entry"])), ("Stop", _stop_text(item)), ("Targets", _targets(item)),
                  ("Now", _number(row, "Now")), ("R:R", _number(row, "R:R")),
                  ("Risk per lot", plain(risk.get("text"), 60) or per_lot),
                  ("Spread", _number(row, "Spread")), ("OI", _number(row, "OI")), ("Cancelled if", cancel))


def stock_facts(row: dict, item: dict, plain: Callable[..., str]) -> list[dict]:
    """Buy zone (the trigger level up to the entry), stop, targets, now, the hold time and the risk per share."""
    d = _detail(item)
    lv = desk_action.levels_of(item)
    entry, stop = _num(lv["entry"]), _num(lv["stop"])
    trigger = _num(d.get("trigger_level"))
    zone = (f"{min(trigger, entry):,.2f} to {max(trigger, entry):,.2f}" if trigger and entry and abs(trigger - entry) > 0.005
            else _price(entry))
    risk = item.get("risk_1_lot") if isinstance(item.get("risk_1_lot"), dict) else {}
    per_share = f"{entry - stop:,.2f}" if entry and stop and entry > stop else None
    return _facts(("Buy zone", zone), ("Stop", _stop_text(item)), ("Targets", _targets(item)), ("Now", _number(row, "Now")),
                  ("R:R", _number(row, "R:R")), ("Hold", row.get("hold")), ("Risk per share", per_share),
                  ("Your sizing", plain(risk.get("text"), 60) or None))


def hedge_words(legs: list[dict], net: Any) -> str | None:
    """What a multi-leg setup's legs do for each other, from its legs alone (no template names): bought options capping
    sold ones (a credit), sold options paying for bought ones (a debit), or bought options only."""
    sold = [x for x in legs if str(x.get("side")).upper() == "SELL"]
    bought = [x for x in legs if str(x.get("side")).upper() == "BUY"]
    names = lambda xs: " and ".join(sorted({"calls" if str(x.get("type")).upper() == "CE" else "puts" for x in xs}))  # noqa: E731
    if sold and bought and str(net).upper() == "CREDIT":
        return f"The bought {names(bought)} cap the loss of the sold {names(sold)}."
    if sold and bought:
        return f"The sold {names(sold)} pay part of the bought {names(bought)} and cap the profit."
    if bought and not sold:
        return "Only bought options: the most you can lose is what you paid."
    return None


def certification_words(idea: dict) -> str:
    """A Strategy idea's family certification in plain words (backtest.multileg_certify.words, carried on the idea when
    it was posted); an idea posted before the paper record existed says Not certified."""
    cert = idea.get("certification") if isinstance(idea.get("certification"), dict) else {}
    return str(cert.get("words") or "Not certified: no paper record yet")


def strategy_facts(alert: dict, card: dict, plain: Callable[..., str]) -> tuple[list[dict], list[str], str | None]:
    """(facts, legs in words, side) of a Strategy idea alert (ideas/ideas/strategy_ideas: detail {card, idea})."""
    from shared.contracts.money import rupees
    detail = alert.get("alert_detail") if isinstance(alert.get("alert_detail"), dict) else {}
    idea = detail.get("idea") if isinstance(detail.get("idea"), dict) else {}
    legs = [x for x in idea.get("legs") or [] if isinstance(x, dict)]
    words = []
    if legs:
        from ideas.ideas.strategy_ideas.card import leg_line
        for leg in legs:
            try:
                words.append(plain(leg_line(leg)))
            except (KeyError, TypeError, ValueError):
                continue
    named = {str(n.get("name")): n.get("value") for n in card.get("numbers") or [] if isinstance(n, dict)}
    net = str(idea.get("net") or ("CREDIT" if "Credit" in named else "DEBIT" if "Cost" in named else "")).upper()
    side = CREDIT if net == "CREDIT" else DEBIT if net == "DEBIT" else None
    money = lambda key: rupees(idea[key], unknown="not capped") if key in idea else None  # noqa: E731
    margin = idea.get("margin") if isinstance(idea.get("margin"), dict) else {}
    margin_words = (rupees(margin.get("final")) if margin.get("state") == "ok"
                    else plain(f"not read: {margin.get('reason') or 'no answer'}") if margin else None)
    facts = _facts(("You receive" if side == CREDIT else "You pay", money("net_rupees") or named.get("Credit") or named.get("Cost")),
                   ("Max profit", money("max_profit")), ("Max loss", money("max_loss") or named.get("Max loss")),
                   ("Margin", margin_words), ("Legs", str(len(legs)) if legs else None),
                   ("Hedge", hedge_words(legs, net)), ("Certification", certification_words(idea)))
    return [{"name": f["name"], "value": plain(str(f["value"]))} for f in facts], [w for w in words if w], side


def pick_side(live: dict) -> str | None:
    """call / put of a watch-list pick whose levels all name one side (its call's CE / PE otherwise); None for both."""
    called = "PE" if str(live.get("call") or "").startswith("PE") else "CE"
    sides = {str(t.get("side") or called).upper() for t in live.get("triggers") or [] if isinstance(t, dict)}
    return (CALL if sides == {"CE"} else PUT if sides == {"PE"} else None)


# ------------------------------------------------------------------------------------------------ one row
def classify(row: dict, item: dict | None = None, *, plain: Callable[..., str], params: dict | None = None,
             tenures: list[dict] | None = None, side: str | None = None, underlying: str | None = None) -> dict:
    """Add idea_kind, side, underlying, underlying_kind (and for an idea row its facts; a stock idea its hold) to one
    served row in place; returns it. ``item``: the monitor's queue item of an idea row, else None."""
    group = str(row.get("group") or "")
    if item is not None:
        from ideas.desk_view_case import underlying_of
        under = underlying_of(item)
    else:
        under = str(underlying if underlying is not None
                    else row.get("label") if group in ("index_level", "pick") else "").upper()
    kind = _kind_of(group, under)
    if kind is None and group == "other" and item is None:
        # a lifecycle or waiting row: its label names the instrument ("Buy NIFTY NOV 25300 CE", "Buy PNB")
        words = [w for w in str(row.get("label") or "").split() if w.upper() not in ("BUY", "SELL")]
        under = under or (words[0].upper() if words else "")
        if _OPTION_TYPE.search(str(row.get("label") or "").upper()) and under:
            kind = INDEX_OPTIONS if is_index(under) else STOCK_OPTIONS
    if item is not None:
        ot = option_type(item)
        trade_side = _pay(item).get("side")
        found = (_side_of_option(ot, trade_side) if kind in (INDEX_OPTIONS, STOCK_OPTIONS)
                 else BUY if str(trade_side or "").upper() == "BUY" else SELL if trade_side else None)
    else:
        found = side or side_of_label(row.get("label"), kind)
    root = index_root(under) if under else None
    row["idea_kind"] = kind
    row["side"] = found
    row["underlying"] = (root or under) or None
    row["underlying_kind"] = ("index" if root else "stock") if under else None
    if item is not None and kind == STOCKS:
        row["hold"] = hold_words(item, params, tenures)
        row["facts"] = stock_facts(row, item, plain)
        if row["hold"]:
            row["chips"] = [*row.get("chips", []), {"text": f"Hold: {row['hold']}", "tone": "info",
                                                    "title": "Tentative: the idea's time stop from its setup type"}]
    elif item is not None and kind in (INDEX_OPTIONS, STOCK_OPTIONS):
        row["facts"] = option_facts(row, item, plain)
    return row


def config_once() -> tuple[dict | None, list[dict] | None]:
    """(ideas.yaml params, equity tenures), read once per Desk build; (None, None) when unreadable (each stock row then
    reads them itself, and says no hold time if that fails too)."""
    from ideas.ideas.equity_tenure import load_tenures
    try:
        from shared.contracts.ideas_params import load_params
        return load_params(), load_tenures()
    except (OSError, ValueError):
        return None, None


# ------------------------------------------------------------------------------------------------ the switcher
def catalogue_safe() -> list[dict]:
    """``catalogue()``, or [] when the config cannot be read (the page then draws its kinds without the watch lines)."""
    try:
        return catalogue()
    except Exception as exc:  # noqa: BLE001 - the switcher's words never break the Desk build
        _log.warning("desk_kinds_unreadable reason=%s", str(exc)[:120])
        return []


def _config(path_name: str) -> dict:
    from pathlib import Path
    from config_cache import load_yaml
    try:
        data = load_yaml(Path(__file__).resolve().parents[1] / "config" / path_name) or {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _names(roots) -> str:
    return ", ".join(INDEX_LABELS.get(str(r), str(r)) for r in roots)


EXPERIMENTAL_LINE = "Experimental and not certified: paper-tracked, never takeable until approved."


def catalogue(params: dict | None = None, strategy_cfg: dict | None = None,
              experimental_cfg: dict | None = None) -> list[dict]:
    """The page's kind switcher: [{id, title, covers: [roots], watches: words, sides: [{id, label, produced, line}]}],
    from config (option_lane.index_roots, option_lane.shock, universe.index, equity.allow_sell, strategy_ideas.yaml
    proposer, experimental_ideas.yaml hedges / sells). A side MarketMind does not produce has ``produced`` False and the
    plain line ``NOT_YET``; an experimental producer's side (owner 16 Nov 2026: hedges for holdings, option sells) is
    produced with ``EXPERIMENTAL_LINE``."""
    if params is None:
        try:
            from shared.contracts.ideas_params import load_params
            params = load_params()
        except (OSError, ValueError):
            params = {}
    lane = params.get("option_lane") if isinstance(params.get("option_lane"), dict) else {}
    roots = [str(r) for r in lane.get("index_roots") or []]
    shock = lane.get("shock") if isinstance(lane.get("shock"), dict) else {}
    universe = str((params.get("universe") or {}).get("index") or "the stock universe")
    sell_stocks = bool((params.get("equity") or {}).get("allow_sell", False))
    proposer = (strategy_cfg if strategy_cfg is not None else _config("strategy_ideas.yaml")).get("proposer") or {}
    strat_roots = [str(r) for r in proposer.get("underlyings") or []] if proposer.get("enabled", True) else []
    yes = lambda i, label: {"id": i, "label": label, "produced": True, "line": None}  # noqa: E731
    no = lambda i, label: {"id": i, "label": label, "produced": False, "line": NOT_YET}  # noqa: E731
    exp = experimental_cfg if experimental_cfg is not None else _config("experimental_ideas.yaml")
    hedges, sells = exp.get("hedges") or {}, exp.get("sells") or {}
    trial = lambda on, i, label: ({"id": i, "label": label, "produced": True, "line": EXPERIMENTAL_LINE}  # noqa: E731
                                  if on else no(i, label))
    sell_index = bool(sells.get("enabled") and sells.get("index"))
    sell_stock_options = bool(sells.get("enabled") and sells.get("stocks"))
    stock_sources = ["the evening list", "today's watch list"]
    if shock.get("enabled"):
        stock_sources.append("the breakout and breakdown scan (experimental)")
    if lane.get("scanner_feed"):
        stock_sources.append("the scanner shortlist (experimental)")
    return [
        {"id": INDEX_OPTIONS, "title": "Index options", "covers": roots,
         "watches": (f"Watches {_names(roots)}: a candle close past the last session's high or low, the market "
                     "scenarios and your own setups." if roots else "No index is watched for option alerts."),
         "sides": [yes(CALL, "Buy calls"), yes(PUT, "Buy puts"), trial(sell_index, SELL, "Sell options")]},
        {"id": STOCK_OPTIONS, "title": "Stock options", "covers": [],
         "watches": f"Watches F&O stocks from {', '.join(stock_sources[:-1])} and {stock_sources[-1]}.",
         "sides": [yes(CALL, "Buy calls"), yes(PUT, "Buy puts"), trial(sell_stock_options, SELL, "Sell options")]},
        {"id": STOCKS, "title": "Stocks", "covers": [],
         "watches": f"Watches {universe} stocks for breakouts and pullbacks; each idea says how long to hold.",
         "sides": [yes(BUY, "Buy")] + ([yes(SELL, "Sell")] if sell_stocks else [
             {"id": SELL, "label": "Sell", "produced": False,
              "line": "Stock ideas are buy only: a short sale in cash cannot be carried overnight."}])},
        {"id": STRATEGIES, "title": "Strategies and hedges", "covers": strat_roots,
         "watches": (f"Multi-leg setups on {_names(strat_roots)}: spreads, straddles and iron condors. Not certified "
                     "and never takeable yet." if strat_roots else "No underlying is set for multi-leg setups."),
         "sides": [yes(DEBIT, "Debit spreads and straddles"), yes(CREDIT, "Credit spreads and condors"),
                   trial(bool(hedges.get("enabled")), HEDGE, "Hedges for your holdings")]},
    ]
