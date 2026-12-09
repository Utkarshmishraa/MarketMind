"""T-3266 (owner 8 Nov 2026, page rebuild): the Desk's ONE prepared first view, built from the /monitor build.

The Desk page used to make ~18 reads on load and work every row out in the browser (lib/desk-logic, 6 k lines). Now the
ideas service hands it the rows already worked out, ranked act now / watch / info:

* act now: idea alerts that are Ready (index options first, then stock options, then stocks) and new critical / action
  alerts that are not about your own position;
* watch: the index levels the options lane fires on and today's picks before they fire (T-3287), ideas that are not ready yet (with
  the one reason), approved ideas waiting for your entry;
* info: picks whose levels have all been crossed and alerts already seen (the quiet lifecycle rows).

T-3287 (owner 9 Nov 2026): the Desk shows the ideas still to take; what you entered (held ideas, open positions, alerts
on your own position) is on Trades. Owner 12 Nov 2026: that includes a position at its stop (Trades and the alert
service carry it), and the Desk serves no day lines (setups today, alert load, My strategy counts) above its list.
Every row carries its case (ideas/desk_view_case.py): why it fired, the levels to watch and its chart.

Each row is a label, a few numbers, one status word and (behind the page's ?) one short plain line. No ticket numbers,
internal codes or file names: every served word goes through ``plain``. A part that cannot be built is served as
``{"state": "error", "reason": ...}`` ("could not be read"), never as an empty list.

Pure: no clock of its own (ages count to the build's as_of on the session calendar, shared.session), never changes the
shared monitor result. The cache, the route and the push live in
ideas/desk_view_router.py. Decision support only: nothing here approves, sizes or orders anything.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any

from ideas import desk_view_kinds
from ideas.clock import ist_hhmm
from ideas.alerts import lifecycle, needs_you
from ideas.ideas import desk_action, my_strategies
from ideas.ideas import desk_row_kinds
from ideas.ideas.strategy_ideas.card import LINE_MAX, _flat as wrap_lines
from shared.contracts.alert_types import STRATEGY_IDEA, SYSTEM_KINDS
from shared.contracts.numeric import finite_number as _num
from shared.contracts.kite_names import INDEX_LABELS, INDEX_SPOT_NAMES, contract_name
from ideas.desk_view_words import ACT, BANDS, INFO, WATCH, WHY_MAX, _first, _numbers, _parse, _stamp, plain, price

AGREEMENT_NONE = 1   # T-3651: a row without a second opinion sorts with "measuring" (ideas/alerts/second_opinion.TILT)
# the Desk's group order inside a band (owner 8 Nov: option alerts first, index then stock)
GROUPS = ("index_option", "stock_option", "stock", "index_level", "strategy", "pick", "alert", "other")
_LANE_GROUP = {desk_row_kinds.INDEX_OPTION: "index_option", desk_row_kinds.STOCK_OPTION: "stock_option",
               desk_row_kinds.STOCK: "stock", desk_row_kinds.OTHER: "other"}
# the queue lane of a row -> (status word, band) when the desk action does not make it Ready
_LANE_WORD = {"items": ("Watch", WATCH), "blocked": ("Blocked", WATCH), "hard_to_exit": ("Thin", WATCH),
              "notices": ("Soon", WATCH), "watch": ("Watch", WATCH), "held": ("Held", INFO)}
ALERT_TIERS = ("critical", "action")   # an unseen alert of these tiers is act now
INFO_ALERTS_MAX = 10                   # seen / info alerts shown (newest first); the rest stay in the alert history
NEXT_UP_SHOWN = 3                      # names on the one Next up line (owner 12 Nov 2026)
# T-3381 (board review 12 Nov 2026: 20 unproven stock rows with R:R 0.5-0.8 among 37 at decision time): a row whose idea
# type is not proven on paper (card_readiness ``unproven``, T-2688) is labelled, ranked below the proven rows of its band
# and folded under one line on the page. It is still alerted, counted and one tap away: noise is ordered, never removed.
UNPROVEN_FOLD = "Idea type not proven on paper"
LOW_RR_CHIP = {"text": "R:R under 1", "tone": "act"}   # the reward to T1 is smaller than the risk to the stop: a label, never a gate


def now_text(ltp: Any, *, closed: bool, at: Any = None, reason: Any = None) -> str:
    """The row's Now (owner 8 Nov): the live price in session; off-market the last price with its close time
    ('1,190.40 · close 8 Nov 15:30'); never 'No last price': an unreadable price says why."""
    value = price(ltp)
    if value is None:
        return f"price could not be read: {plain(reason, 80) or 'no quote for it yet'}"
    stamp = _stamp(at) if closed else None
    return f"{value} · close {stamp}" if closed and stamp else f"{value} · last close" if closed else value


def idea_now(item: dict) -> str:
    """An idea's Now from its own quote (the gate's quote, else the display quote; a stock its equity quote): the one
    price the card calls now (desk_view_facts.now_price, T-3918), the same as its alert line's."""
    from ideas import desk_view_facts
    ltp = desk_view_facts.now_price(item)
    q = next((x for x in (item.get("liquidity"), item.get("quote_display"), item.get("equity_quote")) if isinstance(x, dict)), {})
    state = str(q.get("state") or "").upper()
    return now_text(ltp, closed=state in ("MARKET_CLOSED", "LAST_TRADE"), at=q.get("as_of"),
                    reason=q.get("reason") or (f"quote {state.lower().replace('_', ' ')}" if state else None))


def _pay(item: dict) -> dict:
    return item.get("payload") if isinstance(item.get("payload"), dict) else {}


def _time(item: dict) -> str | None:
    return item.get("event_at") or item.get("received_at") or None


def changed_at(item: dict) -> str | None:
    """T-3825 part 4 (owner 17 Nov 2026: "verify if latest card is being displayed on top"): when the card last changed
    state, the time it sorts by: its alert lifecycle's last change (Ready, Ready again, Confirming, Missed: ``since``),
    else when it became takeable (``ready_since``), else its signal time. Never the signal candle once a state exists."""
    life = item.get("lifecycle") if isinstance(item.get("lifecycle"), dict) else {}
    return life.get("since") or life.get("sent_at") or item.get("ready_since") or _time(item)


def _changed_words(row: dict) -> str | None:
    """The time a row sorts by, as the card says it: 'since 10:32' while it can be taken, 'at 10:18' for one that is
    running without a new entry, ended or missed."""
    at = _parse(row.get("changed_at") or row.get("at"))
    if at is None:
        return None
    clock = ist_hhmm(at)
    ended = row.get("band") == INFO or row.get("part") == needs_you.RUNNING or row.get("status") in ("Missed", "Ended", "Expired")
    return f"at {clock}" if ended else f"since {clock}"




def idea_label(item: dict) -> str:
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    name = (contract_name(contract.get("tradingsymbol"), contract.get("underlying"),
                          contract.get("display_name") or contract.get("name"))
            or pay.get("symbol") or item.get("symbol") or "Idea")
    side = str(pay.get("side") or "").upper()
    word = "Sell" if side in ("SELL", "SHORT") else "Buy" if side == "BUY" else ""
    return plain(f"{word} {name}".strip())


def idea_state(item: dict, lane: str, held: dict | None = None) -> tuple[str, str, str | None, bool, str | None]:
    """(status, band, why, ready, part) of one queue row: the idea's status word and its place, decided once (T-3825:
    the part of Act now by the one rule of ideas/alerts/needs_you.py; ``held`` = needs_you.held_positions of the
    build's open positions). The band keeps T-3687: a sent alert stays in Act until its own exit."""
    lv = desk_action.levels_of(item)
    ready = item.get("desk_action") == desk_action.TAKE and lane != "held"
    status, band = ("Ready", ACT) if ready else _LANE_WORD.get(lane, ("Watch", WATCH))
    if isinstance(item.get("paper_only"), dict):
        status = "Paper"
    why = _first(item.get("why_take"), 2) if ready else _first(item.get("watch_reason")
                                                                or (item.get("paper_only") or {}).get("reason"))
    # T-3549: the lifecycle of the idea's alert: Ready only once its alert was sent after the confirmation step; a sent
    # alert that no longer holds keeps its row with the update in plain words ("Was ready at 10:02. No longer ...")
    life = item.get("lifecycle") if isinstance(item.get("lifecycle"), dict) else {}
    state = life.get("state")
    if lane != "held" and state == "CONFIRMING" and ready:
        status, band, why = "Confirming", WATCH, plain(life.get("words"), WHY_MAX) or why
        ready = False   # not yet sent: never shown as Ready before its alert
    elif lane != "held" and ready and state in lifecycle.REOPENS + (lifecycle.DATA_UNAVAILABLE,):
        # T-3554: takeable again on this pass, but its new (or data-back) alert waits for the confirmation step
        status, band, why = "Confirming", WATCH, plain(f"Confirming again. {life.get('words') or ''}", WHY_MAX) or why
        ready = False
        if state in lifecycle.SENT and life.get("sent_at"):
            # T-3687 (owner 16 Nov 2026; live 16 Nov PAGEIND 31000 PE flipped Act <-> Watch five times): a SENT alert
            # stays in Act until its own exit (CLOSED / EXPIRED); only a never-sent card waits in Watch
            status, band = "Confirming again", ACT
    elif lane != "held" and not ready and state in ("NO_LONGER_TAKEABLE", "NOT_CONFIRMED", "DATA_UNAVAILABLE"):
        status, why = lifecycle.STATUS_WORD[state], plain(life.get("words"), WHY_MAX) or why
        if state in lifecycle.SENT and life.get("sent_at"):
            # T-3687 (owner 16 Nov 2026): a SENT alert stays in Act until its own exit (stop, target, invalidation,
            # contract expiry, end of session: CLOSED / EXPIRED); its status and line still say not to enter fresh
            band = ACT
    elif ready and state == "STILL_VALID":
        status = lifecycle.STATUS_WORD[state]
    elif ready and state == "READY" and int(life.get("episode") or 1) > 1:
        # T-3554: a new episode, linked: "Ready again, verified at 10:30: second time today, first at 10:02"
        status, why = lifecycle.READY_AGAIN, plain(life.get("words"), WHY_MAX) or why
    if isinstance(item.get("paper_only"), dict) and band == ACT:
        band = WATCH   # owner 16 Nov 2026: a paper row is measured, never in Act now
    part = None
    if lane != "held":   # T-3825 / T-3828: Take now or Sent, still running, with why (needs_you.settle)
        status, band, why, part = needs_you.settle(item, status, band, why, life, needs_you.held_of(item, held), lv["entry"])
        why = plain(why, WHY_MAX) or None
        ready = ready and part == needs_you.TAKE
    return status, band, why, ready, part


