"""Notification text for idea events. Our own branding; replay events carry an explicit TEST label."""
from __future__ import annotations

from orchestrator.ideas.lifecycle import HORIZONS, Idea, IdeaEvent
from orchestrator.ideas.series import IST

TEST_LABEL = "🧪 TEST / HISTORICAL REPLAY — not a live recommendation"
STAGED_EVENTS = {"APPROACHING", "WATCHLIST", "IDEA", "ACTIVATED", "IDEA_EXPIRED"}
FOOTER = "Market Inteli Assist · decision support only, not investment advice · no orders placed"


def money(value: float) -> str:
    return f"₹{value:,.0f}" if float(value).is_integer() else f"₹{value:,.2f}"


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
                f"Book profit at {money(event.price)}. Idea closed."]
    if event.type == "STOP_HIT":
        return [f"🛑 {idea.symbol} hit stop loss on {_stamp(event)}",
                f"{recco} · Stoploss {money(event.price)} · {returns}",
                f"Exit at the stop {money(event.price)}; a gap through the stop can fill worse. Idea closed."]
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
        lines = ["🚨 New Options idea — Market Inteli Assist",
                 f"BUY {c['label']} at {money(event.price)}",
                 f"🚀 Potential returns: {(targets[-1] - event.price) / event.price * 100:.1f}%"]
        lines += [f"🎯 Target {i}: {money(t)}" for i, t in enumerate(targets, 1)]
        lines += [f"🛑 Stop loss: {money(stop)}",
                  f"📄 Contract: {c['tradingsymbol']} · expiry {c['expiry_display']} · strike {c['strike_display']}"
                  f" · {c['option_type']} · lot {c['lot_size']}",
                  f"{'📉' if c['option_type'] == 'PE' else '📈'} Why: {why}",
                  f"❌ Invalidation: {idea.symbol} {'above' if c['option_type'] == 'PE' else 'below'}"
                  f" {money(d['underlying_invalidation'])}"]
        return lines
    verb = "BUY" if idea.side == "BUY" else "SELL"
    return [f"🚨 New {HORIZONS[horizon].split(' (')[0]} idea — Market Inteli Assist",
            f"{verb} {idea.symbol} at {money(event.price)}",
            f"⏱ Horizon: {HORIZONS[horizon]}",
            f"🎯 Target: {money(targets[0])} ({pct(idea.move_pct(targets[0]))})",
            f"🛑 Stop loss: {money(stop)} ({pct(idea.move_pct(stop))})",
            f"{'📈' if idea.side == 'BUY' else '📉'} Why: {why}",
            f"❌ Invalidation: price trades {'below' if idea.side == 'BUY' else 'above'} {money(stop)}"]


def _expiry_tag(idea: Idea) -> str:
    from datetime import date
    expiry = date.fromisoformat(idea.contract["expiry"])
    suffix = "TH" if 11 <= expiry.day <= 13 else {1: "ST", 2: "ND", 3: "RD"}.get(expiry.day % 10, "TH")
    return f"{expiry.day}{suffix} {expiry.strftime('%b').upper()}"


def _staged(idea: Idea, event: IdeaEvent) -> list[str] | None:
    d, c = event.detail, idea.contract
    if event.type == "APPROACHING":
        where = "previous-day high" if c["option_type"] == "CE" else "previous-day low"
        return [f"👀 {idea.symbol} approaching its {where} {money(d['level'])}",
                f"Spot {money(d['spot'])} is {d['distance_atr']:.2f} ATR away on rising volume ({d['volume_ratio']:.1f}x).",
                f"Contract to watch: {c['label']} (lot {c['lot_size']}). No entry yet — a watchlist or entry alert "
                "follows only if the break happens and holds."]
    if event.type == "WATCHLIST":
        where = "above previous-day high" if c["option_type"] == "CE" else "below previous-day low"
        return [f"👀 {idea.symbol} {c['strike_display']} {c['option_type']} - {_expiry_tag(idea)}",
                "ADD TO WATCHLIST",
                f"{idea.symbol} holding {where} {money(d['level'])} (spot {money(d['spot'])}). Entry alert follows only "
                "if the setup confirms."]
    if event.type == "IDEA":
        targets = d["targets"]
        verb = "at" if d.get("condition") == "at" else "above"
        lines = ["🚨 New Options Idea — Market Inteli Assist",
                 f"BUY {c['label']} {verb} {money(event.price)}",
                 f"🚀 Potential returns: {(targets[-1] - event.price) / event.price * 100:.1f}%"]
        lines += [f"🎯 Target {i}: {money(t)}" for i, t in enumerate(targets, 1)]
        lines += [f"🔴 Stoploss: {money(d['stop'])}"]
        if verb == "above":
            lines.append("⏳ Wait for ENTRY — use LIMIT orders; the idea activates only if the premium trades through.")
        lines += [f"📄 {c['tradingsymbol']} · expiry {c['expiry_display']} · lot {c['lot_size']}",
                  f"Why: {' · '.join(d['reasons'])}"]
        return lines
    if event.type == "ACTIVATED":
        targets = d["targets"]
        return ["✅ TRADE ACTIVATED", f"🎯 Entry alert: {c['label']}", f"Trade activated: {money(event.price)} ✅",
                "Targets: " + " · ".join(f"T{i} {money(t)}" for i, t in enumerate(targets, 1)),
                f"🔴 Stoploss: {money(d['stop'])}", "Enter the trade now ✅"]
    if event.type == "IDEA_EXPIRED":
        return [f"⌛ Idea not activated — {c['label']}",
                f"Entry {money(event.price)} did not trade before {event.at.astimezone(IST):%H:%M}. Cancel any pending order."]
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
                 f"✅ Suggested: book profit at {money(event.price)}."]
    elif event.type.startswith("TARGET_") and not d.get("final"):
        number = event.type.split("_")[1]
        moved = "cost" if number == "1" else f"Target {int(number) - 1}"
        lines = [f"🎯 Target {number} hit — {label}",
                 f"Book partial profit at the current price {money(event.price)} ({pct(d['return_pct'])}).",
                 f"✅ Book partial lot and move the stop loss to {money(d['new_stop'])} ({moved}).",
                 "🔒 Hold the remaining quantity."]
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
                 f"Hold your position in {label} for {HORIZONS['SHORT_TERM']} ✅"]
    elif event.type == "STOP_TRAILED":
        why = ("Stop moved to cost" if d["reason"] == "STOP_TO_COST" else
               f"Premium made a new high of {money(d['peak'])}")
        lines = [f"🔒 Trail your stop loss — {label}",
                 f"The trade is moving in our favour: premium {money(event.price)} ({pct(d['return_pct'])} from entry"
                 f" {money(idea.entry)}). {why}.",
                 f"✅ Move the stop loss to {money(d['new_stop'])} (was {money(d['previous_stop'])}; locks"
                 f" {pct(d['locked_pct'])}).",
                 f"🎯 Next target: Target {d['next_target_number']} {money(d['next_target'])} · final target"
                 f" {money(d['final_target'])}.",
                 "🔒 Hold the position."]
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
