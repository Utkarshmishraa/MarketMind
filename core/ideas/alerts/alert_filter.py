"""T-3200 (owner, 7 Nov 2026): the filter that decides which ideas may SOUND. On at level E (alerts.yaml alert_filter.enabled; the owner's pick and his words are in that file).

"Lets not time bound the alerts, instead try to filter our the alerts and make sure no duplicate contracts, no same side multiple contracts, stock options with good liquidity."

A filtered idea is never lost: it stays in the record, keeps its forward result and shows on the Desk's Why no alert list with its reason (idea_notify_log, reason ``alert_filter:<code>``). It only does not
sound or notify. This file decides nothing about levels, sizing, verification or orders. Pure: facts and the open-alert state in, one verdict out; ``backtest.tools.alert_noise_search`` runs this same rule table.

Hard filters, always on when the block is on (the owner's):
* one contract once a session; one open alert per stock and side, first in: a side already open stops the next one until it ends;
* liquidity: quoted half-spread, depth on both sides, day volume, open interest at or inside the limits set; a fact not held fails (alert-quality gates fail closed).
Then the named switches of the chosen ladder option (``SWITCHES``): each value is a list of (fact, op, value) on facts known when the alert fires; a fact not held fails it, and the reason says it was not known (code ``<switch>_unknown``), never that the idea failed the test. An index option skips the switches the config names in ``index_exempt`` (owner, 7 Nov 2026: the two checks that cannot be read for an index, its traded volume and its move against NIFTY); the duplicate, one-per-side and liquidity checks and every other switch still apply to it. Whether an idea is an index is the fact ``is_index``, set from ``shared.contracts.kite_names.index_root``: this file holds no list of index names.
Every reason has plain words (``REASON_WORDS``): the Desk's Why no alert list and its Alerts today line show those, never a code.
An invalid block turns the filter off and says so: every idea then sounds as before (alerts.yaml rule: a bad file never hides an alert).
"""
from __future__ import annotations

import logging
import math
import operator
from typing import Mapping

_log = logging.getLogger(__name__)
REASON_PREFIX = "alert_filter:"
QUOTE_MAX_AGE_S = 120.0     # a quote older than this at the alert is no quote
OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq, "!=": operator.ne}
PICKS = ("first", "tightest")


def _ge(fact, v):
    return ((fact, ">=", v),)


def _band(fact, low, high):
    return ((fact, ">=", low), (fact, "<=", high))