def idea_row(item: dict, lane: str, as_of: Any = None, priority: dict | None = None, held: dict | None = None) -> dict:
    """One queue row of the monitor build (an inbox item: an idea alert) as a Desk row, with the old list card's chips
    and short lines (ideas/desk_view_facts.py, owner 11 Nov 2026). Owner 12 Nov 2026: a row whose setup is on the night's
    paper priority list (``priority``: ideas/ideas/priority_list.py {family: entry}) carries the entry's label as its first
    chip, the evidence as the chip's title and its first line, and ranks first in its band (rank). Its band and status are
    unchanged: priority never makes an idea Ready. Its status and band: idea_state."""
    from ideas import desk_view_case, desk_view_facts
    pay = _pay(item)
    lv = desk_action.levels_of(item)
    group = _LANE_GROUP.get(desk_row_kinds.asset_lane(item), "other")
    status, band, why, ready, part = idea_state(item, lane, held)
    liq = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else {}
    option = desk_row_kinds.kind_of(item) == "OPTION"
    oi, spread = _num(liq.get("oi_lots")), _num(liq.get("spread_pct"))
    numbers = _numbers(("Entry", price(lv["entry"])), ("Stop", price(desk_action.stop_shown(item)[0])), ("T1", price(lv["t1"])),
                       ("Now", idea_now(item)), ("R:R", desk_view_facts.rr(lv, item)),
                       ("OI", f"{oi:,.0f} lots" if option and oi is not None else None),
                       ("Spread", f"{spread:.1f}%" if option and spread is not None else None))
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    # owner 16 Nov 2026: the decision facts the page leads an act-now card with: the server's risk for one lot and
    # until when the entry holds (the lane's entry window, else the idea's own valid_until)
    risk = item.get("risk_1_lot") if isinstance(item.get("risk_1_lot"), dict) else {}
    lane_facts = pay.get(desk_action.LANE_KEY) if isinstance(pay.get(desk_action.LANE_KEY), dict) else {}
    decision = {"risk": plain(risk.get("text")) or None,
                "until": lane_facts.get("window_end") or detail.get("valid_until") or None}
    row = {"key": f"idea:{item.get('event_id')}", "band": band, "group": group, "label": idea_label(item),
           "decision": decision, "changed_at": changed_at(item), **({"part": part} if part else {}),
           "status": status, "numbers": numbers, "why": why or None, "at": _time(item),
           "idea_id": pay.get("idea_id"), "kind": "idea", "case": desk_view_case.idea_case(item, plain),
           **desk_view_facts.extras(item, group, ready, as_of, plain)}
    if part == needs_you.RUNNING and why:
        # T-3842 reopened (live 19 Nov 2026: the served reason 'signal gone ...' was nowhere on the page): a sent card
        # that can no longer be taken says why first, on its face
        row["lines"] = [why, *(x for x in row.get("lines", []) if x != why)][:desk_view_facts.LINES_MAX]
    _fold_and_label(row, item, lv)
    news_row(row, item.get("news_context"))
    opinion_row(row, item.get("second_opinion"))
    from ideas import alert_record
    record_row(row, alert_record.current_view(item))
    if detail.get("my_strategy") or item.get("my_strategy"):
        row["my_strategy"] = True   # the owner's own setup: the front door refuses this read to anyone else (T-3383)
        row["edge_rank"] = my_strategies.edge_rank(desk_view_facts.my_grade(item))   # T-3358: orders rows, never hides
    from ideas.ideas.priority_list import entry_for, family_of
    # T-3590: the idea's family code, the key the Desk joins to your Trades results by idea type (never shown as a code)
    row["family"] = family_of(item) or None
    # T-4054: one card per contract (internal, never served): its key and, for an idea the options lane did not make, its
    # rule in plain words (a lane idea's rules come from the lane log, option_lane.agree.agreeing)
    row["contract_key"] = desk_row_kinds.contract_key(item)
    if not lane_facts and row["family"]:
        row["rule"] = plain(row["family"].lower().replace("_", " "))
    if (listed := entry_for(item, priority)):
        evidence = plain(listed["evidence"], 400)
        row["priority"] = {"label": plain(listed["label"]), "evidence": evidence}
        row["chips"] = [{"text": row["priority"]["label"], "tone": "ok", "title": evidence}, *row.get("chips", [])]
        row["lines"] = [plain(listed["evidence"], 120), *row.get("lines", [])][:desk_view_facts.LINES_MAX]
    return row


def _fold_and_label(row: dict, item: dict, lv: dict) -> None:
    """T-3381: ``fold`` on a row whose idea type is not proven on paper, and the R:R under 1 chip. Never a status."""
    from ideas import desk_view_facts
    from ideas.ideas.card_readiness import NOW_KEY
    now = item.get(NOW_KEY) if isinstance(item.get(NOW_KEY), dict) else {}
    if now.get("unproven"):
        row["fold"] = UNPROVEN_FOLD
    rr = desk_view_facts.rr_value(lv, item)
    if rr is not None and rr < 1:   # reward smaller than risk (arithmetic, not a tuned value)
        row["chips"] = [*row.get("chips", []), dict(LOW_RR_CHIP)]


def news_row(row: dict, news: Any) -> None:
    """T-3611 step 5: a sent alert's news context on its row: one chip (worded apart from the status: a news warning,
    never a change to the setup), its line, and ``news`` (labels and evidence links) for the case. Never the status."""
    from ideas import desk_view_facts
    if not isinstance(news, dict) or not news.get("text"):
        return
    row["news"] = {"label": news.get("label"), "labels": list(news.get("labels") or []), "text": plain(news["text"], 160),
                   "tone": news.get("tone") or "mute", "note": plain(news.get("note"), 200),
                   "links": [{"title": plain(x.get("title"), 160) or "Report", "url": x.get("url"),
                              "official": bool(x.get("official"))} for x in news.get("links") or [] if x.get("url")],
                   "later": [plain(x.get("words"), 200) for x in news.get("later") or [] if x.get("words")]}
    row["chips"] = [*row.get("chips", []), {"text": plain(news["text"].split(" (")[0], 48), "tone": row["news"]["tone"],
                                            "title": row["news"]["note"]}]
    if row["news"]["later"]:
        row["lines"] = [*row.get("lines", []), row["news"]["later"][-1]][:desk_view_facts.LINES_MAX]


def record_row(row: dict, record: Any) -> None:
    """How past alerts of this idea's kind did after the fact (ideas/alert_record.py): its chips, after the others, each
    with its full sentences and build time as the title. A label only: never the status, the band, the rank or the alert."""
    if not isinstance(record, dict):
        return
    chips = [{"text": plain(c["text"]), "tone": c.get("tone") or "mute", "title": plain(c.get("title"))}   # whole: no cut
             for c in record.get("chips") or [] if isinstance(c, dict) and c.get("text")]
    if chips:
        row["chips"] = [*row.get("chips", []), *chips]


def opinion_row(row: dict, opinion: Any) -> None:
    """T-3651: a sent alert's second opinion on its row: one chip ("Numbers + market data agree / disagree / measuring",
    precomputed: the read never waits for a score), ``second_opinion`` for the case, and ``agreement`` for the Act now
    sort tilt (rank). Never the status, the band or the alert."""
    if not isinstance(opinion, dict) or not opinion.get("text"):
        return
    row["second_opinion"] = {"state": opinion.get("state"), "text": plain(opinion["text"], 60),
                             "tone": opinion.get("tone") or "mute", "basis": plain(opinion.get("basis"), 300),
                             "note": plain(opinion.get("note"), 200)}
    row["agreement"] = int(opinion.get("rank", AGREEMENT_NONE))
    row["chips"] = [*row.get("chips", []), {"text": row["second_opinion"]["text"], "tone": row["second_opinion"]["tone"],
                                            "title": f"{row['second_opinion']['basis']} {row['second_opinion']['note']}".strip()}]


