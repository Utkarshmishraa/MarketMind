"""Personal-trade rule and level functions (Structure B T1, T-2159: moved out of personal_trades.py unchanged).

Pure functions over a position / leg dict and the stored records: quantities and lots, the verdict and sizing blocks,
the advisory limits and rules (D-006: advisory, never gates), the leg anchor, the stop in force and its sources, the
closed-trade R and rule review, give-back, re-entry and entries history, and the owner's own plan. No Kite call, no
store write, no worker. The session calendar functions (market_open, quiet_since, ...) stay in personal_trades.py,
which imports these by name. Decision support only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import shared.session
from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.session_date import IST   # the one IST (was a second copy here)
from trades.delivery import SOLD_FROM_HOLDINGS   # T-2389
from shared.contracts.numeric import parse_number
from shared.contracts.kite_names import ordinal as _ordinal
from shared.contracts.stop_words import basis_words   # D-41: where a leg's stop at entry came from, in the one phrase

# T-1115: a stop exit of a leg. TRAILING_STOP_HIT = the stop that was hit had been moved by the core trailing rule
# (TRAIL_MOVED), the same kind the idea engine raises for a trailed idea stop (ideas/lifecycle.py), so the alert is
# labelled "Trailing stop reached" and carries the trail history; STOP_HIT = the rule stop as first set. The one set of
# both kinds is shared.contracts.event_kinds.STOP_HIT_KINDS (T-1530).

# T-1338: levels that are an idea's plan (Orchestrator levels.apply_plan), not rule levels computed from the fill
PLAN_BASES = ("APPROVED_PLAN", "ALERTED_IDEA_PLAN")


def event_level(payload: dict) -> float | None:
    """Owner 5 Nov 2026 (NIFTY NOV 23450 CE: "Target 1 hit 585.05" beside a table Target 1 of 576.65, "Trail moved
    656.00" for a stop moved to 594.30): the LEVEL a stored event is about, never the price that traded. TARGET_n_HIT ->
    the target reached; TRAIL_MOVED -> the stop moved to; a stop hit -> the stop hit. Events stored before the `level`
    key read it from what they did record (the rule targets at the time, new_stop / current_stop, the trail detail);
    an own-plan event without it, or any other type, -> None (never a guess)."""
    kind = str(payload.get("event_type") or "")
    level = parse_number(payload.get("level"))
    if level is not None:
        return level
    mine = payload.get("plan_basis") == "USER_PLAN"
    if kind.startswith("TARGET_") and kind.endswith("_HIT") and not mine:
        try:
            n = int(kind.split("_")[1])
        except ValueError:
            return None
        targets = (payload.get("levels") or {}).get("targets") or []
        return parse_number(targets[n - 1]) if 0 < n <= len(targets) else None
    if kind == "TRAIL_MOVED":
        return parse_number(payload.get("new_stop")) if payload.get("new_stop") is not None else parse_number(payload.get("current_stop"))
    if kind in STOP_HIT_KINDS and not mine and payload.get("stop_source") in (None, "MIA_RULE"):
        trail = (payload.get("detail") or {}).get("trail") or {}
        return parse_number(trail.get("stop")) if trail.get("stop") is not None else parse_number(payload.get("current_stop"))
    return None


OPENED = "PERSONAL_OPENED"


def opened_text(pos: dict, exits_today: int | None) -> str:
    """T-2794 (live 3 Nov 13:53, NIFTY NOV 23450 CE: "BUY 65 at avg 484.025" while the fill was 519.60): the opened
    event's sentence states only an entry it knows. With today's fills leg the average is the fills' own. Without one,
    Kite's net ``average_price`` is the DAY's buy average, so after a lot of the same contract was closed earlier that
    day it blends the closed lot in ((448.45 + 519.60) / 2 = 484.025): it is then said as a blend, never as the entry."""
    qty = abs(pos.get("quantity") or 0)
    head = f"{pos['tradingsymbol']} {pos.get('side')} {qty}"
    avg = parse_number(pos.get("avg_price"))
    if pos.get("avg_basis") != "KITE_NET_AVERAGE":
        return f"{head} at an average {avg} (your fills) is now tracked."
    if exits_today:
        return (f"{head} is now tracked; its entry is not known yet: Kite's day average {avg} blends the {exits_today} "
                "closed earlier today in this contract (your fills give the entry).")
    return f"{head} at Kite's average {avg} is now tracked."


def opened_event_view(payload: dict, view: dict) -> dict:
    """T-2794: the served fields of a PERSONAL_OPENED event, said with the entry the rest of the page uses (the record's
    average now, ``view['avg_price']``): ``entry`` and a ``message`` "Opened 3 Nov 13:53 · BUY 65 · traded ₹514.80 when
    first seen; average now ₹519.60". The stored ``price`` is the last traded price when the Tracker first saw the
    position (never a fill); an average first recorded that differs from today's is named for what it was (Kite's day
    average at that read). The stored payload is never rewritten (evidence)."""
    at = datetime.fromisoformat(str(payload.get("event_timestamp")).replace("Z", "+00:00")).astimezone(IST)
    entry, first = parse_number(view.get("avg_price")), parse_number(payload.get("avg_price"))
    seen = parse_number(payload.get("price"))
    qty = abs(payload.get("quantity") or view.get("quantity") or 0)
    parts = [f"Opened {at.day} {at:%b %H:%M}", f"{payload.get('side') or view.get('side')} {qty}"]
    said = [f"traded ₹{seen:,.2f} when first seen"] if seen is not None else []
    said.append(f"average now ₹{entry:,.2f}" if entry is not None else "average not known")
    text = f"{' · '.join(parts)} · {'; '.join(said)}"
    if first is not None and entry is not None and abs(first - entry) > 1e-6:
        text += (f" (the {first:g} recorded when first seen was Kite's day average at that read, which blends any lot "
                 "of this contract closed earlier that day)")
    return {"entry": entry, "side": payload.get("side") or view.get("side"), "quantity": qty, "message": f"{text}."}


def recorded_hits(events: list | None) -> dict:
    """The rule-level hits recorded on a leg, from its events (view rows {type, at, level, traded}): the highest target
    number reached with each hit, and the stop hit (the first one). The verdict and the Targets & stop table read this,
    so a level that was reached and left is never shown as still to come.
    Owner 5 Nov 2026 13:45: a PLAN_RESTARTED (held past the rule stop, trades.plan_restart) ends the hit stop before it:
    ``stop`` is the first stop hit after the latest restart, ``restart`` the latest restart {at, summary,
    stop_before_restart} (None without one)."""
    targets, stop, restart = {}, None, None
    for e in events or []:
        kind = str((e or {}).get("type") or "")
        if kind == "PLAN_RESTARTED":
            restart = {"at": e.get("at"), "summary": e.get("summary"), "stop_before_restart": stop}
            stop = None
            continue
        if kind.startswith("TARGET_") and kind.endswith("_HIT"):
            try:
                n = int(kind.split("_")[1])
            except ValueError:
                continue
            targets.setdefault(n, {"n": n, "at": e.get("at"), "level": e.get("level"), "traded": e.get("traded")})
        elif kind in STOP_HIT_KINDS and stop is None:
            stop = {"type": kind, "at": e.get("at"), "level": e.get("level"), "traded": e.get("traded")}
    return {"targets_hit": max(targets, default=0), "targets": [targets[n] for n in sorted(targets)], "stop": stop,
            "restart": restart}


def lots_of(quantity, lot_size, fallback=None):
    """Lots = |quantity| / lot_size of THIS record (a closed leg's quantity is the leg's opened quantity). The server's
    `lots` is the live net quantity of the row last read, so a leg scaled out to 1 lot before its last exit kept
    `lots: 1` with quantity 260 / lot 65 (live 8 Oct 2026). Not a whole number of lots, or unknown -> `fallback`."""
    qty, lot = parse_number(quantity), parse_number(lot_size)
    if not qty or not lot or lot <= 0:
        return fallback
    n = abs(qty) / lot
    return int(n) if n == int(n) else fallback


def _superseded_carry_close(pos: dict, today: str, carried_today: set) -> bool:
    """An earlier session's record closed today with no fills while today's session holds a carried leg of the same
    contract: the first sync of the day closed it by mistake (T-405) and the carried leg is the real one. It is left
    out of today's view and day budget so the same position is never counted twice or blocks the budget as unknown."""
    if pos.get("status") != "CLOSED" or pos.get("pnl_basis") != "UNKNOWN_NO_FILLS":
        return False
    if pos.get("carried_into") == today:   # T-405: this record IS today's carried leg (closed in place), not a copy
        return False
    if pos.get("position_key") not in carried_today:
        return False
    session = pos.get("session_date") or _parse(pos["first_seen"]).astimezone(IST).date().isoformat()
    return session < today


