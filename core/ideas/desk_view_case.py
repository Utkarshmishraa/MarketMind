"""Owner 12 Nov 2026 ("clicking a desk card is not showing any details of the stock: why it was fired, what levels to
watch"): the case every live Desk row carries, served with the row (ideas/desk_view.py) so it never waits on, or is
lost with, another read:

* ``why``: plain lines. An idea: the rule that fired (the owner's own strategy, the options lane's scenario and where
  the idea came from, or a stock setup's first reason), the trigger (which candle closed past which level of the
  underlying, or the stock's entry trigger) and the confirmations. A watch-list pick or index level: what it alerts on;
* ``levels``: the levels to watch, [{key, name, value, sub}]: entry, stop and every target (the option premium for an
  option), the trigger and the invalidation on the underlying;
* ``chart``: the Charts link's facts (lib/alert-chart-link.js alertChartHref; a row without a time opens its symbol).

Every word goes through ``desk_view.plain``. Pure: no clock, no I/O. Decision support only: nothing here approves,
sizes or orders anything.
"""
from __future__ import annotations
from typing import Any

from ideas.ideas import desk_action
from ideas.ideas import desk_row_kinds
from shared.contracts.numeric import finite_number as _num
from ideas.clock import hhmm_of

WHY_LINES_MAX = 6
# T-3812 (owner 17 Nov 2026: "Grade Not tested" on every stock idea): the untested grade word
# (ideas/tomorrow_watchlist_read._GRADE_WORDS RESEARCH) said once, in the pick's case, in plain words
UNTESTED = "Not tested"
UNTESTED_LINE = ("Not tested on past data yet: this setup type has no record, so treat it as a level to watch, "
                 "not a proven setup.")
SUPPORT_MAX = 3          # a stock setup's further reasons shown after its rule and trigger
_TRIGGER_PREFIX = "entry trigger:"


def _pay(item: dict) -> dict:
    return item.get("payload") if isinstance(item.get("payload"), dict) else {}


def _detail(item: dict) -> dict:
    d = _pay(item).get("detail")
    return d if isinstance(d, dict) else {}


def _contract(item: dict) -> dict:
    c = _pay(item).get("contract")
    return c if isinstance(c, dict) else {}


def _lane(item: dict) -> dict:
    """The options lane's record on the alert (detail or payload), {} for any other idea."""
    from ideas.ideas.option_lane.record import PAYLOAD_KEY
    return next((x for x in (_detail(item).get(PAYLOAD_KEY), _pay(item).get(PAYLOAD_KEY)) if isinstance(x, dict)), {})


def lean_of(option_type: Any, side: Any) -> str | None:
    """'up' | 'down' | None: which way the idea needs the underlying to move (old against-plan.js leanOf)."""
    sell = str(side or "").upper() in ("SELL", "SHORT")
    ot = str(option_type or "").upper()
    if ot == "CE":
        return "down" if sell else "up"
    if ot == "PE":
        return "up" if sell else "down"
    if str(side or "").upper() in ("BUY", "SELL", "SHORT"):
        return "down" if sell else "up"
    return None


def underlying_of(item: dict) -> str:
    c, pay = _contract(item), _pay(item)
    return str(c.get("underlying") or pay.get("symbol") or item.get("symbol") or "").upper()


def chart_of(item: dict) -> dict:
    """The Charts link's facts of an idea: the underlying, the contract, the alert time and the levels."""
    c, pay = _contract(item), _pay(item)
    lv = desk_action.levels_of(item)
    return {"symbol": c.get("underlying") or pay.get("symbol") or item.get("symbol"), "contract": c.get("tradingsymbol"),
            "exchange": c.get("exchange"), "strike": _num(c.get("strike")), "optionType": c.get("option_type"),
            "expiry": c.get("expiry"), "timeframe": pay.get("timeframe"), "at": item.get("event_at"),
            "entry": lv["entry"], "stop": desk_action.stop_shown(item)[0], "t1": lv["t1"]}


def _rule(item: dict, plain) -> str | None:
    """The rule that fired, in plain words: the owner's own strategy, else the options lane's scenario with where the
    idea came from (watch list, index level), else a stock setup's first reason."""
    mine = _detail(item).get("my_strategy")
    if isinstance(mine, dict) and mine.get("name"):
        return plain(f"Rule: My strategy · {mine['name']}", 160)
    lane = _lane(item)
    audit = lane.get("audit") if isinstance(lane.get("audit"), dict) else {}
    scenario = audit.get("scenario") if isinstance(audit.get("scenario"), dict) else {}
    source = plain(lane.get("source_words") or "")
    if scenario.get("name") or source:
        return plain(f"Rule: {' · '.join(x for x in (source, plain(scenario.get('name') or '')) if x)}", 160)
    reasons = [r for r in _detail(item).get("reasons") or [] if isinstance(r, str) and r.strip()]
    return plain(f"Rule: {reasons[0]}", 160) if reasons else None