# name -> value (the words the report and the Desk show) -> conditions. The hard liquidity limits come first. Every fact is signed with the idea: "with" is above zero for a call and for a put alike.
SWITCHES: dict[str, dict[str, tuple]] = {
    "spread": {f"half-spread <= {v:g} %": (("half_spread", "<=", v),) for v in (0.4, 0.6, 0.8, 1.0, 1.5, 2.0, 3.0)},
    "depth": {f"top-5 depth >= {v} lots both sides": _ge("depth_lots", v) for v in (2, 5, 10, 25, 50)},
    "volume": {f"day volume >= {v} lots": _ge("volume_lots", v) for v in (20, 100, 500, 2000)},
    "oi": {f"OI >= {v} lots": _ge("oi_lots", v) for v in (100, 500, 2000)},
    "d_ema": {"day EMA 9/20 with": (("d_ema", ">", 0),)},
    "w_ema": {"week EMA 9/20 with": (("w_ema", ">", 0),)},
    "st_day": {"day SuperTrend 7,3 with": (("st_day", ">", 0),)},
    "st_candle": {"candle SuperTrend 7,3 with": (("st_candle", ">", 0),)},
    "rsi_day": {"RSI day with (>50)": (("rsi_day", ">", 50),), "RSI day 50-70": _band("rsi_day", 50, 70), "RSI day 55-75": _band("rsi_day", 55, 75), "RSI day against (<50)": (("rsi_day", "<", 50),)},
    "rsi_candle": {"RSI candle >50": (("rsi_candle", ">", 50),), "RSI candle 50-70": _band("rsi_candle", 50, 70), "RSI candle >=60": _ge("rsi_candle", 60)},
    "volume_ratio": {f"volume >= {v:g} x usual": _ge("vol_ratio", v) for v in (1.0, 1.5, 2.0, 3.0)},
    "close_pos": {"closes in the top 50 % of the candle": _ge("close_pos", 0.5), "closes in the top 30 % of the candle": _ge("close_pos", 0.7), "closes in the top 15 % of the candle": _ge("close_pos", 0.85)},
    "reclaim": {"closed back over the 20 EMA, last candle": (("reclaim_1", ">", 0),), "closed back over the 20 EMA, last 3 candles": (("reclaim_3", ">", 0),), "closed back over the day 20 EMA, last 3 days": (("reclaim_day", ">", 0),)},
    "stretch": {**{f"stretch from day EMA20 <= {v:g} %": (("stretch_pct", "<=", v),) for v in (1, 2, 3, 5)}, **{f"stretch from day EMA20 <= {v:g} ATR": (("stretch_atr", "<=", v),) for v in (0.5, 1, 2)},
                "on the right side of day EMA20": (("stretch_pct", ">", 0),)},
    "nifty_side": {"NIFTY today with": (("nifty_open", ">", 0),), **{f"NIFTY today with >= {v:g} %": _ge("nifty_open", v) for v in (0.2, 0.5, 1.0)}, "NIFTY today against": (("nifty_open", "<", 0),),
                   "NIFTY day EMA with": (("nifty_d", ">", 0),), "NIFTY day + week with": (("nifty_d", ">", 0), ("nifty_w", ">", 0))},
    "strength": {"stronger than NIFTY": (("strength", ">", 0),), "stronger than NIFTY by 0.5 %": _ge("strength", 0.5), "stronger than NIFTY by 1 %": _ge("strength", 1.0)},
    "who": {"index only": (("is_index", ">", 0),), "stock only": (("is_index", "==", 0),)},
    "side": {"calls only": (("is_long", ">", 0),), "puts only": (("is_long", "==", 0),)},
    "premium": {"premium 20-100": _band("premium", 20, 100), "premium 50-300": _band("premium", 50, 300), "premium >= 100": _ge("premium", 100), "premium <= 50": (("premium", "<=", 50),),
                "lot under Rs 15,000": (("premium_lot", "<=", 15000),), "lot under Rs 30,000": (("premium_lot", "<=", 30000),)},
    "dte": {"expiry >= 7 days": _ge("dte", 7), "expiry >= 15 days": _ge("dte", 15), "expiry 3-14 days": _band("dte", 3, 14), "expiry <= 7 days": (("dte", "<=", 7),)},
    "time": {"09:30-11:30": _band("minutes", 15, 135), "10:00-14:00": _band("minutes", 45, 285), "after 10:00": _ge("minutes", 45), "before 14:30": (("minutes", "<=", 315),)},
    "gift": {"GIFT read with": _ge("gift", 0.1), "GIFT read not against": (("gift", ">", -0.1),), "GIFT gap with by 0.3 % or more": _ge("gift", 0.3), "GIFT gap not against by 0.3 % or more": (("gift", ">", -0.3),), "GIFT gap small, within 0.3 %": _band("gift", -0.3, 0.3)},
    "gap": {"own gap with": _ge("gap_own", 0.25), "own gap against": (("gap_own", "<=", -0.25),), "NIFTY gap with": _ge("gap_nifty", 0.1)},
    "results": {"not near results": (("results", "==", 0),), "near results": (("results", ">", 0),)},
    "cheap": {"cheap spread class only": (("cheap", ">", 0),)},
    "agree": {"2 or more setups agree": _ge("agree", 2), "3 or more setups agree": _ge("agree", 3)},
    # the market regime as read that morning (filter_facts.market_regime). "-1 or above" keeps an unread regime failing.
    "regime_rule": {"calls in up, puts in down, none in sideways": (("regime_with", ">", 0),), "not against the regime": (("regime_with", ">=", 0),), "no alerts in sideways": (("regime", ">=", -1), ("regime", "!=", 0)),
                    "with the regime; in sideways only volume >= 2 x usual": (("regime_fewer", ">", 0),)},
}


