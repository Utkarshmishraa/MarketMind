"""Notification text for idea events. Our own branding; replay events carry an explicit TEST label."""
from __future__ import annotations

from shared.contracts.event_kinds import closes_idea
from shared.contracts.money import rupee_price
from ideas import reward_risk
from ideas.ideas.lifecycle import HORIZONS, INTRADAY_EXIT_LINE, PLAN_EXIT_REASON, TRACKING_ENDED, Idea, IdeaEvent
from ideas.ideas.series import IST

TEST_LABEL = "🧪 TEST / HISTORICAL REPLAY — not a live recommendation"
# T-1249: an entry the ideas pass detected more than PassTuning.latency_target_s after its bar CLOSED (the T-267
# timeliness target) carries detail[LATE_DETAIL_KEY] and is shown with this label, never suppressed. (``late`` alone
# is taken: the T-514 square-off flag on TIME_EXIT.)
LATE_LABEL = "⏰ LATE"
LATE_DETAIL_KEY = "late_detection"
# T-1339 alert-quality gate (fails closed): an entry detected more than monitoring.max_entry_age_minutes after its bar
# CLOSED (or with an unreadable bar / detection time) carries detail[MISSED_DETAIL_KEY]; it is never an approvable entry.
# T-3110 (owner 6 Nov 2026): it reaches the owner as its entry alert, saying how late (entries.late_words), shown last.
MISSED_DETAIL_KEY = "missed_entry"
# T-3110: the info row of an event a data-safety rule keeps from being an entry (IdeaStore._not_offered). No sound.
NOT_OFFERED_EVENT = "NOT_OFFERED"
# T-3110: the plain lines an entry row states besides its verification status (payload key; desk_action reads it)
IDEA_LINES_KEY = "idea_lines"
# T-1339: a successor of an idea whose entry already reached the owner is shown as one information row, never as a
# second IDEA / ACTIVATED.
LEVELS_CORRECTED_EVENT = "LEVELS_CORRECTED"
# T-1339: what a staged derivation was decided on (event detail): rvol_profile "present" = the time-of-day volume
# profile was known (the immediate "at" path could be decided), "absent" = it was not (that path unknown, not "no").
DERIVATION_KEY = "derivation"
STAGED_EVENTS = {"APPROACHING", "WATCHLIST", "IDEA", "ACTIVATED", "IDEA_EXPIRED", "IDEA_CANCELLED"}
# T-1222 (Liquide follow-up study 22 Oct): standard follow-up lines. They describe only what the engine itself tracks:
# the stop it moved, the targets it reached, the close and its result. Partial booking is not modelled (research only,
# T-1224), so no line suggests it. Every follow-up is an idea event: stored once per event_id and routed through the
# inbox to the one alert service (in-app only; nothing is forwarded outside the app).
NO_TRADE_YET = "⏸ No trade yet: the engine is waiting for its entry level; there is nothing to act on until an entry alert."
EXIT_PLAN_PREFIX = "Plan: "
WHOLE_PLAN = "The plan tracks the whole position to the next target or the stop; exit or hold is your decision."
FOOTER = ("Market Inteli Assist · UNPROVEN rules: no validated edge; the card shows the backtest n and its sign after costs "
          "(do not trade on this message alone) · most retail F&O traders lose money (SEBI FY25: 91%) · "
          "Education, not advice · no orders placed")


def exit_plan_line(targets: list, stop: float, held_until: str | None = None, tick: float = 0.05) -> str:
    """Owner 7 Nov 2026: "user should exit at levels if its reached". The plain exit on every option alert and its card, with both levels. A row held for sessions says when its plan ends; a stop of one tick says what it is (T-3199)."""
    words = f"stop {rupee_price(stop)}" + (" (a far backstop: the whole premium is at risk)" if stop <= tick else "")
    target = f"target {rupee_price(targets[0])}" if targets else "the plan's end"
    until = f", or the plan's end on {held_until}" if held_until and targets else ""
    return f"{EXIT_PLAN_PREFIX}exit at {target} or {words}{until}; holding longer is your own call."


