"""T-4237 (owner 19 Nov 2026: 'when we get an idea on screen we see almost all the details but the chart snippet is
missing, telling where and when the breakout or breakdown happened ... when I enter without checking the charts I feel the
system gave the alert too late and the option rebounds from there'): the ``trigger`` block of an idea, served with its
case (ideas/idea_detail.py). It answers four plain questions from what the idea itself stored, with no new rule:

* which rule fired (the options lane's source and scenario, the owner's My strategy, or the idea's family by its name in
  the family register: never a code);
* which candle, at what time (IST) and on which candle length, and the level it broke (above / below it), as stored;
* how long after that candle the alert was sent (the lag) and how far the price moved since (the underlying and the
  contract, percent, from the prices the card already holds);
* whether it is late, by the idea's OWN rules and no other threshold: the late-detection or missed-entry stamp of the
  entry (entries.label_late_entries, the T-267 latency target and the entry-age limit), a lane decision made too late
  (MISSED), or the risk gate's premium chase check failing (risk.yaml entry.max_premium_chase_percent, the one chase
  limit). When none of them is stored the block says the lag only.

It also names what the page draws: the identity of the chart to read (the existing chart view), the candle length, and the
levels in their own panes (the level that broke and the underlying's invalidation on the underlying; the entry, the top of
the entry zone (entry plus the chase limit), the stop now and where it started (level_check.stop_pair), the targets on the
contract). The page computes nothing: the percent, the lag, the words and the zone come from here.

Pure: no clock (``today`` is passed), no I/O except the one cached read of the family register's names. Decision support
only: nothing here approves, sizes or orders anything."""
from __future__ import annotations

import os
from datetime import date, datetime
from typing import Any

from ideas import clock
from ideas.desk_view_case import _contract, _detail, _lane, _pay, lean_of, underlying_of
from ideas.desk_view_words import plain
from ideas.ideas import desk_action, desk_row_kinds
from ideas.ideas.level_check import ENTRY_TYPES
from shared.contracts.numeric import finite_number as _num

_names_kept: dict = {"stamp": None, "names": {}}


def family_names() -> dict[str, str]:
    """{family: its name} of the family register (config/family_basis.yaml labels), read again only when the file changed;
    {} when it cannot be read (the family then reads as its own words)."""
    from ideas import family_evidence
    try:
        stamp = os.stat(family_evidence.BASIS_PATH).st_mtime_ns
    except OSError:
        return {}
    if _names_kept["stamp"] != stamp:
        try:
            families = family_evidence.load_basis()["families"]
        except family_evidence.BasisError:
            return {}
        _names_kept.update(stamp=stamp, names={f: str(v["label"]) for f, v in families.items()
                                               if isinstance(v, dict) and v.get("label")})
    return _names_kept["names"]


def _when(value: Any) -> datetime | None:
    return clock.parse_iso_utc(value if isinstance(value, str) else None)


def _stamp(at: datetime | None, today: date | None) -> str | None:
    """The IST clock time (hour and minute) of a time of today, with its date before it for another day; None without a time."""
    if at is None:
        return None
    local = at.astimezone(clock.IST)
    return f"{local:%H:%M}" if today is None or local.date() == today else f"{local.day} {local:%b %H:%M}"


def timeframe_of(minutes: int | None) -> str | None:
    """The chart view's name of a candle length (the Charts page's own: 'minute', '5minute', '15minute'); the page checks it
    against the lengths the chart reads and says when it falls back."""
    return None if not minutes else "minute" if minutes == 1 else f"{minutes}minute"


def lag_words(lag_s: float | None) -> str | None:
    """'2 min later' / '40 s later' / 'in the same moment'; None without a lag."""
    if lag_s is None:
        return None
    if lag_s < 1:
        return "in the same moment"
    return f"{lag_s:.0f} s later" if lag_s < 90 else f"{lag_s / 60:.0f} min later"


def candle_minutes(item: dict, lane: dict, params: dict | None) -> int | None:
    """The candle length the signal was judged on: the options lane's (a shock or index expansion row its own), a stock
    option's, an equity idea's (ideas/idea_rows.bar_minutes: a staged index family 1, a stock option 5, an equity 15); None when the lane's setting cannot be read."""
    if lane:
        from ideas.ideas.option_lane import watch
        block = ((params or {}).get("option_lane") or {})
        own = block.get(lane.get("source")) if lane.get("source") in (watch.SHOCK, watch.INDEX_EXPANSION) else None
        for value in ((own or {}).get("candle_minutes") if isinstance(own, dict) else None, block.get("pick_candle_minutes")):
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                return value
        return None
    from ideas.ideas.idea_rows import bar_minutes
    return bar_minutes(_pay(item).get("family") or item.get("family"), desk_row_kinds.kind_of(item))


