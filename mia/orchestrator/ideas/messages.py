"""Notification text for idea events. Our own branding; replay events carry an explicit TEST label."""
from __future__ import annotations

from orchestrator.ideas.lifecycle import HORIZONS, INTRADAY_EXIT_LINE, Idea, IdeaEvent
from orchestrator.ideas.series import IST

TEST_LABEL = "🧪 TEST / HISTORICAL REPLAY — not a live recommendation"
STAGED_EVENTS = {"APPROACHING", "WATCHLIST", "IDEA", "ACTIVATED", "IDEA_EXPIRED", "IDEA_CANCELLED"}
FOOTER = ("Market Inteli Assist · UNPROVEN rules: no validated edge; the card shows the backtest n and its sign after costs "
          "(do not trade on this message alone) · most retail F&O traders lose money (SEBI FY25: 91%) · "
          "Education, not advice · no orders placed")


def _if_reached(event_price: float, targets: list, stop: float) -> str:
    """Both sides of the arithmetic, never the best case alone."""
    t1 = (targets[0] - event_price) / event_price * 100
    tl = (targets[-1] - event_price) / event_price * 100
    sl = (stop - event_price) / event_price * 100
    return (f"If Target 1 / last target is reached: {t1:+.1f}% / {tl:+.1f}% of premium; if the stop is hit: {sl:+.1f}%. "
            "Hit rates are not established.")


def money(value: float) -> str:
    return f"₹{value:,.0f}" if float(value).is_integer() else f"₹{value:,.2f}"


# T-905 / SSOT-02: every alias form from the one index-name home (market_contracts.kite_names)
from market_contracts.kite_names import INDEX_ALIASES as INDEX_UNDERLYINGS  # noqa: E402


def level(symbol: str, value: float) -> str:
    """T-456 (desk review 7 Oct #6): an index level is in points (no rupee sign); a stock price stays in rupees."""
    if str(symbol).upper() in INDEX_UNDERLYINGS:
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
    return money(value)


def pct(value: float) -> str:
    return f"{value:+.2f}%"


def name(idea: Idea) -> str:
    return idea.contract["label"] if idea.contract else idea.symbol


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
    recco = f"Recco. price {money(idea.entry)}"
    returns = f"Returns {pct(d['return_pct'])}"
    if event.type == "TARGET_HIT":
        return [f"✅ {idea.symbol} hit the target on {_stamp(event)}",
                f"{recco} · Target {money(event.price)} · {returns}",
                f"Plan rule: take profit at {money(event.price)}. Your decision. Idea closed."]
    if event.type == "STOP_HIT":
        return [f"🛑 {idea.symbol} hit stop loss on {_stamp(event)}",
                f"{recco} · Stoploss {money(event.price)} · {returns}",
                f"Exit at the stop {money(event.price)}; a gap through the stop can fill worse. Idea closed."]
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
                f"{recco} · Exit {money(event.price)} · {returns}", f"{why} Idea closed."]
    if event.type == "TIME_EXIT":
        return [f"⌛ Time exit for {idea.symbol} on {_stamp(event)}",
                f"{recco} · Exit {money(event.price)} · {returns}",
                f"The {HORIZONS[d['horizon']]} window ended; the idea closed at the session close."]
    return None