def entered_on(pos: dict, leg: dict) -> bool | None:
    """T-4203: is ``leg`` (a fills leg of the pass) the leg the stored record ``pos`` was entered on? True / False when
    the record is of a leg entered on a fill (``opened_at_basis`` FIRST_FILL) and its first fill is known to be the
    leg's (a carried leg has none, so it is never an entry of today); None when the record keeps no entry time of its
    own (a carried record, one first seen by the tracker): then only the leg number says."""
    if pos.get("opened_at_basis") != "FIRST_FILL":
        return None
    opened = _parse(pos.get("opened_at"))
    if opened is None:
        return None
    entry = None if leg.get("carried") else _parse(leg.get("entry_at"))
    return entry == opened


def own_leg(pos: dict, legs: list[dict], status: str) -> dict | None:
    """T-4203 (live 19 Nov: NIFTY 25150 CE, four closed records of one close): the leg of ``status`` (OPEN | CLOSED) on
    the record's side that the stored record IS. A record is its leg by the leg's entry fill when it has one: a
    book-day read gone wrong (T-4013) had renumbered the open re-entry's record leg 1 (the carried leg's number), and
    closing it by that number gave it the carried leg's entry, exit and fills while its own closed leg was backfilled as
    a second record. So: the leg entered on the record's own first fill, else the leg of its number only when that leg
    is not known to be another one (``entered_on``); None when neither."""
    sided = [leg for leg in legs if leg["status"] == status and leg["side"] == pos.get("side")]
    same = next((leg for leg in sided if entered_on(pos, leg)), None)
    if same is not None:
        return same
    return next((leg for leg in sided if leg["leg_no"] == pos.get("leg_no") and entered_on(pos, leg) is not False),
                None)
_MINUS = "−"


def _indian(value: float, digits: int = 2) -> str:
    """en-IN grouping like the browser's toLocaleString('en-IN'): 1,23,456.78."""
    text = f"{abs(value):.{digits}f}"
    whole, _, frac = text.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return whole + (f".{frac}" if frac else "")


def _fmt_price(value: float | None) -> str:
    return _indian(value) if value is not None else "—"


def _fmt_rupees(value: float | None, signed: bool = True) -> str:
    if value is None:
        return "—"
    sign = ("+" if value > 0 else _MINUS if value < 0 else "") if signed else (_MINUS if value < 0 else "")
    return f"{sign}₹{_indian(abs(value))}"


def _hit_time(at) -> str:
    """'Wed 10:17' (IST) for an event time, as the row chip says it; '' when unknown."""
    parsed = _parse(at) if at else None
    return parsed.astimezone(IST).strftime("%a %H:%M") if parsed else ""


def verdict_for(p: dict) -> dict | None:
    """THE verdict (``_verdict``); a leg whose rule plan restarted after its stop was hit (owner 5 Nov 2026 13:45,
    trades.plan_restart) says so first: "Past rule stop, plan restarted 13:50 · ...": a state, not an alarm (T-3194)."""
    out = _verdict(p)
    restart = recorded_hits(p.get("events"))["restart"]
    if out is None or restart is None or out.get("reason") in ("STOP", "STOP_HIT_RECORDED"):
        return out
    at = _parse(restart["at"]) if restart.get("at") else None
    when = f", plan restarted {at.astimezone(IST):%H:%M}" if at else ", plan restarted"
    return {**out, "restarted_at": restart.get("at"), "headline": f"Past rule stop{when} · {out['headline']}"}


def _verdict(p: dict) -> dict | None:
    """THE verdict (R-083, T-253): HOLD / BOOK / EXIT from the stop, its trail and the targets ONLY, one
    implementation, server side; the clients render it and compute nothing. No TIGHTEN, no limit stop.

    T-2225 (live 29 Oct, NIFTY NOV 22500 CE: stop in force 529.80 on Trades and the Desk, the verdict "keep the rest
    with stop 548.90"): the verdict measures and names THE stop in force (``level_sources.in_force``, T-2003: your plan
    > your GTT > core's rule stop with its trail); without that block, core's rule stop with its trail. A level the rules
    would move the stop to (after T1 the lifecycle rule moves it to cost, the first entry; or a tighter core trail) is
    ``advised_stop``, said as advice in the headline, never as the stop.

    Adding size changes the average and the quantity but never moves the stop or the targets. The levels follow the
    latest MarketMind signal on the contract (owner decision 5 Nov 2026 06:35, T-2792, replacing trade-analysis
    conclusion 8 "anchored to the first entry"): its targets replace the leg's, its stop only when tighter (never
    loosened), your own plan / GTT stop wins (trades.signal_levels). Trade R stays measured from the stop recorded at
    entry. T1 on a single lot cannot be part-booked, so it is
    "T1 reached"; BOOK is offered only with two or more lots. None without LTP, entry or stop: never invented. Sizing
    is separate (sizing_for)."""
    lv = p.get("levels") or {}
    ltp, entry, stop, trail = parse_number(p.get("ltp")), parse_number(p.get("anchor_entry")), parse_number(lv.get("stop")), parse_number(lv.get("trailing_stop"))
    if entry is None:
        entry = parse_number(p.get("avg_price"))
    if ltp is None or stop is None or entry is None:
        return None
    qty = parse_number(p.get("quantity"))
    short = (qty is not None and qty < 0) or stop > entry
    s = -1 if short else 1
    targets = [t for t in (parse_number(v) for v in (lv.get("targets") if isinstance(lv.get("targets"), list) else [])) if t is not None]
    lots = parse_number(p.get("lots"))
    rule_active = trail if trail is not None and s * (trail - stop) > 0 else stop
    force = (p.get("level_sources") or {}).get("in_force") or {}
    force_stop = parse_number(force.get("stop"))
    active = force_stop if force_stop is not None else rule_active
    source = force.get("source") if force_stop is not None else "MIA_RULE"
    kind = (("the trailing stop" if trail is not None and active == trail else "the stop") if source == "MIA_RULE"
            else STOP_SOURCE_LABEL.get(source, "the stop"))
    doubt = p.get("stop_doubt") if isinstance(p.get("stop_doubt"), dict) else None
    if s * (ltp - active) <= 0 and doubt and parse_number(doubt.get("level")) == active:
        # T-3910 (17 Nov 2026, NIFTY 17 Nov 25300 CE: "Exit now, the stop is hit" on the tick the system itself called
        # "price not believable"): a price through the stop that the stop read does not believe (trades.stop_read) never
        # reads as a stop hit; it says the price is doubted and what was last believed
        believed = parse_number(doubt.get("believed"))
        last = (f"; last believed {doubt.get('believed_basis') or 'price'} {_fmt_price(believed)}"
                if believed is not None else "")
        return {"action": "HOLD", "tone": "bad", "stop": active, "advised_stop": None, "reason": "STOP_DOUBT",
                "headline": f"Price doubted — LTP {_fmt_price(ltp)} through {kind} {_fmt_price(active)} is not "
                            f"believed yet{last}; still read"}
    if s * (ltp - active) <= 0:
        # T-3382: the live distance past the stop, never a static "at stop" (a put 41% under it read the same for days)
        points = round(s * (active - ltp), 2)
        past = {"points": points, "pct": round(points / abs(active) * 100, 1) if active else None}
        where = (f"{_fmt_price(points)} ({past['pct']:g}%) past" if points > 0 and past["pct"] is not None
                 else "at")
        return {"action": "EXIT", "tone": "bad", "stop": active, "advised_stop": None, "reason": "STOP", "past": past,
                "headline": f"Exit — LTP {_fmt_price(ltp)} is {where} {kind} {_fmt_price(active)}"}
    hits = recorded_hits(p.get("events"))
    hit = hits["stop"]
    if hit and parse_number(hit.get("level")) is not None and abs(parse_number(hit["level"]) - active) < 1e-6:
        # owner 5 Nov 2026 (chip "Trailing stop hit · Wed 10:17" beside "T1 reached · next T2" for a leg whose T2 and
        # trailing stop were both recorded): the stop in force WAS hit; the price coming back does not undo that
        when = _hit_time(hit.get("at"))
        traded = f" (traded {_fmt_price(parse_number(hit.get('traded')))})" if parse_number(hit.get("traded")) is not None else ""
        # T-3910: the price is back on the good side of that stop (reaching here means it is): the stop was touched,
        # said with its time and the price now, never "exit now" as if the price were still through it
        back = "above" if s > 0 else "below"
        return {"action": "EXIT", "tone": "bad", "stop": active, "advised_stop": None, "reason": "STOP_HIT_RECORDED",
                "hit_at": hit.get("at"), "back": True,
                "headline": f"{kind[0].upper()}{kind[1:]} {_fmt_price(active)} was touched {when}{traded}; "
                            f"LTP now {_fmt_price(ltp)} is back {back} it"}
    # a target reached earlier stays reached when the price comes back below it (the recorded TARGET_n_HIT)
    reached = max(sum(1 for t in targets if s * (ltp - t) >= 0), min(hits["targets_hit"], len(targets)))
    avg = parse_number(p.get("avg_price"))
    if reached > 0 and under_average(targets[reached - 1], avg, s):
        return _under_average(p, targets, avg, s, active)
    if targets and reached == len(targets):
        return {"action": "EXIT", "tone": "good", "stop": active, "advised_stop": None, "reason": "ALL_TARGETS",
                "headline": f"Exit — every target reached (T{len(targets)} {_fmt_price(targets[-1])})"}
    if reached > 0:
        advised = entry if s * (active - entry) < 0 else None   # the lifecycle rule: T1 moves the stop to cost
        if trail is not None and s * (trail - (advised if advised is not None else active)) > 0:
            advised = trail
        advice = "" if advised is None else (
            f" · advice: move it to {'cost ' if advised == entry else 'the rule trail '}{_fmt_price(advised)}")
        # owner 5 Nov 2026: a target from levels.extended.from_n on is the rule's extension after the last target
        start = (lv.get("extended") or {}).get("from_n") if isinstance(lv.get("extended"), dict) else None
        extended = " (extended)" if isinstance(start, int) and reached + 1 >= start else ""
        nxt = f" · next T{reached + 1} {_fmt_price(targets[reached])}{extended}"
        if lots is None or lots < 2:
            return {"action": "HOLD", "tone": "good", "stop": active, "advised_stop": advised,
                    "reason": "TARGET_REACHED_SINGLE_LOT",
                    "headline": f"T{reached} reached: stop {_fmt_price(active)}{advice}{nxt}"}
        return {"action": "BOOK", "tone": "good", "stop": active, "advised_stop": advised, "reason": "TARGET_REACHED",
                "headline": f"Book part at T{reached}; keep the rest with stop {_fmt_price(active)}{advice}{nxt}"}
    return {"action": "HOLD", "tone": None, "stop": active, "advised_stop": None, "reason": "WITHIN_RULES",
            "headline": f"Hold — stop {_fmt_price(active)}" + (f" · T1 {_fmt_price(targets[0])}" if targets else "")}


