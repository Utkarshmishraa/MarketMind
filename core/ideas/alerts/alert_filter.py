"""T-3200 (owner, 7 Nov 2026): the filter that decides which ideas may SOUND. On at level E (alerts.yaml alert_filter.enabled; the owner's pick and his words are in that file).

"Lets not time bound the alerts, instead try to filter our the alerts and make sure no duplicate contracts, no same side multiple contracts, stock options with good liquidity."

A filtered idea is never lost: it stays in the record, keeps its forward result and shows on the Desk's Why no alert list with its reason (idea_notify_log, reason ``alert_filter:<code>``). It only does not
sound or notify. This file decides nothing about levels, sizing, verification or orders. Pure: facts and the open-alert state in, one verdict out; ``backtest.tools.alert_noise_search`` runs this same rule table.

Hard filters, always on when the block is on (the owner's):
* one contract once a session; one open alert per stock and side, first in: a side already open stops the next one until it ends;
* liquidity: quoted half-spread, depth on both sides, day volume, open interest at or inside the limits set; a fact not held fails (alert-quality gates fail closed).
Then the named switches of the chosen ladder option (``SWITCHES``): each value is a list of (fact, op, value) on facts known when the alert fires; a fact not held fails it, and the reason says it was not known (code ``<switch>_unknown``), never that the idea failed the test.
Last the rising bar (owner, 7 Nov 2026: "Yes, add it"; alerts.yaml alert_filter.rising_bar): after N alerts passed this session, an alert needs a confidence label whose low end reaches the step. Never a first-come cap: a strong alert still passes late. A label that says too few does not pass a raised bar.
It counts from the notify log on every decision, by shared.session's day, so it resets each session, a restart recounts, and it has no time rule of its own. A day that cannot be verified fails closed.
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
    "volume_ratio": ("the stock's volume is not above its usual", "the stock's usual volume could not be read"),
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
REASON_WORDS["rising_bar_unknown"] = "the session could not be verified, so today's bar is not known"
FILTER_PREFIX_WORDS = "the alert filter: "
BAR_CODE = "rising_bar"
BAR_TOO_FEW = "too_few"


def _bar_words(code: str) -> str | None:
    """``rising_bar:<bar>:<low>-<high>`` or ``rising_bar:<bar>:too_few``, the notify log's one reason column carrying what the Desk says."""
    parts = code.split(":")
    if len(parts) != 3 or parts[0] != BAR_CODE:
        return None
    return f"today's bar is {parts[1]} %, " + ("and too few alerts like this one to say, so it does not pass" if parts[2] == BAR_TOO_FEW else f"this one reads {parts[2]} %")


def reason_words(reason: str) -> str | None:
    """The plain words of a stored reason (``alert_filter:<code>``), None for a reason that is not this filter's."""
    if not str(reason).startswith(REASON_PREFIX):
        return None
    code = str(reason)[len(REASON_PREFIX):]
    return FILTER_PREFIX_WORDS + (_bar_words(code) or REASON_WORDS.get(code, "kept quiet (reason not recorded)"))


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


def _bar_steps(raw) -> tuple[tuple[int, float], ...]:
    """((after, low %), ...) rising in both. None or empty: no bar."""
    if raw in (None, []):
        return ()
    if not isinstance(raw, list):
        raise AlertFilterConfigError("rising_bar: a list of {after, low_pct}")
    steps: list[tuple[int, float]] = []
    for step in raw:
        after, low = step.get("after") if isinstance(step, Mapping) else None, step.get("low_pct") if isinstance(step, Mapping) else None
        if isinstance(after, bool) or not isinstance(after, int) or after < 1 or isinstance(low, bool) or not isinstance(low, (int, float)) or not 0 < low <= 100:
            raise AlertFilterConfigError("rising_bar: each step a whole after of 1 or more and a low_pct above 0 up to 100")
        if steps and (after <= steps[-1][0] or low <= steps[-1][1]):
            raise AlertFilterConfigError("rising_bar: after and low_pct both rise step by step")
        steps.append((after, float(low)))
    return tuple(steps)


def bar_now(steps, passed: int) -> float | None:
    """The low end an alert needs after ``passed`` alerts this session; None while the bar has not risen. The read tool and the live pass share this one rule."""
    return max((need for after, need in steps if passed >= after), default=None)


def bar_words(steps) -> str:
    """The Desk's one sentence on the bar, from the same values."""
    return "; ".join(f"after {after}, at least {need:g} %" if i else f"After {after} alerts in a session an alert needs a confidence label low of at least {need:g} %" for i, (after, need) in enumerate(steps)) + "." if steps else ""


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
    return {"pick": pick, "max_open_per_side": cap, "switches": dict(switches), "conditions": table, "rung": raw.get("rung"), "line": str(raw.get("line") or ""), "rising_bar": _bar_steps(raw.get("rising_bar"))}


