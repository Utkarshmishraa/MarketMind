"""Owner 11 Nov 2026 ("the Desk used to show more information"): the facts the old Desk list card showed on each idea row,
served again with the Desk view's row (ideas/desk_view.py idea_row), from what the monitor build already holds:

* ``chips``: the row's asset (index option / stock option / stock), the expiry of a stock option ("Expires today",
  "Expires in 3 sessions"; an index option states its expiry in its own line), My strategy, and the server's
  not-actionable word (target already hit, premium already ran, ...);
* ``lines``: a few short plain lines under the numbers: the risk for one lot and since when a Ready idea is ready, the
  backtest advice, a watched idea's paper result, the alert price against the price now, how old the levels are, the
  idea's own lines (stock score, another idea type agrees, the expiry of an index option, minutes to the plan exit);
* ``R:R`` among the numbers (reward to T1 over risk to the stop).

The old card drew these from the same fields in the browser (lib/desk-logic desk-rows.js rowView, deleted 8 Nov). Every
word goes through ``desk_view.plain``. Pure: no clock of its own (the session calendar counts expiry sessions from the
build's ``as_of``). Decision support only: nothing here approves, sizes or orders anything.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from ideas.ideas import desk_action
from ideas.ideas.series import IST
from shared.contracts.numeric import finite_number as _num

ASSET_WORDS = {"index_option": "Index option", "stock_option": "Stock option", "stock": "Stock"}
LINES_MAX = 5          # the row keeps its height: the rest of the facts are in the case cards
IDEA_LINES_MAX = 2


def _clock(value: Any) -> str | None:
    from ideas.clock import ist_hhmm
    try:
        return ist_hhmm(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (TypeError, ValueError):
        return None


def _day(value: Any) -> date | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(IST).date()
    except (TypeError, ValueError):
        try:
            return date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return None


def expiry_chip(item: dict, group: str, as_of: Any) -> str | None:
    """A stock option's expiry in sessions ("Expires today", "Expires in 2 sessions") on the session calendar."""
    if group != "stock_option":
        return None
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    expiry, today = _day(contract.get("expiry")), _day(as_of or item.get("event_at"))
    if expiry is None or today is None or expiry < today:
        return None
    if expiry == today:
        return "Expires today"
    import shared.session
    n = shared.session.sessions_between(today, expiry)
    return f"Expires in {n} session{'' if n == 1 else 's'}"


def rr(lv: dict, item: dict | None = None) -> str | None:
    """The idea's reward:risk ('1.80'), from the one helper (T-1522, ideas/reward_risk.py): the card's own figure on its
    configured basis when it carries one, else to T1; None without the levels."""
    from ideas import reward_risk
    served = _num((item or {}).get("reward_risk"))
    if served is None:
        rs = reward_risk.per_target(lv.get("entry"), lv.get("stop"), [lv.get("t1")])
        served = _num(rs[0]) if rs else None
    return f"{served:.2f}" if served is not None else None


def alert_vs_now(item: dict, lv: dict) -> str | None:
    """'alert 110.55, now 116.33 (+5.2%)': the alert price against the price now (an entry card with both)."""
    entry = _num(lv.get("entry"))
    now_in, _ = desk_action.live_prices(item, display=True)
    now_in = _num(now_in)
    if entry is None or now_in is None or entry <= 0:
        return None
    pct = (now_in - entry) / entry * 100
    return f"Alert {entry:,.2f}, now {now_in:,.2f} ({pct:+.1f}%)"


def index_frozen(group: str, as_of: Any) -> bool:
    """An index option after the index's own close while F&O still trades (a session whose INDEX segment closes before
    FO, shared.session): the underlying no longer moves, so the old card said INDEX FROZEN."""
    if group != "index_option":
        return False
    try:
        at = datetime.fromisoformat(str(as_of).replace("Z", "+00:00")).astimezone(IST)
    except (TypeError, ValueError):
        return False
    import shared.session
    if shared.session.session_of(at) != at.date():
        return False
    index_close = shared.session.resolve_time("INDEX.close", at.date())
    fo_close = shared.session.resolve_time("FO.close", at.date())
    return bool(index_close and fo_close and index_close < fo_close and index_close <= at.time() < fo_close)


def in_play(item: dict) -> dict | None:
    """T-2778: the advisory 'Stock in play' chip (news on the stock in the last hours; RESEARCH, never a gate), its
    sentence as the chip's title."""
    fact = item.get("news_in_play") if isinstance(item.get("news_in_play"), dict) else None
    if not fact or not fact.get("text"):
        return None
    return {"text": "Stock in play", "tone": "info", "title": str(fact["text"])}