def _rule_words(item: dict, lane: dict, names: dict) -> str | None:
    """The rule that fired, in plain words, without the 'Rule:' label."""
    from ideas.desk_view_case import _rule
    said = _rule(item, plain)
    if said:
        return said.removeprefix("Rule: ").strip() or None
    family = _pay(item).get("family") or item.get("family")
    if not family:
        return None
    return plain(names.get(str(family)) or str(family).lower().replace("_", " "), 80) or None


def _signal_words(item: dict, minutes: int | None, level: float | None, lean: str | None) -> str | None:
    """'5-minute close above 25,300': the candle length, the close and the level it broke; else the stored entry trigger
    words of a stock setup, else the candle alone, None when nothing is stored."""
    candle = f"{minutes}-minute " if minutes else ""
    if level is not None and lean:
        return plain(f"{candle}close {'above' if lean == 'up' else 'below'} {level:,.2f}".replace(".00", ""), 120)
    conf = _detail(item).get("confirmation")
    words = str((conf or {}).get("entry_trigger") or "") if isinstance(conf, dict) else ""
    if words:
        return plain(words.split(":", 1)[1] if words.lower().startswith("entry trigger:") else words, 120)
    return plain(f"{candle}candle close", 60) if minutes else None


def _under_prices(item: dict, lane: dict, index_now: dict | None) -> tuple[float | None, float | None, str]:
    """(the underlying's price at the signal, its price now, its name): at the signal from the lane's stored spot, else the
    entry evidence's underlying price, else (a stock) the entry price; now from the index answer or a stock's quote."""
    pay, detail = _pay(item), _detail(item)
    name = underlying_of(item)
    from shared.contracts.kite_names import INDEX_LABELS, index_root
    root = index_root(name)
    evidence = detail.get("evidence") if isinstance(detail.get("evidence"), dict) else {}
    option = desk_row_kinds.kind_of(item) == "OPTION"
    then = next((v for v in (_num(lane.get("spot")), _num(evidence.get("underlying_price")),
                             None if option else _num(pay.get("price"))) if v is not None and v > 0), None)
    eq = item.get("equity_quote") if isinstance(item.get("equity_quote"), dict) else {}
    now = _num((index_now or {}).get(root)) if root else None
    if now is None and not option:
        now = _num(eq.get("ltp"))
    return then, now if now and now > 0 else None, INDEX_LABELS.get(root, name) if root else name


def _pct(then: float | None, now: float | None) -> float | None:
    return round((now - then) / then * 100, 1) if then and now and then > 0 else None


def late_of(item: dict, lane: dict, lag_s: float | None, move_pct: float | None) -> dict | None:
    """The idea's own 'late' verdict: {word: 'Late', why: plain words} when a stored rule of the idea says so; None when
    none does (including when none is stored: the block then says the lag only)."""
    from ideas.ideas.messages import LATE_DETAIL_KEY, MISSED_DETAIL_KEY
    detail = _detail(item)
    missed, late = detail.get(MISSED_DETAIL_KEY), detail.get(LATE_DETAIL_KEY)
    if lane.get("state") == "MISSED":
        return {"word": "Late", "why": plain(str(lane.get("words") or "decided too late"), 140)}
    if isinstance(missed, dict):
        return {"word": "Late", "why": plain(str(missed.get("message") or "the entry was seen too late"), 140)}
    check = desk_action._check(item, "premium_chase")
    if check and check.get("status") == "FAIL":
        pct, limit = _num(check.get("value")), _num(check.get("limit"))
        said = f"the price ran {pct:+.1f} % past the entry" if pct is not None else "the price ran past the entry"
        return {"word": "Late", "why": plain(f"{said}" + (f"; chase limit {limit:g} %" if limit is not None else ""), 140)}
    if isinstance(late, dict):
        return {"word": "Late", "why": plain(str(late.get("reason") or "seen after its target time"), 140)}
    return None