def _if_reached(event_price: float, targets: list, stop: float) -> str:
    """Both sides of the arithmetic, never the best case alone."""
    t1 = (targets[0] - event_price) / event_price * 100
    tl = (targets[-1] - event_price) / event_price * 100
    sl = (stop - event_price) / event_price * 100
    return (f"If Target 1 / last target is reached: {t1:+.1f}% / {tl:+.1f}% of premium; if the stop is hit: {sl:+.1f}%. "
            "Hit rates are not established.")


# T-905 / SSOT-02: every alias form from the one index-name home (shared.contracts.kite_names)
from shared.contracts.kite_names import INDEX_ALIASES as INDEX_UNDERLYINGS  # noqa: E402


def level(symbol: str, value: float) -> str:
    """T-456 (desk review 7 Oct #6): an index level is in points (no rupee sign); a stock price stays in rupees."""
    if str(symbol).upper() in INDEX_UNDERLYINGS:
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
    return rupee_price(value)


def pct(value: float) -> str:
    return f"{value:+.2f}%"


def name(idea: Idea) -> str:
    return idea.contract["label"] if idea.contract else idea.symbol


def is_final(event: IdeaEvent) -> bool:
    """The event that closes the idea (a stop, a time / expiry exit, the last target)."""
    return closes_idea(event.type, (event.detail or {}).get("final"))


def _initial_stop(idea: Idea) -> float | None:
    """The stop the idea was posted with (the 1R basis): the engine's own record, else the entry event's stop."""
    stop = (idea.exit_state or {}).get("initial_stop")
    if stop is None:
        for e in idea.events:
            if e.type in ("NEW_IDEA", "IDEA", "ACTIVATED") and isinstance((e.detail or {}).get("stop"), (int, float)):
                stop = e.detail["stop"]
                break
    return float(stop) if isinstance(stop, (int, float)) else None


def net_result(idea: Idea, event: IdeaEvent, costs: dict | None) -> dict:
    """T-1222 / T-3132 (finding 4): net R of the whole tracked position (one lot) closed at ``event.price``, from the one net
    of a trade (option_charges.trade_net), at the card's prices with both sides' measured spread estimate: no quote is read
    when this message goes out, so it can differ from the evening's ledger, which prices the recorded quotes. Over
    (entry - initial stop) x lot. ``{"net_r": None, "reason": ...}`` when any input is missing: never a made-up figure."""
    if idea.kind != "OPTION" or not idea.contract:
        return {"net_r": None, "reason": "charges are modelled for options only"}
    if not isinstance(costs, dict) or not costs:
        return {"net_r": None, "reason": "charges config unavailable"}
    entry, exit_price, lot = idea.leg_entry or idea.entry, event.price, idea.contract.get("lot_size")
    stop = _initial_stop(idea)
    if not isinstance(lot, (int, float)) or lot <= 0 or exit_price is None or stop is None or entry - stop <= 0:
        return {"net_r": None, "reason": "entry, stop or lot size unknown"}
    import option_charges
    exchange = str(idea.contract.get("exchange") or "").upper()
    money = option_charges.trade_net(entry, exit_price, int(lot), costs, risk=entry - stop,
                                     exchange=exchange if exchange in ("BFO", "BSE") else None,
                                     symbol=idea.contract.get("tradingsymbol"), at_entry=idea.entry_at, at_exit=event.at)
    if money["net_rupees"] is None:
        return {"net_r": None, "reason": "a charge rate or a measured spread is missing"}
    return {"net_r": round(money["net_r"], 2), "net_rupees": money["net_rupees"], "charges": money["charges"],
            "spread_estimate": money["slippage"], "lot": int(lot)}


