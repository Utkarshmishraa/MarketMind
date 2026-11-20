"""Owner 9 Nov 2026 ("refactor, not change"): the selected Desk idea's case cards, as ONE prepared read.

The old Desk drew each selected idea's case in the browser from ~15 reads (deleted with it in the 8 Nov rebuild). The
same facts come back here, built on demand for one idea from the one /monitor build and the idea's full record (the
case-file read GET /inbox/{event_id}), kept by ideas/desk_view_router.py until the idea or the monitor build changes.
The cards, in the old Desk's order (act now, watch, information):

* decision: Ready - verified (and why) or the one reason it waits; when it lapses; the four plain questions; the chase,
  paper and the idea's own stated lines; the entry's confirmation summary;
* levels: entry, stop, every target with its rupees per lot, the price now, the paper result if taken at the trigger;
* exit liquidity: the quote's spread, volume and open interest against their limits (a thin or quoteless contract);
* plan: the idea placed against the index levels the options alert on (the last session's high and low);
* past results: the backtest figure after costs (advice only, never a block) and the setup's edge record (ideas/edge_record.py);
* trigger (T-4237, served beside the cards, drawn as the Signal card): which rule fired, the signal candle and its level, the
  lag to the alert, the move since and the idea's own late word (ideas/desk_view_trigger.py);
* events: this idea's alerts and status changes, newest first.

The Size card (Kite's margin), the strike context (the option chain), the chart, the AI note and the lesson are read by
the page for the selected idea only, from the ``size``, ``strike``, ``chart`` and ``idea_id`` facts served here.

The builders are the server's own card builders (ideas/ideas/desk_action.py), the old Desk's Against the plan rule
(lib/desk-logic/against-plan.js leanOf / againstPlan) and its past-results wording. Every word goes through
desk_view_words.plain (no ticket numbers or internal codes). Pure: no clock, no I/O. Decision support only: nothing here
approves, sizes or orders anything.
"""
from __future__ import annotations

import logging
from typing import Any

from ideas import clock, desk_view, desk_view_kinds, desk_view_trigger
from ideas import desk_view_words
from ideas.desk_view_words import plain, price
from ideas.desk_view_case import chart_of, lean_of
from ideas.ideas import desk_action
from ideas.ideas import desk_row_kinds
from shared.contracts import kite_names, strategy_legs
from shared.contracts.numeric import finite_number as _num

_log = logging.getLogger(__name__)
EVENTS_MAX = 40
# T-3921: an alert's state now (alerts.service states, as the alert history serves them) in one plain word
ALERT_STATE_WORDS = {"FIRING": "open", "ACKED": "seen", "RESOLVED": "closed", "EXPIRED": "expired",
                     "DISMISSED": "cleared"}
PLAIN_QUESTIONS = {"made_money": "Has this kind of setup made money before?",
                   "gain_vs_loss": "Is the possible gain bigger than the possible loss?",
                   "exit_easily": "Can you get out easily?", "on_time": "Is it still on time?"}
PLAIN_TONE = {"GREEN": "ok", "AMBER": "act", "RED": "crit", "GREY": "info"}
TONE = {"good": "ok", "warn": "act"}
LIVE, MODELLED = "LIVE", "MODELLED_BACKTEST"   # provenance codes, worded by the page (lib/ui-core/provenance.js)


def _pay(item: dict) -> dict:
    return item.get("payload") if isinstance(item.get("payload"), dict) else {}


def _detail(item: dict) -> dict:
    d = _pay(item).get("detail")
    return d if isinstance(d, dict) else {}


def _contract(item: dict) -> dict:
    c = _pay(item).get("contract")
    return c if isinstance(c, dict) else {}


def _row(key: str, label: str, value: Any, sub: Any = None, tone: str = "") -> dict:
    return {"key": key, "label": plain(label), "value": plain(str(value)) if value not in (None, "") else "—",
            "sub": plain(str(sub)) if sub else "", "tone": tone}