def lane_row(entry: dict) -> dict:
    """T-3472 (owner 13 Nov 2026: "index and stock options shows 0 since long time"): an options lane setup of today with
    no queue row (alerted and ended, missed, not alerted) as an info row under its option button, with the lane's words."""
    symbol = str(entry.get("symbol") or "")
    group = _LANE_GROUP.get(desk_row_kinds.asset_lane({"category": "OPTION_IDEA", "symbol": symbol}), "stock_option")
    # T-3915: the display name; a setup the lane found no contract for says so ('Buy IREDA CE · no contract picked')
    name = (contract_name(entry.get("tradingsymbol"), symbol)
            or " · ".join(x for x in (" ".join(x for x in (symbol, str(entry.get("side") or "")) if x),
                                      "no contract picked") if x))
    # T-3917 reopened: the whole reason (it was cut mid-sentence at 140 characters) and the contract's own facts
    row = {"key": f"lane:{entry.get('trigger_id')}", "band": INFO, "group": group, "label": plain(f"Buy {name}"),
           "status": plain(entry.get("status")) or "Not alerted", "numbers": [],
           "why": plain(entry.get("words"), WHY_MAX * 2) or None,
           "facts": _numbers(("Contract", plain(name) or None), ("Underlying", INDEX_LABELS.get(symbol, symbol) or None),
                             ("Signal candle closed", ist_hhmm(_parse(entry.get("at"))) if _parse(entry.get("at")) else None),
                             ("Outcome", plain(entry.get("status")) or "Not alerted")),
           "at": entry.get("at"), "idea_id": entry.get("idea_id"), "kind": "setup",   # its idea's alert row is not repeated
           "contract_key": lane_key(entry), "rule": entry.get("rule")}   # T-4054: one card per contract (internal)
    levels = ended_case_levels(entry.get("levels"), "premium")
    if row["why"] or levels:   # its reason in the case's own Why card, with the underlying's chart (as every idea's case)
        row["case"] = {"why": [row["why"]] if row["why"] else [], "levels": levels,
                       "chart": {"symbol": symbol} if symbol else None}
    return desk_view_kinds.classify(row, plain=plain, underlying=symbol)


def ended_case_levels(levels: Any, unit: str = "") -> list[dict]:
    """T-4231: the case's Levels card of an ended idea (level_check.ended_levels, stamped on its row): the entry, the final stop
    with where it started, every target with 'reached' on the ones the idea hit. ``unit``: "premium" for an option. Empty
    when the row has none."""
    from ideas import desk_view_case
    if not isinstance(levels, dict):
        return []
    out = [desk_view_case._level("entry", "Entry", levels.get("entry"), unit),
           desk_view_case._level("stop", "Final stop", levels.get("stop"), plain(levels.get("stop_note")) or unit)]
    out += [desk_view_case._level(f"t{i + 1}", f"T{i + 1}", t.get("price"), "reached" if t.get("reached") else unit)
            for i, t in enumerate(levels.get("targets") or []) if isinstance(t, dict)]
    return [x for x in out if x]


AGREE_FACT = "Rules that agree"
SIGNALS_FACT = "Signals today"


def lane_key(entry: dict) -> str | None:
    """T-4054: an options lane setup's contract key (desk_row_kinds.contract_key's form: a lane setup is always a buy)."""
    ts = str(entry.get("tradingsymbol") or "").strip().upper()
    return f"{ts}:BUY" if ts else None


def _lead_order(row: dict) -> tuple:
    """The card that speaks for a contract: the most urgent band and part (Take now before Sent, still running), an idea
    before a lane setup, then the newest."""
    at = _parse(row.get("changed_at") or row.get("at"))
    parts = (needs_you.TAKE, needs_you.RUNNING, None)
    return (BANDS.index(row["band"]), parts.index(row.get("part")) if row.get("part") in parts else len(parts),
            row.get("kind") != "idea", -(at.timestamp() if at is not None else float("-inf")))


def one_per_contract(rows: list[dict], agree: dict | None = None) -> list[dict]:
    """T-4054 (owner 17 Nov 2026: "Buy SAGILITY NOV 45 CE- multiple such alerts"; live 17 Nov: 'Buy FINNIFTY DEC 28300
    CE' six times in Info, one row per candle the lane tried it on): one contract and side = one card. The rows that
    share a ``contract_key`` fold into the most urgent one (_lead_order); it keeps its place, band and status, and says
    how many rules agree (a chip on its face) and names them in its details (fact "Rules that agree"; ``agree``: {idea id:
    names} of the lane's joined signals, option_lane.agree.agreeing), and how many signals the contract had today. A row
    without a key is never merged. The served order of the kept rows is unchanged (rank sorts later)."""
    agree = agree or {}
    groups: dict[str, list[dict]] = {}
    for row in rows:
        if row.get("contract_key"):
            groups.setdefault(row["contract_key"], []).append(row)
    drop = set()
    for group in groups.values():
        lead = min(group, key=_lead_order)
        names: list[str] = []
        for row in sorted(group, key=lambda r: str(r.get("at") or "")):
            for name in [*agree.get(str(row.get("idea_id") or ""), []), *([row["rule"]] if row.get("rule") else [])]:
                if (name := plain(name)) and name not in names:
                    names.append(name)
        facts = list(lead.get("facts") or lead.get("numbers") or [])
        if len(names) > 1:
            lead["chips"] = [*lead.get("chips", []), {"text": f"{len(names)} rules agree", "tone": "info",
                                                      "title": ", ".join(names)}]
            facts.append({"name": AGREE_FACT, "value": ", ".join(names)})
        if len(group) > 1:
            facts.append({"name": SIGNALS_FACT, "value": str(len(group))})
        if facts != list(lead.get("facts") or lead.get("numbers") or []):
            lead["facts"] = facts
        drop |= {id(r) for r in group if r is not lead}
    return [r for r in rows if id(r) not in drop]


def lifecycle_row(entry: dict) -> dict:
    """T-3549 (owner 14 Nov 2026: an alert is never removed after the user was told): an idea whose alert was sent this
    session and whose queue row has left (approved, lapsed, ended) as an info row with its last state and line."""
    state = str(entry.get("state") or "")
    band = WATCH if state in ("READY", "STILL_VALID") else INFO
    row = {"key": f"life:{entry.get('idea_id')}", "band": band, "group": "other",
           "label": plain(entry.get("label")) or "Idea", "status": plain(entry.get("status")) or "Ended", "numbers": [],
           "why": plain(entry.get("words"), WHY_MAX) or None, "at": entry.get("since"), "idea_id": entry.get("idea_id"),
           "kind": "setup"}
    if (levels := ended_case_levels(entry.get("levels"))):   # T-4231: an ended idea keeps its entry, final stop and targets
        row["case"] = {"why": [row["why"]] if row["why"] else [], "levels": levels, "chart": None}
    news_row(row, entry.get("news_context"))
    opinion_row(row, entry.get("second_opinion"))
    return row


def waiting_row(link: dict, choices: list[dict] | None = None) -> dict:
    """An approved idea waiting for your entry (the monitor's ``waiting``). Owner 11 Nov 2026 (restored): its link id
    and your open positions not linked yet (``choices``), for the case's "I took this" / Skip (bookkeeping only)."""
    from ideas import desk_view_case
    name = contract_name(link.get("tradingsymbol"), link.get("underlying"),
                         link.get("name") or link.get("display_name")) or "Approved idea"
    row = {"key": f"waiting:{link.get('key') or link.get('link_id') or link.get('idea_id')}", "band": WATCH,
            "group": "other", "label": plain(name), "status": "Approved",
            "numbers": _numbers(("Entry", price(link.get("entry") or link.get("trigger")))),
            "why": "Approved; waiting for your buy before it lapses." if link.get("lapse_at") else None,
            "at": link.get("approved_at"), "idea_id": link.get("idea_id"), "kind": "waiting",
            "link_id": link.get("link_id") or link.get("key"), "choices": choices or [],
            "case": desk_view_case.waiting_case(link, plain),
            "source": "PERSONAL"}   # your approval and positions: the front door refuses this read to anyone else (T-3383)
    return desk_view_kinds.classify(row, plain=plain, underlying=link.get("underlying"))


def link_choices(active: Any) -> list[dict]:
    """Your open positions with no idea linked yet (the old "I took this" chooser), as {id, label}."""
    out = []
    for a in active or []:
        if not isinstance(a, dict) or a.get("closing") or a.get("link") or not a.get("position_id"):
            continue
        name = (contract_name(a.get("tradingsymbol"), a.get("underlying"), a.get("display_name") or a.get("name"))
                or "Position")
        qty = _num(a.get("quantity"))
        out.append({"id": str(a["position_id"]), "label": plain(
            f"{name} · {a.get('side') or ''} {f'{abs(qty):,.0f}' if qty is not None else ''} @ {price(a.get('avg_price')) or '?'}")})
    return out


def alert_reason(alert: dict, name: str, kind: str = "") -> str | None:
    """T-3917 (live 17 Nov 2026: ten 'Not offered · <contract>' rows opened an empty detail, ``why`` None): the alert's
    own words beyond its contract, from its title ('Buy FINNIFTY NOV 28350 CE · Not alerted: spread 1.18% (max 1%)' ->
    'Not alerted: spread 1.18% (max 1%)'); None when the title says nothing more."""
    title = plain(alert.get("title"), WHY_MAX * 2)
    if not title:
        return None
    named = {plain(x).lower() for x in (name, alert.get("tradingsymbol"), alert.get("symbol")) if x}
    parts = [p.strip() for p in title.split(" · ") if p.strip()]
    rest = [p for p in parts if p.lower() != kind.lower() and not any(n and n in p.lower() for n in named)]
    return plain(" · ".join(rest), WHY_MAX) or None


