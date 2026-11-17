"""T-3549 (owner 14 Nov 2026): the lifecycle of an idea's "take it" alert. The user is never told and then untold: an
alert sounds only after its checks held through a confirmation step, and once sent it is history that is never deleted.
Every later change is an UPDATE linked to it ("Was ready at 10:02. No longer takeable since 10:08: premium is through
the stop"), shown on the alert and on the Desk row; nothing about it silently disappears. docs/ARCHITECTURE.md section 9a.

States of one idea in one IST session (a "track"):

* CONFIRMING          the Desk's one rule (ideas/ideas/desk_action.py) says TAKE, but it has not yet held for
                      ``confirm_passes`` consecutive Desk passes spanning ``confirm_seconds``. No sound, nothing sent; a
                      failing pass restarts the count (the reason is kept). config/alerts.yaml ``lifecycle``.
* READY               confirmed: the READY alert is sent once (sound). For an options lane idea that is its held
                      NEW_IDEA; for any other idea READY_TO_TAKE (its NEW_IDEA already rang at intake as SETTING_UP:
                      owner decision T-3092, "every new entry alerts, labelled not verified").
* NO_LONGER_TAKEABLE  a sent alert whose re-check failed (reason, time). Silent update, fail closed: one failing pass is
                      enough (a safety change is never confirmed first). T-3702 exception, the spread alone (live 16 Nov
                      2026, PAGEIND 31000 PE flapping at the 2 % limit, five sounds): a takeable alert turns only after
                      ``spread_exit_passes`` passes in a row over the limit, and a spread-ended one is ready again only
                      once the spread is ``spread_ready_margin`` of the limit under it (2 % -> 1.8 %).
* DATA_UNAVAILABLE    T-3554: a sent alert whose re-check could not run (no live quote, a stale or unjudged quote, its
                      levels unreadable). Silent update in its own words: a data failure never reads as the setup failing.
* STILL_VALID         a DATA_UNAVAILABLE alert whose re-check held again through the same confirmation (data back,
                      still takeable). Silent update.
* CLOSED / EXPIRED    the idea ended (stop, target, exit, withdrawn, cancelled) / its entry window or day ended.
* NOT_CONFIRMED       never sent: the idea ended or its window closed while still CONFIRMING.

T-3554 episodes: after NO_LONGER_TAKEABLE, CLOSED, EXPIRED or NOT_CONFIRMED a later qualifying setup (the Desk says TAKE
again and it holds through the same confirmation) opens a NEW episode: a new READY alert that sounds, linked to the
previous one ("Ready again, verified at 10:30: second time today, first at 10:02"), never a silent revival of the old
alert. Each episode's alert keeps its own updates; the track holds the current episode, its number and the link.
T-4054 (owner 17 Nov 2026, one contract = one alert): the service sends that new alert only when the contract has no
sent alert still running; otherwise the episode's READY is an update on that alert, with no sound
(alerts/service.contract_alert). This rule is unchanged: it still says when an episode is READY.

``step`` is the one rule (pure: no I/O, no clock but ``now``). The live Desk worker pass drives it
(ideas/alerts/service.lifecycle_in) and the replay drives the SAME function over a recorded day's Desk verdicts
(``replay``; backtest/sandbox/lifecycle_replay.py), so a recorded day gives the same lifecycle. Decision support only:
nothing here approves, sizes or orders anything, and it never makes an idea Ready: it only delays and records a sound.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable

from ideas.clock import ist_hhmm

CONFIRMING, SETTING_UP, READY = "CONFIRMING", "SETTING_UP", "READY"
NO_LONGER_TAKEABLE, STILL_VALID = "NO_LONGER_TAKEABLE", "STILL_VALID"
DATA_UNAVAILABLE = "DATA_UNAVAILABLE"
CLOSED, EXPIRED, NOT_CONFIRMED = "CLOSED", "EXPIRED", "NOT_CONFIRMED"
SENT = (READY, STILL_VALID, NO_LONGER_TAKEABLE, DATA_UNAVAILABLE)   # an alert went out: every later change is an update
TAKEABLE = (READY, STILL_VALID)
TERMINAL = (CLOSED, EXPIRED, NOT_CONFIRMED)
REOPENS = (NO_LONGER_TAKEABLE, *TERMINAL)   # T-3554: a later qualifying setup opens a new, linked READY episode
STATES = (CONFIRMING, SETTING_UP, READY, NO_LONGER_TAKEABLE, DATA_UNAVAILABLE, STILL_VALID, CLOSED, EXPIRED,
          NOT_CONFIRMED)
# the Desk's one status word per state (plain words, no codes); a READY of a later episode is READY_AGAIN
STATUS_WORD = {CONFIRMING: "Confirming", SETTING_UP: "Setting up", READY: "Ready", STILL_VALID: "Still ready",
               NO_LONGER_TAKEABLE: "No longer takeable", DATA_UNAVAILABLE: "Data unavailable", CLOSED: "Ended",
               EXPIRED: "Expired", NOT_CONFIRMED: "Not alerted"}
READY_AGAIN = "Ready again"
_ORDINAL = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth"}
# config/alerts.yaml lifecycle (UNCALIBRATED). An invalid block uses these committed values (never a weaker rule:
# the confirmation step is a gate before the sound and fails closed) and says why.
SAFE = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "spread_exit_passes": 2,
        "spread_ready_margin": 0.1}
_RANGES = {"confirm_passes": (1, 10), "confirm_seconds": (0, 300), "spread_exit_passes": (1, 10),
           "spread_ready_margin": (0, 0.5)}
_WHOLE = ("confirm_passes", "spread_exit_passes")
SPREAD = "spread"   # T-3702: the why group of a sent alert's re-check that failed on the spread alone (service.lifecycle_in)


class LifecycleConfigError(ValueError):
    """config/alerts.yaml ``lifecycle`` is invalid."""


def parse(raw: dict) -> dict:
    """The validated ``lifecycle`` block. Raises LifecycleConfigError."""
    block = raw.get("lifecycle") if isinstance(raw, dict) else None
    if not isinstance(block, dict):
        raise LifecycleConfigError("alerts.yaml has no lifecycle block (T-3549)")
    out: dict = {}
    for key, (low, high) in _RANGES.items():
        value = block.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not low <= value <= high:
            raise LifecycleConfigError(f"lifecycle.{key} must be a number in [{low}, {high}]")
        out[key] = int(value) if key in _WHOLE else float(value)
    lane = block.get("confirm_lane")
    if not isinstance(lane, bool):
        raise LifecycleConfigError("lifecycle.confirm_lane must be true or false")
    out["confirm_lane"] = lane
    return {**out, "error": None}


def load(path=None) -> dict:
    """The validated block, else SAFE with ``error`` set (never raises)."""
    from ideas.alerts.config import ALERTS_CONFIG
    try:
        from config_cache import load_yaml
        return parse(load_yaml(path or ALERTS_CONFIG) or {})
    except LifecycleConfigError as exc:
        return {**SAFE, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - unreadable file: the committed values, never a weaker gate
        return {**SAFE, "error": f"alerts.yaml unreadable: {type(exc).__name__}"}


@dataclass(frozen=True)
class Observation:
    """What one Desk pass saw of one idea. ``ok``: the Desk's one rule says TAKE now. ``reason``: its plain words (the
    watch reason, or why it is takeable). ``ended``: plain words when the idea itself ended (CLOSED); ``expired``: its
    entry window or its day ended without that (EXPIRED). ``data``: T-3554, a failing pass whose check could not run on
    the data it had (no live quote, a stale or unjudged quote): DATA_UNAVAILABLE, never NO_LONGER_TAKEABLE. ``spread`` /
    ``spread_max``: T-3702, this pass's live spread and its limit (% of the premium; None: not quoted)."""
    idea_id: str
    ok: bool
    reason: str = ""
    group: str | None = None
    ended: str | None = None
    expired: str | None = None
    label: str = ""
    data: bool = False
    spread: float | None = None
    spread_max: float | None = None