# ---------------------------------------------------------------- the cards
def plain_answers(item: dict) -> list[dict]:
    """The four plain questions (old desk-model.js plainOf): the full form of the detail read, or the list's compact one."""
    p = item.get("plain") or _pay(item).get("plain")
    if not isinstance(p, dict):
        return []
    ids = list(PLAIN_QUESTIONS)
    if isinstance(p.get("questions"), list):
        qs = p["questions"]
    elif isinstance(p.get("q"), list):
        qs = [{"id": ids[i], "colour": a[0], "answer_text": a[1]} if isinstance(a, list) and len(a) > 1 and i < len(ids)
              else a for i, a in enumerate(p["q"])]
    else:
        qs = []
    out = []
    for q in qs:
        if not isinstance(q, dict):
            continue
        colour = str(q.get("colour") or q.get("color") or "GREY").upper()
        qid = str(q.get("id") or "")
        out.append({"id": qid, "question": plain(q.get("question") or PLAIN_QUESTIONS.get(qid) or qid),
                    "text": plain(q.get("answer_text") or q.get("text") or "Unknown"),
                    "tone": PLAIN_TONE.get(colour, "info")})
    return out


def decision_card(item: dict, lane: str) -> dict:
    lv = desk_action.levels_of(item)
    ready = item.get("desk_action") == desk_action.TAKE and lane != "held"
    if ready:
        verdict = {"tone": "ok", "text": plain(f"Ready - verified: {item.get('why_take') or 'every check passes'}")}
    else:
        reason = item.get("watch_reason") or (item.get("paper_only") or {}).get("reason") \
            or (desk_action.readiness_reason(item) or (None,))[0]
        verdict = {"tone": "act", "text": plain(f"Watch: {reason}" if reason else "Watch: not ready to take yet")}
    notes = []
    if (chase := desk_action.chase_reason(item, lv)):
        notes.append({"tone": "act", "text": plain(chase)})
    if (risk := desk_action.risk_1_lot(item, lv)):
        notes.append({"tone": "info", "text": plain(risk["text"])})
    notes += [{"tone": "info", "text": plain(line)} for line in desk_action.idea_lines(item)]
    conf = _detail(item).get("confirmation")
    if isinstance(conf, dict) and conf.get("summary"):
        notes.append({"tone": "info", "text": plain(conf["summary"])})
    lapse = item.get("lapse_at") or item.get("expires_at")
    return {"id": "decision", "title": "Decision", "provenance": LIVE, "verdict": verdict,
            "lapse": plain(f"Lapses {desk_view_words._stamp(lapse)}") if desk_view_words._stamp(lapse) else "",
            "answers": plain_answers(item), "notes": notes}


def levels_card(item: dict) -> dict | None:
    """Entry, stop, every target with the rupees from the entry for one lot (an option or future) or one share (a
    stock), the price now (old desk-view.js levelsCardOf). T-3923 (live 17 Nov 2026: Buy AARTIPHARM read 'Stop 964.90
    (-₹66 per lot)'): a cash stock has no lot; its unit is the share, to the paisa."""
    lv = desk_action.levels_of(item)
    targets = [t for t in (_num(x) for x in (_detail(item).get("targets") or [])) if t is not None and t > 0]
    if lv["entry"] is None and lv["stop"] is None and not targets:
        return None
    lot, entry, sign = lv["lot"], lv["entry"], desk_row_kinds.sign_of(item)
    in_lots = desk_row_kinds.kind_of(item) in desk_row_kinds.QUOTED_KINDS
    unit = "lot" if in_lots else "share"

    def per_unit(level):
        if entry is None or level is None or not lot:
            return None
        rupees = f"{abs(level - entry) * lot:,.0f}" if in_lots else f"{abs(level - entry) * lot:,.2f}"
        return f"{'+' if sign * (level - entry) >= 0 else '-'}₹{rupees} per {unit}"
    rows = [_row("entry", "Entry", price(entry)), _row("stop", "Stop", price(lv["stop"]), per_unit(lv["stop"]), "act")]
    rows += [_row(f"t{i + 1}", f"T{i + 1}", price(t), per_unit(t)) for i, t in enumerate(targets)]
    rows.append(_row("now", "Now", desk_view.idea_now(item)))
    paper = desk_action.paper_block(item, lv)
    what = "option premium" if desk_row_kinds.kind_of(item) == "OPTION" else "price"
    return {"id": "levels", "title": "Trade levels", "provenance": LIVE, "rows": rows,
            "note": plain(f"{what} in ₹, per {unit}" + (" where known" if in_lots else "")),
            "text": plain(paper) if paper else ""}