def alert_row(alert: dict) -> dict:
    """One alert of the one alert service that is not an idea already listed (a position's stop, an exit, a paper result).
    T-4259: never a system alert (``SYSTEM_KINDS``: a service, lost live data, the backup drive, a silent news source): those
    are the alert strip's, ``_alerts`` leaves them out."""
    tier = str(alert.get("severity") or "info").lower()
    seen = bool(alert.get("acked")) or str(alert.get("alert_state") or "").upper() in ("ACKED", "RESOLVED", "EXPIRED")
    kind = plain(str(alert.get("kind") or alert.get("event_type") or "alert")).capitalize()
    name = contract_name(alert.get("tradingsymbol"), alert.get("symbol"), alert.get("name")) or alert.get("symbol") or ""
    personal = bool(alert.get("position_id")) or str(alert.get("category") or "").upper() == "PERSONAL_TRADE"
    detail = alert.get("alert_detail") if isinstance(alert.get("alert_detail"), dict) else {}
    if str(alert.get("kind") or alert.get("event_type") or "").upper() == STRATEGY_IDEA and isinstance(detail.get("card"), dict):
        return strategy_row(alert, detail["card"], seen)
    urgent, why = tier in ALERT_TIERS, None
    said = alert.get("said") if isinstance(alert.get("said"), dict) else {}
    code = str(alert.get("kind") or alert.get("event_type") or "").upper()
    # T-3917: what the alert says beyond its contract: its own stored reason first (a Not offered row), then its title
    why = why or plain(said.get("why"), WHY_MAX * 2) or alert_reason(alert, name, kind)
    # T-4171 (live 19 Nov 2026: 'Stop hit · PAYTM' opened an empty card and did not say it was paper): a result of an
    # idea that is not your own position is the idea's own tracking, said on the row, its chip and its card
    # (never an idea you entered or a contract you hold: alert_budget.mark_held_ideas / mark_held_contracts stamp those)
    yours = personal or bool(alert.get("held_link_id")) or bool(alert.get("held_contract"))
    paper = not yours and (said.get("paper") is True or (bool(alert.get("idea_id")) and code in PAPER_RESULT_KINDS))
    at_price = price(said.get("price"))
    if paper:
        why = " ".join(x for x in (PAPER_RESULT, f"{kind} at {at_price}." if at_price else f"{kind}.",
                                   why if why and why.upper() != "PAPER TRIAL" else "") if x)
    row = {"key": f"alert:{alert.get('alert_id') or alert.get('event_id')}",
           "band": ACT if urgent and not seen else INFO, "group": "alert",
           "label": plain(f"{kind} · {name}" if name else kind), "status": "Seen" if seen else "New",
           "numbers": [], "why": why or (None if urgent else ALERT_SAYS_NO_MORE),
           "at": alert.get("fired_at") or alert.get("event_at"),
           "href": "/trades" if personal else None, "kind": "alert"}
    if not urgent and not personal:   # T-3917: an information row's card says what, on what and at what price
        row["facts"] = _numbers(("What happened", kind), ("On", plain(name) or None), ("Price then", at_price),
                                ("Tracking", "Paper, not your trade" if paper else None))
    if paper:
        row["paper_result"] = True
        row["chips"] = [{"text": "Paper", "tone": "mute", "title": PAPER_RESULT}]
    if code == NOT_OFFERED and alert.get("tradingsymbol"):
        row["contract_key"] = f"{str(alert['tradingsymbol']).strip().upper()}:BUY"   # T-4054: folds into its contract's card
    symbol = str(alert.get("symbol") or "").strip()
    if symbol and not personal and not urgent:
        # the card's reason and chart, in the same places as every idea's (T-4056); its instrument, for the kind buttons
        row["case"] = {"why": [row["why"]], "levels": [], "chart": {"symbol": symbol}}
        cat = str(alert.get("category") or "").upper()
        lane = (desk_row_kinds.STOCK if cat == "STOCK_IDEA"
                else desk_row_kinds.asset_lane({"category": cat, "symbol": symbol}) if cat == "OPTION_IDEA" else None)
        if lane in _LANE_GROUP and lane != desk_row_kinds.OTHER:
            kinded = desk_view_kinds.classify({"group": _LANE_GROUP[lane], "label": row["label"]}, plain=plain,
                                              underlying=symbol)
            row.update({k: kinded[k] for k in ("idea_kind", "side", "underlying", "underlying_kind")})
    if personal:
        row["source"] = "PERSONAL"   # an alert on the owner's own trade: stripped for anyone else
    return row


NOT_OFFERED = "NOT_OFFERED"   # = ideas.ideas.messages.NOT_OFFERED_EVENT
PAPER_RESULT = "Paper result: the idea's own tracking, not a trade of yours."
ALERT_SAYS_NO_MORE = "Information only: this alert says no more than its name and time."
# an idea's own result events (never your position's: those carry a position and live on Trades)
PAPER_RESULT_KINDS = frozenset({"STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "PLAN_EXIT", "TARGET_1_HIT", "TARGET_2_HIT",
                                "TARGET_3_HIT", "STOP_TRAILED", "ENTRY_MISSED", "IDEA_EXPIRED"})


def strategy_row(alert: dict, card: dict, seen: bool) -> dict:
    """T-3612: a Strategy idea (a ready multi-leg setup, ideas/ideas/strategy_ideas): Watch while unseen, Act now only
    when takeable (owner 16 Nov 2026);
    its lines say the legs, cost, max loss and profit, breakevens, margin, budget fit, evidence and its family's
    certification (owner 16 Nov 2026: the paper record in words, ``certification``); its chip says Takeable only when
    the idea was posted with the owner's approval of a certified family, else Not takeable. Its case says what could
    go wrong and marks the breakevens. Never an order."""
    lines = [plain(x, LINE_MAX) for x in card.get("lines") or [] if isinstance(x, str)]
    breakevens = [_num(x) for x in card.get("breakevens") or [] if _num(x) is not None]
    levels = [{"key": f"be{i + 1}", "name": "Breakeven", "value": price(x), "sub": "at expiry"}
              for i, x in enumerate(breakevens)]
    symbol = alert.get("symbol")
    facts, legs, side = desk_view_kinds.strategy_facts(alert, card, plain)
    detail = alert.get("alert_detail") if isinstance(alert.get("alert_detail"), dict) else {}
    idea = detail.get("idea") if isinstance(detail.get("idea"), dict) else {}
    takeable = idea.get("takeable") is True
    # owner 16 Nov 2026: a TAKEABLE Strategy idea (posted with the owner's approval of a certified family) is Act now
    # while unseen, as every takeable idea; a not takeable one never is
    row = {"key": f"alert:{alert.get('alert_id') or alert.get('event_id')}",
            "band": INFO if seen else ACT if takeable else WATCH, "takeable": takeable,
            "group": "strategy", "label": plain(card.get("label")) or "Strategy idea",
            "status": plain(card.get("status")) or "Not certified",
            "numbers": [{"name": plain(n.get("name")), "value": plain(n.get("value"))} for n in card.get("numbers") or []
                        if isinstance(n, dict) and n.get("value")],
            "why": None, "at": alert.get("fired_at") or alert.get("event_at"), "kind": "strategy",
            "lines": [x for x in lines if x],
            "chips": [{"text": "Strategy idea", "tone": "info"},
                      {"text": "Takeable", "tone": "info"} if takeable else {"text": "Not takeable", "tone": "mute"}],
            "certification": plain(desk_view_kinds.certification_words(idea), LINE_MAX * 2),
            "case": {"why": [plain(x, LINE_MAX) for x in card.get("risks") or [] if isinstance(x, str)],
                     "levels": levels, "chart": {"symbol": symbol} if symbol else None},
           "facts": facts, "legs": legs,
            # T-4070: the card that explains itself (ideas.ideas.strategy_ideas.card.sections) and the alert it saves to the basket from
            "strategy": card.get("sections") if isinstance(card.get("sections"), dict) else None,
            "alert_id": alert.get("alert_id")}
    return desk_view_kinds.classify(row, plain=plain, underlying=symbol or idea.get("underlying") or "", side=side)


INDEX_LEVEL_WHY = "An option alert fires when a candle closes above the high or below the low of the last session."


def index_level_row(root: str, high: float, low: float, waits: str | None = None, special: str | None = None) -> dict:
    """T-3287: an index's previous-session high and low, the levels its options alert on when a candle closes past them:
    a CE setup above the high, a PE setup below the low. ``waits``: off-session, the status of the next session.
    ``special`` (T-3259): the special session's plain line (desk_view_router.special_note), said first."""
    from ideas import desk_view_case
    return {"key": f"level:{root}", "band": WATCH, "group": "index_level", "label": root, "status": waits or "Watch",
            "numbers": _numbers(("CE above", price(high)), ("PE below", price(low))),
            "why": f"{plain(special)} {INDEX_LEVEL_WHY}" if special else INDEX_LEVEL_WHY,
            "at": None, "kind": "level", "case": desk_view_case.level_case(root, high, low)}


