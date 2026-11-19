"""Owner 11 Nov 2026 ("the Desk used to show more information"): the facts the old Desk list card showed on each idea row,
served again with the Desk view's row (ideas/desk_view.py idea_row), from what the monitor build already holds:

* ``chips``: the row's asset (index option / stock option / stock), the expiry of a stock option ("Expires today",
  "Expires in 3 sessions"; an index option states its expiry in its own line), My strategy, and the server's
  not-actionable word (target already hit, premium already ran, ...);
* ``lines``: a few short plain lines under the numbers: the risk for one lot and since when a Ready idea is ready, the
  backtest advice, a watched idea's paper result, the alert price against the price now, how old the levels are, the
  idea's own lines (stock score, another idea type agrees, the expiry of an index option, minutes to the plan exit);
* ``R:R`` among the numbers, to each target by name ('T1 1.00 · T2 1.50', T-3909).

The old card drew these from the same fields in the browser (lib/desk-logic desk-rows.js rowView, deleted 8 Nov). Every
word goes through ``desk_view.plain``. Pure: no clock of its own (the session calendar counts expiry sessions from the
build's ``as_of``). Decision support only: nothing here approves, sizes or orders anything.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from ideas.ideas import desk_action, my_strategies
from ideas.ideas import desk_row_kinds
from shared.session import IST
from shared.contracts.numeric import finite_number as _num
from ideas.clock import hhmm_of

ASSET_WORDS = {"index_option": "Index option", "stock_option": "Stock option", "stock": "Stock"}
LINES_MAX = 5          # the row keeps its height: the rest of the facts are in the case cards
IDEA_LINES_MAX = 2
# T-3812 reopened (live 19 Nov 2026, on a sent idea: 'Setup score 53.6 (weights UNCALIBRATED)', 'PULLBACK is UNPROVEN
# (class s4 short term reversal)'): words the stored lines carry for the record, said plainly on the card
_CLASS_CODE = re.compile(r"\s*\(class s\d+[^)]*\)")
_CARD_WORDS = (("(weights UNCALIBRATED)", "(a first-estimate score, not yet checked against results)"),
               (" is UNPROVEN", " is not proven on paper yet"))


def card_words(text: Any) -> str:
    """A stored line as the card says it: no setup class code, no 'UNCALIBRATED' / 'UNPROVEN' label words."""
    out = _CLASS_CODE.sub("", str(text or ""))
    for old, new in _CARD_WORDS:
        out = out.replace(old, new)
    return out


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


def rr_values(lv: dict, item: dict | None = None) -> list[float | None]:
    """T-3909 (live 17 Nov 2026: every option card read "T1 158.40 ... R:R 1.50" while T1 was 1R away; the 1.50 was the
    served ``reward_risk`` on the configured T2 basis, risk.yaml entry.rr_basis): the reward:risk to EACH target, by
    position, from the one helper (T-1522, ideas/reward_risk.py), side-signed (a sell's stop sits above its entry).
    [] without an entry and a stop on the loss side."""
    from ideas import reward_risk
    pay = (item or {}).get("payload") if isinstance((item or {}).get("payload"), dict) else {}
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    targets = [t if (_num(t) or 0) > 0 else None   # an unset target is stored as 0
               for t in (detail.get("targets") if isinstance(detail.get("targets"), list) else [])[:2]] or [lv.get("t1")]
    side = "SELL" if desk_row_kinds.sign_of(item or {}) < 0 else "BUY"
    return reward_risk.per_target(lv.get("entry"), lv.get("stop"), targets, side)


def rr_value(lv: dict, item: dict | None = None) -> float | None:
    """The reward:risk to T1 (the R:R under 1 chip's measure); None without the levels."""
    rs = rr_values(lv, item)
    return _num(rs[0]) if rs else None


def rr(lv: dict, item: dict | None = None) -> str | None:
    """The idea's reward:risk as shown, naming the target each ratio is to: 'T1 1.00 · T2 1.50' ('T1 1.80' with one
    target); None without the levels."""
    shown = [f"T{i + 1} {r:.2f}" for i, r in enumerate(rr_values(lv, item)) if r is not None]
    return " · ".join(shown) or None


def now_price(item: dict) -> float | None:
    """T-3918 (live 17 Nov 2026: every option card read 'Now 124.00' in its numbers and 'Alert ..., now 124.60' in its
    lines, the bid against the ask): the ONE price an idea card calls now, what a new entry would pay at this quote
    (the ask for a buy, the bid for a sell; a stock its last price; desk_action.live_prices), the other side when that
    side is missing. The numbers' Now and the alert line both read it."""
    entry_side, exit_side = desk_action.live_prices(item, display=True)
    return _num(entry_side) if _num(entry_side) is not None else _num(exit_side)


def alert_vs_now(item: dict, lv: dict, ready: bool = False) -> str | None:
    """'alert 110.55, now 116.33 (+5.2%)': the alert price against the price now (an entry card with both). T-3842 (owner
    17 Nov 2026: a Midcap call read Ready while its premium sat 6 % under the alert price): a Ready card whose price
    moved against its side says so first, side-signed ('Ready · 6.1 % under the alert price: ...' for a buy, 'over'
    for a sell)."""
    entry = _num(lv.get("entry"))
    now_in = now_price(item)
    if entry is None or now_in is None or entry <= 0:
        return None
    pct = (now_in - entry) / entry * 100
    if ready and desk_row_kinds.sign_of(item) * pct < 0 and round(abs(pct), 1) > 0:
        where = "under" if pct < 0 else "over"
        return f"Ready · {abs(pct):.1f} % {where} the alert price: alert {entry:,.2f}, now {now_in:,.2f}"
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


def in_play(item: dict, group: str | None = None) -> dict | None:
    """T-2778: the advisory 'Stock in play' chip (news on the stock in the last hours; RESEARCH, never a gate), its
    sentence as the chip's title. T-4035 (live 17 Nov 2026: 'Stock in play' on Buy SENSEX NOV 82600 CE): never on an
    index option. The label's study measured a stock after its own company story (ideas/news_in_play.py); a story
    tagged with an index name is not that, and an index is not a stock."""
    fact = item.get("news_in_play") if isinstance(item.get("news_in_play"), dict) else None
    if group == "index_option" or not fact or not fact.get("text"):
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
        # T-3812 reopened (live 19 Nov 2026: 'NIFTY downtrend' on a MIDCPNIFTY idea read as that index's own trend): the
        # regime is the market's, read on NIFTY; on another index's idea it says so
        from shared.contracts.kite_names import index_root
        root = index_root(str(pay["symbol"])) if pay.get("symbol") else None
        words = str(regime).replace("_", " ")
        out["regime"] = plain(f"NIFTY {words}" if root in (None, "NIFTY") else f"Market regime, read on NIFTY: {words}")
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
           "quote_at": hhmm_of(quote.get("quote_at")) if quote.get("quote_at") else None}
    return {k: v for k, v in out.items() if v}


def my_grade(item: dict) -> str | None:
    """T-3358: a My strategy row's grade word as the options lane recorded it on the alert (payload option_lane.grade:
    "Proven" / "Small edge" / "No edge yet" / "Not graded"); None when the row carries none."""
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    lane = pay.get("option_lane") if isinstance(pay.get("option_lane"), dict) else {}
    grade = lane.get("grade")
    return grade.strip() if isinstance(grade, str) and grade.strip() else None


def extras(item: dict, group: str, ready: bool, as_of: Any, plain) -> dict:
    """{chips: [{text, tone}], lines: [str]} of one idea row (``plain``: desk_view.plain); ``setting`` (regime and
    scenario, see setting()) on an options-lane alert."""
    chips = [{"text": ASSET_WORDS[group], "tone": "mute"}] if group in ASSET_WORDS else []
    if (exp := expiry_chip(item, group, as_of)):
        chips.append({"text": exp, "tone": "act" if exp == "Expires today" else "mute"})
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    if detail.get("my_strategy") or item.get("my_strategy"):
        # T-3358: the evidence grade on every My strategy row ("My strategy · No edge yet"), from the lane's facts
        grade = my_grade(item)
        chips.append({"text": f"My strategy · {grade}" if grade else "My strategy",
                      "tone": "act" if grade == my_strategies.NO_EDGE_WORD else "info"})
    if isinstance(item.get("not_actionable"), str) and item["not_actionable"]:
        chips.append({"text": plain(item["not_actionable"]), "tone": "mute"})
    if (news := in_play(item, group)):
        chips.append({**news, "title": plain(news["title"], 240)})
    if index_frozen(group, as_of):
        chips.append({"text": "Index closed", "tone": "act",
                      "title": "The index has closed for the day while its options still trade: the underlying no longer moves."})
    lines: list[str] = []
    risk = item.get("risk_1_lot") if isinstance(item.get("risk_1_lot"), dict) else {}
    if ready:
        since, checked = hhmm_of(item.get("ready_since")), hhmm_of(item.get("checked_at"))   # T-3842: last passing check
        lines.append(" · ".join(x for x in (plain(risk.get("text")), f"Ready since {since}" if since else "Ready now",
                                            f"checked {checked}" if checked else "") if x))
    advice = item.get("backtest_advisory") if isinstance(item.get("backtest_advisory"), dict) else {}
    if advice.get("text"):
        lines.append(plain(card_words(advice["text"]), 120))
    if not ready and isinstance(item.get("paper"), str) and item["paper"]:
        lines.append(plain(item["paper"], 120))
    if (moved := alert_vs_now(item, desk_action.levels_of(item), ready)):
        lines.append(moved)
    if isinstance(item.get("levels_age"), str) and item["levels_age"]:
        lines.append(plain(item["levels_age"].split(" (")[0]))
    own = item.get("idea_lines") if isinstance(item.get("idea_lines"), list) else []
    lines += [plain(card_words(x), 120) for x in own[:IDEA_LINES_MAX]]
    out = {"chips": chips, "lines": [x for x in lines if x][:LINES_MAX]}
    if (where := setting(item, plain)):
        out["setting"] = where
    from ideas import news_sentiment   # T-4119: the news-flow sentence, company facts and the against-the-flow chip
    flow_chips, flow_lines = news_sentiment.display(item, plain)
    if flow_lines:
        out["chips"] = chips + flow_chips
        out["news_sentiment"] = {"lines": flow_lines, "against": bool(flow_chips)}
    return out