def _parse(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def hhmm(value) -> str:
    return ist_hhmm(_parse(value)) or "?"


def ordinal(n: int) -> str:
    return _ORDINAL.get(int(n), f"{int(n)}th")


def again_words(track: dict) -> str:
    """T-3554: the link of a later episode to the first ("second time today, first at 10:02"); "" for the first."""
    episode = int(track.get("episode") or 1)
    if episode < 2:
        return ""
    return f"{ordinal(episode)} time today, first at {hhmm(track.get('first_sent_at') or track.get('sent_at'))}"


def words(state: str, track: dict, at: datetime, reason: str = "") -> str:
    """The one plain line of a state (the alert's update text and the Desk row's line). T-3702: a sent alert names its
    FIRST send of the session (a later episode's send read "Was ready at 14:28" for an alert sent at 14:11)."""
    first = track.get("first_sent_at") or track.get("sent_at")
    sent = f"Was ready at {hhmm(first)}" if first else ""
    why = reason.strip().rstrip(".")
    if state == NO_LONGER_TAKEABLE and track.get("group") == SPREAD and first:
        return f"Alert sent {hhmm(first)}; {why or 'spread over the limit'} at {hhmm(at)}"
    if state == READY:
        if (again := again_words(track)):
            return f"Ready again, verified at {hhmm(at)}: {again}"
        return f"Ready, verified at {hhmm(at)}: held on {track.get('passes') or 1} checks"
    if state == NO_LONGER_TAKEABLE:
        return f"{sent}. No longer takeable since {hhmm(at)}: {why or 'a check failed'}"
    if state == DATA_UNAVAILABLE:
        return (f"{sent}. Data unavailable since {hhmm(at)}: {why or 'no live data'}. The setup itself was not"
                f" re-checked")
    if state == STILL_VALID:
        return f"{sent}. Data back since {hhmm(at)}: still takeable (re-checked)"
    if state == CLOSED:
        return f"{sent}. Ended {hhmm(at)}: {why or 'the idea ended'}" if sent else f"Ended {hhmm(at)}: {why or 'the idea ended'}"
    if state == EXPIRED:
        return f"{sent}. Expired {hhmm(at)}: {why or 'its entry window passed'}" if sent else \
            f"Expired {hhmm(at)}: {why or 'its entry window passed'}"
    if state == NOT_CONFIRMED:
        return f"Never became ready: it did not hold on the re-check{f' ({why})' if why else ''}"
    if state == CONFIRMING:
        return f"Confirming: check {track.get('passes') or 0} of {track.get('need') or SAFE['confirm_passes']} passed"
    return why


def new_track(obs: Observation, session: str, kind: str) -> dict:
    return {"idea_id": obs.idea_id, "session": session, "state": CONFIRMING, "alert_kind": kind, "alert_id": None,
            "held_ref": None, "ok_since": None, "passes": 0, "sent_at": None, "since": None, "reason": "",
            "group": None, "label": obs.label, "words": "", "episode": 1, "prev_alert_id": None, "first_sent_at": None}


def _confirmed(track: dict, now: datetime, cfg: dict) -> bool:
    since = _parse(track.get("ok_since"))
    return (since is not None and int(track.get("passes") or 0) >= int(cfg["confirm_passes"])
            and (now - since).total_seconds() >= float(cfg["confirm_seconds"]))


def _move(track: dict, state: str, now: datetime, reason: str, group: str | None, send: bool = False) -> dict:
    track.update(state=state, since=now.isoformat(), reason=reason, group=group)
    track["words"] = words(state, track, now, reason)
    return {"state": state, "at": now.isoformat(), "reason": reason, "group": group, "words": track["words"],
            "send": send}


def _cfg(cfg: dict, key: str):
    """A lifecycle value; a block written before it (a test's or replay's dict) uses the committed one."""
    return cfg.get(key, SAFE[key])


def _spread_clear(obs: Observation, cfg: dict) -> bool:
    """T-3702: this pass's spread is at least ``spread_ready_margin`` of its limit under it (2 % -> 1.8 %); unknown is
    not clear (fails closed: the alert stays No longer takeable)."""
    if obs.spread is None or obs.spread_max is None:
        return False
    return obs.spread <= obs.spread_max * (1 - float(_cfg(cfg, "spread_ready_margin")))


def _reopen(track: dict, now: datetime, kind: str) -> None:
    """T-3554: the next episode of a track whose alert ended its run (no longer takeable, closed, expired) or was never
    sent. A sent episode is linked (its alert id, the first send of the session); a never-sent one is simply retried."""
    if track.get("sent_at"):
        track.update(episode=int(track.get("episode") or 1) + 1, prev_alert_id=track.get("alert_id"),
                     first_sent_at=track.get("first_sent_at") or track["sent_at"], held_ref=None,
                     alert_kind=kind or track.get("alert_kind"))
    track.update(alert_id=None, sent_at=now.isoformat())


def step(track: dict | None, obs: Observation, now: datetime, cfg: dict, session: str,
         kind: str) -> tuple[dict | None, list[dict]]:
    """(the track after this pass, its transitions). A track is created only when the idea first passes; a transition
    with ``send`` is the one moment its READY alert may sound. A track that ended (REOPENS) changes again only when a
    later setup holds through the confirmation step: then a new linked episode sounds (T-3554)."""
    if track is not None and track["state"] in TERMINAL and not obs.ok:
        if track.get("ok_since"):   # a re-confirmation in progress restarts
            track = dict(track)
            track.update(ok_since=None, passes=0)
        return track, []
    if obs.ended or obs.expired:
        if track is None:
            return None, []
        track = dict(track)
        track.update(ok_since=None, passes=0)   # a later episode confirms from the start (T-3554)
        why = obs.ended or obs.expired or ""
        if track["state"] in SENT:
            return track, [_move(track, CLOSED if obs.ended else EXPIRED, now, why, obs.group)]
        return track, [_move(track, NOT_CONFIRMED, now, track.get("reason") or why, track.get("group"))]
    if obs.ok:
        track = dict(track) if track is not None else new_track(obs, session, kind)
        if obs.label:
            track["label"] = obs.label
        if track["state"] in TAKEABLE:
            if not track.get("ok_since"):   # T-3702: the spread is back under its limit: the count over it restarts
                track["passes"] = 0
            return track, []
        if track["state"] == NO_LONGER_TAKEABLE and track.get("group") == SPREAD and not _spread_clear(obs, cfg):
            track.update(ok_since=None, passes=0)   # T-3702: ready again only once the spread is clearly under
            return track, []
        if not track.get("ok_since"):
            track.update(ok_since=now.isoformat(), passes=0)
        track["passes"] = int(track.get("passes") or 0) + 1
        track["need"] = int(cfg["confirm_passes"])
        if not _confirmed(track, now, cfg):
            if track["state"] == CONFIRMING:
                track["words"] = words(CONFIRMING, track, now)
            return track, []
        if track["state"] == CONFIRMING:
            track["sent_at"] = now.isoformat()
            return track, [_move(track, READY, now, obs.reason, "take", send=True)]
        if track["state"] in REOPENS:   # T-3554: a new episode with its own alert, linked to the last one
            _reopen(track, now, kind)
            return track, [_move(track, READY, now, obs.reason, "take", send=True)]
        return track, [_move(track, STILL_VALID, now, obs.reason, "take")]   # DATA_UNAVAILABLE: data back
    if track is None:
        return None, []
    track = dict(track)
    # T-3702: a takeable track whose ok_since was cleared counts in ``passes`` its spread passes over the limit in a row
    over = 0
    if track["state"] in TAKEABLE and obs.group == SPREAD and not obs.data:
        over = (0 if track.get("ok_since") else int(track.get("passes") or 0)) + 1
    track.update(ok_since=None, passes=0)
    if over and over < _cfg(cfg, "spread_exit_passes"):   # T-3702: the spread alone, not yet enough passes in a row
        track["passes"] = over
        return track, []
    if track["state"] == CONFIRMING:   # never sent: the count restarts, nothing is said
        track.update(reason=obs.reason, group=obs.group)
        return track, []
    if obs.data:   # T-3554: the check could not run: said as missing data, never as the setup failing
        if track["state"] in TAKEABLE:
            return track, [_move(track, DATA_UNAVAILABLE, now, obs.reason, obs.group)]
        return track, []
    if track["state"] in (*TAKEABLE, DATA_UNAVAILABLE) or (track["state"] == NO_LONGER_TAKEABLE
                                                           and obs.group != track.get("group")):
        return track, [_move(track, NO_LONGER_TAKEABLE, now, obs.reason, obs.group)]
    return track, []


# ── replay: the same rule over a recorded day's Desk verdicts ──────────────────────────────────────────────────────

def replay(verdicts: Iterable[dict], cfg: dict, session: str, end: datetime | None = None,
           ended: dict[str, tuple[datetime, str]] | None = None) -> dict[str, dict]:
    """{idea_id: {track, transitions}} from a recorded session's Desk verdict log (card_verdict_log: one row per idea
    each time its verdict changed: {idea_id, at, verdict TAKE / WATCH, failing_check, reason, label}). A change log
    holds no pass count, so each recorded change is one pass and a verdict that still held ``confirm_seconds`` later is
    observed once more at that instant (labelled RECONSTRUCTED by the caller). ``ended``: {idea_id: (at, words)} when
    the idea ended that day; ``end``: the session end (every open track then EXPIRES)."""
    by_idea: dict[str, list[dict]] = {}
    for row in sorted(verdicts, key=lambda r: (str(r.get("idea_id")), str(r.get("at")))):
        by_idea.setdefault(str(row["idea_id"]), []).append(row)
    out: dict[str, dict] = {}
    hold = timedelta(seconds=float(cfg["confirm_seconds"]))
    for idea_id, rows in by_idea.items():
        track, said = None, []
        stop = (ended or {}).get(idea_id)
        for i, row in enumerate(rows):
            at = _parse(row["at"])
            if at is None or (stop and at >= stop[0]):
                continue
            nxt = _parse(rows[i + 1]["at"]) if i + 1 < len(rows) else None
            limit = min(x for x in (nxt, stop[0] if stop else None, end) if x is not None) if (nxt or stop or end) else None
            obs = Observation(idea_id, str(row.get("verdict")) == "TAKE", str(row.get("reason") or ""),
                              "take" if str(row.get("verdict")) == "TAKE" else row.get("failing_check"),
                              label=str(row.get("label") or ""))
            passes = [at]
            if obs.ok:   # re-observed while it holds, until the confirmation count and time are met
                need = int(cfg["confirm_passes"])
                extra = [at + hold * k / (need - 1) for k in range(1, need)] if need > 1 else [at + hold] if hold else []
                passes += [again for again in extra if limit is None or again < limit]
            for when in passes:
                track, moved = step(track, obs, when, cfg, session, "")
                said += moved
        if stop and track is not None:
            track, moved = step(track, Observation(idea_id, False, ended=stop[1]), stop[0], cfg, session, "")
            said += moved
        elif end is not None and track is not None:
            track, moved = step(track, Observation(idea_id, False, expired="the session ended"), end, cfg, session, "")
            said += moved
        if track is not None:
            out[idea_id] = {"track": track, "transitions": said}
    return out