def levels_missing_row(root: str) -> dict:
    """T-3494 (review 13 Nov): an index the options lane watches but has no last-session high / low for (no stored day
    bar): the lane cannot alert on it today, said on the Desk instead of the row vanishing."""
    return {"key": f"level:{root}", "band": WATCH, "group": "index_level", "label": root, "status": "Levels missing",
            "numbers": [], "why": "No last-session high or low is stored for this index, so no option alert can fire on "
                                  "it until the day's levels are loaded.", "at": None, "kind": "level"}


NOT_WATCHED = "Not watched"


def not_recorded_row(root: str) -> dict:
    """T-3660: a recorded index (shared.contracts.kite_names) the options lane does not watch yet: listed, in plain
    words, so it is never missing from Ideas; no levels and no alert (nothing is invented for it). T-3812 (owner 17 Nov
    2026, "options lane" is an internal word): its display name, and whether it can ever alert."""
    name = INDEX_LABELS.get(root, root)
    return {"key": f"level:{root}", "band": INFO, "group": "index_level", "label": root, "status": NOT_WATCHED,   # T-4264: not watched, so not in the Watch count
            "numbers": [], "why": f"The index option alerts do not watch {name} yet, so no alert fires on it. It can "
                                  "alert once it is added to the indices they watch (a settings change).",
            "at": None, "kind": "level"}


def row_grade(grade: Any) -> str | None:
    """T-3812 (owner 17 Nov 2026: "Grade Not tested" on every stock idea): a pick's grade on its row only when its setup
    type was tested; an untested one says what that means once, in its case (desk_view_case.pick_case)."""
    from ideas.desk_view_case import UNTESTED
    word = plain(grade)
    return word if word and word != UNTESTED else None


def waits_word(target: Any) -> str | None:
    """'Waits for Wed 11 Nov open' for the next session's ISO date; None when it is not a date."""
    try:
        day = datetime.fromisoformat(str(target)).date()
    except (TypeError, ValueError):
        return None
    return f"Waits for {day:%a} {day.day} {day:%b} open"


def next_pick_row(symbol: str, live: dict, waits: str) -> dict:
    """Owner 10 Nov 2026: one pick of the next session's backtested list off-session (a holiday, weekend or evening):
    its CE (bullish, above its level) or PE (bearish, below its level) setup, the trigger level, the grade from its
    backtest record, and that it waits for the next open. RESEARCH: a pick is not an alert or an order."""
    triggers = [t for t in live.get("triggers") or [] if isinstance(t, dict) and price(t.get("level"))]
    called = "PE" if str(live.get("call") or "").startswith("PE") else "CE"
    sides = [str(t.get("side") or called) for t in triggers]
    numbers = _numbers(*((f"{s} {'above' if s == 'CE' else 'below'}", price(t.get("level"))) for s, t in zip(sides, triggers)),
                       ("Grade", row_grade(live.get("grade"))))
    from ideas import desk_view_case
    # T-3812: the pick's own "Waits for ... to open" note or word already says when; the status is not said twice in its case
    # (live 9 Dec 2026: the note carried it, so the case said it twice)
    said = any(str(live.get(k) or "").startswith("Waits for") for k in ("note", "word"))
    row = {"key": f"pick:{symbol}", "band": WATCH, "group": "pick", "label": plain(symbol), "status": waits,
           "numbers": numbers, "why": plain(live.get("call"), WHY_MAX) or None, "at": None, "kind": "pick",
           "case": desk_view_case.pick_case(symbol, live, plain, [] if said else [plain(waits)])}
    return desk_view_kinds.classify(row, plain=plain, underlying=symbol, side=desk_view_kinds.pick_side(live))


def pick_row(symbol: str, live: dict) -> dict:
    """T-3287: one of today's watchlist picks (GET /premarket-plan/watchlist-live, the Dashboard watchlist's data):
    Watch while a level of it has not been crossed, Info once every level has (its alert, if any, is an idea row)."""
    triggers = [t for t in live.get("triggers") or [] if isinstance(t, dict)]
    open_levels = [t for t in triggers if not str(t.get("state") or "").startswith("crossed")]
    fired = bool(triggers) and not open_levels
    pct = _num(live.get("pct"))
    numbers = _numbers(*((f"Level {i + 1}" if len(open_levels) > 1 else "Level", price(t.get("level")))
                         for i, t in enumerate(open_levels)),
                       ("Now", price(live.get("price"))),
                       ("Move", f"{pct:+.1f}% {plain(live.get('since'))}".strip() if pct is not None else None))
    why = " · ".join(w for w in (plain(live.get("call")), plain(live.get("note")), plain(live.get("word"))) if w)
    from ideas import desk_view_case
    row = {"key": f"pick:{symbol}", "band": INFO if fired else WATCH, "group": "pick", "label": plain(symbol),
           "status": "Crossed" if fired else "Watch", "numbers": numbers, "why": plain(why, WHY_MAX) or None,
           "at": None, "kind": "pick", "case": desk_view_case.pick_case(symbol, live, plain)}
    return desk_view_kinds.classify(row, plain=plain, underlying=symbol, side=desk_view_kinds.pick_side(live))


def _watch(watch: dict | None) -> list[dict]:
    """T-3287 (owner 9 Nov 2026): the Watch band: the options lane's index levels and today's picks, before they fire.
    ``watch``: {"levels": {root: (high, low)} in the lane's index order, "live": the watchlist-live answer}
    (desk_view_router builds it; owner 13 Nov 2026: every index the lane watches, not NIFTY / BANKNIFTY only)."""
    if watch is None:
        raise LookupError("the watch list was not read")
    if watch.get("error"):
        raise LookupError(str(watch["error"]))
    levels = watch.get("levels") or {}
    live = watch.get("live") if isinstance(watch.get("live"), dict) else {}
    picks = [(str(sym), p) for sym, p in (live.get("picks") or {}).items() if isinstance(p, dict)]
    # owner 10 Nov 2026: off-session (holiday, weekend, evening) the Watch band is the NEXT session's list, never empty
    waits = waits_word(live.get("target_session")) if live.get("state") == "WAITING" else None
    if waits is None and watch.get("off_session"):
        waits = waits_word(watch.get("session"))
    special = watch.get("special") if isinstance(watch.get("special"), str) else None
    rows = [index_level_row(str(root), *pair, waits=waits, special=special) for root, pair in levels.items()]
    rows += [levels_missing_row(str(root)) for root in watch.get("levels_missing") or [] if root not in levels]
    # T-3660 (owner 16 Nov 2026: "new indices nowhere visible"): every recorded index has its row, in kite_names order
    shown = {r["label"] for r in rows}
    rows += [not_recorded_row(root) for root in INDEX_SPOT_NAMES if root not in shown]
    if live.get("session_today") is True:   # the list made for the session in hand
        rows += [pick_row(sym, p) for sym, p in picks]
    elif live.get("state") == "WAITING" and waits:   # the list made for the next session, before it opens
        rows += [next_pick_row(sym, p, waits) for sym, p in picks]
    nxt = live.get("next") if isinstance(live.get("next"), dict) else None
    if nxt:   # owner 11 Nov 2026: the provisional list for the next session, from about 15:10 in session
        rows += [provisional_pick_row(str(sym), p, nxt) for sym, p in (nxt.get("picks") or {}).items() if isinstance(p, dict)]
    if isinstance(live.get("changes"), dict):
        rows.append(changes_row(live["changes"]))
    return rows


def scanner_line(view: Any) -> dict | None:
    """Owner 12 Nov 2026: the scanner's shortlist as ONE compact line, "Next up: X CE 2.1% from level · Y PE at level",
    with the scanner's own count of scanned names and the close it scanned (the page adds the age). None before the
    first scan. The scanner never alerts: this is a display line only (ideas/ideas/next_up.py)."""
    if not isinstance(view, dict) or not view.get("at"):
        return None
    names = []
    for pick in (view.get("shortlist") or [])[:NEXT_UP_SHOWN]:
        distance = _num(pick.get("distance_pct")) if isinstance(pick, dict) else None
        if distance is None or not pick.get("symbol") or pick.get("side") not in ("CE", "PE"):
            continue
        where = "at level" if distance <= 0 else f"{distance:.1f}% from level"
        names.append(f"{pick['symbol']} {pick['side']} {where}")
    text = "Next up: " + (" · ".join(names) if names else "nothing near its level yet")
    return {"text": text, "scanned": int(_num(view.get("scanned")) or 0), "at": view["at"],
            "ready": [r for r in (_getting_ready(p) for p in (view.get("shortlist") or [])[:NEXT_UP_SHOWN]) if r]}


def _getting_ready(pick: Any) -> dict | None:
    """T-3973: one shortlisted name as a quiet 'Getting ready' row: its side in plain words, the distance to its level and what
    has to happen for the lane to fire (a 5-minute close beyond the level). A display row: never an alert, never a sound."""
    if not isinstance(pick, dict) or not pick.get("symbol") or pick.get("side") not in ("CE", "PE"):
        return None
    distance, level = _num(pick.get("distance_pct")), price(pick.get("level"))
    if distance is None:
        return None
    up = pick["side"] == "CE"
    source = "the evening list's level" if pick.get("level_kind") == "list" else f"the previous day's {'high' if up else 'low'}"
    return {"symbol": pick["symbol"], "side": "Up" if up else "Down", "distance_pct": round(distance, 2), "level": level,
            "needs": (f"a 5-minute close {'above' if up else 'below'} {level} ({source})" if level
                      else f"a 5-minute close {'above' if up else 'below'} its level")}


