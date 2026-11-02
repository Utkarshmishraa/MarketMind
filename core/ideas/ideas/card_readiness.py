"""T-2690 / T-2692 (2 Nov 2026 alerts-vs-trades review, local-data/reviews/2026-11-02-alerts-vs-trades.txt): when an
entry card is too late, too close to the plan exit or built on old levels to be "Ready to take". Alert-quality rules
(fail closed), never the backtest gate (D-006).

Live 2 Nov: KEI 3900 CE ACTIVATED for the 14:46 bar was re-offered as decidable at 15:00 when a side-cap slot freed:
14 min after its bar, 15 min before the 15:15 plan exit, on levels computed at 12:24 (142 min old); the owner bought it
at +5.2% and lost. CGPOWER's activation reached the inbox 34 min after its bar, NTPC 16, UPL 14.

* ``missed``: a card shown (put up, or re-offered by the side cap) more than ``monitoring.max_entry_age_minutes``
  (config/ideas.yaml, the ONE entry-age limit that ideas/ideas/entries.py applies at save time too) after its signal
  bar closed is "Missed - arrived N min late", never ready. Unreadable times count as too late.
* ``near_plan_exit``: no card is ready within ``card_readiness.plan_exit_buffer_minutes`` of the plan exit
  (lifecycle.plan_exit_time: early_exit.yaml time_stop.last_exit_ist via shared.session, 15:15 today). A day with no
  plan exit time (schedule unknown) fails closed.
* ``levels_age``: the levels were computed at ``detail.level_inputs.at``; older than
  ``card_readiness.levels_max_age_minutes`` at the card's activation, the card says "levels are N min old".

The thresholds are UNCALIBRATED house values (no exchange or broker source defines them), registered in
core/config/settings_registry.yaml. Pure: the caller passes ``now`` (ideas.clock) and the settings."""
from __future__ import annotations

from datetime import date, datetime

from ideas.clock import ist_hhmm
from ideas.ideas.series import IST

SETTINGS_KEY = "card_readiness"


def settings(params: dict | None) -> dict:
    """{max_age_s, plan_exit_buffer_minutes, levels_max_age_minutes, params}. Raises (KeyError / TypeError /
    ValueError) when a value is missing or not a positive number: the caller fails closed."""
    from ideas.ideas.entries import max_entry_age_s
    params = params or {}
    block = params[SETTINGS_KEY]
    out = {"max_age_s": max_entry_age_s(params), "params": params}
    for key in ("plan_exit_buffer_minutes", "levels_max_age_minutes"):
        value = float(block[key])
        if not value > 0:
            raise ValueError(f"config/ideas.yaml {SETTINGS_KEY}.{key} must be > 0, got {block[key]!r}")
        out[key] = value
    return out