def _trigger(item: dict, plain) -> str | None:
    """The trigger: the candle that closed past the underlying's level (options lane), or a stock's entry trigger."""
    lane, detail = _lane(item), _detail(item)
    conf = detail.get("confirmation") if isinstance(detail.get("confirmation"), dict) else {}
    words = str(conf.get("entry_trigger") or "")
    if words:
        if words.lower().startswith(_TRIGGER_PREFIX):
            words = words[len(_TRIGGER_PREFIX):].strip()
        level = _num(detail.get("trigger_level"))
        tail = f"; trigger level {level:,.2f}" if level is not None and level > 0 else ""
        return plain(f"Trigger: {words}{tail}", 160)
    if not lane:
        return None
    at = hhmm_of(lane.get("bar_close_at"))
    level = _num(lane.get("level"))
    c = _contract(item)
    lean = lean_of(c.get("option_type"), _pay(item).get("side"))
    under = underlying_of(item)
    if level is not None and level > 0 and lean:
        when = f" on the {at} candle" if at else ""
        return plain(f"Trigger: {under} closed {'above' if lean == 'up' else 'below'} {level:,.2f}{when}", 160)
    return plain(f"Trigger: the {at} candle close of {under}", 160) if at else None


def idea_why(item: dict, plain) -> list[str]:
    """Why the idea fired: the rule, the trigger, a stock setup's next reasons and the confirmation summary."""
    lines = [_rule(item, plain), _trigger(item, plain)]
    detail = _detail(item)
    if not isinstance(detail.get("my_strategy"), dict) and not _lane(item):
        reasons = [r for r in detail.get("reasons") or [] if isinstance(r, str) and r.strip()]
        # the rule is the first reason; the entry line repeats the trigger
        lines += [plain(r, 140) for r in reasons[1:] if "trigger" not in r.lower()][:SUPPORT_MAX]
    conf = detail.get("confirmation") if isinstance(detail.get("confirmation"), dict) else {}
    if conf.get("summary"):
        lines.append(plain(f"Confirmations: {conf['summary']}", 160))
    out = []
    for line in lines:
        if line and line not in out:
            out.append(line)
    return out[:WHY_LINES_MAX]


def _level(key: str, name: str, value: Any, sub: str = "") -> dict | None:
    v = _num(value)
    return {"key": key, "name": name, "value": f"{v:,.2f}", "sub": sub} if v is not None and v > 0 else None


def idea_levels(item: dict, plain) -> list[dict]:
    """Entry, stop, every target (the premium for an option, the price for a stock), then the trigger and the
    invalidation on the underlying."""
    lv, detail = desk_action.levels_of(item), _detail(item)
    option = desk_row_kinds.kind_of(item) == "OPTION"
    unit = "premium" if option else ""
    targets = [t for t in (_num(x) for x in (detail.get("targets") or [])) if t is not None and t > 0]
    stop, _, note = desk_action.stop_shown(item)   # the stop in force now, said once with where it started
    out = [_level("entry", "Entry", lv["entry"], unit), _level("stop", "Stop", stop, plain(note) or unit)]
    out += [_level(f"t{i + 1}", f"T{i + 1}", t, unit) for i, t in enumerate(targets)]
    under = underlying_of(item)
    lean = lean_of(_contract(item).get("option_type"), _pay(item).get("side"))
    trigger = _num(detail.get("trigger_level")) or _num(_lane(item).get("level"))
    out.append(_level("trigger", plain(f"Trigger ({under})" if under else "Trigger"), trigger,
                      "the level the setup fired on" if not option else f"{under} level the alert fired on"))
    inval = _num(detail.get("underlying_invalidation"))
    if lean and under:
        sub = plain(f"{under} {'below' if lean == 'up' else 'above'} this cancels the setup")
    else:
        sub = "beyond this the setup is cancelled"
    out.append(_level("invalidation", plain(f"Invalidation ({under})" if under else "Invalidation"), inval, sub))
    return [x for x in out if x]


