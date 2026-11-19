"""T-3842 (owner 17 Nov 2026, live: "how come midcap is still waiting as ready and bullish when market is falling"): a
sent options-lane alert's OWN signal, re-checked on closed candles of its underlying.

Before this, a lane row was judged again on every Desk pass only on its option's live quote (desk_action._lane_live:
quote OK, premium between stop and T1, the chase check, the entry window). What made the signal (the level it broke,
the moving-average relation) was never read again after it fired, so a card could read "Ready" for an hour while its
own reason had gone.

Each signal kind defines "still holds" ONCE, in its own module, as a list of points on closed candles after the signal's
candle ({at, gap, ref, words}: ``gap`` side-signed, > 0 = the signal holds on that candle):

* ``LEVEL`` (a list, index, scanner, shock or index-expansion row: it fired on a close beyond ``level``):
  fire.level_points, on the lane's own closed candles of that source;
* ``EMA`` (a My strategy with an intraday average, EMA or DEMA fast/slow): my_strategies.signal_points, the evaluator's
  own candles and averages.

T-3842 reopened (live 19 Nov 2026: 'Buy NIFTY 1st w DEC 25100 PE' said "Cancelled if NIFTY above 25,141.80"; NIFTY
closed its minutes above that from 09:38 and the card read Ready until 09:41, the reason came at 09:45, after two
5-minute candles): a level row's card names the level as what cancels it, so the level is also read on every closed
1-MINUTE candle (``cancel``: fire.level_points on 1-minute candles, the lane's own refresh step). The first closed
minute back through it fails the signal (CANCEL_CLOSES: the card's own words, not a tuned count); it holds again only
on a closed minute ``ready_margin_pct`` clear of the level (the same no-flap margin). The candle rule below still
applies on top (it can only keep a signal failed longer).

``walk`` is the one hysteresis rule over those points (the T-3702 spread pattern): the signal fails after
``exit_closes`` closed candles in a row with gap <= 0, and holds again only on a closed candle with the gap above
``ready_margin_pct`` % of its reference (the level, or the slow average), so it never flaps at the boundary.
config/ideas.yaml ``option_lane.signal_recheck``, UNCALIBRATED.

The live lane (option_lane.live.LiveLane, after each close's decisions) refreshes every sent alert of the session at
each 1-minute close (``refresh``) into ``HOLDS``; the Desk's one rule (desk_action.lane_verdict) reads it with ``desk_check``. A
failed signal is a WATCH row with the reason and numbers (group ``signal_failed``): the alert lifecycle
(alerts/lifecycle.step) turns the sent alert "No longer takeable since HH:MM: ..." as a silent linked update, and a
later re-qualification is its T-3554 "Ready again" episode, unchanged. Fails closed: a re-check that could not run
(bars unreadable, settings invalid, the setup gone) or that stopped (no refresh for ``STALE_AFTER_S``) is a data row
(group ``signal_unchecked``: DATA_UNAVAILABLE, never Ready). Decision support only: nothing here approves, sizes or
orders anything.

T-4064 (live 17 Nov 2026: an ideas restart at 19:32 IST logged "Option lane signal recheck changed: APOLLOHOSP CE now no
longer holds ... closed 8,781.50 at 14:30"): HOLDS lived only in memory, so a restart re-derived every sent alert's
state hours after the close and announced a 14:30 change at night. Now the re-check runs only while the lane works
(fire.resting: from the pre-open to the F&O close's last final candle); after that the last re-check is final for the
session (``rests_from`` on the run entry: desk_check never calls it stale, so nothing ends, changes or re-sounds an
alert after the close). HOLDS is kept on disk beside the ideas database (ideas.kept_on_disk, ``KEPT_NAME``) after every
refresh and read back when the service starts, so a restart serves the session's last re-checks and a state that did
not change is never announced again.
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import date, datetime, timedelta

from ideas.clock import IST, ist_hhmm

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

LEVEL, EMA = "level_breakout", "ema_cross"   # the signal kinds (each one's points live in its own module)
KINDS = (LEVEL, EMA)
HOLDS_STATE, FAILED, UNKNOWN, NONE = "HOLDS", "FAILED", "UNKNOWN", "NONE"   # NONE: this signal has no re-check defined
FAILED_GROUP, UNCHECKED_GROUP = "signal_failed", "signal_unchecked"   # desk_action why groups (UNCHECKED: a data group)
MY_STRATEGY = "my_strategy"   # = fire.MY_STRATEGY (the lane source of a My strategy signal)
# Plumbing, no trading value: the lane refreshes every 1-minute close, so a sent alert whose re-check is older than
# this (or a new alert with none after this long) is not being re-checked: a data row, never Ready (fails closed)
STALE_AFTER_S = 180.0
_RANGES = {"exit_closes": (1, 10), "ready_margin_pct": (0, 5)}
# T-3842 reopened: the card says "Cancelled if <underlying> above / below <level>": the first closed minute through the
# level is that, in the lane's own 1-minute step (what the card states, not tuned values)
CANCEL_MINUTES, CANCEL_CLOSES = 1, 1

# idea_id -> {session, kind, state, reason, since, checked_at, judged_to}: the live lane's last re-check of each sent
# alert of the session (one process: the lane and the Desk passes run in the ideas service)
HOLDS: dict[str, dict] = {}
RUN_KEY = ""   # HOLDS[RUN_KEY]: {session, checked_at, rests_from} of the live lane's last refresh (never an idea id)
# T-4064: HOLDS on disk (ideas.kept_on_disk, one JSON file beside the ideas database). The format tag stands in for the
# code build, so a deploy keeps the session's re-checks; a change of the entry's shape changes this tag
KEPT_NAME, KEPT_FORMAT = "option_lane_signal_recheck", "signal-recheck/1"


class SignalRecheckError(ValueError):
    """config/ideas.yaml ``option_lane.signal_recheck`` is missing or invalid."""


def settings(params: dict) -> dict:
    """{kind: {exit_closes, ready_margin_pct}} from ideas.yaml option_lane.signal_recheck; every value required and in
    range (no code defaults: an invalid block leaves every sent alert unchecked, a data row). Raises SignalRecheckError."""
    block = ((params or {}).get("option_lane") or {}).get("signal_recheck")
    if not isinstance(block, dict):
        raise SignalRecheckError("option_lane signal_recheck could not be read")
    out: dict = {}
    for kind in KINDS:
        one = block.get(kind)
        if not isinstance(one, dict):
            raise SignalRecheckError(f"option_lane signal_recheck {kind}: a block of exit_closes and ready_margin_pct")
        got = {}
        for key, (low, high) in _RANGES.items():
            value = one.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                    or not low <= value <= high:
                raise SignalRecheckError(f"option_lane signal_recheck {kind}.{key}: a number from {low} to {high}")
            got[key] = value
        if got["exit_closes"] != int(got["exit_closes"]):
            raise SignalRecheckError(f"option_lane signal_recheck {kind}.exit_closes: a whole number")
        got["exit_closes"] = int(got["exit_closes"])
        out[kind] = got
    return out


def walk(points: list[dict], exit_closes: int, ready_margin_pct: float) -> dict:
    """The one hysteresis rule over a signal's closed-candle points after its own candle, oldest first. Holding, it
    fails on the ``exit_closes``-th candle in a row with gap <= 0; failed, it holds again on a candle whose gap is above
    ``ready_margin_pct`` % of that candle's reference. {holds, failed: the point it failed on (None while it holds),
    reason, judged_to: the last candle's close (None: no candle yet)}. Pure."""
    holds, run, failed = True, 0, None
    for p in points:
        if holds:
            run = run + 1 if p["gap"] <= 0 else 0
            if run >= exit_closes:
                holds, failed = False, p
        elif p["gap"] > ready_margin_pct / 100.0 * abs(p["ref"]):
            holds, run, failed = True, 0, None
    reason = ""
    if failed is not None:
        reason = failed["words"] if exit_closes == 1 else f"{failed['words']} ({exit_closes} candles in a row)"
    return {"holds": holds, "failed": failed, "reason": reason, "judged_to": points[-1]["at"] if points else None}