def exit_card(item: dict, lane: str) -> dict | None:
    """A thin or quoteless contract's exit facts (the old Desk's Exit liquidity card)."""
    q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    if desk_row_kinds.kind_of(item) not in desk_row_kinds.QUOTED_KINDS:
        return None
    if lane != "hard_to_exit" and not item.get("hard_to_exit") and (q or {}).get("verdict") == "OK":
        return None
    ok, words = desk_action.liquidity_check(item)
    q = q or {}
    lim = q.get("limits") if isinstance(q.get("limits"), dict) else {}

    def fact(key, label, value, limit, fmt):
        v, lmt = _num(value), _num(limit)
        return _row(key, label, fmt(v) if v is not None else None, f"limit {fmt(lmt)}" if lmt is not None else None)
    rows = [fact("spread", "Spread", q.get("spread_pct"), lim.get("max_spread_pct"), lambda v: f"{v:g}%"),
            fact("volume", "Volume", q.get("volume_lots"), lim.get("min_volume_lots"), lambda v: f"{v:,.0f} lots"),
            fact("oi", "Open interest", q.get("oi_lots"), lim.get("min_oi_lots"), lambda v: f"{v:,.0f} lots"),
            _row("bid", "Bid / ask", " / ".join(p for p in (price(q.get("bid")), price(q.get("ask"))) if p) or None)]
    return {"id": "exit-liquidity", "title": "Exit liquidity", "provenance": LIVE, "rows": rows,
            "text": plain(words), "tone": "ok" if ok else "act"}


def plan_card(item: dict, levels: dict | None, index_now: dict | None) -> dict:
    """The idea against the day's index plan (old against-plan.js againstPlan). The plan is now the levels the options
    alert on: an index's last-session high (calls above) and low (puts below)."""
    c, pay = _contract(item), _pay(item)
    under = str(c.get("underlying") or pay.get("symbol") or item.get("symbol") or "").upper()
    root = kite_names.index_root(under) or under
    card = {"id": "plan", "title": "Against the plan"}
    if kite_names.index_root(under) is None:   # owner 13 Nov 2026: every index the lane watches has a plan, not two
        return {**card, "state": "other", "text": plain(f"The day's plan is for the indices; this idea is on "
                                                        f"{under or 'another symbol'}")}
    lean = lean_of(c.get("option_type"), pay.get("side"))
    if lean is None:
        return {**card, "state": "no-side", "text": "Side not known, so it cannot be placed against the plan"}
    pair = (levels or {}).get(root)
    level = _num(pair[0] if lean == "up" else pair[1]) if pair else None
    if level is None:
        return {**card, "state": "no-plan", "text": f"No {root} {'high' if lean == 'up' else 'low'} of the last session"}
    head = f"Plan: {'calls above' if lean == 'up' else 'puts below'} {price(level)}"
    now = _num((index_now or {}).get(root))
    if now is None:
        return {**card, "state": "no-price", "text": f"{head} · {root} price not available"}
    agrees = now > level if lean == "up" else now < level
    return {**card, "state": "agrees" if agrees else "not-yet",
            "text": f"{head} · now {price(now)} · {'agrees' if agrees else 'not yet'}"}


def past_card(item: dict) -> dict:
    """The backtest figure after costs (advice only, never a block) and whether it passes."""
    adv = desk_action.backtest_advisory(item)
    passes, words = desk_action.backtest_figure(item)
    from ideas import edge_record
    return {"id": "past", "title": "Past results", "provenance": MODELLED, "tone": TONE.get(adv.get("tone"), "act"),
            "text": plain(adv.get("text")), "rows": [_row("figure", "Verdict", words, None, "ok" if passes else "act")],
            "edge": edge_record.for_card(item)}   # owner 19 Nov 2026: the setup's measured edge, one cached table read