def result_line(idea: Idea, event: IdeaEvent, costs: dict | None) -> str:
    """The standard close line: gross premium move, targets reached, net R after charges and the estimated spread at the
    card's prices (or 'not computed')."""
    d = event.detail or {}
    parts = [f"📊 Result: {pct(d['return_pct'])} gross" if isinstance(d.get("return_pct"), (int, float)) else "📊 Result:"]
    if idea.targets:
        hit = len(idea.targets) if d.get("final") else d.get("targets_hit", idea.targets_hit)
        parts.append(f"targets reached {hit} of {len(idea.targets)}")
    res = net_result(idea, event, costs)
    parts.append(f"net {res['net_r']:+.2f} R after charges and estimated spread, at card prices (1 lot of {res['lot']}, "
                 f"charges {rupee_price(res['charges'])}, spread {rupee_price(res['spread_estimate'])})"
                 if res["net_r"] is not None else f"net R after costs: not computed ({res['reason']})")
    return " · ".join(parts)


def _when(event: IdeaEvent) -> str:
    return event.at.astimezone(IST).strftime("%d %b %Y %H:%M IST")


def _stamp(event: IdeaEvent) -> str:
    """Exit-card time, e.g. 05 Jun '25, 11:22 am."""
    t = event.at.astimezone(IST)
    return f"{t:%d %b '%y}, {t.hour % 12 or 12}:{t:%M} {'am' if t.hour < 12 else 'pm'}"


def _stock_exit(idea: Idea, event: IdeaEvent) -> list[str] | None:
    """Cash-equity exits in the exit-card layout: what happened, recommended price, exit level and return."""
    if event.type not in {"TARGET_HIT", "STOP_HIT", "TIME_EXIT"}:
        return None
    d = event.detail
    recco = f"Recco. price {rupee_price(idea.entry)}"
    returns = f"Returns {pct(d['return_pct'])}"
    if event.type == "TARGET_HIT":
        return [f"✅ {idea.symbol} hit the target on {_stamp(event)}",
                f"{recco} · Target {rupee_price(event.price)} · {returns}",
                f"Plan rule: take profit at {rupee_price(event.price)}. Your decision. Idea closed."]
    if event.type == "STOP_HIT":
        return [f"🛑 {idea.symbol} hit stop loss on {_stamp(event)}",
                f"{recco} · Stoploss {rupee_price(event.price)} · {returns}",
                f"Exit at the stop {rupee_price(event.price)}; a gap through the stop can fill worse. Idea closed."]
    if event.type == "TIME_EXIT" and d.get("reason") == "INTRADAY_SQUARE_OFF":   # T-514: a cash short squares off
        if d.get("carried"):
            why = ("CARRIED CASH SHORT: still open on a later session. A cash short is not carried overnight "
                   "(delivery is due at settlement); closed at this session's first price.")
        elif d.get("late"):
            why = "Intraday square-off missed its bar; closed at the session close. A cash short is never carried overnight."
        else:
            at = (d.get("square_off_at") or "")[11:16]
            why = f"Intraday square-off{f' (by {at} IST)' if at else ''}: a cash short is never carried overnight."
        return [f"⌛ Square-off for {idea.symbol} on {_stamp(event)}",
                f"{recco} · Exit {rupee_price(event.price)} · {returns}", f"{why} Idea closed."]
    if event.type == "TIME_EXIT":
        return [f"⌛ Time exit for {idea.symbol} on {_stamp(event)}",
                f"{recco} · Exit {rupee_price(event.price)} · {returns}",
                f"The {HORIZONS[d['horizon']]} window ended; the idea closed at the session close."]
    return None