def provisional_pick_row(symbol: str, live: dict, nxt: dict) -> dict:
    """Owner 11 Nov 2026: one pick of the provisional next-session list (built in session to about 15:10), for a buy before
    the close held overnight: CE / PE and its level, the grade, the day's move, the owner's hold rule, and the overnight
    gap risk. RESEARCH: not an alert or an order. Its own key, so a name on today's list keeps its row too."""
    row = next_pick_row(symbol, live, plain(nxt.get("title")) or "Provisional")
    row["numbers"] = row["numbers"] + _numbers(("Day", plain(live.get("day_move")) or None))
    row["why"] = plain(" · ".join(w for w in (plain(live.get("call")), plain(live.get("hold")), plain(nxt.get("overnight"))) if w),
                       WHY_MAX * 3) or None
    from ideas import desk_view_case
    row["case"] = desk_view_case.pick_case(symbol, live, plain, [plain(live.get("hold")), plain(nxt.get("overnight"))])
    return {**row, "key": f"next:{symbol}"}


def changes_row(change: dict) -> dict:
    """Owner 11 Nov 2026: what the after-close list changed against the provisional one: added and dropped names."""
    return {"key": "next:changes", "band": INFO, "group": "pick", "label": "List changes", "idea_kind": "stock_options",   # T-4264: a note on the list, not a name on it
            "side": None, "underlying": None, "underlying_kind": None,
            "status": f"Since {plain(change.get('provisional_at'))}" if change.get("provisional_at") else "Changes",
            "numbers": _numbers(("Added", ", ".join(map(str, change.get("added") or [])) or "none"),
                                ("Dropped", ", ".join(map(str, change.get("dropped") or [])) or "none")),
            "why": plain(change.get("text"), WHY_MAX * 3) or None, "at": None, "kind": "pick"}


EXPERIMENTAL_GROUP = {"strategies": "strategy", "index_options": "index_option", "stock_options": "stock_option"}
_RAW_CONTRACT = re.compile(r"\b[A-Z][A-Z0-9&-]*\d{2}[A-Z0-9.]*\d(?:CE|PE)\b")   # an option's raw trading code in a line


def contract_words(text: str) -> str:
    """A line with every raw option code said by its display name ('NIFTY26DEC24100PE' -> 'NIFTY DEC 24100 PE')."""
    return _RAW_CONTRACT.sub(lambda m: contract_name(m.group(0)) or m.group(0), text)


def experimental_row(idea: dict) -> dict:
    """Owner 16 Nov 2026: one experimental idea (a hedge for a holding, an option sell; ideas/experimental_ideas.py):
    Watch, never Act now (not takeable: EXPERIMENTAL, not certified), labelled so, with its kind fields, facts, legs and
    paper record. Never an order."""
    paper = idea.get("paper_state") if isinstance(idea.get("paper_state"), dict) else None
    marks = (paper or {}).get("marks") or []
    last = marks[-1] if marks else {}
    paper_line = None
    if paper:
        closed = paper.get("closed") or {}
        pnl = closed.get("pnl") if closed else last.get("pnl")
        paper_line = (f"Paper: {('closed ' + str(closed.get('reason')).lower().replace('_', ' ')) if closed else 'open'}"
                      + (f", {pnl:+,.0f} rupees" if isinstance(pnl, (int, float)) else ""))
    takeable = idea.get("takeable") is True
    chips = [{"text": "Experimental", "tone": "info"}, {"text": "Not certified", "tone": "mute"},
             {"text": "Paper-tracked", "tone": "info"}] + ([] if takeable else [{"text": "Not takeable", "tone": "mute"}])
    # T-3812 reopened (live 19 Nov 2026: 'NIFTY26DEC24100PE: no quote' on a hedge row): its contracts by display name
    idea = {**idea, "lines": [contract_words(x) for x in idea.get("lines") or [] if isinstance(x, str)],
            "legs": [contract_words(x) for x in idea.get("legs") or [] if isinstance(x, str)],
            "facts": [{**f, "value": contract_words(f["value"])} if isinstance(f.get("value"), str) else f
                      for f in idea.get("facts") or [] if isinstance(f, dict)]}
    # owner 16 Nov 2026: a line is wrapped at a word, never cut with an ellipsis (live 9 Dec: a hedge reason ended 'so no index…')
    lines = wrap_lines(plain(x) for x in [*(idea.get("lines") or []), paper_line] if isinstance(x, str))
    return {"key": f"exp:{idea.get('producer')}:{idea.get('key')}", "band": WATCH,
            "group": EXPERIMENTAL_GROUP.get(str(idea.get("idea_kind")), "other"),
            "label": plain(idea.get("label")) or "Experimental idea", "status": plain(idea.get("status")) or "Experimental",
            "numbers": [{"name": plain(n.get("name")), "value": plain(str(n.get("value")))}
                        for n in idea.get("numbers") or [] if isinstance(n, dict) and n.get("value")],
            # kind strategy: the page titles its case "What could go wrong" (the risks), as a Strategy idea's
            "why": plain(idea.get("quote_basis"), WHY_MAX) or None, "at": idea.get("at"), "kind": "strategy",
            "experimental": True,
            "lines": [x for x in lines if x], "chips": chips, "takeable": takeable,
            "maturity": idea.get("maturity"), "certified": idea.get("certified") is True, "family": idea.get("family"),
            "case": {"why": wrap_lines(plain(x) for x in idea.get("risks") or [] if isinstance(x, str)), "levels": [],
                     "chart": {"symbol": idea.get("underlying")} if idea.get("underlying") else None},
            "facts": [{"name": plain(f.get("name")), "value": plain(str(f.get("value")))} for f in idea.get("facts") or []
                      if isinstance(f, dict) and f.get("value") not in (None, "")],
            "legs": [plain(x) for x in idea.get("legs") or [] if isinstance(x, str)],
            "idea_kind": idea.get("idea_kind"), "side": idea.get("side"), "underlying": idea.get("underlying"),
            "underlying_kind": idea.get("underlying_kind"),
            # owner 16 Nov 2026: the page draws a card per producer (a hedge, an option sell) and the Paper page's
            # experimental table: which producer, which suggestion (the key's last part) and the paper state as figures
            "producer": idea.get("producer"), "template": str(idea.get("key") or "").rsplit(":", 1)[-1] or None,
            "paper": ({"state": "closed" if (paper or {}).get("closed") else "open",
                       "pnl": _num(((paper or {}).get("closed") or {}).get("pnl") if (paper or {}).get("closed")
                                   else last.get("pnl")),
                       "reason": plain(str(((paper or {}).get("closed") or {}).get("reason") or "").lower()
                                       .replace("_", " ")) or None} if paper else None)}


def _time_words(sessions: Any, year: Any) -> str | None:
    """T-3812: a count of trading sessions in calendar words ("about 11 months", "about 2 years"), from the review's own
    sessions per year; a short count stays in trading days."""
    n, per_year = _num(sessions), _num(year)
    if n is None or not per_year or per_year <= 0:
        return None
    if n < per_year / 12:
        return f"{int(n)} trading day{'' if int(n) == 1 else 's'}"
    if n < per_year:
        months = max(1, round(n * 12 / per_year))
        return f"about {months} month{'' if months == 1 else 's'}"
    years = round(2 * n / per_year) / 2
    return f"about {years:g} year{'' if years == 1 else 's'}"


def _day_words(session: Any) -> str | None:
    """'Mon 16 Nov' of an ISO session date (the app's date words), else None."""
    try:
        day = datetime.fromisoformat(str(session)).date()
    except (TypeError, ValueError):
        return None
    return f"{day:%a} {day.day} {day:%b}"


def review_numbers(review: dict) -> tuple[list[dict], list[str]]:
    """T-3812 (owner 17 Nov 2026: "Odds 34% within 252 sessions (199 of 582 past starts)" needs plain words): the
    stop, the first target and the chance of reaching it within a year, then one line on how long such rises took, from
    the review's own figures (ideas/holding_review.py); its short words when a figure is missing."""
    short = review.get("short") if isinstance(review.get("short"), dict) else {}
    rec = review.get("horizon") if isinstance(review.get("horizon"), dict) else {}
    now = _num(review.get("price"))
    stop = _num((review.get("stop") or {}).get("price")) if isinstance(review.get("stop"), dict) else None
    target = next((t for t in review.get("targets") or [] if isinstance(t, dict) and _num(t.get("price"))), None)
    year = _num(rec.get("year_sessions"))
    stop_text = (f"{price(stop)} ({100 * (now - stop) / now:.1f}% below the price)" if stop and now
                 else plain(short.get("stop")) or None)
    need = 100 * (_num(target["price"]) / now - 1) if target and now else None
    target_text = (f"{price(target['price'])} ({'your average cost' if target.get('kind') == 'BREAK_EVEN' else 'the next resistance'}"
                   f", +{need:.1f}%)" if need is not None else plain(short.get("target")) or None)
    year_words = _time_words(year, year) or "a year"
    if rec.get("state") == "OK" and _num(rec.get("odds_year")) is not None:
        chance = f"{100 * _num(rec['odds_year']):.0f}% within {year_words}"
        lines = [f"In this stock's past, {int(_num(rec.get('reached_year')) or 0):,} of {int(_num(rec.get('starts')) or 0):,} "
                 f"days like today went on to reach the target within {year_words}.",
                 "Neighbouring days share one path, so these are far fewer separate cases than the count.",   # T-4267
                 f"Rises this size took {_time_words(rec.get('median'), year) or 'an unknown time'} at the median; "
                 f"3 in 4 came within {_time_words(rec.get('p75'), year) or 'an unknown time'}."]
    elif rec.get("state") == "NOT_SEEN":
        chance, lines = "Never seen", [f"A rise this size never came in this stock's past ({int(_num(rec.get('starts')) or 0):,} days checked)."]
    else:
        chance = None
        lines = [f"How long such a rise takes: {plain(short['horizon'])}"] if short.get("horizon") else []
    if chance is None and short.get("odds"):
        chance = plain(short.get("odds"))
    return _numbers(("Stop", stop_text), ("Target", target_text), ("How often in its past", chance)), lines   # T-4267: not a "Chance": the days overlap