def sent_rows(store, session: str) -> list[dict]:
    """The session's lane alerts whose own signal the lane re-checks (record.StoreRecorder.signal_rows), oldest first:
    {idea_id, source, family, symbol, side, level, bar_close_at}. As record.alerts_of: one held and never sent is not
    here. Read only."""
    from ideas.ideas.option_lane import record
    with store.connect() as conn:
        rows = conn.execute(f"SELECT idea_id, source, family, symbol, side, level, MIN(bar_close_at) AS bar_close_at FROM"
                            f" option_lane_log l WHERE mode=? AND session=? AND state=? AND idea_id IS NOT NULL AND NOT"
                            f" {record._unsent(conn)} GROUP BY idea_id ORDER BY MIN(fired_at), idea_id",
                            (store.mode, session, record.ALERTED)).fetchall()
    return [dict(r) for r in rows]


def kind_of(facts: dict) -> str | None:
    """The signal kind of a lane row's facts (record._lane_facts): a My strategy is judged on its own averages, a row
    with a level on that level; None: no re-check is defined for it (a scenario)."""
    if facts.get("source") == MY_STRATEGY:
        return EMA
    level = facts.get("level")
    return LEVEL if isinstance(level, (int, float)) and not isinstance(level, bool) and math.isfinite(level) else None


