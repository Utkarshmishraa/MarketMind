"""The lane's reads for its index expansion source (option_lane/expansion.py; split out of runner.py as shock_read.py):
the settings, failing closed; the roots it judges (an index without a recorded option chain is skipped with a plain
reason, logged once a session); each judged index's bars (today's 1-minute, earlier sessions' 5-minute for the
time-of-day baseline, closed 15-minute for its own trend) read through the lane's own bar path; and its qualification
(its own rule, never NIFTY's regime)."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import expansion, fire, qualify
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.kite_names import INDEX_SPOT_NAMES

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
_SKIPPED_SAID: set = set()   # (session, root): each skipped index said once a session, not on every close
_READ_OK: set = set()        # (session, root): an index whose bars were read at least once this session
_UNREAD_SAID: set = set()    # (session, root): an index whose bars were never readable, said once a session (T-4246)
RULE = ("Index breakout/breakdown: a range expansion for this time of day through the session, opening-range or "
        "recent-swing level, judged on the index's own trend; NIFTY's regime not used")


def settings(params: dict) -> dict | None:
    """option_lane.index_expansion (expansion.settings); an invalid block is logged and the source does nothing (fails
    closed): the rest of the lane is never stopped by it."""
    try:
        return expansion.settings(params)
    except expansion.ExpansionConfigError as exc:
        _log.warning("option_lane_index_expansion_invalid error=%s", exc)
        return None


def roots(deps: LaneDeps, day: date, index_roots: tuple) -> tuple[dict[str, int], dict[str, str]]:
    """({root: spot token} judged, {root: why skipped}) over every index root of kite_names (INDEX_SPOT_NAMES)."""
    listed = fire.listed_roots(deps.contracts, day)
    judged, skipped = {}, {}
    for root in INDEX_SPOT_NAMES:
        if root not in index_roots:
            skipped[root] = "no recorded option chain (not in option_lane.index_roots)"
        elif root not in deps.index_tokens:
            skipped[root] = "no index spot token in the catalogue"
        elif root not in listed:
            skipped[root] = "no listed option contract for today"
        else:
            judged[root] = int(deps.index_tokens[root])
    return judged, skipped


def _due(at: datetime, opened: datetime) -> bool:
    """A new 5-minute candle can be final only in the first minutes after its grid close (fire.closed_candles: its last
    minute held, or SETTLE_GRACE after it): the bars are read on those closes only, not on all five."""
    return int((at - opened).total_seconds() // 60) % int(expansion.CANDLE.total_seconds() // 60) <= 2


async def lane_triggers(deps: LaneDeps, xcfg: dict | None, index_roots: tuple, day: date, at: datetime, win,
                        done: dict, others: list = (), waiting: set = frozenset()) -> list:
    """This close's index expansion triggers of every judged index (expansion.triggers); [] when switched off
    (``xcfg`` None). A trigger on the same index, side and candle as a level row of this close (``others``) stays the
    row's; none while one of the same index and side waits on its price read (``waiting``, as the runner's other
    retried sources), unless it is that one."""
    if xcfg is None:
        return []
    rowed = {(t.root, t.side, t.bar_close_at) for t in others}
    return [t for t in await _triggers(deps, xcfg, index_roots, day, at, win, done)
            if (t.root, t.side, t.bar_close_at) not in rowed
            and (t.trigger_id in deps.pending or (t.root, t.side, t.source) not in waiting)]


def _unreadable(day: date, root: str) -> None:
    """T-4246: an index whose bars could not be read. One whose bars were read earlier this session lost a read that
    worked (a real fault): a warning every time. One whose bars have never been readable this session (an index with no
    recorded bars, such as NIFTY Next 50's) is said once a session and then left quiet, instead of a warning every
    2-3 minutes: it waits for a later close either way."""
    if (day, root) in _READ_OK:
        _log.warning("option_lane_index_expansion_bars_unreadable root=%s", root)
        return
    if (day, root) in _UNREAD_SAID:
        return
    if len(_UNREAD_SAID) > 1000:
        _UNREAD_SAID.clear()
    _UNREAD_SAID.add((day, root))
    _log.info("option_lane_index_expansion_skipped root=%s reason=no bars could be read for it this session", root)


async def _triggers(deps: LaneDeps, xcfg: dict, index_roots: tuple, day: date, at: datetime, win, done: dict) -> list:
    judged, skipped = roots(deps, day, tuple(index_roots))
    for root, why in skipped.items():
        if (day, root) not in _SKIPPED_SAID:
            if len(_SKIPPED_SAID) > 1000:
                _SKIPPED_SAID.clear()
            _SKIPPED_SAID.add((day, root))
            _log.info("option_lane_index_expansion_skipped root=%s reason=%s", root, why)
    pending = any(t.source == expansion.INDEX_EXPANSION for t in deps.pending.values())
    if not judged or not (_due(at, win.opened) or pending):
        return []
    schedule = deps.schedule
    base_from = shared.session.fetch_start(
        shared.session.oldest_kept_session(day, int(xcfg["baseline_sessions"]), schedule=schedule), schedule=schedule)
    warm_from = shared.session.fetch_start(day - timedelta(days=int(xcfg["trend_warm_days"])), schedule=schedule)
    names = sorted(judged)
    got = await asyncio.gather(*(deps.bars(judged[r], "1m", win.opened) for r in names),
                               *(deps.bars(judged[r], "5m", base_from) for r in names),
                               *(deps.bars(judged[r], "15m", warm_from) for r in names), return_exceptions=True)
    out = []
    n = len(names)
    for i, root in enumerate(names):
        minutes, five, fifteen = got[i], got[n + i], got[2 * n + i]
        if any(isinstance(x, BaseException) for x in (minutes, five, fifteen)):   # this index waits for a later close
            _unreadable(day, root)
            continue
        _READ_OK.add((day, root))
        today = [b for b in minutes or [] if b.ts >= win.opened]
        candles = fire.closed_candles(today, int(xcfg["candle_minutes"]), win.opened, at, [])
        if len(candles) < 2:
            continue
        base = expansion.baseline(five or [], day, xcfg, schedule)
        series = my_strategies.series_of(fifteen or [], today, day, schedule)
        found = expansion.hits(root, judged[root], candles, base, _trend_reader(root, series, xcfg), win.opened, xcfg)
        out += expansion.triggers(found, candles, done, day, at, win, xcfg)
    return out


def _trend_reader(root: str, series: list, xcfg: dict):
    from shared.contracts import setup_evaluator as af
    memo: dict = {}

    def trend_at(close_at: datetime) -> dict:
        view = af.KnownBars(root, series, close_at, memo)
        candles = view.candles(int(xcfg["trend_minutes"]))
        key = (len(candles), candles[-1].ts if candles else None)
        if key not in memo:
            memo[key] = expansion.own_trend(candles, xcfg)
        return memo[key]
    return trend_at


def qualified(t, nifty_regime: str | None, qcfg: dict) -> qualify.Qualification:
    """Its own rule (expansion.hits: range for the time of day, a level broken, the index's own trend) is its
    qualification, met when it was found: never refused for NIFTY's regime, for "NIFTY agrees" or a 15-minute ADX
    vote. ``regime`` is left empty so no NIFTY "against the market" label is put on another index; NIFTY's regime is
    kept as ``nifty_regime`` and the index's own trend in the facts."""
    facts = dict((t.signal or {}).get("expansion") or {})
    return qualify.Qualification(
        True, expansion.QUALIFIED_SCORE, f"Qualified: {(t.signal or {}).get('words') or RULE}",
        {"regime": None, "nifty_regime": nifty_regime, "own_trend": facts.get("own_trend"), "version": qcfg.get("version"),
         "rule": RULE, "agree": None, "passed": True, "expansion": facts})