def setting(item: dict, plain) -> dict | None:
    """Owner 12 Nov 2026 (the Desk's "Take this?" summary): NIFTY's regime and the scenario an options-lane alert was
    judged in, from the lane's own audit on the alert (option_lane.audit.build: ``regime.state``, ``scenario.name`` and
    its maturity label, EXPERIMENTAL / SHADOW-VALIDATED, '' when approved) and what it used (trace()). None for any other
    idea."""
    from ideas.ideas.option_lane.record import PAYLOAD_KEY
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    lane = next((x for x in (detail.get(PAYLOAD_KEY), pay.get(PAYLOAD_KEY)) if isinstance(x, dict)), None)
    audit = (lane or {}).get("audit") if isinstance((lane or {}).get("audit"), dict) else {}
    regime = (audit.get("regime") or {}).get("state") if isinstance(audit.get("regime"), dict) else None
    scenario = audit.get("scenario") if isinstance(audit.get("scenario"), dict) else {}
    out = {}
    if regime:
        out["regime"] = plain(f"NIFTY {str(regime).replace('_', ' ')}")
    if scenario.get("name"):
        out["scenario"] = plain(scenario["name"], 60)
    maturity = scenario.get("label") if "label" in scenario else (lane or {}).get("maturity")
    if out and maturity:
        out["maturity"] = plain(str(maturity).replace("-", " ").capitalize())
    out.update(trace(audit))
    return out or None


def _strategy_words(code: Any) -> str:
    """A lane strategy id in plain words: OPTION_LANE -> 'option lane', OL-BASELINE-REGIME-ROUTER -> 'options lane
    baseline regime router'."""
    words = [w for w in re.split(r"[-_\s]+", str(code or "").strip().lower()) if w]
    return " ".join("options lane" if w == "ol" else w for w in words)


def trace(audit: dict) -> dict:
    """MM-MVP-028 (T-3299): what an options-lane alert used, from its own audit: the strategy (plain words), the config
    hash (already short: 12 hex, as option_lane.config_hash prints it) and the IST time of the quote it was judged on.
    Only the keys the audit carries."""
    quote = audit.get("quote") if isinstance(audit.get("quote"), dict) else {}
    out = {"strategy_id": _strategy_words(audit.get("strategy_id")),
           "config_hash": str(audit.get("config_hash") or ""),
           "quote_at": _clock(quote.get("quote_at")) if quote.get("quote_at") else None}
    return {k: v for k, v in out.items() if v}


def extras(item: dict, group: str, ready: bool, as_of: Any, plain) -> dict:
    """{chips: [{text, tone}], lines: [str]} of one idea row (``plain``: desk_view.plain); ``setting`` (regime and
    scenario, see setting()) on an options-lane alert."""
    chips = [{"text": ASSET_WORDS[group], "tone": "mute"}] if group in ASSET_WORDS else []
    if (exp := expiry_chip(item, group, as_of)):
        chips.append({"text": exp, "tone": "act" if exp == "Expires today" else "mute"})
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    if detail.get("my_strategy") or item.get("my_strategy"):
        chips.append({"text": "My strategy", "tone": "info"})
    if isinstance(item.get("not_actionable"), str) and item["not_actionable"]:
        chips.append({"text": plain(item["not_actionable"]), "tone": "mute"})
    if (news := in_play(item)):
        chips.append({**news, "title": plain(news["title"], 240)})
    if index_frozen(group, as_of):
        chips.append({"text": "Index closed", "tone": "act",
                      "title": "The index has closed for the day while its options still trade: the underlying no longer moves."})
    lines: list[str] = []
    risk = item.get("risk_1_lot") if isinstance(item.get("risk_1_lot"), dict) else {}
    if ready:
        since = _clock(item.get("ready_since"))
        lines.append(" · ".join(x for x in (plain(risk.get("text")), f"Ready since {since}" if since else "Ready now") if x))
    advice = item.get("backtest_advisory") if isinstance(item.get("backtest_advisory"), dict) else {}
    if advice.get("text"):
        lines.append(plain(advice["text"], 120))
    if not ready and isinstance(item.get("paper"), str) and item["paper"]:
        lines.append(plain(item["paper"], 120))
    if (moved := alert_vs_now(item, desk_action.levels_of(item))):
        lines.append(moved)
    if isinstance(item.get("levels_age"), str) and item["levels_age"]:
        lines.append(plain(item["levels_age"].split(" (")[0]))
    own = item.get("idea_lines") if isinstance(item.get("idea_lines"), list) else []
    lines += [plain(str(x), 120) for x in own[:IDEA_LINES_MAX]]
    out = {"chips": chips, "lines": [x for x in lines if x][:LINES_MAX]}
    if (where := setting(item, plain)):
        out["setting"] = where
    return out


def my_sides(result: dict) -> str | None:
    """T-3144: 'My strategy signals today: 2 long (calls), 1 short (puts)' (the monitor's alert statistics)."""
    stats = result.get("alert_stats") if isinstance(result.get("alert_stats"), dict) else {}
    sides = stats.get("my_signals") if isinstance(stats.get("my_signals"), dict) else {}
    long_, short = _num(sides.get("long")) or 0, _num(sides.get("short")) or 0
    if not (long_ or short):
        return None
    return f"My strategy signals today: {long_:.0f} long (calls), {short:.0f} short (puts)"


def alert_load(result: dict) -> str | None:
    """'Alert load: 12 alerts in the last 15 min (normal)' from the monitor build's alert statistics."""
    stats = result.get("alert_stats") if isinstance(result.get("alert_stats"), dict) else {}
    n, minutes, level = _num(stats.get("current_window")), _num(stats.get("window_minutes")), stats.get("level")
    if n is None or minutes is None:
        return None
    word = f" ({str(level).lower()})" if level else ""
    return f"Alert load: {n:,.0f} alert{'' if n == 1 else 's'} in the last {minutes:,.0f} min{word}"