def _when(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else None
    try:
        out = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return out if out.tzinfo else None


def lateness_minutes(bar_at, shown_at) -> float | None:
    """Minutes from the signal bar's close (``bar_at``: an entry event's ``at`` is already the bar close) to when the
    card was shown; None when either time cannot be read."""
    bar, shown = _when(bar_at), _when(shown_at)
    if bar is None or shown is None:
        return None
    return (shown - bar).total_seconds() / 60


def missed(bar_at, shown_at, cfg: dict) -> str | None:
    """'Missed - arrived N min late ...' when the card was shown more than the entry-age limit after its bar (or a time
    cannot be read: fails closed); None when it was on time."""
    late = lateness_minutes(bar_at, shown_at)
    limit = cfg["max_age_s"] / 60
    if late is None:
        return "Missed: the signal bar or the time it was shown could not be read"
    if late <= limit:
        return None
    return (f"Missed - arrived {late:.0f} min late (signal bar {ist_hhmm(_when(bar_at))}, shown "
            f"{ist_hhmm(_when(shown_at))}; cards older than {limit:g} min are not offered)")


def plan_exit_at(day: date, cfg: dict) -> datetime | None:
    """The plan exit of ``day`` as an IST datetime (lifecycle.plan_exit_time), None when it cannot be resolved."""
    from ideas.ideas.lifecycle import plan_exit_time
    try:
        t = plan_exit_time(cfg["params"], day)
    except Exception:  # noqa: BLE001 - no schedule row / unreadable spec: the caller fails closed
        return None
    return datetime.combine(day, t, IST) if t is not None else None


def near_plan_exit(now: datetime, cfg: dict) -> str | None:
    """'Too close to the plan exit ...' within the buffer of the plan exit (or the plan exit cannot be read: fails
    closed); None otherwise. A plan that carries (no flat-by-close plan) has no plan exit: None."""
    if not (cfg["params"].get("plan_exit") or {}).get("flat_by_close"):
        return None
    day = now.astimezone(IST).date()
    exit_at = plan_exit_at(day, cfg)
    if exit_at is None:
        return "Too close to the plan exit: today's plan exit time could not be read"
    left = (exit_at - now).total_seconds() / 60
    buffer = cfg["plan_exit_buffer_minutes"]
    if left > buffer:
        return None
    return (f"Too close to the plan exit: {max(left, 0):.0f} min left before the {exit_at:%H:%M} plan exit "
            f"(no new entry inside {buffer:g} min)")


NOW_KEY = "readiness_now"   # the card annotation's facts at read time (router.mark_readiness), read by desk_action
ENTRY_EVENTS = ("IDEA", "ACTIVATED", "NEW_IDEA")


def _target_hit(idea: dict | None) -> str | None:
    """'Target 1 already hit at 13:45 ...' when the card's idea reached a target (live 2 Nov: HINDZINC bought 7 min
    after its TARGET 1 HIT alert)."""
    for e in (idea or {}).get("events") or []:
        kind = str((e or {}).get("type") or "").upper()
        if kind.startswith("TARGET") and kind.endswith("_HIT"):
            n = "".join(ch for ch in kind if ch.isdigit())
            when = _when(e.get("at"))
            return (f"Target{f' {n}' if n else ''} already hit{f' at {ist_hhmm(when)}' if when else ''}: the move "
                    "this card was for has happened")
    return None


_UNSET = object()


def annotate(item: dict, idea: dict | None, now: datetime, cfg: dict | None, near=_UNSET) -> dict | None:
    """The read-time readiness facts of one entry card (None for any other row): {target_hit, missed, near_plan_exit,
    levels} (absent keys pass). ``cfg`` None (rules unreadable): {"unreadable": why}, which desk_action holds.
    ``near``: near_plan_exit(now, cfg) when the caller already worked it out for many cards (one schedule read)."""
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    if str(pay.get("event_type") or "").upper() not in ENTRY_EVENTS:
        return None
    if cfg is None:
        return {"unreadable": "Not takeable: the card readiness rules could not be read"}
    out: dict = {}
    if (hit := _target_hit(idea)) is not None:
        out["target_hit"] = hit
    # a card's first showing is aged when it is saved (entries.label_late_entries and IdeaStore.save_ideas: a late
    # entry never becomes a card); a card re-offered later by the side cap is aged here, at its re-offer time
    cap = pay.get("side_cap") if isinstance(pay.get("side_cap"), dict) else {}
    if cap.get("reopened_at") and (late := missed(item.get("event_at"), cap["reopened_at"], cfg)) is not None:
        out["missed"] = late
    if near is _UNSET:
        near = near_plan_exit(now, cfg)
    if near is not None:
        out["near_plan_exit"] = near
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else None
    if (lv := levels_age(detail, item.get("event_at"), cfg)) is not None:
        out["levels"] = lv
    return out


def levels_age(detail: dict | None, at, cfg: dict) -> dict | None:
    """{minutes, text, stale} of the card's levels at ``at`` (the activation), from ``detail.level_inputs.at``; None when
    the card does not say when its levels were computed. ``stale`` past ``levels_max_age_minutes``."""
    inputs = (detail or {}).get("level_inputs") if isinstance(detail, dict) else None
    made, when = _when((inputs or {}).get("at")), _when(at)
    if made is None or when is None:
        return None
    minutes = max(0.0, (when - made).total_seconds() / 60)
    stale = minutes > cfg["levels_max_age_minutes"]
    text = (f"Levels are {minutes:.0f} min old (computed {ist_hhmm(made)}, limit {cfg['levels_max_age_minutes']:g} min)"
            if stale else f"Levels computed {ist_hhmm(made)}")
    return {"minutes": round(minutes), "stale": stale, "text": text}