def review_row(review: dict) -> dict:
    """Owner 16 Nov 2026: the holding recovery review of one holding (ideas/holding_review.py, after the close) under
    Stocks, in plain words: the action word, the stop, the first target, the chance and how long. Research, not advice."""
    symbol = str(review.get("symbol") or "")
    ok = review.get("state") == "OK"
    numbers, lines = review_numbers(review) if ok else ([], [])
    day = _day_words(review.get("session"))
    # T-3812 reopened (live 19 Nov 2026: four 'No ... recorded' cards beside a holding row): the review's own reasons and
    # its stop and target fill the Why and Levels cards every idea has (T-4056); the stock's chart is one tap away
    stop = _num((review.get("stop") or {}).get("price")) if isinstance(review.get("stop"), dict) else None
    target = next((t for t in review.get("targets") or [] if isinstance(t, dict) and _num(t.get("price"))), None)
    levels = [{"key": key, "name": name, "value": price(value), "sub": sub}
              for key, name, value, sub in (("stop", "Stop", stop, "exit if it trades below"),
                                            ("t1", "Target", (target or {}).get("price"), "the review's first target"))
              if ok and price(value)]
    case = {"why": [plain(str(r), LINE_MAX * 2) for r in review.get("reasons") or [] if str(r).strip()][:4],
            "levels": levels, "chart": {"symbol": symbol} if symbol else None}
    return {"key": f"review:{review.get('account') or ''}:{symbol}", "band": INFO, "group": "stock", "case": case,
            "label": plain(f"Your holding · {symbol}"),
            "status": plain(review.get("action_text")) if ok else "Not reviewed",
            "numbers": numbers,
            "why": plain("Research, not advice: " + "; ".join(str(r) for r in review.get("reasons") or []), WHY_MAX * 3)
            or None, "at": None, "kind": "review",
            # T-4266 (live review 20 Nov 2026: 'Not reviewed' beside 'Reviewed after the close of Thu 19 Nov'): only a review that was made says so
            "lines": [plain(x, LINE_MAX) for x in (*lines, ok and day and f"Reviewed after the close of {day}") if x],
            "chips": [{"text": "Holding review", "tone": "info"}],
            "account": plain(review.get("account_label")) or None,
            "idea_kind": desk_view_kinds.STOCKS, "side": None, "underlying": symbol or None,
            "underlying_kind": "stock" if symbol else None}


def merge_reviews(rows: list[dict]) -> list[dict]:
    """T-3812 (owner 17 Nov 2026: SHIPWAVES listed twice): a stock held in two accounts is one row when its review
    reads the same in both, naming both accounts; when the reviews differ (another average cost), each row names its
    account. Order kept (the first account's place)."""
    by: dict[str, list[dict]] = {}
    for row in rows:
        by.setdefault(str(row.get("underlying") or row["key"]), []).append(row)
    out, done = [], set()
    for row in rows:
        sym = str(row.get("underlying") or row["key"])
        group = by[sym]
        if len(group) == 1:
            out.append(group[0])
            continue
        if sym in done:
            continue
        done.add(sym)
        # "Account B (main)" -> "Account B" (the account selector's own button words)
        names = [re.sub(r"\s*\([^)]*\)\s*$", "", str(r.get("account") or "")) or "an account" for r in group]
        same = all((r["status"], r["numbers"], r["why"]) == (group[0]["status"], group[0]["numbers"], group[0]["why"])
                   for r in group)
        if same:
            first = group[0]
            out.append({**first, "key": f"review:all:{sym}",
                        "lines": [f"Held in {' and '.join(names)}", *first["lines"]]})
        else:
            out += [{**r, "label": plain(f"{r['label']} · {name}")} for r, name in zip(group, names)]
    return out


def _experimental(watch: dict | None) -> list[dict]:
    if watch is None:
        raise LookupError("the experimental ideas were not read")
    exp = watch.get("experimental")
    if not isinstance(exp, dict):
        return []
    if exp.get("error"):
        raise LookupError(str(exp["error"]))
    return ([experimental_row(i) for i in exp.get("ideas") or [] if isinstance(i, dict)]
            + merge_reviews([review_row(r) for r in exp.get("reviews") or [] if isinstance(r, dict)]))


def _part(build, *args) -> tuple[list[dict], dict]:
    """Build one part; a failure is that part's "could not be read" with its reason, never an empty list."""
    try:
        rows = build(*args)
    except Exception as exc:  # noqa: BLE001 - one part failing never hides the others
        reason = exc.args[0] if exc.args and isinstance(exc.args[0], str) else str(exc)
        return [], {"state": "error", "reason": plain(reason, WHY_MAX) or "unknown error"}
    return rows, {"state": "ok"}


def _ideas(result: dict, priority: dict | None = None) -> list[dict]:
    queue = result.get("queue")
    if not isinstance(queue, dict):
        raise ValueError("the monitor build has no idea queue")
    # T-3287 (owner 9 Nov 2026): the Desk shows the ideas still to take; an idea you hold ("held") is on Trades
    params, tenures = desk_view_kinds.config_once()
    held = needs_you.held_positions(result.get("active"))   # T-3828: a contract you hold runs, it is not Take now
    rows = [desk_view_kinds.classify(idea_row(i, lane, result.get("as_of"), priority, held), i, plain=plain, params=params,
                                     tenures=tenures)
            for lane in desk_action.LANES if lane != "held" for i in queue.get(lane) or [] if isinstance(i, dict)]
    why = queue.get("why_none") if isinstance(queue.get("why_none"), dict) else {}
    # T-3549: an idea whose alert was sent and whose row left the queue stays on the Desk with its last state
    ended = {str(e["idea_id"]): e for e in why.get("lifecycle_rows") or [] if isinstance(e, dict) and e.get("idea_id")}
    lanes = [e for e in why.get("lane_rows") or [] if isinstance(e, dict)]
    # T-3472; T-3914 / T-4016: twin triggers of one setup are one row at the source (option_lane agree.one_per_setup)
    rows += [lane_row({**e, "status": ended[str(e["idea_id"])]["status"], "words": ended[str(e["idea_id"])]["words"]}
                      if str(e.get("idea_id") or "") in ended else e) for e in lanes]
    rows = one_per_contract(rows, why.get("agree") if isinstance(why.get("agree"), dict) else None)   # T-4054
    in_lane = {str(e.get("idea_id")) for e in lanes if e.get("idea_id")}
    rows += [lifecycle_row(e) for idea_id, e in ended.items() if idea_id not in in_lane]
    choices = link_choices(result.get("active"))
    rows += [waiting_row(w, choices) for w in result.get("waiting") or [] if isinstance(w, dict)]
    return rows


def _alerts(result: dict, listed: set, contracts: set | None = None) -> list[dict]:
    # T-3287: an alert on your own position is on Trades
    # T-4259 (live 20 Nov 2026: 'Take now 1' counted the 'Backup drive missing' alert as an idea with 'No reason recorded'): a
    # system alert (a service, lost live data, the backup drive, a silent news source) is not an idea: it is in the alert
    # strip (the bell and its panel) and on System, never a row, a count or a Take now part of the Ideas page
    rows = [alert_row(a) for a in result.get("alerts") or []
            if isinstance(a, dict) and not (a.get("idea_id") and a["idea_id"] in listed)
            and str(a.get("kind") or a.get("event_type") or "").upper() not in SYSTEM_KINDS]
    rows = [r for r in rows if r.get("source") != "PERSONAL"]
    # T-4054 reopened (live 19 Nov 2026: 'Not offered · POLYCAB DEC 7200 PE' beside 'Buy POLYCAB DEC 7200 PE · Missed',
    # seven contracts twice in Info): a contract's Not offered notice is its setup's own card, which says the same reason
    rows = [r for r in rows if not (r.get("contract_key") and r["contract_key"] in (contracts or ()))]
    acts = [r for r in rows if r["band"] == ACT]
    ideas = [r for r in rows if r["band"] != ACT and r["kind"] == "strategy"]   # T-3612: never cut by the info cap
    rest = sorted((r for r in rows if r["band"] != ACT and r["kind"] != "strategy"), key=lambda r: r["at"] or "",
                  reverse=True)
    return acts + ideas + rest[:INFO_ALERTS_MAX]