def under_average(target, avg, s: int) -> bool:
    """T-4031: is ``target`` at or past the average entry ``avg`` on the losing side (side sign ``s``: +1 bought, -1
    sold)? The ONE rule the verdict, the target alerts (personal_levels) and the ladder's 'reached' mark (view_file)
    share, so the card, the alert and the ladder can never disagree. An unknown value is False (judged as before)."""
    target, avg = parse_number(target), parse_number(avg)
    return target is not None and avg is not None and s * (target - avg) <= 0


def _under_average(p: dict, targets: list[float], avg: float, s: int, active: float) -> dict:
    """T-4031 (live 17 Nov 2026, NIFTY 17th w NOV 25400 CE, Account B: opened at 49.50, added at 54.90 and 75.30,
    average 72.42; T1-T3 54.50 / 58.60 / 65.35 read "target hit" and "Book part at T4" at P&L -393): the ladder stays
    where it was set (adding size never moves the targets, T-2792), so after adds at worse prices every target reached
    can sit at or past the average on the losing side. Such a target is no "target hit" and never "book part": the
    verdict holds and says where the ladder was set, the next target past the average, and the break-even after
    charges (``break_even``). Advisory only (D-006); side-signed for any segment."""
    under = sum(1 for t in targets if s * (t - avg) <= 0)
    span = "T1" if under == 1 else f"T1–T{under}"
    first = parse_number(p.get("anchor_entry"))
    side_word = "above" if s > 0 else "below"
    if first is not None and abs(first - avg) > 1e-9:
        lead = f"{span} set at first entry {_fmt_price(first)}; average {_fmt_price(avg)} after adds is {side_word} them"
    else:
        lead = f"{span} at or {'below' if s > 0 else 'above'} your average {_fmt_price(avg)}"
    ahead = next(((n, t) for n, t in enumerate(targets, 1) if s * (t - avg) > 0), None)
    nxt = f" · next T{ahead[0]} {_fmt_price(ahead[1])}" if ahead else " · no target past your average"
    be = parse_number(p.get("break_even"))
    even = f" · break-even {_fmt_price(be)} after charges" if be is not None else ""
    return {"action": "HOLD", "tone": None, "stop": active, "advised_stop": None, "reason": "TARGETS_UNDER_AVERAGE",
            "next_target": ahead[1] if ahead else None, "break_even": be,
            "headline": f"No target hit — {lead}{nxt}{even}"}


def break_even(avg: float | None, qty: float | None, side: str | None, charges) -> float | None:
    """T-4031: the price at which the open quantity nets zero after its round-trip charges (``charges(entry, exit,
    qty)``, gtt_plan.charges_for: the costs table already in the code), side-signed. The charges grow with the exit
    price, so the figure is settled by re-reading them at the last estimate. None when an input or the rates are unknown."""
    qty = abs(qty) if qty else None
    if avg is None or not qty or charges is None:
        return None
    s = -1 if str(side or "").upper() == "SELL" else 1
    price = avg
    for _ in range(3):
        cost = charges(avg, price, qty)
        if cost is None:
            return None
        price = avg + s * cost / qty
    return round(price, 2)


def sizing_for(p: dict) -> dict:
    """R-083: the held size as FACTS only (never a stop, an exit instruction or a judgement): risk_at_stop = held
    quantity x |average - rule stop| and one_lot_risk = one lot x the same distance, gross. T-887 (owner 16 Oct 2026: no
    personal rules): no 1R, lot count or OVER_BUDGET / SKIP_SIZE flag exists; any `risk.one_r` a caller passes is ignored.
    Unknown stop, average, quantity or lot size -> None (never a guess)."""
    lv = p.get("levels") or {}
    stop, avg = parse_number(lv.get("stop")), parse_number(p.get("avg_price"))
    qty = abs(parse_number(p.get("quantity")) or 0) or None
    lot = parse_number(p.get("lot_size")) or (1.0 if p.get("kind") == "EQUITY" else None)
    if None in (stop, avg, qty, lot):
        return {"risk_at_stop": None, "one_lot_risk": None}
    per_unit = abs(avg - stop)
    return {"risk_at_stop": round(per_unit * qty, 2), "one_lot_risk": round(per_unit * lot, 2)}


_CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"