def levels_of(item: dict, level: float | None, lean: str | None) -> dict:
    """The levels the page draws, each in its own pane: ``broke`` / ``invalidation`` on the underlying; ``entry``,
    ``zone_high`` (the entry plus the gate's chase limit, a buy; the mirror for a sell), ``stop_now``, ``stop_initial`` and
    ``targets`` on the contract (or on the stock itself)."""
    lv, detail = desk_action.levels_of(item), _detail(item)
    pair = item.get("stop_pair") if isinstance(item.get("stop_pair"), dict) else {}
    stop_now = _num(pair.get("stop_now")) or lv["stop"]
    stop_initial = _num(pair.get("stop_initial")) or lv["stop"]
    limit = _num((desk_action._check(item, "premium_chase") or {}).get("limit"))
    entry, sign = lv["entry"], desk_row_kinds.sign_of(item)
    zone = round(entry * (1 + sign * limit / 100), 2) if entry and limit is not None and limit > 0 else None
    targets = [t for t in (_num(x) for x in detail.get("targets") or []) if t is not None and t > 0]
    inval = _num(detail.get("underlying_invalidation"))
    return {"broke": level, "direction": lean, "invalidation": inval if inval and inval > 0 else None, "entry": entry,
            "zone_high": zone, "stop_now": stop_now if stop_now and stop_now > 0 else None,
            "stop_initial": stop_initial if stop_initial and stop_initial > 0 else None, "targets": targets}


def trigger_of(item: dict, *, index_now: dict | None = None, today: date | None = None, params: dict | None = None,
               names: dict | None = None) -> dict | None:
    """The trigger block of an idea's entry row, or None for a row that is no entry (an update, an exit, an index plan).
    ``index_now``: {root: last price}; ``today``: the IST day (a signal of another day says its date); ``params``: the
    ideas.yaml settings (the lane's candle length); ``names``: {family: name} (the register, read when not given)."""
    pay, lane = _pay(item), _lane(item)
    kind = str(pay.get("event_type") or "").upper()
    if not lane and kind and kind not in ENTRY_TYPES:   # an update, an exit or a watch: no signal candle of its own
        return None
    detail, contract = _detail(item), _contract(item)
    late_stamp = detail.get("late_detection") if isinstance(detail.get("late_detection"), dict) else {}
    life = item.get("lifecycle") if isinstance(item.get("lifecycle"), dict) else {}
    signal = _when(lane.get("bar_close_at")) or _when(late_stamp.get("bar_time")) or _when(item.get("bar_time")) \
        or _when(item.get("event_at"))
    alert = _when(life.get("sent_at")) or _when(item.get("received_at")) or _when(lane.get("fired_at"))
    lag = (alert - signal).total_seconds() if signal and alert and alert >= signal else None
    minutes = candle_minutes(item, lane, params)
    level = _num(lane.get("level")) or _num(detail.get("trigger_level"))
    level = level if level is not None and level > 0 else None
    lean = lean_of(contract.get("option_type"), pay.get("side"))
    then_u, now_u, under = _under_prices(item, lane, index_now)
    lv = desk_action.levels_of(item)
    option = desk_row_kinds.kind_of(item) == "OPTION"
    from ideas import desk_view_facts
    now_c = desk_view_facts.now_price(item) if option else None
    move_u, move_c = _pct(then_u, now_u), _pct(lv["entry"], now_c) if option else None
    late = late_of(item, lane, lag, move_u if move_u is not None else move_c)
    rule = _rule_words(item, lane, names if names is not None else family_names())
    words = _signal_words(item, minutes, level, lean)
    at_text, alert_text = _stamp(signal, today), _stamp(alert, today)
    moved = [f"{under} {move_u:+.1f} %" if move_u is not None else None,
             f"option {move_c:+.1f} %" if move_c is not None else None]
    moved = [m for m in moved if m]
    lag_text = lag_words(lag)
    sent = [f"Signal {at_text}" + (f" ({words})" if words else "") if at_text else "Signal time not stored",
            f"alert {alert_text}" + (f", {lag_text}" if lag_text else "") if alert_text else None,
            f"{', '.join(moved)} since the signal" if moved else None]
    chart = {"symbol": underlying_of(item) or None, "contract": contract.get("tradingsymbol") if option else None,
             "exchange": (contract.get("exchange") or pay.get("exchange")) if option else pay.get("exchange"),
             "kind": "OPTION" if option else desk_row_kinds.kind_of(item),
             "strike": _num(contract.get("strike")), "option_type": contract.get("option_type"),
             "timeframe": timeframe_of(minutes)}
    return {"rule": rule, "lines": {"rule": f"Rule: {rule}" if rule else "Rule: not recorded on this idea",
                                    "signal": " · ".join(x for x in sent if x)},
            "signal": {"at": signal.isoformat() if signal else None, "at_text": at_text, "candle_minutes": minutes,
                       "level": level, "direction": lean, "words": words},
            "alert": {"at": alert.isoformat() if alert else None, "at_text": alert_text, "lag_s": None if lag is None else round(lag, 1),
                      "lag_text": lag_text},
            "moved": {"underlying": {"name": under, "at_signal": then_u, "now": now_u, "pct": move_u},
                      "contract": {"at_signal": lv["entry"] if option else None, "now": now_c, "pct": move_c}},
            "late": late, "levels": levels_of(item, level, lean), "chart": chart}