def _when(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def desk_check(item: dict, facts: dict, now: datetime) -> tuple[str, str] | None:
    """(reason, why group) when this pass must not say Ready on the signal's own condition, else None. A row with no
    re-check defined is None (its quote checks decide, as before). A new alert holds on its own trigger until its first
    refresh; after STALE_AFTER_S with none, or with a re-check that could not run, it is a data row (fails closed)."""
    kind = kind_of(facts)
    run = HOLDS.get(RUN_KEY)
    if kind is None or run is None or run.get("session") != now.astimezone(IST).date().isoformat():
        return None   # no re-check defined, or no live lane re-checking in this process this session (a replay, a test)
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    hit = HOLDS.get(str(pay["idea_id"])) if pay.get("idea_id") else None
    if hit is None:
        fired = _when(facts.get("fired_at"))
        if fired is not None and (now - fired).total_seconds() <= STALE_AFTER_S:
            return None   # just decided: the trigger itself is the signal holding
        return "its own signal was not re-checked", UNCHECKED_GROUP
    checked = _when(hit.get("checked_at"))
    rests = _when(run.get("rests_from"))
    final = rests is not None and now >= rests   # T-4064: the session's last re-check is final after the close
    if checked is None or (not final and (now - checked).total_seconds() > STALE_AFTER_S):
        return f"its own signal was not re-checked since {ist_hhmm(checked) or '?'}", UNCHECKED_GROUP
    if hit["state"] == FAILED:
        return hit["reason"], FAILED_GROUP
    if hit["state"] == UNKNOWN:
        return hit["reason"] or "its own signal could not be re-checked", UNCHECKED_GROUP
    return None


def _entry(session: date, kind: str | None, state: str, at: datetime, reason: str = "", walked: dict | None = None) -> dict:
    failed = (walked or {}).get("failed")
    judged = (walked or {}).get("judged_to")
    return {"session": session.isoformat(), "kind": kind, "state": state, "reason": reason,
            "since": failed["at"].isoformat() if failed else None, "checked_at": at.isoformat(),
            "judged_to": judged.isoformat() if judged else None}


def _token(deps, root: str) -> int | None:
    return (deps.index_tokens or {}).get(root) or (deps.tokens or {}).get(root)


def _level_minutes(source: str, params: dict, lane_cfg: dict) -> int:
    """The candle the source's level fired on: a shock / index expansion its own candle_minutes, else the lane's."""
    from ideas.ideas.option_lane import watch
    block = (params or {}).get("option_lane") or {}
    own = {watch.SHOCK: block.get("shock"), watch.INDEX_EXPANSION: block.get("index_expansion")}.get(source)
    minutes = (own or {}).get("candle_minutes") if isinstance(own, dict) else None
    return int(minutes) if isinstance(minutes, int) and not isinstance(minutes, bool) and minutes > 0 \
        else int(lane_cfg["pick_candle_minutes"])


async def _points(row: dict, kind: str, deps, day: date, win, at: datetime, lane_cfg: dict, mine) \
        -> tuple[list[dict] | None, list[dict] | None]:
    """(the signal's points after its own candle (its kind's module); None: no re-check defined for this setup, the
    level's points on closed 1-minute candles; None: the card names no level of its own). Raises LookupError with plain
    words when it cannot be read."""
    import shared.session
    from ideas.ideas import my_strategies
    from ideas.ideas.option_lane import fire
    root, since = str(row["symbol"]), _when(row["bar_close_at"])
    token = _token(deps, root)
    if since is None:
        raise LookupError("its signal's candle time could not be read")
    if token is None:
        raise LookupError(f"no price series for {root}")
    if kind == LEVEL:
        bars = await deps.bars(token, "1m", win.opened)
        level, side = float(row["level"]), str(row["side"])
        return (fire.level_points(bars, level, side, root, _level_minutes(str(row["source"]), deps.params, lane_cfg),
                                  win.opened, at, since),
                fire.level_points(bars, level, side, root, CANCEL_MINUTES, win.opened, at, since))
    strategy = mine.by_family(row.get("family")) if mine is not None else None
    if strategy is None:
        raise LookupError("its setup is no longer in the setups file")
    sched = deps.schedule
    start = shared.session.fetch_start(day, schedule=sched)
    warm_from = shared.session.fetch_start(day - timedelta(days=mine.warm_days), schedule=sched)
    closed, today = await asyncio.gather(deps.bars(token, "15m", warm_from), deps.bars(token, "1m", start))
    series = my_strategies.series_of(closed, today, day, sched)
    return my_strategies.signal_points(strategy, series, at, since), None


async def refresh(at: datetime, deps, holds: dict) -> int:
    """The live lane, after each close's decisions (option_lane.live.LiveLane): re-check every alert of the session the
    lane sent (deps.recorder.signal_rows) on the candles closed by ``at`` into ``holds`` (HOLDS: the Desk reads it).
    Returns how many were re-checked. Never raises: a pass that fails is logged and the Desk then says the signal was not
    re-checked (STALE_AFTER_S, fails closed). A replay or a test never calls it."""
    import shared.session
    from ideas.ideas.option_lane import check, fire
    try:
        lane_cfg = check.settings(deps.params)
        if fire.resting(at, deps.schedule) is not None:
            return 0   # T-4064: after the close (or off-session) the last re-check stands: nothing changes or is said
        day = shared.session.session_of(at, deps.schedule) if deps.schedule is not None else shared.session.session_of(at)
        win = fire.window(day, lane_cfg, deps.schedule) if day is not None else None
        if win is None or at < win.start:
            return 0   # no session, or before the lane's first candle: no alert to re-check
        from ideas.ideas import my_strategies
        mine = deps.mine if deps.mine is not None else await asyncio.to_thread(my_strategies.load)
        return await _refresh(at, deps, holds, day, win, lane_cfg, mine)
    except Exception as exc:   # noqa: BLE001 - fails closed on the Desk; the next close tries again
        _log.warning("option_lane_signal_recheck_pass_failed error=%s", type(exc).__name__, exc_info=True)
        return 0


async def _refresh(at: datetime, deps, holds: dict, day: date, win, lane_cfg: dict, mine) -> int:
    rows = await asyncio.to_thread(deps.recorder.signal_rows, day)
    try:
        rcfg = settings(deps.params)
    except SignalRecheckError as exc:
        _log.warning("option_lane_signal_recheck_invalid error=%s", exc)
        rcfg = None
    for key in [k for k, v in holds.items() if v.get("session") != day.isoformat()]:
        holds.pop(key, None)   # one session's alerts only
    from ideas.ideas.option_lane import fire
    rests = fire.rests_from(day, deps.schedule)
    holds[RUN_KEY] = {"session": day.isoformat(), "checked_at": at.isoformat(),   # the live lane re-checks here
                      "rests_from": rests.isoformat() if rests is not None else None}
    done = 0
    for row in rows:
        idea_id = str(row.get("idea_id") or "")
        kind = kind_of(row)
        if not idea_id or kind is None:
            continue
        before = holds.get(idea_id) or {}
        if rcfg is None:
            holds[idea_id] = _entry(day, kind, UNKNOWN, at, "the re-check settings could not be read")
            continue
        try:
            points, cancel = await _points(row, kind, deps, day, win, at, lane_cfg, mine)
        except LookupError as exc:
            holds[idea_id] = _entry(day, kind, UNKNOWN, at, f"its own signal could not be re-checked: {exc}")
            continue
        except Exception as exc:   # noqa: BLE001 - this alert is a data row (fails closed); the others still run
            _log.warning("option_lane_signal_recheck_failed idea_id=%s root=%s error=%s", idea_id, row.get("symbol"),
                         type(exc).__name__)
            holds[idea_id] = _entry(day, kind, UNKNOWN, at, "its own signal could not be re-checked: price bars not read")
            continue
        if points is None:   # a setup with no intraday condition to re-read (a My strategy with no average)
            holds[idea_id] = _entry(day, None, NONE, at)
            continue
        walked = walk(points, rcfg[kind]["exit_closes"], float(rcfg[kind]["ready_margin_pct"]))
        if cancel is not None:   # the card's own cancel level, minute by minute: it fails first, with its own time
            minute = walk(cancel, CANCEL_CLOSES, float(rcfg[kind]["ready_margin_pct"]))
            if not minute["holds"]:
                walked = minute
        entry = _entry(day, kind, HOLDS_STATE if walked["holds"] else FAILED, at, walked["reason"], walked)
        holds[idea_id] = entry
        done += 1
        # T-4074: only a change between two real judgements is news; the first judgement after a restart or after a read
        # that could not run (UNKNOWN, or no re-check defined) is the state coming back, not the signal changing
        if before.get("state") in (HOLDS_STATE, FAILED) and entry["state"] != before["state"]:
            _log.info("option_lane_signal_recheck_changed idea_id=%s root=%s side=%s now=%s reason=%s", idea_id,
                      row.get("symbol"), row.get("side"), "still holds" if walked["holds"] else "no longer holds",
                      walked["reason"] or "-")
    return done


def kept_for(store):
    """T-4064: the live ideas store's kept-on-disk folder (ideas.kept_on_disk, beside its database) for HOLDS; None for
    a store that is not the live one or has no database file (a replay, a test's fake)."""
    path = getattr(store, "database_path", None)
    if path is None or getattr(store, "mode", None) != "LIVE":
        return None
    from pathlib import Path
    from ideas.kept_on_disk import DiskKept
    db = Path(path)
    return DiskKept(db.with_name(f"{db.stem}-kept-views"), build=KEPT_FORMAT)


def keep(holds: dict, kept) -> bool:
    """T-4064: write HOLDS (the live lane's re-checks of the session) to ``kept`` (ideas.kept_on_disk.DiskKept) after a
    refresh. False when it could not be written (logged there; the memory copy still serves this process)."""
    if RUN_KEY not in holds:
        return False
    return kept.save(KEPT_NAME, {k: dict(v) for k, v in holds.items()})


def restore(holds: dict, kept) -> int:
    """T-4064: on start, the kept re-checks into an empty ``holds`` (no clock read: each entry carries its session, the
    Desk serves only the current session's and the next refresh drops another's). Returns how many alerts came back;
    an unreadable or missing file restores nothing (the next refresh re-checks, as before)."""
    if holds:
        return 0
    try:
        got = kept.load(KEPT_NAME)
    except Exception as exc:   # noqa: BLE001 - nothing restored
        _log.warning("option_lane_signal_recheck_not_restored error=%s", type(exc).__name__)
        return 0
    value = got[0] if got is not None else None
    if not isinstance(value, dict) or not isinstance(value.get(RUN_KEY), dict):
        return 0
    holds.update({str(k): dict(v) for k, v in value.items() if isinstance(v, dict)})
    back = len(holds) - 1
    if back:
        _log.info("Option lane: the last re-checks of %d sent alerts of the %s session were read back after the restart",
                  back, holds[RUN_KEY].get("session"))
    return back