def session_alert_rows(item: dict, open_alerts: list[dict]) -> list[dict]:
    """T-3921 (17 Nov: 'No alerts on this idea yet' on an idea that alerted at 10:21 and 10:23): the idea's alerts of
    the session are the alert history's rows (ideas/alert_history.py, every firing in every state), attached to the
    item as ``session_alerts`` by alert_history.with_idea_alerts. The monitor build's alerts are only the OPEN ones; they
    are used only when the history could not be read (``session_alerts`` absent or None)."""
    rows = item.get("session_alerts")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else list(open_alerts)


def events_card(item: dict, alerts: list[dict]) -> dict:
    """This idea's alerts of the session (the alert history, else the open alerts) and its status changes, newest
    first; each alert with its time and its state now in one word."""
    out = []
    for a in session_alert_rows(item, alerts):
        what = plain(a.get("message") or a.get("summary") or a.get("title") or a.get("name") or a.get("kind")
                     or a.get("event_type") or "alert")
        px = price(a.get("price"))
        state = ALERT_STATE_WORDS.get(str(a.get("status") or a.get("state") or "").upper())
        out.append({"at": a.get("fired_at") or a.get("event_at"),
                    "tier": str(a.get("severity") or a.get("tier") or "info").lower(),
                    "text": f"{what}{f' at {px}' if px else ''}{f' · {state}' if state else ''}"})
    for h in item.get("history") or []:
        if isinstance(h, dict) and h.get("to"):
            out.append({"at": h.get("at"), "tier": "info",
                        "text": plain(f"{str(h['to']).replace('_', ' ').lower()}{': ' + h['note'] if h.get('note') else ''}",
                                      120)})
    out.sort(key=lambda e: str(e.get("at") or ""), reverse=True)
    return {"id": "events", "title": "This idea's alerts", "items": out[:EVENTS_MAX]}


# ---------------------------------------------------------------- what the page reads itself
def size_subject(item: dict) -> dict | None:
    """The Size card's inputs (old SizeCard.jsx sizeSubject): the idea's sizing and its margin request facts."""
    sizing = item.get("sizing") if isinstance(item.get("sizing"), dict) else None
    if sizing is None:
        return None
    lv, c, pay = desk_action.levels_of(item), _contract(item), _pay(item)
    side = str(pay.get("side") or "BUY").upper()
    return {"sizing": sizing, "option": desk_row_kinds.kind_of(item) == "OPTION", "side": "SELL" if side in ("SELL", "SHORT") else "BUY",
            "exchange": c.get("exchange") or pay.get("exchange"), "tradingsymbol": c.get("tradingsymbol") or pay.get("tradingsymbol"),
            "lotSize": _num(c.get("lot_size")) or _num((item.get("liquidity") or {}).get("lot_size")),
            "entry": lv["entry"], "stop": lv["stop"]}


def strike_subject(item: dict) -> dict | None:
    """The option-chain line's subject {underlying, strike, optionType, stop}, or None (not an option)."""
    c = _contract(item)
    if str(c.get("option_type") or "").upper() not in ("CE", "PE"):
        return None
    return {"underlying": c.get("underlying") or _pay(item).get("symbol") or "", "strike": _num(c.get("strike")),
            "optionType": str(c["option_type"]).upper(), "stop": _num(_detail(item).get("underlying_invalidation"))}