def advisory_limits(config_dir: Path | None = None) -> dict:
    """The personal-rule values the advisory list checks (read only; never a gate, D-006): risk.yaml
    entry.last_new_entry_time_ist, early_exit.yaml time_stop.last_exit_ist (plan exit) and guardrails.yaml
    trades_per_day (with its `enabled` flag; checked as information even when the guardrail cards are off). A file that
    cannot be read leaves its value None, and its rule is simply not checked."""
    import yaml
    base = config_dir or _CONFIG_DIR

    def read(name: str) -> dict:
        try:
            data = yaml.safe_load((base / name).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, yaml.YAMLError):
            return {}

    def hhmm(value) -> str | None:
        """'HH:MM', or (T-873 / T-874) a session-schedule anchor such as 'INDEX.close' kept as given and resolved per
        trade day by resolve_limit."""
        if isinstance(value, str) and len(value) == 5 and value[2] == ":":
            return value
        return value if isinstance(value, str) and "." in value else None

    risk, early, guard = read("risk.yaml"), read("early_exit.yaml"), read("guardrails.yaml")
    per_day = guard.get("trades_per_day")
    chase = (risk.get("entry") or {}).get("max_premium_chase_percent")
    # T-1525: the closed-trade rule review reads the same files: the chase limit (T-2122: the null opening window is
    # deleted; the entry window starts at the open). The session open is a market fact: closed_rule_review reads
    # it from shared.session (batch 2 review, 24 Oct: it was risk.yaml idea_gate.market_open_ist, a second owner)
    return {"last_entry": hhmm((risk.get("entry") or {}).get("last_new_entry_time_ist")),
            "plan_exit": hhmm((early.get("time_stop") or {}).get("last_exit_ist")),
            "chase_pct": float(chase) if isinstance(chase, (int, float)) and not isinstance(chase, bool) else None,
            "trades_per_day": per_day if isinstance(per_day, int) and not isinstance(per_day, bool) else None,
            "guardrails_enabled": guard.get("enabled") is True,
            # T-993: the after-exit card's window and the re-entry record's lookback (display values, UNCALIBRATED)
            "after_exit_minutes": _positive(guard.get("after_exit_card_minutes")),
            "reentry_lookback_days": _positive(guard.get("reentry_lookback_days")),
            # T-993 part 3: the trade-type checklist's lookback on Performance (display value, UNCALIBRATED)
            "losing_types_lookback_days": _positive(guard.get("losing_types_lookback_days")),
            # T-2691: the Trades advisory lines (give-back share of today's best; re-entry after a losing exit within
            # the owner's one cool-down preference). Words only, never a gate (D-006)
            "giveback_advisory_pct": _positive(guard.get("giveback_advisory_pct")),
            "cooldown_after_loss_minutes": _positive(guard.get("cooldown_after_loss_minutes"))}


