"""Drive the idea engine through bars in time order (shared by live scanning and historical replay).

Each session is processed in sequence: existing ideas advance through that session's bars, new
triggers use only the previous close's context plus bars up to the trigger bar's close.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from shared.contracts.event_kinds import closes_idea
from shared.contracts.kite_names import is_index
from ideas.ideas import cash_short
from ideas.ideas.equity import daily_contexts, find_setups, find_trigger, flash_levels
from ideas.ideas.evidence import entry_evidence
from ideas.ideas.lifecycle import (Idea, close_session_equity, expiry_exit, intraday_square_off, open_idea,
                                          positional_followup, positional_followup_at_time_limit, stable_id,
                                          step_equity, step_option)
from ideas.ideas.options import (Contract, choose_contract, expiry_week_notice, find_intraday_signal,
                                        premium_levels, same_day_exit_due, sessions_to_expiry)
from ideas.ideas.rvol import profiles_for
from ideas.ideas.series import IST, Bar

import shared.session


def session_close_at(session: date) -> datetime:
    """When the day's official close of an F&O stock is known, from config/session_schedule.yaml (T-360): 15:30 before
    3 Aug 2026, 15:35 (end of the closing-auction matching) from then on. Session-close exits use that close price.
    T-2756: a past special session whose row states no such time (Muhurat 21 Oct 2025, Budget 1 Feb 2026) uses its own
    continuous end, as the pre-auction era does; a stock idea open across one aborted the whole replay."""
    schedule = shared.session.load()
    known = (schedule.official_close_known_at(session, "CM_CAS", any_day=True)   # F1: the bars' session
             or schedule.close_time(session, "CM_CAS", any_day=True))
    if known is None:
        raise ValueError(f"no session schedule row covers {session.isoformat()}")
    return datetime.combine(session, known, IST)


def fo_close_at(session: date, expiry: date | None = None, underlying: str | None = None) -> datetime:
    """T-1610: end of continuous trading of the idea's F&O contract on ``session`` (config/session_schedule.yaml: the FO
    close, 15:40 in the CAS eras). T-1546: on the expiry day of an INDEX contract the era's earlier stop applies (from
    7 Dec 2026 15:30 while F&O trades to 15:45, SEBI CAS review para 4.2.4). The same-day expiry-week exit of an
    intraday option idea uses the last 5-minute bar ending by then."""
    close = shared.session.load().contract_close_time(session, expiry, index=is_index(underlying), any_day=True)
    if close is None:
        raise ValueError(f"no session schedule row covers {session.isoformat()}")
    return datetime.combine(session, close, IST)


@dataclass(frozen=True)
class Note:
    symbol: str
    session: date
    code: str
    detail: str


def by_session(bars: list[Bar]) -> dict[date, list[Bar]]:
    grouped: dict[date, list[Bar]] = defaultdict(list)
    for bar in bars:
        grouped[bar.session].append(bar)
    return grouped


def prior_context(contexts, session: date):
    earlier = [c for c in contexts if c.session < session]
    return earlier[-1] if earlier else None


def active_at(idea: Idea, moment: datetime) -> bool:
    closing = [e for e in idea.events if closes_idea(e.type, e.detail.get("final"))]
    return idea.entry_at <= moment and not any(e.at <= moment for e in closing)


def simulate_equity(symbol: str, daily_bars: list[Bar], intraday_bars: list[Bar], bar_minutes: int,
                    sessions: list[date], params: dict, notes: list[Note] | None = None,
                    contexts=None, eligible_sessions: set[date] | None = None,
                    allow_sell: bool | None = None) -> list[Idea]:
    """``allow_sell`` (T-871): None = ideas.yaml equity.allow_sell (default False, the live Equity section is BUY only);
    the backtest passes True so bearish setups stay measured as research."""
    notes = notes if notes is not None else []
    allow_sell = cash_short.sell_offered(params) if allow_sell is None else allow_sell
    # T-876: the breakout level over the lookback of THESE params (a replay may sweep it)
    contexts = (contexts if contexts is not None
                else daily_contexts(symbol, daily_bars, lookback=params["equity"]["breakout"]["lookback_sessions"]))
    today_ctx = {c.session: c for c in contexts}
    intraday = by_session(intraday_bars)
    ideas: list[Idea] = []
    for session in sessions:
        bars, prev = intraday.get(session) or [], prior_context(contexts, session)
        if not bars or prev is None:
            continue
        cursor: dict[str, int] = {}   # T-2978: the next bar of this session each idea is stepped from
        square_off: datetime | None = None   # T-514: today's cash-short square-off, resolved once when needed

        def short_term_free(idea: Idea) -> bool:
            return not any(o is not idea and o.status == "ACTIVE" and o.horizon == "SHORT_TERM" for o in ideas)

        def advance(upto: int) -> None:
            """T-2978: step every idea through this session's bars before index ``upto``, each from its own cursor, so
            a new trigger is checked against what was still open at its bar close (live and backtest share this)."""
            nonlocal square_off
            k = 0
            while k < len(ideas):   # a follow-up appended below is stepped from the bar after it opened
                idea = ideas[k]
                k += 1
                is_short = idea.horizon == cash_short.HORIZON and idea.status == "ACTIVE"
                if is_short and idea.opened_session < session:
                    # T-514: a cash short must never be carried; one still open from an earlier session (missing
                    # data) is flagged CARRIED_CASH_SHORT and closed at this session's first price
                    intraday_square_off(idea, bars[0].open, bars[0].ts, carried=True)
                    continue
                if is_short:
                    square_off = square_off or cash_short.square_off_at(session, params)
                start = cursor.get(idea.idea_id, 0)
                cursor[idea.idea_id] = max(start, upto)
                for j in range(start, upto):
                    bar = bars[j]
                    if idea.status != "ACTIVE":
                        break
                    if is_short and bar.ts + timedelta(minutes=bar_minutes) > square_off:
                        break   # T-514: bars after the square-off never move a cash short
                    free = short_term_free(idea)
                    events = step_equity(idea, bar, bar_minutes, prev, params, can_convert=free)
                    if events and events[-1].type == "STOP_HIT" and free:
                        follow = positional_followup(idea, bar, bar_minutes, prev, params)
                        if _add_followup(ideas, follow):
                            cursor[follow.idea_id] = j + 1

        candidates: list[tuple] = []
        if eligible_sessions is None or session in eligible_sessions:
          for setup in find_setups(prev, params):
            if setup.side == "SELL" and not allow_sell:   # T-871: never offered (the setup still feeds the scan)
                notes.append(Note(symbol, session, cash_short.SELL_NOT_OFFERED,
                                  f"SELL {setup.family} trigger {getattr(setup, 'trigger', None)}: the Equity section is BUY only"))
                continue
            result = find_trigger(setup, bars, params, bar_minutes)
            if isinstance(result, str):
                notes.append(Note(symbol, session, result, f"{setup.side} {setup.family} trigger {setup.trigger}"))
                continue
            if result is not None:
                candidates.append((bars.index(result.bar), setup, result))
        # T-2978: triggers in bar order (stable: setup order on the same bar); every idea is stepped to the trigger
        # bar's close first, so a FLASH idea closed at 10:00 no longer blocks an 11:00 trigger, and one still open does
        candidates.sort(key=lambda c: c[0])
        for index, setup, result in candidates:
            advance(index + 1)
            if any(i.status == "ACTIVE" and i.horizon in ("FLASH", cash_short.HORIZON) for i in ideas):
                continue
            entry_at = result.bar.ts + timedelta(minutes=bar_minutes)
            short = cash_short.is_cash_short("EQUITY", setup.side)
            if short:
                # T-514: a stock SELL is a cash short, INTRADAY only; no entry at or after its square-off bar
                try:
                    square_off = square_off or cash_short.square_off_at(session, params)
                except ValueError as exc:   # T-1642: square-off unknown (special session): no cash short (fail closed)
                    notes.append(Note(symbol, session, "CASH_SHORT_SQUARE_OFF_UNKNOWN", f"SELL {setup.family}: {exc}"))
                    continue
                if entry_at + timedelta(minutes=bar_minutes) > square_off:   # no full bar left before the square-off
                    notes.append(Note(symbol, session, "CASH_SHORT_PAST_SQUARE_OFF",
                                      f"SELL {setup.family} entry {entry_at.isoformat()} leaves no full bar before "
                                      f"the square-off {square_off.isoformat()}"))
                    continue
            target, stop = flash_levels(setup.side, result.entry, prev, params)
            reasons = list(setup.reasons)
            if result.volume_pace is not None:
                reasons.append(f"session volume pace {result.volume_pace:.1f}x normal at trigger")
            moved = None
            if result.level is not None:   # T-361 (H-003): the price at alert time and how far it is past the trigger
                moved = round((result.entry - result.level) * (1 if setup.side == "BUY" else -1), 2)
                reasons.append(f"entry = close of the trigger bar {result.entry:,.2f}; trigger level {result.level:,.2f};"
                               f" moved {moved:+,.2f} ({moved / result.level * 100:+.2f}%,"
                               f" {moved / prev.atr if prev.atr else 0.0:+.2f} ATR) since the trigger")
            idea = open_idea(idea_id=stable_id("EQUITY", symbol, setup.side, setup.family, session), kind="EQUITY",
                             symbol=symbol, side=setup.side, family=setup.family,
                             horizon=cash_short.HORIZON if short else "FLASH",
                             entry=result.entry, entry_at=entry_at, stop=stop,
                             targets=[target], reasons=reasons, opened_session=session, score=setup.score,
                             score_parts=dict(getattr(setup, "score_parts", None) or {}))
            if short:
                idea.reasons.append(f"intraday cash short: square off by {square_off.strftime('%H:%M')} IST the same "
                                    "session; never carried overnight (SEBI 5 Jan 2024: no naked short selling, "
                                    "delivery due at settlement)")
                idea.events[0].detail.update(square_off_at=square_off.isoformat(), reasons=list(idea.reasons),
                                             short_rule=dict(cash_short.SOURCE))
            idea.events[0].detail["evidence"] = entry_evidence(entry=result.entry, stop=stop, targets=[target],
                                                               lot_size=None, underlying_price=result.entry)
            if result.level is not None:
                idea.events[0].detail.update(trigger_level=result.level, moved_since_trigger=moved)
            ideas.append(idea)
            cursor[idea.idea_id] = index + 1
        advance(len(bars))
        for idea in ideas:   # T-514: a cash short still open is squared off at its square-off bar
            if idea.horizon == cash_short.HORIZON and idea.status == "ACTIVE" and idea.opened_session == session:
                square_off = square_off or cash_short.square_off_at(session, params)
                slot = _square_off_bar(bars, bar_minutes, square_off)
                if slot is not None and slot.ts + timedelta(minutes=bar_minutes) >= idea.entry_at:
                    intraday_square_off(idea, slot.close, slot.ts + timedelta(minutes=bar_minutes),
                                        square_off_at=square_off)
        if session in today_ctx:
            for idea in list(ideas):   # a time-limit follow-up opens at this close and is stepped from the next session
                free = short_term_free(idea)
                events = close_session_equity(idea, today_ctx[session], session_close_at(session), params,
                                              can_convert=free)
                if events and events[-1].type == "TIME_EXIT" and free:
                    _add_followup(ideas, positional_followup_at_time_limit(
                        idea, today_ctx[session], session_close_at(session), params))
    return ideas


def _square_off_bar(bars: list[Bar], minutes: int, square_off: datetime) -> Bar | None:
    """T-514: the bar whose close is the cash-short square-off price: the last bar ending at or before the square-off
    time, once it is known (its end is the final slot before the square-off, or a later bar already exists). None
    while the session has not reached it (live pass mid-session)."""
    step = timedelta(minutes=minutes)
    eligible = [b for b in bars if b.ts + step <= square_off]
    if not eligible:
        return None
    last = eligible[-1]
    if last.ts + 2 * step > square_off or len(eligible) < len(bars):
        return last
    return None


def _add_followup(ideas: list[Idea], follow: Idea | None) -> bool:
    """Append a positional follow-up (with its entry evidence) unless it is absent or already present."""
    if follow is None or any(i.idea_id == follow.idea_id for i in ideas):
        return False
    follow.events[0].detail["evidence"] = entry_evidence(entry=follow.entry, stop=follow.stop,
                                                         targets=list(follow.targets), lot_size=None,
                                                         underlying_price=follow.entry)
    ideas.append(follow)
    return True


def contract_payload(contract: Contract) -> dict:
    strike = int(contract.strike) if contract.strike == int(contract.strike) else contract.strike
    return {"tradingsymbol": contract.tradingsymbol, "instrument_token": contract.instrument_token,
            "underlying": contract.underlying, "expiry": contract.expiry.isoformat(),
            "expiry_display": contract.expiry.strftime("%d %b %Y"), "strike": contract.strike,
            "strike_display": str(strike), "option_type": contract.option_type, "lot_size": contract.lot_size,
            "exchange": contract.kite_exchange, "label": contract.label, "display_name": contract.label,
            # T-1614: the contract's own tick (Kite instrument master; None = unknown), the sizing slippage floor
            "tick_size": contract.tick_size}


def simulate_options(symbol: str, daily_bars: list[Bar], underlying_5m: list[Bar], sessions: list[date],
                     contracts: list[Contract] | dict[date, list[Contract]], option_bars: dict[int, list[Bar]], params: dict,
                     notes: list[Note] | None = None, contexts=None) -> list[Idea]:
    notes = notes if notes is not None else []
    contexts = contexts if contexts is not None else daily_contexts(symbol, daily_bars)
    underlying = by_session(underlying_5m)
    # T-876: time-of-day relative volume from the earlier sessions of the same 5m series (no extra data); T-1753: one
    # grouping of the series for every session of the run
    profiles = profiles_for(underlying_5m, sessions, params)
    ideas: list[Idea] = []
    # T-1610: ideas due for the same-day expiry-week exit whose F&O-close bar was not seen in their session (a live pass
    # before the close, or a thin contract with no trade in the last slot): the last bar before that close, used once a
    # LATER session is simulated (the earlier session is then over). Live never has a later session mid-day.
    unclosed: dict[str, Bar] = {}

    def advance(idea: Idea, session: date, after: datetime) -> None:
        series = [b for b in option_bars.get(idea.contract["instrument_token"], []) if b.session == session
                  and b.ts >= after]
        # T-1610 (was options.exit_days_before_expiry 7 calendar days, closed at the latest bar: at once in a live pass
        # on a current-month idea): in the expiry week (E-4 on) the idea is not carried; it exits at this F&O close
        expiry = date.fromisoformat(idea.contract["expiry"])
        due = same_day_exit_due(session, expiry)
        close = fo_close_at(session, expiry, idea.contract.get("underlying") or idea.symbol) if due else None
        spot = {b.ts: b for b in underlying.get(session) or []}
        for bar in series:
            if idea.status != "ACTIVE":
                return
            if close is not None and bar.ts + timedelta(minutes=5) > close:
                break
            step_option(idea, bar, 5, params, spot.get(bar.ts))
        if idea.status != "ACTIVE" or close is None:
            return
        final = _square_off_bar(series, 5, close)
        if final is not None:
            unclosed.pop(idea.idea_id, None)
            expiry_exit(idea, final, 5)
            return
        before = [b for b in series if b.ts + timedelta(minutes=5) <= close]
        if before:
            unclosed[idea.idea_id] = before[-1]

    for session in sessions:
        for idea in ideas:
            if idea.status == "ACTIVE" and idea.idea_id in unclosed and idea.opened_session < session:
                expiry_exit(idea, unclosed.pop(idea.idea_id), 5)   # its session ended without an F&O-close bar
            if idea.status == "ACTIVE" and idea.opened_session < session:
                advance(idea, session, datetime.combine(session, time(0, 0), IST))
        bars, prev = underlying.get(session) or [], prior_context(contexts, session)
        if not bars or prev is None:
            continue
        session_contracts = contracts.get(session, []) if isinstance(contracts, dict) else contracts
        profile = profiles[session]
        if profile is None:
            notes.append(Note(symbol, session, "RELATIVE_VOLUME_UNAVAILABLE",
                              "not enough earlier sessions of 5m volume for a time-of-day profile: no intraday signal"))
            continue
        signal = find_intraday_signal(prev, bars, params, profile=profile)
        if signal is None:
            continue
        at = signal.confirmed_at
        if any(active_at(i, at) for i in ideas):
            notes.append(Note(symbol, session, "ACTIVE_IDEA_EXISTS", f"{signal.side} signal at {at.isoformat()}"))
            continue
        contract = choose_contract(session_contracts, signal.spot, signal.side, session, params)
        if contract is None:
            notes.append(Note(symbol, session, "NO_ELIGIBLE_CONTRACT", f"{signal.side} spot {signal.spot}"))
            continue
        series = option_bars.get(contract.instrument_token)
        if not series:
            notes.append(Note(symbol, session, "OPTION_HISTORY_MISSING", contract.tradingsymbol))
            continue
        known = [b for b in series if b.ts + timedelta(minutes=5) <= at]
        if not known or at - (known[-1].ts + timedelta(minutes=5)) > timedelta(minutes=15):
            notes.append(Note(symbol, session, "STALE_OPTION_PREMIUM", contract.tradingsymbol))
            continue
        levels = premium_levels(known[-1].close, signal.spot, signal.invalidation, contract, at, params)
        if levels is None:
            notes.append(Note(symbol, session, "PREMIUM_LEVELS_UNAVAILABLE", contract.tradingsymbol))
            continue
        family = "INTRADAY_BREAKDOWN" if signal.side == "PE" else "INTRADAY_BREAKOUT"
        expiry_line = ([expiry_week_notice(sessions_to_expiry(session, contract.expiry))]
                       if same_day_exit_due(session, contract.expiry) else [])   # T-1610: says the same-day exit
        idea = open_idea(idea_id=stable_id("OPTION", symbol, signal.side, session), kind="OPTION", symbol=symbol,
                         side="BUY", family=family, horizon="OPTION", entry=levels.entry, entry_at=at,
                         stop=levels.stop, targets=list(levels.targets),
                         reasons=list(signal.reasons) + [f"IV {levels.implied_vol * 100:.0f}%, delta {levels.delta}"]
                         + expiry_line,
                         opened_session=session, contract=contract_payload(contract),
                         underlying_invalidation=signal.invalidation)
        idea.events[0].detail["evidence"] = entry_evidence(entry=levels.entry, stop=levels.stop,
                                                           targets=list(levels.targets), lot_size=contract.lot_size,
                                                           underlying_price=signal.spot)
        ideas.append(idea)
        advance(idea, session, at)
    return ideas