def _new_idea(idea: Idea, event: IdeaEvent) -> list[str]:
    d = event.detail
    why = " · ".join(d["reasons"])
    stop, targets, horizon = d["stop"], d["targets"], d["horizon"]
    if idea.kind == "OPTION":
        c = idea.contract
        lines = ["RULE-MATCH (unproven): options setup — Market Inteli Assist",
                 f"If you buy: {c['label']} at {money(event.price)} (limit)",
                 _if_reached(event.price, targets, stop), INTRADAY_EXIT_LINE]
        lines += [f"🎯 Target {i}: {money(t)}" for i, t in enumerate(targets, 1)]
        lines += [f"🛑 Stop loss: {money(stop)}",
                  f"📄 Contract: {c['tradingsymbol']} · expiry {c['expiry_display']} · strike {c['strike_display']}"
                  f" · {c['option_type']} · lot {c['lot_size']}",
                  f"{'📉' if c['option_type'] == 'PE' else '📈'} Why: {why}",
                  f"❌ Invalidation: {idea.symbol} {'above' if c['option_type'] == 'PE' else 'below'}"
                  f" {level(idea.symbol, d['underlying_invalidation'])}"]
        return lines
    verb = "BUY" if idea.side == "BUY" else "SELL"
    where = (f"If you {verb.lower()}: {idea.symbol} trigger level {money(event.price)} (check the live price first; "
             "the level may already be passed)")
    if d.get("trigger_level") is not None:   # T-361 (H-003): the price at alert time and the move since the trigger
        moved = d.get("moved_since_trigger") or 0.0
        where = (f"If you {verb.lower()}: {idea.symbol} near {money(event.price)} (close of the trigger bar; trigger "
                 f"level {money(d['trigger_level'])}, moved {moved:+,.2f} since the trigger; check the live price first)")
    head = [f"RULE-MATCH (unproven): {HORIZONS[horizon].split(' (')[0]} setup — Market Inteli Assist"]
    if d.get("follows_idea_id"):   # user 8 Oct 2026 (panel Q3): a separate new decision, never an update of the Flash idea
        head = _followup_head(idea, event)
    horizon_line = [f"⏱ Horizon: {HORIZONS[horizon]}"]
    if horizon == "INTRADAY":   # T-514: a stock SELL is a cash short, squared off the same session
        at = (d.get("square_off_at") or "")[11:16]
        horizon_line.append(f"🕒 Square off by {at or 'the session square-off'} IST today; a cash short is never "
                            "carried overnight (SEBI 5 Jan 2024: no naked short selling, delivery due at settlement)")
    return head + [where, *horizon_line,
            f"🎯 Target: {money(targets[0])} ({pct(idea.move_pct(targets[0]))})",
            f"🛑 Stop loss: {money(stop)} ({pct(idea.move_pct(stop))})",
            f"{'📈' if idea.side == 'BUY' else '📉'} Why: {why}",
            f"❌ Invalidation: price trades {'below' if idea.side == 'BUY' else 'above'} {money(stop)}"]


def _followup_head(idea: Idea, event: IdeaEvent) -> list[str]:
    """Title and risk lines of a positional follow-up (lifecycle.positional_followup): a new idea with its own entry,
    stop and target. The risk from the Flash entry is shown for anyone still holding the earlier position."""
    d = event.detail
    stop, target = d["stop"], d["targets"][0]
    risk, reward = abs(event.price - stop), abs(target - event.price)
    flash_entry, flash_stop = d["flash_entry"], d["flash_stop"]
    flash_risk = abs(flash_entry - flash_stop)
    from_flash = abs(flash_entry - stop) / flash_entry * 100
    times = f", {abs(flash_entry - stop) / flash_risk:.1f}x the Flash plan's risk" if flash_risk else ""
    if d.get("flash_exit") == "TIME_EXIT":   # user 9 Oct 2026: the time-limit case gets the same split
        title = f"New positional idea after the Flash idea reached its time limit (result recorded {pct(d['flash_loss_pct'])})"
        closed = (f"The Flash idea is closed at its time limit {money(d.get('flash_exit_price', event.price))}; this "
                  "is a new trade decision with its own entry, stop and target, its own checks and your approval. If you still hold the Flash position, "
                  "its plan has ended.")
    else:
        title = f"New positional idea after the Flash idea stopped out (loss recorded {pct(d['flash_loss_pct'])})"
        closed = (f"The Flash idea is closed at its stop {money(flash_stop)}; this is a new trade decision with its own "
                  "entry, stop and target, its own checks and your approval. If you still hold the Flash position, its "
                  "plan stop has already been hit.")
    return [f"{title} — Market Inteli Assist",
            f"RULE-MATCH (unproven): new, separate {HORIZONS['SHORT_TERM']} idea. {closed}",
            f"Reward:risk from this entry {money(event.price)}: {reward / risk:.2f} (risk "
            f"{risk / event.price * 100:.2f}%). From the Flash entry {money(flash_entry)} this stop is "
            f"{from_flash:.2f}% away{times}."]


def _expiry_tag(idea: Idea) -> str:
    from datetime import date
    expiry = date.fromisoformat(idea.contract["expiry"])
    suffix = "TH" if 11 <= expiry.day <= 13 else {1: "ST", 2: "ND", 3: "RD"}.get(expiry.day % 10, "TH")
    return f"{expiry.day}{suffix} {expiry.strftime('%b').upper()}"