def settings(raw: Mapping | None) -> dict | None:
    """``load``, where a bad block means off, logged: every idea sounds as before."""
    try:
        return load(raw)
    except AlertFilterConfigError as exc:
        _log.warning("alert_filter_invalid: off, every idea sounds: %s", exc)
        return None


def judge(facts: Mapping, state: Mapping, cfg: Mapping) -> dict | None:
    """Why this idea stays quiet, or None when it may sound. ``facts``: symbol, side (CE/PE), tradingsymbol, family and the FACT names of ``SWITCHES``. ``state`` (only what passed earlier):
    contracts (alerted this session), open_pairs ((symbol, side) with a passed idea not ended), open_sides (side -> how many passed ideas are open), passed_today (alerts passed this session, None when that cannot be said; read only with a rising bar).
    ``facts['label_band']``: the confidence label's (low, high) in %, None when it says too few."""
    contract = facts.get("tradingsymbol")
    if contract in state.get("contracts", ()):
        return {"code": "duplicate_contract", "why": f"{contract} already alerted today"}
    pair = (facts.get("symbol"), facts.get("side"))
    if pair in state.get("open_pairs", ()):
        return {"code": "side_held", "why": f"{pair[0]} {pair[1]} already has an open alert; the next one waits until it ends"}
    cap = cfg.get("max_open_per_side") or 0
    if cap and state.get("open_sides", {}).get(facts.get("side"), 0) >= cap:
        return {"code": "side_full", "why": f"{cap} {facts.get('side')} alerts already open across the market"}
    for name, conditions in cfg["conditions"].items():
        if not holds(facts, conditions):
            code = "liquidity" if name in LIQUIDITY else name
            missing = unknown(facts, conditions)
            return {"code": f"{code}_unknown" if missing else code, "why": f"not known, so it stays quiet: needs {cfg['switches'][name]}" if missing else f"needs {cfg['switches'][name]}"}
    steps = cfg.get("rising_bar") or ()
    if not steps:
        return None
    passed = state.get("passed_today")
    if passed is None:
        return {"code": f"{BAR_CODE}_unknown", "why": "the session could not be verified, so today's count is not known"}
    need = bar_now(steps, passed)
    band = facts.get("label_band")
    if need is None or (band and band[0] >= need):
        return None
    read = f"{band[0]}-{band[1]}" if band else BAR_TOO_FEW
    return {"code": f"{BAR_CODE}:{need:g}:{read}", "why": f"{passed} alerts passed today, so the bar is {need:g} %"}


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


def passed_today(conn, mode: str, at, idea_id: str) -> int | None:
    """How many other option alerts passed in this idea's session, by shared.session's day, from the store: a restart recounts, the next session starts at 0. None on a day that cannot be verified."""
    import shared.session
    day = shared.session.session_of(at)
    if day is None:
        return None
    return conn.execute("SELECT COUNT(DISTINCT n.idea_id) FROM idea_notify_log n JOIN ideas i ON i.idea_id = n.idea_id WHERE n.mode=? AND n.session=? AND n.shown=1 AND n.idea_id<>? AND i.kind='OPTION'",
                        (mode, day.isoformat(), idea_id)).fetchone()[0]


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


def apply_in(conn, idea, entry_event, cfg: Mapping, mode: str, now, quote_of, market_of, label_table: Mapping | None = None) -> dict | None:
    """Inside the store's transaction, before the idea is written: an idea the filter keeps quiet gets ``notify`` false and its reason, so the store's one silent path records it, logs it and lists it. A decision sticks: an idea
    that passed stays heard, an idea filtered stays quiet with its first reason. Returns the verdict, or None when it may sound."""
    from ideas.alerts.filter_facts import contract_facts, gift_fact, quote_facts, results_fact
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
    facts.update(quote_facts(quote_of(facts["tradingsymbol"]), facts["lot"], now, QUOTE_MAX_AGE_S))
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
    if cfg.get("rising_bar"):
        from ideas.alerts import alert_confidence
        facts["label_band"] = alert_confidence.label(label_table, idea.family, cfg.get("rung") or alert_confidence.ALL_TIERS, facts["is_index"] > 0, facts["side"]).get("band")
        state["passed_today"] = passed_today(conn, mode, at, idea.idea_id)
    verdict = judge(facts, state, cfg)
    if verdict is None:
        return None
    idea.notify = False
    idea.silent_reasons["*"] = quiet_reason(verdict)
    return verdict


def _ist():
    from ideas.ideas.series import IST
    return IST


def quiet_reason(verdict: Mapping) -> dict:
    """The notify log's row for a filtered idea: the Desk's Why no alert list counts it under this reason."""
    reason = f"{REASON_PREFIX}{verdict['code']}"
    return {"reason": reason, "cap": None, "why": verdict["why"], "words": reason_words(reason)}