def _positive(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def resolve_limit(value, day) -> str | None:
    """T-873 / T-874: 'HH:MM' as is; a session-schedule anchor ('INDEX.close') resolved for ``day`` (None if unknown)."""
    if not value or (len(str(value)) == 5 and str(value)[2] == ":"):
        return value or None
    if day is None:
        return None
    try:
        resolved = shared.session.resolve_time(value, day)
    except Exception:  # noqa: BLE001 - an unreadable anchor: the rule is simply not checked
        return None
    return resolved.strftime("%H:%M") if resolved else None


def advisory_rules(p: dict, sizing: dict | None, limits: dict, *, entries_today: int | None,
                   after_close: bool) -> list[dict]:
    """Rules an OPEN leg broke (live 8 Oct: a 15:15 entry still showed "WITHIN_RULES"). ADVISORY ONLY (D-006): never
    blocks, never changes HOLD / BOOK / EXIT; listed so the UI can show them. Each item: {rule, text, source}.
    T-887: no rule is checked against a 1R (the personal 1R is removed, T-882); `sizing` is accepted and not judged."""
    out = []
    opened = _parse(p.get("opened_at")) if p.get("opened_at_basis") == "FIRST_FILL" else None
    at = opened.astimezone(IST).strftime("%H:%M") if opened else None
    day = opened.astimezone(IST).date() if opened else None
    last_entry = resolve_limit(limits.get("last_entry"), day)
    # T-874: the last entry is the end of continuous trading ([open, close)): an entry AT the boundary is outside it
    if at and last_entry and at >= last_entry:
        plan = resolve_limit(limits.get("plan_exit"), day)
        tail = f", at or after the plan exit {plan}" if plan and at >= plan else ""
        out.append({"rule": "late_entry", "text": f"entry {at} at or after the last entry time {last_entry}{tail}",
                    "source": "risk.yaml entry.last_new_entry_time_ist"})
    limit = limits.get("trades_per_day")
    if limit and entries_today is not None and entries_today > limit:
        out.append({"rule": "trades_today_over_limit", "text": f"{entries_today} entries today, limit {limit}"
                    + ("" if limits.get("guardrails_enabled") else " (guardrail cards are off; shown as information)"),
                    "source": "guardrails.yaml trades_per_day"})
    return out


def position_facts(p: dict, after_close: bool) -> list[dict]:
    """T-3165 (owner 7 Nov 2026: carrying is the trader's own call): plain facts of a leg, never a broken rule."""
    if str(p.get("product") or "").upper() == "NRML" and (p.get("carried") or after_close):
        return [{"fact": "carried_overnight_nrml", "text": "NRML position held past the session close: overnight gap risk; carrying it is your own call"}]
    return []


# ── T-1525: the closed-trade rule review (KEPT / BROKEN), built once here; the Desk and Trades render review.checks ──
REVIEW_BASIS = ("your fills, the stop recorded at entry and the risk / exit-time settings (risk.yaml, early_exit.yaml); "
                "advisory, never a gate (D-006)")


# ── T-2031: THE anchor entry of a leg (the price its core rule levels are computed from), set in this one place ──
ANCHOR_FILLS = "LEG_FIRST_FILL"                  # the first fill of THIS leg (fills_basis first_entry_price)
ANCHOR_KITE = "KITE_AVERAGE_NO_EXIT_TODAY"       # Kite's net average, only while the contract had no exit today
ANCHOR_WAIT_REASON = ("waiting for this leg's own fills: Kite's average price of this contract includes legs already "
                      "closed today, so no rule levels are asked for yet")
ANCHOR_FIX_REASON = ("the levels were computed from Kite's average price of the contract, which included legs closed "
                     "earlier today, not this leg's own entry")


def set_leg_anchor(pos: dict, leg: dict | None, *, exits_today: int | None = None,
                   now: datetime | None = None) -> bool:
    """Set ``anchor_entry`` of a leg from that leg's own fills, never from an earlier closed leg (T-2031, live 26 Oct:
    NIFTY26OCT22700PE leg 4 bought at 79.20 was anchored at Kite's blended 181.58 and got a stop of 149.80).

    * a fills leg: its first fill (kept once set from fills). A non-first leg anchored on Kite's average (a re-opened
      contract seen before its fills arrived, or a row stored before this rule) is corrected; levels computed from the
      wrong anchor are moved to ``levels_wrong_anchor`` and cleared, so an open leg asks for its own levels again.
    * no fills leg: Kite's net average only when the contract had no exit today (``exits_today`` = Kite's sold
      quantity for a long, bought for a short); otherwise no anchor (fail closed: no levels) until the fills arrive.
    Returns True when an anchor was corrected."""
    old = parse_number(pos.get("anchor_entry"))
    if leg is not None:
        first = parse_number(leg.get("first_entry_price"))
        if first is None:
            return False
        if old is None or old == first:
            pos.update(anchor_entry=first, anchor_basis=ANCHOR_FILLS, anchor_reason=None)
            return False
        if pos.get("anchor_basis") == ANCHOR_FILLS or int(leg.get("leg_no") or 1) <= 1:
            return False   # anchored to this leg's fills already / a first leg's Kite average is its own average
        pos["anchor_corrected"] = {"from": old, "to": first, "at": _iso(now) if now else None,
                                   "reason": ANCHOR_FIX_REASON}
        pos.update(anchor_entry=first, anchor_basis=ANCHOR_FILLS, anchor_reason=None)
        if pos.get("levels") or pos.get("levels_at_entry"):
            pos["levels_wrong_anchor"] = {"anchor_entry": old, "levels_at_entry": pos.get("levels_at_entry"),
                                          "stop": (pos.get("levels") or {}).get("stop"),
                                          "current_stop": pos.get("current_stop")}
            pos.update(levels=None, levels_at_entry=None, levels_requested_at=None, current_stop=None,
                       trail_state=None, targets_hit=0, peak=None, events_seen=[])
        return True
    if old is not None:
        return False
    if exits_today:
        pos.update(anchor_entry=None, anchor_basis=None, anchor_reason=ANCHOR_WAIT_REASON)
        return False
    avg = parse_number(pos.get("avg_price"))
    pos.update(anchor_entry=avg, anchor_basis=ANCHOR_KITE if avg is not None else None,
               anchor_reason=None if avg is not None else "no entry price for this leg yet")
    return False


def exits_today_of(row: dict | None, side: str | None) -> int | None:
    """Kite's quantity on the exit side of a contract today (sold for a long, bought for a short); None = not sent."""
    if not row:
        return None
    value = row.get("sell_quantity") if side == "BUY" else row.get("buy_quantity")
    return abs(int(value)) if isinstance(value, (int, float)) else None


def stop_side_problem(side: str | None, entry, stop) -> str | None:
    """A stop must sit on the loss side of the entry (below it for a long, above it for a short). The plain reason when
    it does not, so no wrong stop is ever shown or alerted (T-2031, fail closed); None when it is fine or unknown."""
    entry, stop = parse_number(entry), parse_number(stop)
    if entry is None or stop is None:
        return None
    long = side != "SELL"
    if (entry - stop if long else stop - entry) > 0:
        return None
    return (f"the rule stop {stop:g} is {'at or above' if long else 'at or below'} the entry {entry:g} of this "
            f"{'long' if long else 'short'} leg (a stop must be {'below' if long else 'above'} the entry): no stop shown")


def entry_stop_problem(pos: dict) -> str | None:
    """Why the core rule stop recorded at entry is not this leg's own stop (anchor corrected from another leg's price,
    or a stop on the wrong side of the leg's own entry); None when it is valid or there is none."""
    at_entry = pos.get("levels_at_entry") or {}
    if parse_number(at_entry.get("stop")) is None:
        return ANCHOR_FIX_REASON if pos.get("anchor_corrected") and pos.get("levels_wrong_anchor") else None
    entry = pos.get("entry_price") if pos.get("entry_price") is not None else pos.get("avg_price")
    return stop_side_problem(pos.get("side"), entry, at_entry.get("stop"))


def entry_stop_of(pos: dict) -> tuple[float | None, str | None, str | None]:
    """The stop trade R is measured from: the core rule stop recorded at entry, else the user's own stop as FIRST
    recorded (trader review, T-400). Returns (stop, source MIA_RULE | USER_AT_ENTRY, recorded at). T-2031: a core rule
    stop that is not this leg's own (``entry_stop_problem``) is never used."""
    at_entry = pos.get("levels_at_entry") or {}
    if parse_number(at_entry.get("stop")) is not None and entry_stop_problem(pos) is None:
        return parse_number(at_entry.get("stop")), "MIA_RULE", pos.get("opened_at")
    plan = pos.get("user_plan") or {}
    first = parse_number(plan.get("initial_stop"))
    if first is None:
        first = parse_number(plan.get("stop"))
    return (first, "USER_AT_ENTRY", plan.get("initial_set_at") or plan.get("set_at")) if first is not None \
        else (None, None, None)


def no_stop_reason_of(pos: dict) -> str:
    """Why a leg has no stop (6 Oct: the old NO_LEVELS hid WHY): it opened and closed between two reads, or its core rule
    levels request failed. Nothing is invented after the fact. T-2031: a stop that was not this leg's own says why."""
    problem = entry_stop_problem(pos)
    if problem:
        return problem
    if not pos.get("levels_requested_at"):
        return "opened and closed between two Tracker reads: no levels were requested"
    return "; ".join(str(r) for r in ((pos.get("levels") or {}).get("reasons") or [])[:2]) or "rule levels were unavailable"


def closed_trade_risk(pos: dict) -> tuple[float | None, float | None]:
    """(entry anchor, trade risk in rupees) of a closed leg. T-512 (re-review D-01): the leg's own average entry (FIFO
    entry average), never the first lot's price, so the sign of R always matches the rupee result; risk =
    |anchor - stop recorded at entry| x closed quantity."""
    entry = parse_number(pos.get("entry_price")) if pos.get("entry_price") is not None else parse_number(pos.get("avg_price"))
    anchor = entry if entry is not None else parse_number(pos.get("anchor_entry"))
    stop = entry_stop_of(pos)[0]
    quantity = abs(pos.get("closed_quantity") or pos.get("quantity") or 0) or None
    risk = abs(anchor - stop) * quantity if None not in (anchor, stop, quantity) and anchor != stop else None
    return anchor, risk


R_BASIS = "R-multiple of the trade's own risk |average entry - stop recorded at entry|"


def closed_r(pos: dict, net: float | None) -> dict:
    """T-1813: THE trade R of a closed leg (gross from the exit price, net from the contract's net), the stop it is
    measured from and the risk per unit, so every reader (closed-trades analytics, positions, the Desk's Review card via
    /personal/closed) shows one figure and no reader keeps a stop rule of its own."""
    sign = 1 if pos.get("side") == "BUY" else -1
    exit_ = pos.get("exit_price")
    stop, stop_source, _ = entry_stop_of(pos)
    anchor, trade_risk = closed_trade_risk(pos)
    per_unit = abs(anchor - stop) if None not in (anchor, stop) and anchor != stop else None
    r_multiple = round(sign * (exit_ - anchor) / per_unit, 2) if per_unit and exit_ is not None else None
    return {"r_multiple": r_multiple, "r_gross": r_multiple,
            "r_net": round(net / trade_risk, 2) if net is not None and trade_risk else None,
            "r_basis": R_BASIS, "r_stop": stop, "r_stop_source": stop_source, "r_anchor": anchor,
            "risk_per_unit": per_unit, "trade_risk": trade_risk}


STOP_LAG = timedelta(seconds=120)   # a stop alert is raised on a poll: the exit fill can be a little ahead of it
FIRST_FILL_GAP = timedelta(minutes=2)


def first_fill_entry(pos: dict) -> dict:
    """Owner 21 Nov 2026 (BANKNIFTY NOV 63200 CE: "In 14:53, held 19 min" beside a buy that filled at 10:23): a leg the
    Tracker first SAW (``opened_at_basis`` FIRST_SEEN_BY_TRACKER: it started late) is entered when its own first OPEN
    fill says, once the fills journal holds that fill and it is more than two minutes before the first sight. The
    returned copy has that fill's time as ``opened_at`` (basis FIRST_FILL) and keeps the first sight as ``tracked_from``;
    a carried leg, one already on a first fill, or one whose journal has no earlier fill is returned unchanged."""
    if pos.get("opened_at_basis") != "FIRST_SEEN_BY_TRACKER" or pos.get("carried") or pos.get("carried_into"):
        return pos
    seen = _parse(pos.get("opened_at"))
    times = [_parse(r.get("time")) for r in pos.get("fill_list") or []
             if isinstance(r, dict) and r.get("effect") == "OPEN" and not r.get("carried") and r.get("time")]
    first = min((t for t in times if t), default=None)
    if seen is None or first is None or first > seen - FIRST_FILL_GAP:
        return pos
    return {**pos, "opened_at": _iso(first), "opened_at_basis": "FIRST_FILL", "tracked_from": pos.get("opened_at")}


def _stop_hits(events) -> list[dict]:
    """The stop-hit events of a leg, oldest first, as {at, level}: ``events`` are view rows (type, at, level), stored
    payloads (event_type, event_timestamp) or bare type names (no time, no level)."""
    hits = []
    for e in events or []:
        row = {} if isinstance(e, str) else (e or {})
        kind = e if isinstance(e, str) else str(row.get("type") or row.get("event_type") or "")
        if kind not in STOP_HIT_KINDS:
            continue
        when = row.get("at") or row.get("event_timestamp")
        hits.append({"at": _parse(when) if when else None, "level": parse_number(row.get("level"))})
    return sorted(hits, key=lambda h: h["at"] or datetime.min.replace(tzinfo=timezone.utc))


def exit_slip(pos: dict, events, trade_risk) -> dict | None:
    """How far the fills that CLOSED a stopped leg went past the stop that was in force when they filled: points,
    rupees and the share of the trade's OWN risk (T-887: no R against a personal 1R). None when no stop was hit or no
    closing fill was past its stop.
    Owner 21 Nov 2026 (BANKNIFTY NOV 63200 CE: "Exit 1044.28 was 398.57 beyond the stop 1442.85", a Rs 23,914 slip): the
    leg's average exit mixed a deliberate profit sale of half (650) with the final stop exit (1438.55). Only closing
    fills at or after a stop-hit event are judged (quantity-weighted), each against the level of the latest stop hit
    before it, never the whole trade's average and never a stop set after an earlier sale. Without event times the
    final order's fills are judged against the stop in force; without exit fills (a close read from the last price)
    there is nothing honest to judge."""
    sign = 1 if pos.get("side") == "BUY" else -1
    hits = _stop_hits(events)
    plan = pos.get("user_plan") or {}
    own = entry_stop_problem(pos) is None   # T-2031: levels that were not this leg's own are not judged
    mia_stop = pos.get("current_stop") if own else None
    held = parse_number(mia_stop) if mia_stop is not None else parse_number(plan.get("stop"))
    fills = []
    for r in pos.get("fill_list") or []:
        t = _parse(r.get("time")) if isinstance(r, dict) and r.get("time") else None
        q, p = parse_number((r or {}).get("qty")), parse_number((r or {}).get("price"))
        if isinstance(r, dict) and r.get("effect") == "CLOSE" and None not in (t, q, p) and q > 0:
            fills.append((t, q, p))
    if not hits or not fills:
        return None
    judged = []   # (quantity, price, stop level)
    if all(h["at"] for h in hits):
        for t, q, p in fills:
            before = [h for h in hits if h["at"] <= t + STOP_LAG]
            if not before:
                continue   # sold before any stop was hit: a sale of your own, not a stop exit
            level = before[-1]["level"] if own and before[-1]["level"] is not None else held if before[-1] is hits[-1] else None
            if level is not None:
                judged.append((q, p, level))
    elif held is not None:
        last = max(t for t, _, _ in fills)
        judged = [(q, p, held) for t, q, p in fills if t == last]
    short = [(q, p, lv, q * max(0.0, sign * (lv - p))) for q, p, lv in judged]
    slip_rs = round(sum(s[3] for s in short), 2)
    quantity = sum(s[0] for s in short)
    if not quantity or slip_rs <= 0:
        return None
    exit_avg = sum(q * p for q, p, _, _ in short) / quantity
    stop = sum(q * lv for q, _, lv, _ in short) / quantity
    points = round(slip_rs / quantity, 2)
    at_entry = entry_stop_of(pos)[0]
    trailed = at_entry is None or abs(stop - at_entry) >= 0.005
    many = len(short) > 1
    return {"points": points, "rupees": slip_rs, "stop": round(stop, 2), "exit": round(exit_avg, 2), "quantity": quantity,
            "stop_kind": "TRAILED" if trailed else "AT_ENTRY", "stop_at_entry": at_entry,
            "of_trade_risk": round(slip_rs / trade_risk, 3) if trade_risk else None,
            "text": f"The closing fill{'s' if many else ''} ({quantity:g} qty, average {exit_avg:,.2f}) "
                    f"{'were' if many else 'was'} {points:.2f} beyond the {'trailed stop' if trailed else 'stop set at entry'} "
                    f"{stop:,.2f}" + (f" (the stop at entry was {at_entry:,.2f})" if trailed and at_entry is not None else "")
                    + f": {_fmt_rupees(slip_rs, signed=False)} slip"
                    + (f" ({slip_rs / trade_risk:.2f} of the trade's risk)" if trade_risk else "")}


def _ist(value) -> datetime | None:
    """An ISO time in IST; None when absent or not a time (an unreadable stamp leaves its check UNAVAILABLE)."""
    try:
        parsed = _parse(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return parsed.astimezone(IST) if parsed else None


def chase_check(pos: dict, label: str, chase: float | None, idea_linked: bool, idea_entry: float | None) -> dict:
    """T-2929 (live 5 Nov, MUTHOOTFIN 2850 CE: fill 72.08 vs the idea's entry 88.50, checked "no alert linked"): the
    leg's first fill against the linked idea's entry. Paying more than the entry by more than the chase limit (a buy;
    receiving less, a sale) is BROKEN. No linked idea: N/A; a linked idea without a recorded entry or fill: UNAVAILABLE."""
    if not idea_linked:
        return {"id": "chase", "label": label, "status": "N/A", "detail": "personal trade, no alert linked"}
    fill = parse_number(pos.get("entry_price") if pos.get("entry_price") is not None else pos.get("avg_price"))
    if idea_entry is None or fill is None or idea_entry <= 0:
        return {"id": "chase", "label": label, "status": "UNAVAILABLE",
                "detail": "the linked idea's entry price is not recorded with the leg" if idea_entry is None
                else "the leg's fill price is unknown"}
    sell = str(pos.get("side") or "").upper() == "SELL"
    pct = ((idea_entry - fill) if sell else (fill - idea_entry)) / idea_entry * 100
    how = f"{pct:.1f}% against you" if pct > 0 else f"{-pct:.1f}% better than the entry" if pct < 0 else "at the entry"
    words = f"fill {_fmt_price(fill)} vs the idea's entry {_fmt_price(idea_entry)} ({how})"
    if chase is None:
        return {"id": "chase", "label": label, "status": "UNAVAILABLE",
                "detail": f"{words}; the chase limit (risk.yaml) is not readable"}
    return {"id": "chase", "label": label, "status": "BROKEN" if pct > chase else "KEPT", "detail": words}


def closed_rule_review(pos: dict, *, event_types, idea_linked: bool, limits: dict, slip: dict | None,
                       idea_entry: float | None = None) -> dict:
    """The rule checks of ONE closed leg, from its fills, the stop recorded at entry and the settings only. Each check
    {id, label, status KEPT | BROKEN | N/A | UNAVAILABLE, detail}; `broken` names the broken ids, `verdict` is
    RULES_BROKEN / PARTLY_CHECKED / RULES_KEPT and `learn` names only the broken rules and their cost. Advisory only."""
    if pos.get("close_kind") == SOLD_FROM_HOLDINGS:
        # T-2389: a sale of shares the account held (bought in an earlier session, no entry the Tracker watched): the
        # trade rules (entry stop, entry window, chase, plan exit, size) do not apply; said so, never "rules broken"
        return {"checks": [{"id": "holdings", "label": "Sale from your holdings", "status": "N/A",
                            "detail": "shares you held, sold today: no trade entry, stop or plan to check"}],
                "broken": [], "verdict": "NOT_A_TRADE", "learn": "A sale from your holdings: no trade rules apply.",
                "basis": REVIEW_BASIS}
    checks: list[dict] = []
    stop, source, stop_at = entry_stop_of(pos)
    opened, closed = _ist(pos.get("opened_at")), _ist(pos.get("closed_at"))
    entry_hm = opened.strftime("%H:%M") if opened else None
    exit_hm = closed.strftime("%H:%M") if closed else None
    # 1 stop recorded at entry
    problem = entry_stop_problem(pos)
    if stop is None and problem:   # T-2031: the system's levels were not this leg's own: not the trader's rule break
        checks.append({"id": "stop", "label": "Stop recorded at entry", "status": "UNAVAILABLE",
                       "detail": f"no valid rule stop for this leg: {problem}"})
    elif stop is None:
        checks.append({"id": "stop", "label": "Stop recorded at entry", "status": "BROKEN",
                       "detail": f"no stop recorded: {no_stop_reason_of(pos)}; trade R is unknown"})
    else:
        when = _ist(stop_at)
        late = source == "USER_AT_ENTRY" and when and opened and when > opened
        checks.append({"id": "stop", "label": "Stop recorded at entry", "status": "KEPT",
                       "detail": (f"your stop {_fmt_price(stop)}, first recorded {when.strftime('%H:%M')} "
                                  f"({round((when - opened).total_seconds() / 60)} min after the entry {entry_hm})") if late
                       else f"{'rule stop' if source == 'MIA_RULE' else 'your stop'} {_fmt_price(stop)}"
                       + (f" · {basis_words(pos.get('stop_basis'))}" if source == "MIA_RULE" and basis_words(pos.get("stop_basis")) else "")})
    # 2 entry inside the window [open + opening minutes, last entry) (T-874: an entry AT the last entry is outside)
    day = opened.date() if opened else None
    opens_at = shared.session.session_open_at(day) if day else None   # the continuous-session open of that day's era
    market_open = opens_at.strftime("%H:%M") if opens_at else None
    last_entry = resolve_limit(limits.get("last_entry"), day)
    if pos.get("carried") or pos.get("carried_into") or pos.get("opened_at_basis") == "CARRIED_FROM_EARLIER_SESSION":
        checks.append({"id": "window", "label": "Entry inside the entry window", "status": "N/A",
                       "detail": "carried from an earlier session"})
    elif not market_open or not last_entry:
        checks.append({"id": "window", "label": "Entry inside the entry window", "status": "UNAVAILABLE",
                       "detail": "the entry window (the session schedule's market open and risk.yaml's last new entry "
                                 "time) is not readable"})
    elif entry_hm is None:
        checks.append({"id": "window", "label": "Entry inside the entry window", "status": "UNAVAILABLE",
                       "detail": "entry time unknown"})
    else:
        h, m = (int(x) for x in market_open.split(":"))
        start = f"{h:02d}:{m:02d}"
        ok = start <= entry_hm < last_entry
        checks.append({"id": "window", "label": f"Entry inside {start}–{last_entry}", "status": "KEPT" if ok else "BROKEN",
                       "detail": f"entry {entry_hm} (risk.yaml last_new_entry_time_ist: the spot freezes at {last_entry})"})
    # 3 chase limit: the fill against the linked idea's entry (T-2929: recorded with the leg's idea match)
    chase = limits.get("chase_pct")
    label = f"Fill within the chase limit {chase:g}%" if chase is not None else "Fill within the chase limit"
    checks.append(chase_check(pos, label, chase, idea_linked, idea_entry))
    # 4 exit at or before the stop
    if stop is None:
        checks.append({"id": "exitStop", "label": "Exit at or before the stop", "status": "N/A", "detail": "no stop recorded"})
    elif slip:
        tr = f" = {slip['of_trade_risk']:.2f} trade R" if slip.get("of_trade_risk") is not None else ""
        checks.append({"id": "exitStop", "label": "Exit at or before the stop", "status": "BROKEN", "slip": slip,
                       "detail": f"closing fill {_fmt_price(slip['exit'])} was {slip['points']:.2f} pts past the "
                                 f"{'trailed ' if slip['stop_kind'] == 'TRAILED' else ''}stop {_fmt_price(slip['stop'])}: "
                                 f"{_fmt_rupees(slip['rupees'], signed=False)}{tr}"})
    elif STOP_HIT_KINDS & set(event_types) and not any(isinstance(r, dict) and r.get("effect") == "CLOSE"
                                                      for r in pos.get("fill_list") or []):
        checks.append({"id": "exitStop", "label": "Exit at or before the stop", "status": "UNAVAILABLE",
                       "detail": "the stop was reached but the exit fills were not kept, so the exit cannot be judged"})
    else:
        checks.append({"id": "exitStop", "label": "Exit at or before the stop", "status": "KEPT",
                       "detail": "stop reached; exit not past it" if STOP_HIT_KINDS & set(event_types) else "stop not reached"})
    # 5 exit before the plan time; an overnight hold is shown, not judged
    plan = resolve_limit(limits.get("plan_exit"), closed.date() if closed else None)
    if not plan:
        checks.append({"id": "plan", "label": "Exit before the plan time", "status": "UNAVAILABLE",
                       "detail": "the plan exit time (early_exit.yaml time_stop.last_exit_ist) is not readable"})
    elif opened and closed and opened.date() != closed.date():
        checks.append({"id": "plan", "label": f"Exit before the plan time {plan}", "status": "N/A",
                       "detail": f"held overnight ({pos.get('product') or 'product unknown'}: shown, not judged)"})
    elif exit_hm is None:
        checks.append({"id": "plan", "label": f"Exit before the plan time {plan}", "status": "UNAVAILABLE",
                       "detail": "exit time unknown"})
    else:
        checks.append({"id": "plan", "label": f"Exit before the plan time {plan}",
                       "status": "KEPT" if exit_hm <= plan else "BROKEN", "detail": f"exit {exit_hm} (early_exit.yaml)"})
    # 6 size
    checks.append({"id": "size", "label": "Size within the lots the cash allowed", "status": "UNAVAILABLE",
                   "detail": "sizing at entry is not stored with a closed leg"})
    broken = [c for c in checks if c["status"] == "BROKEN"]
    unchecked = [c for c in checks if c["status"] == "UNAVAILABLE"]

    def lesson(c: dict) -> str:
        if c["id"] == "exitStop":
            s = c["slip"]
            tr = f" ({s['of_trade_risk']:.2f} trade R)" if s.get("of_trade_risk") is not None else ""
            return (f"Exit past the stop cost {_fmt_rupees(s['rupees'], signed=False)}{tr}: exit with a limit order when "
                    "the stop is reached.")
        return {"stop": "No stop was recorded, so neither risk nor trade R could be measured: record a stop when you enter.",
                "window": f"Entry outside the entry window ({c['detail']}).",
                "plan": f"Exit after the plan time ({c['detail']})."}.get(c["id"], c["label"])
    return {"checks": checks, "broken": [c["id"] for c in broken],
            "verdict": "RULES_BROKEN" if broken else "PARTLY_CHECKED" if unchecked else "RULES_KEPT",
            "learn": " ".join(lesson(c) for c in broken) if broken else "Nothing broken.",
            "basis": REVIEW_BASIS}


def _day_range(days: list[str]) -> str:
    if not days:
        return ""
    a, b = date.fromisoformat(min(days)), date.fromisoformat(max(days))
    if a == b:
        return f"{a.day} {a:%b}"
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}-{b.day} {b:%b}"
    return f"{a.day} {a:%b} - {b.day} {b:%b}"


ENTRIES_HISTORY_BASIS = ("your stored legs, per session day in entry order (first fill; carried-in legs are entries of "
                         "the day they opened); closed legs only, net of charges (costs.yaml); legs without fills or "
                         "charges are left out and counted")


def entries_history(records_by_day: dict[str, list[dict]], limit: int) -> dict | None:
    """Own-data fact for the advisory trade-count flag: the total net result of the entries numbered limit+1 and later
    on each stored day. `records_by_day`: session day -> that day's entry records (carried-in duplicates excluded),
    each with `opened_at`/`first_seen`, `status`, `realised` and `costs`. None when no closed leg past the limit has a
    known net (the number is then omitted, never guessed)."""
    total, legs, unknown, days = 0.0, 0, 0, []
    for day, recs in records_by_day.items():
        ordered = sorted(recs, key=lambda r: (_parse(r.get("opened_at")) or _parse(r.get("first_seen"))
                                              or datetime.max.replace(tzinfo=timezone.utc)))
        late = [r for r in ordered[limit:] if r.get("status") == "CLOSED"]
        known = [r for r in late if parse_number(r.get("realised")) is not None and parse_number(r.get("costs")) is not None]
        unknown += len(late) - len(known)
        if known:
            days.append(day)
            legs += len(known)
            total += sum(float(r["realised"]) - float(r["costs"]) for r in known)
    if not legs:
        return None
    total = round(total, 2)
    span = _day_range(days)
    text = (f"trades {limit + 1}+ {'lost' if total < 0 else 'made'} {_fmt_rupees(abs(total), signed=False)} in total "
            f"on {span}" + (f" ({unknown} leg{'s' if unknown != 1 else ''} with unknown P&L left out)" if unknown else ""))
    return {"from_trade": limit + 1, "total_net": total, "legs": legs, "legs_unknown": unknown, "days": sorted(days),
            "span": span, "text": text, "basis": ENTRIES_HISTORY_BASIS}


def entries_advisory(entries_today: int | None, limit: int | None, history: dict | None,
                     guardrails_enabled: bool) -> dict:
    """ADVISORY trade-count flag (D-006; user 8 Oct 2026: from the 10th entry). Information only: never a block."""
    out = {"limit": limit, "entries_today": entries_today, "reached": False, "text": None, "history": history,
           "guardrails_enabled": guardrails_enabled, "source": "guardrails.yaml trades_per_day",
           "basis": "entry = a leg opened today (first fill); legs carried in from an earlier day are not entries",
           "label": None}
    if not limit or entries_today is None:
        return out
    out["label"] = f"{entries_today} of {limit} entries today (advisory)"
    if entries_today >= limit:
        out["reached"] = True
        out["text"] = (f"{_ordinal(entries_today)} entry today — your advisory limit is {limit}"
                       + (f"; {history['text']}" if history else "") + ". Information only: nothing is blocked.")
    return out


LEVEL_RULE = ("One stop per position, by precedence (owner 26 Oct, T-2003): your own plan stop, else your broker GTT stop, "
              "else the rule stop (with its trail); `in_force` names the one in force and its source. The rule's own levels "
              "stay beside it for reference")
STOP_PRECEDENCE = ("USER_PLAN", "BROKER_GTT", "MIA_RULE")
STOP_SOURCE_LABEL = {"USER_PLAN": "your plan stop", "BROKER_GTT": "your broker GTT stop", "MIA_RULE": "the rule stop"}


def _gtt_level(pos: dict, label: str) -> float | None:
    """The one broker GTT trigger of ``label`` that covers the whole open quantity; two DIFFERENT covering triggers
    give no single level (code review 23 Oct #8: two equal ones, a duplicate left by a modify, are one level)."""
    broker = pos.get("broker_gtt") or {}
    triggers = (broker.get("triggers") or []) if broker.get("status") == "AVAILABLE" else []
    values = {parse_number(t.get("trigger")) for t in triggers if t.get("label") == label and t.get("covers_position")}
    values.discard(None)
    return values.pop() if len(values) == 1 else None


def stop_in_force(pos: dict) -> dict:
    """T-2003 (26 Oct: the open NIFTY 22700PE showed 133.4 on the Tracker, 89.6 as the GTT risk stop and "no plan" on
    the monitor): THE stop of an open leg, read by the Tracker (risk, day facts), the monitor and the Desk through
    ``level_sources.in_force`` / ``risk_now``. Precedence (owner): the owner's own plan stop > the broker GTT stop
    (covering the whole quantity) > core's rule stop with its trail. {stop, source, label}; all None when none exists."""
    levels = pos.get("levels") or {}
    rule = parse_number(pos.get("current_stop")) if levels.get("status") == "AVAILABLE" or levels.get("status") is None else None
    found = {"USER_PLAN": parse_number((pos.get("user_plan") or {}).get("stop")), "BROKER_GTT": _gtt_level(pos, "STOP_TRIGGER"),
             "MIA_RULE": rule}
    source = next((s for s in STOP_PRECEDENCE if found[s] is not None), None)
    return {"stop": found[source] if source else None, "source": source,
            "label": STOP_SOURCE_LABEL.get(source) if source else None}


def level_sources(pos: dict) -> dict:
    """T-1311 (owner 22 Oct: "system should keep its own sl and mine for reference"; "sl should stay unified across"):
    the ONE level block of an open leg, read by every view (Desk row, Trades, /charts, alerts). ``mia`` is the SL and
    targets (MIA_RULE: the rule or adopted-plan levels, the trailed stop as current_stop); ``yours`` is the owner's own
    broker GTT triggers and own stop with their source and time. Before, the Desk row mixed them (SL = core 4.05, T1 =
    GTT 11.00) and the Orchestrator monitor's current_stop was the risk stop (the farther of core / own / GTT stop).
    T-1529: every leg carries it, a closed one too (its core rule stop at entry and targets for the chart lines, which
    had no other source but a fallback to the raw ``levels``); a closed leg has no stop IN FORCE, so ``in_force`` is None."""
    levels = pos.get("levels") or {}
    available = levels.get("status") == "AVAILABLE"
    initial, current = (parse_number(levels.get("stop")), parse_number(pos.get("current_stop"))) if available else (None, None)
    broker = pos.get("broker_gtt") or {}
    user = pos.get("user_plan") or {}
    return {"rule": LEVEL_RULE, "in_force": None if pos.get("status") == "CLOSED" else stop_in_force(pos),
            "mia": {"source": "MIA_RULE", "status": levels.get("status"), "basis": levels.get("basis"),
                    "method": levels.get("method"), "stop": current, "initial_stop": initial,
                    "trailed": None not in (current, initial) and current != initial,
                    "stop_note": basis_words(pos.get("stop_basis")) or None,   # D-41: "stop from the idea's signal"
                    "targets": list(levels.get("targets") or []) if available else []},
            "yours": {"source": "BROKER_GTT", "gtt_status": broker.get("status"), "gtt_as_of": broker.get("as_of"),
                      "gtt_stop": _gtt_level(pos, "STOP_TRIGGER"), "gtt_target": _gtt_level(pos, "TARGET_TRIGGER"),
                      "own_stop": parse_number(user.get("stop")), "own_stop_source": "USER_PLAN" if parse_number(user.get("stop")) is not None else None}}


OWN_PLAN_SOURCE_MAX = 40   # characters of the owner's "where the idea came from" label (display only)


def _plan_exit_at(value: str, now: datetime) -> str:
    """T-1906: the owner's plan exit 'HH:MM' (IST, today) as an ISO time; inside today's trading window from
    config/session_schedule.yaml and still ahead. ValueError (422) otherwise; a day with no schedule row refuses."""
    try:
        hm = time.fromisoformat(str(value).strip())
    except ValueError:
        raise ValueError("exit time must be HH:MM (IST)") from None
    day = now.astimezone(IST).date()
    window = shared.session.load().trading_window(day)
    if window is None:
        raise ValueError(f"no trading session schedule for {day}: a plan exit time cannot be checked")
    if not window[0] <= hm.replace(second=0, microsecond=0) <= window[1]:
        raise ValueError(f"exit time must be inside today's session {window[0]:%H:%M}-{window[1]:%H:%M} IST")
    at = datetime.combine(day, hm.replace(second=0, microsecond=0), IST)
    if at <= now:
        raise ValueError(f"exit time {at:%H:%M} has already passed")
    return at.isoformat()


def _plan_source(value) -> str | None:
    """T-1906: the owner's label for where an own trade came from ("Liquide", "my own idea"); trimmed, bounded."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    if len(text) > OWN_PLAN_SOURCE_MAX:
        raise ValueError(f"source must be at most {OWN_PLAN_SOURCE_MAX} characters")
    return text or None


def own_plan(pos: dict) -> dict | None:
    """T-1906: the owner's own plan when it drives this position's alerts: a recorded stop on a leg that has no
    MarketMind idea plan behind it (levels basis not APPROVED_PLAN / ALERTED_IDEA_PLAN). A linked idea keeps its plan."""
    plan = pos.get("user_plan") or {}
    if parse_number(plan.get("stop")) is None or (pos.get("levels") or {}).get("basis") in PLAN_BASES:
        return None
    return plan


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