def _staged(idea: Idea, event: IdeaEvent) -> list[str] | None:
    d, c = event.detail, idea.contract
    if event.type == "APPROACHING":
        where = "previous-day high" if c["option_type"] == "CE" else "previous-day low"
        return [f"👀 {idea.symbol} approaching its {where} {level(idea.symbol, d['level'])}",
                f"Spot {level(idea.symbol, d['spot'])} is {d['distance_atr']:.2f} ATR away on rising volume ({d['volume_ratio']:.1f}x).",
                f"Contract to watch: {c['label']} (lot {c['lot_size']}). No entry yet — a watchlist or entry alert "
                "follows only if the listed conditions are met (a rule match, not a validation)."]
    if event.type == "WATCHLIST":
        where = "above previous-day high" if c["option_type"] == "CE" else "below previous-day low"
        return [f"👀 {idea.symbol} {c['strike_display']} {c['option_type']} - {_expiry_tag(idea)}",
                "WATCH (rule match, not a validation)",
                f"{idea.symbol} holding {where} {level(idea.symbol, d['level'])} (spot {level(idea.symbol, d['spot'])}). Entry alert follows only "
                "if the listed conditions are met (rule match, not a validation)."]
    if event.type == "IDEA":
        targets = d["targets"]
        verb = "at" if d.get("condition") == "at" else "above"
        lines = ["RULE-MATCH (unproven): staged options setup — Market Inteli Assist",
                 (f"If you buy: {c['label']} at {money(event.price)} (limit)" if verb == "at" else
                  f"If you buy: {c['label']} only if the premium trades above {money(event.price)} (stop-limit: trigger"
                  f" {money(event.price)}, limit slightly above the trigger)"),
                 _if_reached(event.price, targets, d["stop"]), INTRADAY_EXIT_LINE]
        lines += [f"🎯 Target {i}: {money(t)}" for i, t in enumerate(targets, 1)]
        lines += [f"🔴 Stoploss: {money(d['stop'])}"]
        if verb == "above":
            lines.append("⏳ Wait for ENTRY: a plain limit buy above the current premium fills at once, before the trigger;"
                         " the entry level counts as reached only if the premium trades through.")
        lines += [f"📄 {c['tradingsymbol']} · expiry {c['expiry_display']} · lot {c['lot_size']}",
                  f"Why: {' · '.join(d['reasons'])}"]
        return lines
    if event.type == "ACTIVATED":
        targets = d["targets"]
        return ["ENTRY LEVEL REACHED (paper idea, not your trade)", f"Entry condition met: {c['label']} at {money(event.price)}",
                "Targets: " + " · ".join(f"T{i} {money(t)}" for i, t in enumerate(targets, 1)),
                f"Stoploss: {money(d['stop'])}",
                "Rule match, unproven; no statistical edge shown. Your decision; check the live quote first."]
    if event.type == "IDEA_CANCELLED":   # T-361 (H-004): the setup failed before the entry traded
        side = "below" if c["option_type"] == "CE" else "above"
        return [f"❌ Idea cancelled before entry — {c['label']}",
                f"{idea.symbol} closed {side} the idea's invalidation {money(d['invalidation'])} (spot "
                f"{money(d['underlying'])}) before the entry {money(event.price)} traded.",
                "The idea is no longer a rule match; any pending order for it no longer matches the plan."]
    if event.type == "IDEA_EXPIRED":
        if event.price is None or event.price <= 0:
            return [f"⌛ Idea expired untriggered — {c['label']}",
                    f"The staged watch ended at {event.at.astimezone(IST):%H:%M} without a posted entry level."]
        return [f"⌛ Idea expired untriggered — {c['label']}",
                f"Entry {money(event.price)} did not trade before {event.at.astimezone(IST):%H:%M}; "
                "any pending order for it no longer matches the plan."]
    return None


def render_index_levels(levels: dict, at, test: bool = False) -> str:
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