# switch -> (what the switch asks, what it could not read). One line per switch: a switch with no words fails its test.
SWITCH_WORDS: dict[str, tuple[str, str]] = {
    "spread": ("the option's bid and ask are too far apart", "no fresh quote for the option"),
    "depth": ("too little waiting to buy and sell in the option", "no fresh quote depth for the option"),
    "volume": ("too little traded in the option today", "the option's volume today is not known"),
    "oi": ("too little open interest in the option", "the option's open interest is not known"),
    "d_ema": ("the stock's daily trend is against it", "the stock's daily trend could not be read"),
    "w_ema": ("the stock's weekly trend is against it", "the stock's weekly trend could not be read"),
    "st_day": ("the stock's daily SuperTrend is against it", "the stock's daily SuperTrend could not be read"),
    "st_candle": ("the stock's candle SuperTrend is against it", "the stock's candle SuperTrend could not be read"),
    "rsi_day": ("the stock's daily RSI is outside the range", "the stock's daily RSI could not be read"),
    "rsi_candle": ("the stock's candle RSI is too weak", "the stock's candle RSI could not be read"),
    "volume_ratio": ("the stock's volume on its last 15-minute candle is too low against its usual for that time of day", "the stock's volume against its usual is not known: no finished 15-minute candle today, or fewer than 5 earlier days held"),
    "close_pos": ("the candle did not close strongly", "the candle could not be read"),
    "reclaim": ("the stock did not just close back over its 20 EMA", "the stock's 20 EMA could not be read"),
    "stretch": ("the stock is on the wrong side of, or too far from, its daily 20 EMA", "the stock's daily 20 EMA could not be read"),
    "nifty_side": ("NIFTY is not moving this way today", "NIFTY's move today could not be read"),
    "strength": ("the stock is not stronger than NIFTY today", "the stock's move against NIFTY could not be read"),
    "who": ("not the kind of underlying this filter takes", "the underlying could not be read"),
    "side": ("not the side this filter takes", "the side could not be read"),
    "premium": ("the premium is outside the range", "the premium is not known"),
    "dte": ("too close to expiry", "the expiry is not known"),
    "time": ("outside the hours this filter takes", "the time could not be read"),
    "gift": ("GIFT NIFTY's morning read points the other way", "GIFT NIFTY's morning read is not held"),
    "gap": ("the opening gap is not with it", "the opening gap could not be read"),
    "results": ("results are due today or tomorrow", "the results calendar could not be read"),
    "cheap": ("this option class costs too much to trade", "this option class's cost is not known"),
    "agree": ("too few setups agree on this stock and side", "the setups agreeing could not be read"),
    "regime_rule": ("the market's trend is against it", "the market's trend could not be read"),
    "row": ("this setup is left out of the filter", "the setup could not be read"),
}
LIQUIDITY = ("spread", "depth", "volume", "oi")
REASON_WORDS: dict[str, str] = {
    "duplicate_contract": "this contract already alerted today", "side_held": "this stock and side is already open", "side_full": "enough open on this side",
    "liquidity": "the option is not liquid enough", "liquidity_unknown": "the option's quote could not be read",
    **{name: words[0] for name, words in SWITCH_WORDS.items() if name not in LIQUIDITY}, **{f"{name}_unknown": words[1] for name, words in SWITCH_WORDS.items() if name not in LIQUIDITY},
}
FILTER_PREFIX_WORDS = "the alert filter: "


def reason_words(reason: str) -> str | None:
    """The plain words of a stored reason (``alert_filter:<code>``), None for a reason that is not this filter's."""
    if not str(reason).startswith(REASON_PREFIX):
        return None
    code = str(reason)[len(REASON_PREFIX):]
    return FILTER_PREFIX_WORDS + REASON_WORDS.get(code, "kept quiet (reason not recorded)")


class AlertFilterConfigError(ValueError):
    """The block cannot be used."""


def conditions_of(name: str, value: str) -> tuple:
    """The conditions of a named switch value; a row value is built from its words: ``row FAMILY`` / ``not row FAMILY``."""
    if name == "row":
        if value.startswith("not row "):
            return (("family", "!=", value[8:]),)
        if value.startswith("row "):
            return (("family", "==", value[4:]),)
    return SWITCHES[name][value]


def _unheld(got) -> bool:
    return got is None or (isinstance(got, float) and math.isnan(got))


def holds(facts: Mapping, conditions: tuple) -> bool:
    """A fact not held, or NaN, fails: never a pass."""
    return all(not _unheld(facts.get(fact)) and OPS[op](facts[fact], want) for fact, op, want in conditions)


def unknown(facts: Mapping, conditions: tuple) -> bool:
    """A condition of this switch could not be read: the reason says so instead of saying the idea failed it."""
    return any(_unheld(facts.get(fact)) for fact, _op, _want in conditions)