def _new_idea(idea: Idea, event: IdeaEvent) -> list[str]:
    d = event.detail
    why = " · ".join(d["reasons"])
    stop, targets, horizon = d["stop"], d["targets"], d["horizon"]
    if idea.kind == "OPTION":
        c = idea.contract
        lines = ["RULE-MATCH (unproven): options setup — Market Inteli Assist",
                 f"If you buy: {c['label']} at {rupee_price(event.price)} (limit)",
                 _if_reached(event.price, targets, stop), INTRADAY_EXIT_LINE]
        lines += [f"🎯 Target {i}: {rupee_price(t)}" for i, t in enumerate(targets, 1)]
        lines += [f"🛑 Stop loss: {rupee_price(stop)}",
                  f"📄 Contract: {c['tradingsymbol']} · expiry {c['expiry_display']} · strike {c['strike_display']}"
                  f" · {c['option_type']} · lot {c['lot_size']}",
                  f"{'📉' if c['option_type'] == 'PE' else '📈'} Why: {why}",
                  f"❌ Invalidation: {idea.symbol} {'above' if c['option_type'] == 'PE' else 'below'}"
                  f" {level(idea.symbol, d['underlying_invalidation'])}"]
        return lines
    verb = "BUY" if idea.side == "BUY" else "SELL"
    where = (f"If you {verb.lower()}: {idea.symbol} trigger level {rupee_price(event.price)} (check the live price first; "
             "the level may already be passed)")
    if d.get("trigger_level") is not None:   # T-361 (H-003): the price at alert time and the move since the trigger
        moved = d.get("moved_since_trigger") or 0.0
        where = (f"If you {verb.lower()}: {idea.symbol} near {rupee_price(event.price)} (close of the trigger bar; trigger "
                 f"level {rupee_price(d['trigger_level'])}, moved {moved:+,.2f} since the trigger; check the live price first)")
    head = [f"RULE-MATCH (unproven): {HORIZONS[horizon].split(' (')[0]} setup — Market Inteli Assist"]
    if d.get("follows_idea_id"):   # user 8 Oct 2026 (panel Q3): a separate new decision, never an update of the Flash idea
        head = _followup_head(idea, event)
    horizon_line = [f"⏱ Horizon: {HORIZONS[horizon]}"]
    if horizon == "INTRADAY":   # T-514: a stock SELL is a cash short, squared off the same session
        at = (d.get("square_off_at") or "")[11:16]
        horizon_line.append(f"🕒 Square off by {at or 'the session square-off'} IST today; a cash short is never "
                            "carried overnight (SEBI 5 Jan 2024: no naked short selling, delivery due at settlement)")
    return head + [where, *horizon_line,
            f"🎯 Target: {rupee_price(targets[0])} ({pct(idea.move_pct(targets[0]))})",
            f"🛑 Stop loss: {rupee_price(stop)} ({pct(idea.move_pct(stop))})",
            f"{'📈' if idea.side == 'BUY' else '📉'} Why: {why}",
            f"❌ Invalidation: price trades {'below' if idea.side == 'BUY' else 'above'} {rupee_price(stop)}"]


def _followup_head(idea: Idea, event: IdeaEvent) -> list[str]:
    """Title and risk lines of a positional follow-up (lifecycle.positional_followup): a new idea with its own entry,
    stop and target. The risk from the Flash entry is shown for anyone still holding the earlier position."""
    d = event.detail
    stop = d["stop"]
    risk = abs(event.price - stop)
    # T-1522: the one helper; T1 by name (this message names one target, the first)
    rr = reward_risk.value(event.price, stop, d["targets"][:1], "t1")
    flash_entry, flash_stop = d["flash_entry"], d["flash_stop"]
    flash_risk = abs(flash_entry - flash_stop)
    from_flash = abs(flash_entry - stop) / flash_entry * 100
    times = f", {abs(flash_entry - stop) / flash_risk:.1f}x the Flash plan's risk" if flash_risk else ""
    if d.get("flash_exit") == "TIME_EXIT":   # user 9 Oct 2026: the time-limit case gets the same split
        title = f"New positional idea after the Flash idea reached its time limit (result recorded {pct(d['flash_loss_pct'])})"
        closed = (f"The Flash idea is closed at its time limit {rupee_price(d.get('flash_exit_price', event.price))}; this "
                  "is a new trade decision with its own entry, stop and target, its own checks and your approval. If you still hold the Flash position, "
                  "its plan has ended.")
    else:
        title = f"New positional idea after the Flash idea stopped out (loss recorded {pct(d['flash_loss_pct'])})"
        closed = (f"The Flash idea is closed at its stop {rupee_price(flash_stop)}; this is a new trade decision with its own "
                  "entry, stop and target, its own checks and your approval. If you still hold the Flash position, its "
                  "plan stop has already been hit.")
    return [f"{title} — Market Inteli Assist",
            f"RULE-MATCH (unproven): new, separate {HORIZONS['SHORT_TERM']} idea. {closed}",
            f"Reward:risk from this entry {rupee_price(event.price)}: {'unknown' if rr is None else f'{rr:.2f}'} (risk "
            f"{risk / event.price * 100:.2f}%). From the Flash entry {rupee_price(flash_entry)} this stop is "
            f"{from_flash:.2f}% away{times}."]