def render(idea: Idea, event: IdeaEvent, test: bool = False) -> str:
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
                 f"Your {label} idea has given {pct(d['return_pct'])} (entry {money(idea.entry)}).",
                 f"Plan rule: take profit at {money(event.price)}. Your decision."]
    elif event.type.startswith("TARGET_") and not d.get("final"):
        number = event.type.split("_")[1]
        moved = "cost" if number == "1" else f"Target {int(number) - 1}"
        lines = [f"🎯 Target {number} hit — {label}",
                 f"Price now {money(event.price)} ({pct(d['return_pct'])}).",
                 # T-456 (05 C5): one lot cannot be split, so the rule never says "book a partial lot"
                 f"Plan rule: move the stop to {money(d['new_stop'])} ({moved}); with one lot, exit or hold, with more "
                 "lots you may book part. Your decision."]
    elif event.type.startswith("TARGET_"):
        number = event.type.split("_")[1]
        lines = [f"🏁 Target {number} hit — {label}",
                 f"Book full profit at {money(event.price)} ({pct(d['return_pct'])} from entry {money(idea.entry)}).",
                 "Idea closed."]
    elif event.type == "CONVERTED":
        cause = (f"Flash stop {money(d['flash_stop'])} was breached" if d["reason"] == "FLASH_STOP_BREACHED"
                 else f"The 10-session flash horizon ended at {money(event.price)}")
        trend = ("uptrend is intact above the 20-session swing low" if idea.side == "BUY"
                 else "downtrend is intact below the 20-session swing high")
        lines = [f"🚨 Important update — {label}",
                 f"We are converting this {HORIZONS['FLASH']} idea to {HORIZONS['SHORT_TERM']}.",
                 f"{cause}; the flash leg is recorded at {pct(d['flash_leg_return_pct'])}. "
                 f"The daily {trend} {money(d['trend_level'])} (EMA50 {money(d['ema50'])}).",
                 "Revised levels:",
                 f"🎯 Updated target: {money(d['new_target'])}",
                 f"🛑 Updated stop loss: {money(d['new_stop'])}",
                 f"Plan rule: the idea continues as {HORIZONS['SHORT_TERM']}. It is POSITIONAL: on an intraday-only"
                 " desk exit by the session close and do not carry it overnight."]
    elif event.type == "STOP_TRAILED":
        why = ("Stop moved to cost" if d["reason"] == "STOP_TO_COST" else
               f"Premium made a new high of {money(d['peak'])}")
        lines = [f"🔒 Trail your stop loss — {label}",
                 f"The trade is moving in our favour: premium {money(event.price)} ({pct(d['return_pct'])} from entry"
                 f" {money(idea.entry)}). {why}.",
                 f"Plan rule: move the stop to {money(d['new_stop'])} (was {money(d['previous_stop'])}; locks"
                 f" {pct(d['locked_pct'])}).",
                 f"🎯 Next target: Target {d['next_target_number']} {money(d['next_target'])} · final target"
                 f" {money(d['final_target'])}.",
                 "Your decision whether to hold."]
    elif event.type == "STOP_HIT" and d.get("reason") == "UNDERLYING_INVALIDATION":
        side = "above" if (idea.contract or {}).get("option_type") == "PE" else "below"
        lines = [f"❌ Setup invalidated — {label}",
                 f"{idea.symbol} closed {side} the invalidation level {money(d['invalidation'])}"
                 f" (spot {money(d['underlying'])}).",
                 f"Exit at the current premium {money(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "TIME_EXIT" and d.get("reason") == "TIME_STOP":
        lines = [f"⌛ Time stop — {label}",
                 f"Target 1 was not reached within {d['minutes']} minutes of entry.",
                 f"Exit at the current premium {money(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "STOP_HIT":
        lines = [f"🛑 Stop loss hit — {label}", f"Exit at {money(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    elif event.type == "TRAILING_STOP_HIT":
        lines = [f"🔒 Trailing stop hit — {label}",
                 f"Remaining quantity exits at {money(event.price)} ({pct(d['return_pct'])} from entry). Idea closed."]
    elif event.type == "EXPIRY_EXIT":
        lines = [f"⌛ Expiry-week exit — {label}", f"Exit at {money(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    else:
        lines = [f"⌛ Time exit — {label}", f"Exit at {money(event.price)} ({pct(d['return_pct'])}). Idea closed."]
    if stock_exit is None:
        lines.append(f"🕒 {_when(event)}")
    if test:
        lines.insert(0, TEST_LABEL)
    lines.append(FOOTER)
    return "\n".join(lines)