def load(raw: Mapping | None) -> dict | None:
    """The usable block, else None (off). Raises AlertFilterConfigError for a block that is on and wrong; ``settings`` turns that into off with a log line."""
    if not isinstance(raw, Mapping) or not raw.get("enabled"):
        return None
    pick = raw.get("pick", "first")
    if pick not in PICKS:
        raise AlertFilterConfigError(f"pick: one of {list(PICKS)}")
    cap = raw.get("max_open_per_side", 0)
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        raise AlertFilterConfigError("max_open_per_side: a whole number, 0 = no cap")
    switches = raw.get("switches") or {}
    if not isinstance(switches, Mapping) or "spread" not in switches:
        raise AlertFilterConfigError("switches: a block with at least spread (the owner's liquidity filter is always on)")
    table = {}
    for name, value in switches.items():
        try:
            table[name] = conditions_of(name, value)
        except KeyError as exc:
            raise AlertFilterConfigError(f"switches.{name}: unknown value {value!r}") from exc
    exempt = raw.get("index_exempt") or []
    if isinstance(exempt, (str, bytes)) or not isinstance(exempt, (list, tuple)) or any(name not in SWITCHES or name in LIQUIDITY for name in exempt):
        raise AlertFilterConfigError(f"index_exempt: a list of switch names, never a liquidity one ({', '.join(LIQUIDITY)}), from {sorted(SWITCHES)}")
    return {"pick": pick, "max_open_per_side": cap, "switches": dict(switches), "conditions": table, "index_exempt": tuple(exempt), "rung": raw.get("rung"), "line": str(raw.get("line") or "")}


def settings(raw: Mapping | None) -> dict | None:
    """``load``, where a bad block means off, logged: every idea sounds as before."""
    try:
        return load(raw)
    except AlertFilterConfigError as exc:
        _log.warning("alert_filter_invalid: off, every idea sounds: %s", exc)
        return None


def judge(facts: Mapping, state: Mapping, cfg: Mapping) -> dict | None:
    """Why this idea stays quiet, or None when it may sound. ``facts``: symbol, side (CE/PE), tradingsymbol, family and the FACT names of ``SWITCHES``. ``state`` (only what passed earlier):
    contracts (alerted this session), open_pairs ((symbol, side) with a passed idea not ended), open_sides (side -> how many passed ideas are open)."""
    contract = facts.get("tradingsymbol")
    if contract in state.get("contracts", ()):
        return {"code": "duplicate_contract", "why": f"{contract} already alerted today"}
    pair = (facts.get("symbol"), facts.get("side"))
    if pair in state.get("open_pairs", ()):
        return {"code": "side_held", "why": f"{pair[0]} {pair[1]} already has an open alert; the next one waits until it ends"}
    cap = cfg.get("max_open_per_side") or 0
    if cap and state.get("open_sides", {}).get(facts.get("side"), 0) >= cap:
        return {"code": "side_full", "why": f"{cap} {facts.get('side')} alerts already open across the market"}
    index = facts.get("is_index") == 1
    for name, conditions in cfg["conditions"].items():
        if index and name in cfg.get("index_exempt", ()):
            continue
        if not holds(facts, conditions):
            code = "liquidity" if name in LIQUIDITY else name
            missing = unknown(facts, conditions)
            return {"code": f"{code}_unknown" if missing else code, "why": f"not known, so it stays quiet: needs {cfg['switches'][name]}" if missing else f"needs {cfg['switches'][name]}"}
    return None


def state_in(conn, mode: str, session: str, idea_id: str) -> dict:
    """What passed before this idea: contracts alerted this session, stocks and sides with a passed idea not ended, how many are open per side. Read from the notify log (shown = 1) and the ideas' own status."""
    from ideas.ideas.store import IDEA_TERMINAL_STATUS
    contracts: set = set()
    pairs: set = set()
    sides: dict = {}
    rows = conn.execute("SELECT DISTINCT n.idea_id, n.session, i.symbol, i.status, json_extract(i.payload_json, '$.contract.tradingsymbol'), json_extract(i.payload_json, '$.contract.option_type')"
                        " FROM idea_notify_log n JOIN ideas i ON i.idea_id = n.idea_id WHERE n.mode=? AND n.shown=1 AND n.idea_id<>? AND i.kind='OPTION'"
                        " AND (n.session=? OR i.status NOT IN (" + ",".join("?" * len(IDEA_TERMINAL_STATUS)) + "))", (mode, idea_id, session, *sorted(IDEA_TERMINAL_STATUS))).fetchall()
    for _other, day, symbol, status, contract, side in rows:
        if day == session and contract:
            contracts.add(contract)
        if status not in IDEA_TERMINAL_STATUS:
            pairs.add((symbol, side))
            sides[side] = sides.get(side, 0) + 1
    return {"contracts": contracts, "open_pairs": pairs, "open_sides": sides}


