"""17 Nov 2026: the lane's paper mode per source (watch.PAPER_MODE: ``mode: paper`` in option_lane.index_expansion /
option_lane.shock; the index breakout / breakdown watch starts there after the 16 Nov replay, where the 6 alerts that
could be priced all missed target 1: local-data/live-checks/2026-11-17-index-expansion-replay.md).

A decision of such a source that passed every check (the four checks, the quality filters, the fire-time checks) becomes
PAPER before the session list, the open-alert cap and the budgets are applied (``mark``), so it takes none of them.
record.record then writes it exactly as an alert (the OPTION idea at the quoted ask plus slippage, held to its exit plan,
its NEW_IDEA event and Desk row: the paper ledger and the lane's own walk track it) but silent (``silence``: notify
false, so no later event reaches the inbox; ``mode: paper`` in its lane facts, so ideas/ideas/paper_only.py labels the
row and alerts/facts.from_inbox makes no alert of it: no sound, notification or confirmation step). The lane log keeps
it as REFUSED with failed_check ``paper`` (``logged``: the log's state list has a CHECK, so no new state), so no ALERTED
count ever includes it; record.decided_ids names it fire.PAPER."""
from __future__ import annotations

from dataclasses import replace

from ideas import family_standing
from ideas.clock import IST
from ideas.ideas.lifecycle import stable_id
from ideas.inbox import ALERT_ONLY
from ideas.ideas import paper_only
from ideas.ideas.option_lane import watch
from ideas.ideas.option_lane.check import Verdict
from ideas.ideas.option_lane.fire import PAPER as PAPER_CHECK

PAPER = "PAPER"   # the decision's state (record.PAPER); never stored as a state


def counter_trend(d) -> bool:
    """Owner 11 Dec 2026 ("rules must be aware of the market regime before firing"): a put while NIFTY trends up, or a
    call while it trends down (fire_context.against_market), is paper. MEASURED, paper ledger 9 Nov - 10 Dec 2026, the
    lane's own classifier replayed at each entry: against the trend 23 % reached target 1, -0.34 R (210) and 24 %,
    -0.26 R (134) in the earlier and later sessions; with it 38 %, 0.00 R (525) and 37 %, -0.07 R (479). The shock
    rule keeps its own (a stock breaking down while NIFTY rises is its event, T-3704). Pure."""
    return d.trigger.source != watch.SHOCK and bool((getattr(d, "context", None) or {}).get("against_market"))


def mark(decisions: list, scfg: dict | None, ecfg: dict | None, families: frozenset = frozenset()) -> list:
    """``decisions`` [(Decision, score)] with every ALERTED one of a source in paper mode, or of a paper only family
    (ideas/family_standing.py: the owner's list and the automatic demotions, 19 Nov 2026), or one against NIFTY's trend
    (:func:`counter_trend`), turned PAPER."""
    paper = watch.paper_sources((watch.SHOCK, scfg), (watch.INDEX_EXPANSION, ecfg))
    return [(replace(d, state=PAPER) if d.state == "ALERTED" and (d.trigger.source in paper or d.trigger.family in families
                                                                  or (d.trigger.family, d.trigger.root) in families
                                                                  or counter_trend(d))
             else d, s) for d, s in decisions]


def without_edge(decisions, gate) -> frozenset:
    """The (family, symbol) of the ALERTED ``decisions`` (Decision objects) that ``gate`` (LaneDeps.edge_gate: family, grade -> why not,
    or None) holds to paper because they have no edge yet (owner 9 Dec 2026). A family cleared on that symbol is not held
    (family_standing.cleared_on, owner 11 Dec 2026). No gate: none."""
    return frozenset() if gate is None else frozenset(
        (d.trigger.family, d.trigger.root) for d in decisions if d.state == "ALERTED" and gate(d.trigger.family, d.trigger.grade)
        and not family_standing.cleared_on(d.trigger.family, d.trigger.root))


def silence(idea, facts: dict, lines: list) -> str:
    """Make a PAPER decision's idea silent and its Desk row paper (in place); returns the row's words."""
    idea.notify = False
    idea.silent_reasons["*"] = {"reason": paper_only.LANE_SILENT}
    facts.update(mode=paper_only.LANE_MODE, words=paper_only.LANE_REASON)
    lines.insert(0, paper_only.LANE_REASON)
    return paper_only.LANE_REASON


def logged(d, refused: str):
    """The lane log's form of a PAPER decision: ``refused`` (record.REFUSED) with the paper check and its words."""
    words = paper_only.LANE_REASON
    return replace(d, state=refused, words=words,
                   verdict=Verdict(False, PAPER_CHECK, True, words, dict(d.verdict.facts) if d.verdict else {}))


WATCH_MIN_RISK_PCT = 1.0   # the watch plan's stop is at least this % of the price from the entry (about half a typical F&O stock's daily range)
WATCH_MAX_RISK_PCT = 2.0   # and at most this %: a broken level far behind a big move is not the stop of a trade taken now