def strategy_subject(item: dict) -> dict:
    """T-3525 (owner 14 Nov 2026, multi-leg strategies Phase 0): the idea as its one-leg strategy (the shared strategy
    contract), derived on read and never stored; an idea that cannot state its side, instrument or option right and
    strike gets no strategy and the reason, never a guess."""
    c, pay = _contract(item), _pay(item)
    idea_id = pay.get("idea_id") or item.get("event_id")
    raw = {"kind": desk_row_kinds.kind_of(item), "side": pay.get("side"), "tradingsymbol": c.get("tradingsymbol") or
           pay.get("tradingsymbol") or pay.get("symbol"), "exchange": c.get("exchange") or pay.get("exchange"),
           "underlying": c.get("underlying") or pay.get("symbol"), "option_type": c.get("option_type"),
           "strike": _num(c.get("strike")), "expiry": c.get("expiry"), "lot_size": _num(c.get("lot_size")),
           "instrument_token": c.get("instrument_token")}
    try:
        return {"strategy": strategy_legs.one_leg(raw, source="IDEA", ref_kind="IDEA", leg_ref=str(idea_id),
                                                  family=pay.get("family"), source_ref=str(idea_id)), "reason": None}
    except ValueError as exc:
        return {"strategy": None, "reason": str(exc)}


def head(item: dict, lane: str) -> dict:
    c, pay = _contract(item), _pay(item)
    return {"label": desk_view.idea_label(item), "side": str(pay.get("side") or "").upper() or None,
            "symbol": c.get("tradingsymbol") or pay.get("tradingsymbol") or pay.get("symbol"),
            "exchange": c.get("exchange") or pay.get("exchange") or ("NFO" if c else "NSE"),
            "expiry": plain(desk_action.expiry_line(item) or ""),
            "chart": chart_of(item)}


def trigger_block(item: dict, index_now: dict | None) -> dict | None:
    """T-4237: the idea's trigger (ideas/desk_view_trigger.py): the rule, the signal candle and level, the lag, the move
    since and the idea's own 'late' word. A failure leaves the case without it (and says so in the log), never without
    its cards."""
    try:
        return desk_view_trigger.trigger_of(item, index_now=index_now, today=clock.today(),
                                            params=desk_view_kinds.config_once()[0])
    except (ValueError, TypeError, KeyError, AttributeError):
        _log.warning("desk_idea_trigger_failed event=%s", item.get("event_id"), exc_info=True)
        return None


def build(item: dict, lane: str, *, alerts: list[dict] | None = None, levels: dict | None = None,
          index_now: dict | None = None) -> dict:
    """The case of one idea alert (an inbox item with its full annotation) in monitor lane ``lane``."""
    pay = _pay(item)
    cards = [decision_card(item, lane)]
    for card in (levels_card(item), exit_card(item, lane)):
        if card is not None:
            cards.append(card)
    cards += [plan_card(item, levels, index_now), past_card(item), events_card(item, alerts or [])]
    idea = {"event_id": item.get("event_id"), "idea_id": pay.get("idea_id"), "lane": lane, "head": head(item, lane),
            "cards": cards, "size": size_subject(item), "strike": strike_subject(item),
            "chart_instrument": _contract(item).get("instrument_token"), "strategy": strategy_subject(item)}
    idea["trigger"] = trigger_block(item, index_now)
    if _detail(item).get("my_strategy") or item.get("my_strategy"):
        idea["my_strategy"] = True   # the owner's own setup: the front door refuses this read to anyone else (T-3383)
    return {"view": "desk-idea", "idea": idea, "disclaimer": "Decision support only. Nothing here places an order."}


def find(result: dict | None, event_id: str) -> tuple[dict | None, str | None]:
    """The queue row of ``event_id`` in one monitor build and its lane, else (None, None)."""
    queue = (result or {}).get("queue")
    if not isinstance(queue, dict):
        return None, None
    for lane in desk_action.LANES:
        for i in queue.get(lane) or []:
            if isinstance(i, dict) and str(i.get("event_id")) == str(event_id):
                return i, lane
    return None, None


def idea_alerts(result: dict | None, idea_id: Any) -> list[dict]:
    return [a for a in (result or {}).get("alerts") or [] if isinstance(a, dict) and idea_id and a.get("idea_id") == idea_id]


def index_prices(indices: Any) -> dict:
    """{root: last price} from the index answer the service already holds (no read here)."""
    rows = (indices or {}).get("indices") if isinstance(indices, dict) else None
    out = {}
    for r in rows or []:
        if isinstance(r, dict) and (v := _num(r.get("last"))) is not None:
            out[str(r.get("symbol") or "").upper()] = v
    return out
