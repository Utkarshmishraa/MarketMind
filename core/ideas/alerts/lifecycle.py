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
                      enough (a safety change is never confirmed first).
* STILL_VALID         a NO_LONGER_TAKEABLE alert whose re-check held again through the same confirmation. Silent update.
* CLOSED / EXPIRED    terminal: the idea ended (stop, target, exit, withdrawn, cancelled) / its entry window or day ended.
* NOT_CONFIRMED       terminal and never sent: the idea ended or its window closed while still CONFIRMING.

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

from ideas.clock import IST

CONFIRMING, SETTING_UP, READY = "CONFIRMING", "SETTING_UP", "READY"
NO_LONGER_TAKEABLE, STILL_VALID = "NO_LONGER_TAKEABLE", "STILL_VALID"
CLOSED, EXPIRED, NOT_CONFIRMED = "CLOSED", "EXPIRED", "NOT_CONFIRMED"
SENT = (READY, STILL_VALID, NO_LONGER_TAKEABLE)            # an alert went out: every later change is an update
TAKEABLE = (READY, STILL_VALID)
TERMINAL = (CLOSED, EXPIRED, NOT_CONFIRMED)
STATES = (CONFIRMING, SETTING_UP, READY, NO_LONGER_TAKEABLE, STILL_VALID, CLOSED, EXPIRED, NOT_CONFIRMED)
# the Desk's one status word per state (plain words, no codes)
STATUS_WORD = {CONFIRMING: "Confirming", SETTING_UP: "Setting up", READY: "Ready", STILL_VALID: "Ready again",
               NO_LONGER_TAKEABLE: "No longer takeable", CLOSED: "Ended", EXPIRED: "Expired",
               NOT_CONFIRMED: "Not alerted"}
# config/alerts.yaml lifecycle (UNCALIBRATED). An invalid block uses these committed values (never a weaker rule:
# the confirmation step is a gate before the sound and fails closed) and says why.
SAFE = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True}
_RANGES = {"confirm_passes": (1, 10), "confirm_seconds": (0, 300)}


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
        out[key] = int(value) if key == "confirm_passes" else float(value)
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
    entry window or its day ended without that (EXPIRED)."""
    idea_id: str
    ok: bool
    reason: str = ""
    group: str | None = None
    ended: str | None = None
    expired: str | None = None
    label: str = ""


def _parse(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def hhmm(value) -> str:
    at = _parse(value)
    return at.astimezone(IST).strftime("%H:%M") if at is not None else "?"


def words(state: str, track: dict, at: datetime, reason: str = "") -> str:
    """The one plain line of a state (the alert's update text and the Desk row's line)."""
    sent = f"Was ready at {hhmm(track.get('sent_at'))}" if track.get("sent_at") else ""
    why = reason.strip().rstrip(".")
    if state == READY:
        return f"Ready, verified at {hhmm(at)}: held on {track.get('passes') or 1} checks"
    if state == NO_LONGER_TAKEABLE:
        return f"{sent}. No longer takeable since {hhmm(at)}: {why or 'a check failed'}"
    if state == STILL_VALID:
        return f"{sent}. Takeable again since {hhmm(at)} (re-checked)"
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
            "group": None, "label": obs.label, "words": ""}


def _confirmed(track: dict, now: datetime, cfg: dict) -> bool:
    since = _parse(track.get("ok_since"))
    return (since is not None and int(track.get("passes") or 0) >= int(cfg["confirm_passes"])
            and (now - since).total_seconds() >= float(cfg["confirm_seconds"]))


def _move(track: dict, state: str, now: datetime, reason: str, group: str | None, send: bool = False) -> dict:
    track.update(state=state, since=now.isoformat(), reason=reason, group=group)
    track["words"] = words(state, track, now, reason)
    return {"state": state, "at": now.isoformat(), "reason": reason, "group": group, "words": track["words"],
            "send": send}


def step(track: dict | None, obs: Observation, now: datetime, cfg: dict, session: str,
         kind: str) -> tuple[dict | None, list[dict]]:
    """(the track after this pass, its transitions). A track is created only when the idea first passes; a transition
    with ``send`` is the one moment its READY alert may sound. Terminal tracks never change."""
    if track is not None and track["state"] in TERMINAL:
        return track, []
    if obs.ended or obs.expired:
        if track is None:
            return None, []
        track = dict(track)
        why = obs.ended or obs.expired or ""
        if track["state"] in SENT:
            return track, [_move(track, CLOSED if obs.ended else EXPIRED, now, why, obs.group)]
        return track, [_move(track, NOT_CONFIRMED, now, track.get("reason") or why, track.get("group"))]
    if obs.ok:
        track = dict(track) if track is not None else new_track(obs, session, kind)
        if obs.label:
            track["label"] = obs.label
        if track["state"] in TAKEABLE:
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
        return track, [_move(track, STILL_VALID, now, obs.reason, "take")]
    if track is None:
        return None, []
    track = dict(track)
    track.update(ok_since=None, passes=0)
    if track["state"] == CONFIRMING:   # never sent: the count restarts, nothing is said
        track.update(reason=obs.reason, group=obs.group)
        return track, []
    if track["state"] in TAKEABLE or (track["state"] == NO_LONGER_TAKEABLE and obs.group != track.get("group")):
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