def _expiry_tag(idea: Idea) -> str:
    from datetime import date
    expiry = date.fromisoformat(idea.contract["expiry"])
    suffix = "TH" if 11 <= expiry.day <= 13 else {1: "ST", 2: "ND", 3: "RD"}.get(expiry.day % 10, "TH")
    return f"{expiry.day}{suffix} {expiry.strftime('%b').upper()}"


def _staged(idea: Idea, event: IdeaEvent) -> list[str] | None:
    d, c = event.detail, idea.contract
    if event.type == "APPROACHING":
        from ideas.ideas.staged import is_index_symbol   # lazy: staged imports this module's neighbours
        where = "previous-day high" if c["option_type"] == "CE" else "previous-day low"
        return [f"👀 {idea.symbol} approaching its {where} {level(idea.symbol, d['level'])}",
                f"Spot {level(idea.symbol, d['spot'])} is {d['distance_atr']:.2f} ATR away"
                + (" (index: no traded volume, volume not checked)." if is_index_symbol(idea.symbol)
                   else f" on rising volume ({d['volume_ratio']:.1f}x)."),
                f"Contract to watch: {c['label']} (lot {c['lot_size']}). No entry yet — a watchlist or entry alert "
                "follows only if the listed conditions are met (a rule match, not a validation).", NO_TRADE_YET]
    if event.type == "WATCHLIST":
        where = "above previous-day high" if c["option_type"] == "CE" else "below previous-day low"
        return [f"👀 {idea.symbol} {c['strike_display']} {c['option_type']} - {_expiry_tag(idea)}",
                "WATCH (rule match, not a validation)",
                f"{idea.symbol} holding {where} {level(idea.symbol, d['level'])} (spot {level(idea.symbol, d['spot'])}). Entry alert follows only "
                "if the listed conditions are met (rule match, not a validation).", NO_TRADE_YET]
    if event.type == "IDEA":
        targets = d["targets"]
        verb = "at" if d.get("condition") == "at" else "above"
        lines = ["RULE-MATCH (unproven): staged options setup — Market Inteli Assist",
                 (f"If you buy: {c['label']} at {rupee_price(event.price)} (limit)" if verb == "at" else
                  f"If you buy: {c['label']} only if the premium trades above {rupee_price(event.price)} (stop-limit: trigger"
                  f" {rupee_price(event.price)}, limit slightly above the trigger)"),
                 _if_reached(event.price, targets, d["stop"]), INTRADAY_EXIT_LINE]
        lines += [f"🎯 Target {i}: {rupee_price(t)}" for i, t in enumerate(targets, 1)]
        lines += [f"🔴 Stoploss: {rupee_price(d['stop'])}"]
        if verb == "above":
            lines.append("⏳ Wait for ENTRY: a plain limit buy above the current premium fills at once, before the trigger;"
                         " the entry level counts as reached only if the premium trades through.")
        lines += [f"📄 {c['tradingsymbol']} · expiry {c['expiry_display']} · lot {c['lot_size']}",
                  f"Why: {' · '.join(d['reasons'])}"]
        return lines
    if event.type == "ACTIVATED":
        targets = d["targets"]
        return ["ENTRY LEVEL REACHED (paper idea, not your trade)", f"Entry condition met: {c['label']} at {rupee_price(event.price)}",
                "Targets: " + " · ".join(f"T{i} {rupee_price(t)}" for i, t in enumerate(targets, 1)),
                f"Stoploss: {rupee_price(d['stop'])}",
                "Rule match, unproven; no statistical edge shown. Your decision; check the live quote first."]
    if event.type == "IDEA_CANCELLED" and d.get("reason") == "PREMIUM_BELOW_STOP":   # T-1350
        return [f"❌ Idea cancelled before entry — {c['label']}",
                f"The option premium closed at {rupee_price(d['premium'])}, at or below the idea's own stop"
                f" {rupee_price(d['stop'])}, before the entry {rupee_price(event.price)} traded.",
                "The idea is no longer a rule match; any pending order for it no longer matches the plan."]
    if event.type == "IDEA_CANCELLED" and d.get("reason") == "LOSS_FILTER":   # T-1006 (staged.loss_filters)
        return [f"❌ Idea not taken at entry — {c['label']}",
                f"The entry {rupee_price(event.price)} traded, but the idea fails a loss filter: {d.get('why') or 'see detail'}.",
                "The idea is no longer a rule match; any pending order for it no longer matches the plan."]
    if event.type == "IDEA_CANCELLED":   # T-361 (H-004): the setup failed before the entry traded
        side = "below" if c["option_type"] == "CE" else "above"
        return [f"❌ Idea cancelled before entry — {c['label']}",
                f"{idea.symbol} closed {side} the idea's invalidation {rupee_price(d['invalidation'])} (spot "
                f"{rupee_price(d['underlying'])}) before the entry {rupee_price(event.price)} traded.",
                "The idea is no longer a rule match; any pending order for it no longer matches the plan."]
    if event.type == "IDEA_EXPIRED":
        if event.price is None or event.price <= 0:
            return [f"⌛ Entry not triggered — {c['label']}",
                    f"The staged watch ended at {event.at.astimezone(IST):%H:%M} without a posted entry level."
                    + (f" {d['reason']}." if d.get("reason") else ""),
                    "No trade was opened by this plan; the idea is closed."]
        return [f"⌛ Entry not triggered — {c['label']}",
                f"Entry {rupee_price(event.price)} did not trade before {event.at.astimezone(IST):%H:%M}; the idea expired.",
                "No trade was opened by this plan; any pending order for it no longer matches the plan."]
    return None