def checklist(item: dict, plain) -> str | None:
    """T-4388: the five facts to read before taking a bought option, in the case's last why line, 'not known' where unmeasured: the
    direction check made at the signal, NIFTY's trend, the setup's own option record, the spread and the rupees one lot
    loses at the stop. None for anything else. A label only: never the status or the alert."""
    if desk_row_kinds.kind_of(item) != "OPTION":
        return None
    from ideas import family_standing
    from ideas.ideas.priority_list import family_of
    conf = _detail(item).get("confirmation")
    groups = conf.get("groups") if isinstance(conf, dict) and isinstance(conf.get("groups"), dict) else {}
    direction = next((str(g.get("verdict") or "").lower().replace("_", " ") for g in groups.values()
                      if isinstance(g, dict) and g.get("label") == "Direction"), None)
    record = family_standing.option_result(family_of(item) or "")
    liq = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else {}
    spread = _num(liq.get("spread_pct"))
    risk = item.get("risk_1_lot") if isinstance(item.get("risk_1_lot"), dict) else {}
    facts = (("direction", direction), ("NIFTY trend", family_standing.market_today()),
             ("option record", f"{record:+.2f} R after time decay" if record is not None else None),
             ("spread", f"{spread:.1f}%" if spread is not None else None), ("at the stop", risk.get("text")))
    return plain("Check: " + " · ".join(f"{name} {value or 'not known'}" for name, value in facts), 300)


def idea_case(item: dict, plain) -> dict:
    check = checklist(item, plain)
    why = idea_why(item, plain)
    return {"why": [*why, check] if check else why, "levels": idea_levels(item, plain), "chart": chart_of(item)}


# ---------------------------------------------------------------- the rows that are not idea alerts
def level_case(root: str, high: float, low: float) -> dict:
    """An index's last-session high and low: calls alert above the high, puts below the low."""
    # T-4171 (live 19 Nov 2026: 'a MIDCPNIFTY candle' under the card 'Midcap NIFTY'): the index by the name its card has
    from shared.contracts.kite_names import INDEX_LABELS
    name = INDEX_LABELS.get(root, root)
    from ideas import family_standing
    why = [f"A {word} alert can fire when a {name} candle closes {where} {level:,.2f}, the last session's {end}, unless NIFTY trends {against}."
           if family_standing.level_alerts(root, side) else
           f"A {name} close {where} {level:,.2f}, the last session's {end}, is paper only: no {word} alert."
           for side, word, where, level, end, against in (("CE", "call (CE)", "above", high, "high", "down"),
                                                          ("PE", "put (PE)", "below", low, "low", "up"))]
    return {"why": why,
            "levels": [x for x in (_level("ce", "CE above", high, "last session high"),
                                   _level("pe", "PE below", low, "last session low")) if x],
            "chart": {"symbol": root}}


def pick_case(symbol: str, live: dict, plain, extra: list[str] | None = None) -> dict:
    """A watch-list pick: its call, what each level alerts on, its grade; the levels with the price now."""
    from ideas import family_standing
    triggers = [t for t in live.get("triggers") or [] if isinstance(t, dict) and _num(t.get("level"))]
    called = "PE" if str(live.get("call") or "").startswith("PE") else "CE"
    why = [plain(f"Setup: {live['call']}", 140)] if live.get("call") else []
    levels = []
    for i, t in enumerate(triggers):
        side = str(t.get("side") or called).upper()
        where = "above" if side == "CE" else "below"
        level = _num(t.get("level"))
        crossed = str(t.get("state") or "").startswith("crossed")
        said = (f"A {side} alert can fire when {symbol} closes a candle {where} {level:,.2f}"
                if family_standing.level_alerts(symbol, side, live.get("grade")) else
                f"{symbol} closing {where} {level:,.2f} is paper only: no {side} alert")
        why.append(plain(said + (" (already crossed)" if crossed else "."), 140))
        levels.append(_level(f"level{i + 1}", f"{side} {where}", level, "crossed" if crossed else ""))
    why += [plain(x, 160) for x in (live.get("note"), live.get("word")) if x]
    if live.get("grade"):
        why.append(UNTESTED_LINE if live["grade"] == UNTESTED else plain(f"Backtest grade: {live['grade']}", 120))
    why += [x for x in (extra or []) if x]
    levels.append(_level("now", "Now", live.get("price")))
    return {"why": [w for w in why if w][:WHY_LINES_MAX], "levels": [x for x in levels if x], "chart": {"symbol": symbol}}


def waiting_case(link: dict, plain) -> dict:
    """An approved idea waiting for your entry: the entry it was approved at."""
    name = link.get("tradingsymbol") or link.get("name")
    return {"why": [plain("You approved this idea; it waits for your buy in Kite before it lapses.")],
            "levels": [x for x in (_level("entry", "Entry", link.get("entry") or link.get("trigger")),
                                   _level("stop", "Stop", link.get("stop"))) if x],
            "chart": {"symbol": link.get("underlying") or name} if (link.get("underlying") or name) else None}
