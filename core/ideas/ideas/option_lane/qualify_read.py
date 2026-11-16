"""The options lane's qualification reads (split out of runner.py to keep each lane module small): NIFTY's 5-minute
bars asked for by count for the regime router, and each trigger's qualification (qualify.judge) on its underlying's
closed 15-minute history and today's 1-minute bars, read once per underlying. Bars that cannot be read fail closed."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import check, expansion_read, qualify, shock
from ideas.ideas.option_lane.watch import INDEX_EXPANSION, SHOCK
from ideas.ideas.option_lane.types import LaneDeps

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
SCENARIO_OFF = "scenario_off"   # a baseline trigger whose scenario (B1 / R) the owner switched off (record.LOG_ONLY_CHECKS)
# Review A F-2 (P0, 17 Nov 2026): bars WE could not read are our own failure (check.DATA), never "did not qualify" or an
# unknown regime: the trigger is tried again on a later close (fire.RETRIED_AFTER)
NIFTY_UNREAD = "Not alerted yet: could not read NIFTY's 5-minute bars; tried again on a later close"
BARS_UNREAD = "Not alerted yet: could not read the underlying's bars; tried again on a later close"


def _unread(words: str, facts: dict) -> qualify.Qualification:
    return qualify.Qualification(False, 0.0, words, {**facts, "agree": 0, "passed": False, "refusal": words},
                                 check.DATA)


REGIME_MAX_SESSIONS = 30    # the walk-back bound of the regime's bars (a read bound, not a trading value)
SESSION_FIVE_MINUTE_BARS = 75   # a full CM session's 5-minute bars: only the first guess of how far back to ask


SHOCK_RULE = ("F&O breakout/breakdown: the shock rule (range and volume expansion through a level, close near the "
              "extreme, weaker / stronger than NIFTY); NIFTY's regime a label only")


def shock_qualified(t, regime: str | None, inputs: dict | None, qcfg: dict) -> qualify.Qualification:
    """T-3704: a shock (option_lane/shock.py) is qualified by its own trigger rule, already met when it was found:
    range and volume expansion, the close near the candle's extreme and the stock's move against NIFTY's. It is never
    refused for NIFTY's regime (an unknown one too), for "NIFTY agrees" or for a lagging 15-minute ADX / average: a
    stock breaking down while NIFTY is flat or rising is exactly the event. The regime is kept as a label (the alert's
    "against the market" line, fire_context) and every number of the shock is in the facts."""
    facts = dict((t.signal or {}).get("shock") or {})
    return qualify.Qualification(
        True, shock.QUALIFIED_SCORE, f"Qualified: {(t.signal or {}).get('words') or SHOCK_RULE}",
        {"regime": regime, "classifier_inputs": inputs, "version": qcfg.get("version"), "rule": SHOCK_RULE,
         "agree": None, "passed": True, "shock": facts})


async def nifty_regime_bars(deps: LaneDeps, nifty: int, day: date, at: datetime, bars: int) -> list:
    """NIFTY's 5-minute bars asked for BY COUNT (owner 10 Nov 2026: "the same 260 closed 5-minute NIFTY bars as replay
    ... request bars by count, exclude the forming candle"): from the open of the session ``k`` trading sessions before
    ``day`` (shared.session: weekends, holidays and special sessions counted as the exchange does), ``k`` starting at
    the sessions ``bars`` needs plus one and doubled until ``bars`` of them are CLOSED by ``at`` (the earliest trigger
    close), at most REGIME_MAX_SESSIONS. The classifier then reads exactly the last ``bars`` closed ones
    (qualify.regime_of); fewer after the bound = unknown, refused. A stable ``k`` keeps one cached series a day."""
    k = -(-bars // SESSION_FIVE_MINUTE_BARS) + 1
    schedule = getattr(deps, "schedule", None)   # the caller's loaded schedule (None: shared.session loads it)
    while True:
        got = await deps.bars(nifty, "5m", shared.session.fetch_start(
            shared.session.oldest_kept_session(day, k, schedule=schedule), schedule=schedule))
        if k >= REGIME_MAX_SESSIONS or qualify.closed_bars(got or [], at) >= bars:
            return got or []
        k = min(REGIME_MAX_SESSIONS, 2 * k)


async def qualify_triggers(deps: LaneDeps, triggers: list, day: date, qcfg: dict, book=None) -> dict:
    """{trigger id: qualify.Qualification} on each underlying's closed 15-minute history (``warm_days``) and today's
    1-minute bars, read once per underlying. Bars that cannot be read fail closed (not qualified, said why)."""
    token_of = {}
    for t in triggers:
        token = (t.signal or {}).get("token") or deps.index_tokens.get(t.root) or deps.tokens.get(t.root)
        token_of[t.trigger_id] = int(token) if token is not None else None
    nifty = deps.index_tokens.get("NIFTY")   # the market component's index and the router's classifier input
    tokens = sorted({tok for tok in [*token_of.values(), nifty] if tok is not None})
    warm_from = shared.session.fetch_start(day - timedelta(days=int(qcfg["warm_days"])), schedule=deps.schedule)
    today = shared.session.fetch_start(day, schedule=deps.schedule)
    routing = qcfg.get("by_regime") is not None and bool(triggers)
    closes = {t.bar_close_at for t in triggers}   # a retried trigger keeps its first candle: its own close's regime
    five = [nifty_regime_bars(deps, nifty, day, min(closes), int(qcfg["regime_bars"]))] \
        if routing and nifty is not None else []
    got = await asyncio.gather(*(deps.bars(tok, "15m", warm_from) for tok in tokens),
                               *(deps.bars(tok, "1m", today) for tok in tokens), *five, return_exceptions=True)
    series = {}
    for i, tok in enumerate(tokens):
        warm, minutes = got[i], got[len(tokens) + i]
        if isinstance(warm, BaseException) or isinstance(minutes, BaseException):
            _log.warning("option_lane_qualify_bars_unreadable token=%s", tok)
            continue
        series[tok] = my_strategies.series_of(warm or [], minutes or [], day, deps.schedule)
    market = series.get(nifty) if nifty is not None else None
    regimes: dict = {}
    nifty_unread = False
    if routing:   # classified once per candle close, on NIFTY's 5-minute bars closed by that close
        five_bars = got[-1] if five else None
        if five_bars is None or isinstance(five_bars, BaseException):
            _log.warning("option_lane_regime_bars_unreadable token=%s", nifty)
            nifty_unread = isinstance(five_bars, BaseException)
            regimes = {c: ("unknown", {"why": "NIFTY 5-minute bars could not be read"}) for c in closes}
        else:
            regimes = {c: qualify.regime_of(five_bars, c, int(qcfg["regime_bars"])) for c in closes}
            for c, (label, facts) in regimes.items():
                if facts.get("closed_bars") is not None:
                    _log.warning("option_lane_regime_too_few_bars close=%s closed_bars=%s needed=%s",
                                 c.isoformat(), facts["closed_bars"], facts.get("needed"))
    out = {}
    for t in triggers:
        r, i = regimes.get(t.bar_close_at, (None, None))
        if getattr(t, "source", None) == SHOCK:   # T-3704: its own rule, never NIFTY's regime (relative weakness is the point)
            out[t.trigger_id] = shock_qualified(t, r, i, qcfg)
            continue
        if getattr(t, "source", None) == INDEX_EXPANSION:   # owner 16 Nov 2026: its own rule and trend, never NIFTY's
            out[t.trigger_id] = expansion_read.qualified(t, r, qcfg)
            continue
        if nifty_unread:
            out[t.trigger_id] = _unread(NIFTY_UNREAD, {"regime": r, "classifier_inputs": i})
            continue
        rule, routed = qualify.route(qcfg, r, i)
        if rule is None:
            out[t.trigger_id] = qualify.refused_by_regime(r, routed)
            continue
        entry = book.baseline_for(r) if book is not None else None
        if entry is not None and not entry.enabled:   # the owner switched the baseline scenario (B1 / R) off
            why = f"{entry.scenario_id} ({entry.name}) is switched off"
            out[t.trigger_id] = qualify.Qualification(False, 0.0, f"Not alerted: {why}",
                                                      {**routed, "agree": 0, "passed": False, "refusal": why,
                                                       "scenario": entry.scenario_id}, SCENARIO_OFF)
            continue
        bars = series.get(token_of[t.trigger_id])
        if not bars:
            out[t.trigger_id] = _unread(BARS_UNREAD, routed)
            continue
        tok = token_of[t.trigger_id]   # T-3594: an opening range on a provisional first bar says so
        fb = deps.first_bar(tok, day) if deps.first_bar is not None and tok is not None else None
        out[t.trigger_id] = qualify.judge(t, bars, rule, market, routed, first_bar=fb)
    return out