def render_index_levels(levels: dict, at, test: bool = False) -> str:
    if levels.get("band") == "CROSSED":   # T-2664: crossed levels are no band, no targets, no watch contracts
        lines = [f"📊 {levels['symbol']} — Intraday levels", f"Plan {levels['band_reason']}.",
                 f"🕒 {at.astimezone(IST):%d %b %Y %H:%M IST}"]
        if test:
            lines.insert(0, TEST_LABEL)
        lines.append(FOOTER)
        return "\n".join(lines)
    lines = [f"📊 {levels['symbol']} — Intraday levels",
             f"Above {levels['bullish_above']:,.0f}: sustained trade can open "
             + " → ".join(f"{v:,.0f}" for v in levels["upside"]) + ".",
             f"Below {levels['bearish_below']:,.0f}: sustained weakness can test "
             + " → ".join(f"{v:,.0f}" for v in levels["downside"]) + ".",
             f"Bias: bullish above {levels['bullish_above']:,.0f}; bearish below {levels['bearish_below']:,.0f}."]
    watch = levels.get("contracts") or {}
    for side, word in (("CE", "above"), ("PE", "below")):
        c = watch.get(side)
        if c:
            level = levels["bullish_above" if side == "CE" else "bearish_below"]
            lines.append(f"👀 {word.capitalize()} {level:,.0f} watch {c['label']} (lot {c['lot_size']}) · "
                         "entry alert follows only if the break sustains")
    lines.append(f"🕒 {at.astimezone(IST):%d %b %Y %H:%M IST}")
    if test:
        lines.insert(0, TEST_LABEL)
    lines.append(FOOTER)
    return "\n".join(lines)