def act_rows(result: dict) -> list[dict]:
    """T-3825: the Act now group of this build, light: the ideas placed by idea_state (no case, facts or news built)
    and the alert rows of _alerts, in the Desk's order. The same list as the full view's Act now rows (tested), read
    by the compact /monitor view=alerts answer (ideas/alerts/needs_you.needs_you)."""
    queue = result.get("queue") if isinstance(result.get("queue"), dict) else {}
    held = needs_you.held_positions(result.get("active"))
    rows, listed = [], set()
    for lane in desk_action.LANES:
        if lane == "held":
            continue
        for item in queue.get(lane) or []:
            if not isinstance(item, dict):
                continue
            pay = _pay(item)
            if pay.get("idea_id"):
                listed.add(pay["idea_id"])
            status, band, _why, _ready, part = idea_state(item, lane, held)
            if band == ACT:
                rows.append({"key": f"idea:{item.get('event_id')}", "band": band, "group": _LANE_GROUP.get(
                    desk_row_kinds.asset_lane(item), "other"), "label": idea_label(item), "status": status, "part": part,
                    "at": _time(item), "changed_at": changed_at(item), "idea_id": pay.get("idea_id"), "kind": "idea",
                    "contract_key": desk_row_kinds.contract_key(item)})
    why = queue.get("why_none") if isinstance(queue.get("why_none"), dict) else {}
    listed |= {str(e["idea_id"]) for e in why.get("lifecycle_rows") or [] if isinstance(e, dict) and e.get("idea_id")}
    listed |= {str(e["idea_id"]) for e in why.get("lane_rows") or [] if isinstance(e, dict) and e.get("idea_id")}
    listed |= {r["idea_id"] for r in (waiting_row(w, []) for w in result.get("waiting") or [] if isinstance(w, dict))
               if r.get("idea_id")}
    rows = one_per_contract(rows)   # T-4054: the same one card per contract as the full view's Act now
    for r in rows:
        r.pop("contract_key", None)
    rows +=[r for r in _alerts(result, listed) if r["band"] == ACT]
    return rank(rows)


def rank(rows: list[dict]) -> list[dict]:
    """Act now, then watch, then info. T-3825 part 4 (owner 17 Nov 2026: "verify if latest card is being displayed on
    top of ideas page in all buttons"): inside a band the card whose state changed most recently is first (changed_at:
    when it last became Ready / Ready again / Confirming or was missed; a row with no state, its own time; a row with
    no time at all, e.g. an index level, last). The page keeps this served order under every filter, so the newest is
    first under every button. Ties keep the earlier rank: a setup on the paper priority list first (owner 12 Nov 2026),
    then a row whose idea type is not proven on paper (T-3381), then by group (index options first), then by evidence
    grade (T-3358), then in Act now by the second opinion (T-3651: agree first, disagree last). Each row carries
    ``changed``, the time it sorts by in words ("since 10:32"), so the order is readable on the card."""
    ties = sorted(rows, key=lambda r: ("priority" not in r, "fold" in r, GROUPS.index(r["group"]),
                                       r.get("edge_rank", my_strategies.edge_rank(None)), _tilt(r)))
    for r in ties:
        if (words := _changed_words(r)):
            r["changed"] = words
        if r["band"] == ACT:   # T-3825: an Act now alert or Strategy row needs you now; an idea row says its own part
            r.setdefault("part", needs_you.TAKE)
        else:
            r.pop("part", None)

    def newest(r: dict) -> float:
        at = _parse(r.get("changed_at") or r.get("at"))
        return at.timestamp() if at is not None else float("-inf")
    by_time = sorted(ties, key=newest, reverse=True)   # stable: equal times keep the rank above
    parts = (needs_you.TAKE, needs_you.RUNNING, None)   # inside Act now: Take now, then Sent, still running
    return sorted(by_time, key=lambda r: (BANDS.index(r["band"]), parts.index(r.get("part"))))


def _tilt(row: dict) -> int:
    """T-3651: the Act now sort tilt by the second opinion: agree, then measuring (or none), then disagree, among rows
    otherwise equal. Act now only; every row stays."""
    return int(row.get("agreement", AGREEMENT_NONE)) if row.get("band") == ACT else AGREEMENT_NONE


def standing_rows(rows: list[dict], standing: dict | None) -> list[dict]:
    """Owner 19 Nov 2026 21:00: a paper only family's idea row (a paper row that is not takeable) is served with its measured
    record, what promotion takes and where the gate stands (``paper_standing``; ideas/family_standing.views), the record as
    its first line, so Ideas shows it under Paper only. A sent card of the family that is still running (Act now, Sent) is
    not changed: it was alerted before the decision. Rows in place; returns ``rows``."""
    from ideas import desk_view_facts
    for row in rows:
        view = (standing or {}).get(row.get("family")) if row.get("kind") == "idea" else None
        if view is None or row.get("band") == ACT or row.get("part") == needs_you.RUNNING:
            continue
        row["status"] = "Paper"
        row["paper_standing"] = {"label": plain(view["label"]), "record": plain(view["record"], 160),
                                 "promote": plain(view["promote"], 400), "gate": plain(view["gate"]),
                                 "source": view["source"]}
        row["lines"] = [plain(view["record"], 160), *(x for x in row.get("lines", []) if x != view["record"])][:desk_view_facts.LINES_MAX]
    return rows


def build(result: dict | None, meta: dict | None = None, error: str | None = None, watch: dict | None = None,
          priority: dict | None = None, standing: dict | None = None) -> dict:
    """The Desk view body from one monitor build ``result`` (or the reason it could not be read) and the Watch band's
    inputs (``watch``, T-3287). Owner 10 Nov 2026: no index line (the header ticker has NIFTY and BANK NIFTY).
    ``priority``: the night's paper priority list ({family: entry}, ideas/ideas/priority_list.py; owner 12 Nov 2026).
    ``standing``: the paper only families' views ({family: ideas/family_standing.views}, owner 19 Nov 2026)."""
    from ideas import desk_view_kpis
    watching, p_watch = _part(_watch, watch)
    experimental, p_exp = _part(_experimental, watch)   # owner 16 Nov 2026: hedges, option sells, holding reviews
    scanner = scanner_line(watch.get("scanner")) if isinstance(watch, dict) else None
    if result is None:
        reason = plain(error or "the ideas service did not answer", WHY_MAX)
        parts = {name: {"state": "error", "reason": reason} for name in ("ideas", "alerts")}
        return _body(rank([*watching, *experimental]), {**parts, "watch": p_watch, "experimental": p_exp}, meta, [],
                     scanner)
    ideas, p_ideas = _part(_ideas, result, priority)
    standing_rows(ideas, standing)
    listed = {r["idea_id"] for r in ideas if r.get("idea_id")}
    alerts, p_alerts = _part(_alerts, result, listed, {r["contract_key"] for r in ideas if r.get("contract_key")})
    rows = rank([*ideas, *alerts, *watching, *experimental])
    parts = {"ideas": p_ideas, "alerts": p_alerts, "watch": p_watch, "experimental": p_exp}
    # T-3773: nothing to take now: the silence card says so, with its time and what would change it
    from ideas import desk_view_silence
    quiet = desk_view_silence.silence(rows, parts, result.get("as_of"),
                                      watch.get("scanner") if isinstance(watch, dict) else None,
                                      watch.get("clock") if isinstance(watch, dict) else None, plain)
    from ideas import desk_view_thin
    thin = desk_view_thin.thin_indices(rows, result.get("as_of"), plain)   # T-4006: an index too thin today says so once
    return _body(rows, parts, meta, desk_view_kpis.kpis(result, rows), scanner, quiet, thin, positions_read(result))


def positions_read(result: dict | None) -> dict | None:
    """T-4111 (1): when the positions on the Desk are the last good Tracker read (T-4077: a build whose read was slow),
    {state, read_at, words} as the monitor build labelled it ('positions as of 10:12, slow to answer'); None when they
    were just read, so a normal view carries nothing extra."""
    read = (result or {}).get("active_read")
    if not isinstance(read, dict) or not read.get("read_at"):
        return None
    return {"state": str(read.get("state") or "LAST_GOOD"), "read_at": read["read_at"], "words": plain(str(read.get("words") or ""))}


def _body(rows: list[dict], parts: dict, meta: dict | None, kpis: list[dict], scanner: dict | None = None,
          silence: dict | None = None, thin: list[dict] | None = None, positions: dict | None = None) -> dict:
    for row in rows:
        for key in ("idea_id", "contract_key", "rule"):   # internal: the merge keys (T-4054)
            row.pop(key, None)
        if "idea_kind" not in row:   # owner 16 Nov 2026: every row says its kind (levels, picks, alerts, lifecycle rows)
            desk_view_kinds.classify(row, plain=plain)
    # no row counts here: the page counts the rows it is served (a stripped read must not count the owner's own rows);
    # owner 16 Nov 2026: ``kinds`` is the page's kind switcher (what each kind watches, its sides, what is not produced)
    core = {"rows": rows, "parts": parts, "kpis": kpis, "scanner": scanner, "silence": silence, "thin_indices": thin or [],
            "kinds": desk_view_kinds.catalogue_safe(), "positions": positions}
    version = hashlib.sha1(json.dumps(core, sort_keys=True, default=str).encode()).hexdigest()[:16]
    return {"view": "desk", **core, "version": version,
            "source": {"monitor_version": (meta or {}).get("version"), "monitor_built_at": (meta or {}).get("built_at")},
            "disclaimer": "Decision support only. Nothing here places an order."}