def watch_plan(spot: float, invalidation: float, side: str, targets_r) -> dict:
    """Owner 11 Dec 2026 ("the underlying and its details like entry, stop and target"): the cash price plan of a stock
    shock. Entry the trigger candle's close; the stop at the broken level, kept between WATCH_MIN_RISK_PCT and
    WATCH_MAX_RISK_PCT of the price; the targets the options plan's R multiples (options.targets_r) of that risk. Pure."""
    sign = 1 if side == "CE" else -1
    risk = min(max(abs(spot - invalidation), spot * WATCH_MIN_RISK_PCT / 100), spot * WATCH_MAX_RISK_PCT / 100)
    tick = lambda x: round(round(x / 0.05) * 0.05, 2)   # noqa: E731
    return {"side": "BUY" if sign > 0 else "SELL", "entry": tick(spot), "stop": tick(spot - sign * risk),
            "targets": [tick(spot + sign * risk * k) for k in targets_r], "risk_pct": round(risk / spot * 100, 2)}


def plan_words(plan: dict) -> str:
    t = plan["targets"]
    return (f"entry {plan['entry']:,.2f} · stop {plan['stop']:,.2f} · targets "
            + " / ".join(f"{x:,.2f}" for x in t) + f" (risk {plan['risk_pct']}% of the price)")


# owner 12 Dec 2026: an option that cannot be offered (spread, premium, open interest, the open-alerts cap) is a fact about the
# instrument, not about the stock's move. 11 Dec: SWIGGY (premium 7.40), APARINDS (spread 16 %), CUB (spread 2.8 %) and the
# cap's 3 open alerts left five "Worked" picks with no idea at all. Over 7 weeks the stocks whose option was refused for one of
# these moved +0.5 to +0.7 % with the call by the close; the stock plan is given for them.
# Owner 12 Dec 2026 (second round: "check and fix", HCLTECH and TATAELXSI, "make sure nothing blocks reversals"): the
# qualification and the regime router read yesterday's trend and NIFTY, so a stock turning against them (a reversal, or its
# own news) was refused at 09:20-09:25; those refusals, the list-full refusal and a stock held to paper (no edge yet, or against
# NIFTY's trend) are told as the stock's watch notice too. The option alert itself still waits for its edge.
INSTRUMENT_CHECKS = ("spread", "quality", "oi", "open_cap", "volume", "depth", "qualification", "regime", "daily_list_full")


def is_stock(root: str) -> bool:
    from shared.contracts.kite_names import is_index
    return not is_index(root)


def stock_plan_only(d) -> bool:
    """True for a stock trigger refused only on an instrument check: its cash plan is still told (watch_notice)."""
    from shared.contracts.kite_names import is_index
    return d.verdict is not None and d.verdict.failed in INSTRUMENT_CHECKS and not is_index(d.trigger.root)


def watch_notice(store, conn, d, idea_id: str, footer: str):
    """The watch notice of a stock shock held to paper, or of a listed stock whose option could not be offered: the stock
    itself (cash price), its entry, stop and targets, never an option and never a buy call; ``watch_follow`` tells what
    happens to the plan afterwards. One notice per stock and side a session."""
    from shared.contracts.ideas_params import load_params
    from ideas.ideas.option_lane import news_watch   # owner 12 Dec 2026: what the Drishti news says about this stock's move
    t = d.trigger
    plan = watch_plan(t.spot, t.invalidation, t.side, load_params()["options"]["targets_r"])
    move = "breaking out" if t.side == "CE" else "breaking down"
    title = f"{paper_only.WATCH_LABEL} · {t.root} {move} · {plan_words(plan)}"
    why = ("Big candle on heavy volume, moving against NIFTY." if t.source == watch.SHOCK
           else f"Went through its {f'{t.level:,.2f} ' if t.level else ''}level.")
    if stock_plan_only(d):
        why += f" The option was not offered ({d.words}); the stock's move is still the idea."
    elif (getattr(d, "context", None) or {}).get("against_market"):
        why += " It moves against NIFTY's trend: a reversal to watch."
    return store.inbox.accept_in(
        conn, event_id=stable_id("option_lane", "watch", t.bar_close_at.astimezone(IST).date().isoformat(), t.root, t.side),
        source="IDEAS", category="STOCK_IDEA", title=title,
        message="\n".join([title, f"{why} No studied edge yet: measured on paper, not a buy call.",
                           *([news] if (news := news_watch.news_line(t.root, t.side)) else []), footer]),
        payload={"idea_id": idea_id, "event_type": paper_only.WATCH_EVENT, "mode": "ALERT", "kind": "EQUITY",
                 "symbol": t.root, "side": plan["side"], "price": plan["entry"],
                 "detail": {"plan": plan, "bar_time": t.bar_close_at.isoformat(), "label": paper_only.WATCH_LABEL}},
        symbol=t.root, event_at=t.bar_close_at.isoformat(), status=ALERT_ONLY)