def render(idea: Idea, event: IdeaEvent, test: bool = False, costs: dict | None = None) -> str:
    """``costs`` = config/costs.yaml (read by the caller before its write transaction); without it the close line says
    the net R is not computed."""
    d = event.detail
    label = name(idea)
    staged = _staged(idea, event) if idea.contract and event.type in STAGED_EVENTS else None
    stock_exit = _stock_exit(idea, event) if idea.kind == "EQUITY" else None
    if staged is not None:
        lines = staged
    elif stock_exit is not None:
        lines = stock_exit
    elif event.type == "NEW_IDEA":
        lines = _new_idea(idea, event)
    elif event.type == "TARGET_HIT":
        lines = [f"🎉 Target hit — {label}",
                 f"Your {label} idea has given {pct(d['return_pct'])} (entry {rupee_price(idea.entry)}).",
                 f"Plan rule: take profit at {rupee_price(event.price)}. Your decision."]
    elif event.type.startswith("TARGET_") and not d.get("final"):
        number = int(event.type.split("_")[1])
        moved = "cost" if number == 1 else f"Target {number - 1}"
        # T-1222: the engine itself moved its stop here (lifecycle.step_option); partial booking is not modelled (T-1224)
        nxt = (f"Next: Target {number + 1} {rupee_price(idea.targets[number])}" if number < len(idea.targets) else "")
        lines = [f"🎯 Target {number} hit — {label}",
                 f"Premium {rupee_price(event.price)} ({pct(d['return_pct'])} from entry {rupee_price(idea.entry)}).",
                 f"🔒 Stop moved by the engine to {rupee_price(d['new_stop'])} ({moved}). "
                 + (f"{nxt}; the idea stays open." if nxt else "The idea stays open."),
                 WHOLE_PLAN]
    elif event.type.startswith("TARGET_"):
        number = event.type.split("_")[1]
        lines = [f"🏁 Final target {number} hit — {label}",
                 f"Premium reached {rupee_price(event.price)} ({pct(d['return_pct'])} from entry {rupee_price(idea.entry)}). "
                 "Idea closed."]
    elif event.type == "CONVERTED":
        cause = (f"Flash stop {rupee_price(d['flash_stop'])} was breached" if d["reason"] == "FLASH_STOP_BREACHED"
                 else f"The 10-session flash horizon ended at {rupee_price(event.price)}")
        trend = ("uptrend is intact above the 20-session swing low" if idea.side == "BUY"
                 else "downtrend is intact below the 20-session swing high")
        lines = [f"🚨 Important update — {label}",
                 f"We are converting this {HORIZONS['FLASH']} idea to {HORIZONS['SHORT_TERM']}.",
                 f"{cause}; the flash leg is recorded at {pct(d['flash_leg_return_pct'])}. "
                 f"The daily {trend} {rupee_price(d['trend_level'])} (EMA50 {rupee_price(d['ema50'])}).",
                 "Revised levels:",
                 f"🎯 Updated target: {rupee_price(d['new_target'])}",
                 f"🛑 Updated stop loss: {rupee_price(d['new_stop'])}",
                 f"Plan rule: the idea continues as {HORIZONS['SHORT_TERM']}. It is POSITIONAL: on an intraday-only"
                 " desk exit by the session close and do not carry it overnight."]
    elif event.type == "STOP_TRAILED":
        why = ("moved to cost" if d["reason"] == "STOP_TO_COST" else
               f"trailed after the premium made a new high of {rupee_price(d['peak'])}")
        # T-1222: only the engine's own move (lifecycle.manage_exits), stated as a fact, never "trail your stop"
        lines = [f"🔒 Stop moved — {label}",
                 f"The engine's stop is now {rupee_price(d['new_stop'])} (was {rupee_price(d['previous_stop'])}; {why}; locks"
                 f" {pct(d['locked_pct'])} if hit). Premium {rupee_price(event.price)} ({pct(d['return_pct'])} from entry"
                 f" {rupee_price(idea.entry)}).",
                 f"🎯 Next target: Target {d['next_target_number']} {rupee_price(d['next_target'])} · final target"
                 f" {rupee_price(d['final_target'])}.",
                 WHOLE_PLAN]
    elif event.type == "STOP_HIT" and d.get("reason") == "UNDERLYING_INVALIDATION":
        side = "above" if (idea.contract or {}).get("option_type") == "PE" else "below"
        lines = [f"❌ Setup invalidated — {label}",
                 f"{idea.symbol} closed {side} the invalidation level {rupee_price(d['invalidation'])}"
                 f" (spot {rupee_price(d['underlying'])}).",
                 f"Exit at the current premium {rupee_price(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "TIME_EXIT" and d.get("next_open"):   # T-3164: a My strategy held overnight
        lines = [f"⌛ Next-open exit — {label}",
                 "This plan holds overnight and ends at the next session's open.",
                 f"Exit at {rupee_price(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "TIME_EXIT" and d.get("held_until"):   # T-3165: a My strategy held for sessions
        when = (d.get("plan_exit_at") or "")[11:16]
        lines = [f"⌛ Plan exit — {label}",
                 f"This plan's last session has reached its plan exit{f' ({when} IST)' if when else ''}. If this setup "
                 f"signals again, a new contract comes as its own alert; holding longer is your own call.",
                 f"Exit at {rupee_price(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "TIME_EXIT" and d.get("reason") == PLAN_EXIT_REASON:   # T-2348: flat by the plan exit
        when = (d.get("plan_exit_at") or "")[11:16]
        lines = [f"⌛ Plan exit — {label}",
                 f"The plan is flat by the plan exit{f' ({when} IST)' if when else ''}: the idea is not carried "
                 f"overnight. Carrying is your own choice.",
                 f"Exit at {rupee_price(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "TIME_EXIT" and d.get("reason") == "TIME_STOP":
        lines = [f"⌛ Time stop — {label}",
                 f"Target 1 was not reached within {d['minutes']} minutes of entry.",
                 f"Exit at the current premium {rupee_price(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "STOP_HIT":
        lines = [f"🛑 Stop loss hit — {label}", f"Exit at {rupee_price(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "TRAILING_STOP_HIT":
        lines = [f"🔒 Trailing stop hit — {label}",
                 f"Remaining quantity exits at {rupee_price(event.price)} ({pct(d['return_pct'])} from entry). Idea closed."]
    elif event.type == "EXPIRY_EXIT":
        lines = [f"⌛ Expiry-week exit — {label}", f"Exit at {rupee_price(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == TRACKING_ENDED:   # T-1886: no exit price is known, so no result is stated
        lines = [f"⏹ Tracking ended — {label}", f"The system no longer follows this idea: {d['reason']}.",
                 "Result not known. Any position you took is yours to manage."]
    else:
        lines = [f"⌛ Time exit — {label}", f"Exit at {rupee_price(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    if staged is None and is_final(event):   # T-1222: every close states its result
        lines.append(result_line(idea, event, costs))
    if stock_exit is None:
        lines.append(f"🕒 {_when(event)}")
    late = d.get(LATE_DETAIL_KEY)
    if late:   # T-1249: an entry seen after the timeliness target is labelled, never sent as fresh
        lines.insert(0, f"{LATE_LABEL}: {late['reason']}. Check the live price before acting.")
    if test:
        lines.insert(0, TEST_LABEL)
    lines.append(FOOTER)
    return "\n".join(lines)