def agreeing_in(conn, mode: str, session: str, idea, at, seconds: float = 1800.0) -> float:
    """How many setups said this stock and side in the last 30 minutes, this one included, heard or filtered alike."""
    from datetime import timedelta
    side = (idea.contract or {}).get("option_type")
    rows = conn.execute("SELECT DISTINCT i.family FROM idea_notify_log n JOIN ideas i ON i.idea_id = n.idea_id WHERE n.mode=? AND n.session=? AND i.symbol=? AND n.at>=? AND json_extract(i.payload_json, '$.contract.option_type')=?",
                        (mode, session, idea.symbol, (at - timedelta(seconds=seconds)).isoformat(), side)).fetchall()
    return float(len({r[0] for r in rows} | {idea.family}))


def wanted_facts(cfg: Mapping) -> set[str]:
    return {c[0] for conditions in cfg["conditions"].values() for c in conditions}


def needs_market(cfg: Mapping) -> bool:
    """Whether the chosen switches read the bars at all, so a hard-filters-only option costs no bar read."""
    own = {"half_spread", "depth_lots", "volume_lots", "oi_lots", "premium", "premium_lot", "dte", "minutes", "cheap", "agree", "is_index", "is_long", "family", "gift", "results"}
    return bool(wanted_facts(cfg) - own)


def apply_in(conn, idea, entry_event, cfg: Mapping, mode: str, now, quote_of, market_of, reads: Mapping | None = None) -> dict | None:
    """Inside the store's transaction, before the idea is written: an idea the filter keeps quiet gets ``notify`` false and its reason, so the store's one silent path records it, logs it and lists it. A decision sticks: an idea
    that passed stays heard, an idea filtered stays quiet with its first reason. Returns the verdict, or None when it may sound.
    ``reads`` (T-3260): the service's pre-save quote reads ({tradingsymbol: (quote, why)}, ``filter_facts.entry_quotes``), used when the held quote is missing or too old; why there was no usable quote is in the held-by words."""
    from ideas.alerts.filter_facts import contract_facts, decision_quote, gift_fact, quote_facts, results_fact
    if idea.kind != "OPTION" or not idea.contract or not idea.notify:
        return None
    logged = conn.execute("SELECT shown, reason FROM idea_notify_log WHERE idea_id=? AND mode=? ORDER BY rowid", (idea.idea_id, mode)).fetchall()
    if any(r[0] for r in logged):
        return None
    earlier = next((r[1] for r in logged if str(r[1] or "").startswith(REASON_PREFIX)), None)
    if earlier:
        idea.notify = False
        idea.silent_reasons["*"] = {"reason": earlier, "cap": None, "words": reason_words(earlier)}
        return {"code": earlier[len(REASON_PREFIX):], "why": "as first decided"}
    if entry_event is None:
        return None
    at = entry_event.at
    session = at.astimezone(_ist()).date().isoformat()
    facts = contract_facts(idea, at)
    quote, no_quote = decision_quote(quote_of(facts["tradingsymbol"]), (reads or {}).get(str(facts["tradingsymbol"] or "").upper()), now, QUOTE_MAX_AGE_S)
    facts.update(quote_facts(quote, facts["lot"], now, QUOTE_MAX_AGE_S))
    facts["agree"] = agreeing_in(conn, mode, session, idea, at)
    direction = 1 if facts["side"] == "CE" else -1
    if needs_market(cfg):
        facts.update(market_of(idea.symbol, direction, at) if market_of else {})
    wanted = wanted_facts(cfg)   # read only when a chosen switch asks; a missing read is unknown, and the reason says so
    if "gift" in wanted:
        facts["gift"] = gift_fact(direction, at)
    if "results" in wanted:
        facts["results"] = results_fact(idea.symbol, at)
    state = state_in(conn, mode, session, idea.idea_id)
    verdict = judge(facts, state, cfg)
    if verdict is None:
        return None
    if verdict["code"] == "liquidity_unknown" and no_quote:
        verdict = {**verdict, "why": f"{verdict['why']} ({no_quote})", "quote": no_quote}
    idea.notify = False
    idea.silent_reasons["*"] = quiet_reason(verdict)
    return verdict


def _ist():
    from ideas.ideas.series import IST
    return IST


def quiet_reason(verdict: Mapping) -> dict:
    """The notify log's row for a filtered idea: the Desk's Why no alert list counts it under this reason."""
    reason = f"{REASON_PREFIX}{verdict['code']}"
    words = reason_words(reason)
    return {"reason": reason, "cap": None, "why": verdict["why"], "words": f"{words} ({verdict['quote']})" if verdict.get("quote") else words}
