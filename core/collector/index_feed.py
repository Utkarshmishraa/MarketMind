"""T-4232: one verdict per recorded index spot, from the facts the collector already holds (pure: no clock, no I/O).

Live 19 Nov 2026: the Charts page showed the BANKEX 1-minute series ending at 11:14 and the Data collection card said
"ticks recorded for 3 sessions, newest Thu 19 Nov" (it judges by day). The collector's health listed only the engine's
three indices (``stats()["instruments"]``): the six stream-only index spots (MIDCPNIFTY, NIFTYNXT50, SENSEX, BANKEX, NIFTYFPI,
SENSEX50, leases.StreamIndexRuntime) were left out so "a bars-only series never degrades health", which also meant an index
that fell silent, or whose series stopped growing while its ticks went on, was seen by nobody. This module judges every
index spot in its own continuous session (shared.session, the one session owner; the thresholds are named there and
UNCALIBRATED):

* ``silent``: in the INDEX continuous session the newest tick is older than ``INDEX_SILENT_AFTER_S`` (or none came today
  since the open): "BANKEX has had no ticks since 11:14";
* ``series_behind``: ticks arrive but the newest closed 1-minute bar trails the tick's minute by ``INDEX_SERIES_BEHIND_MIN``
  minutes or more: "BANKEX 1-minute series ends at 11:14 while ticks go on";
* ``ok``; ``not_judged`` outside the continuous session (the last tick time is still reported, labelled).

Read-only: the refill that answers an incident is service.Engine's (``_refill_index_feed``).
"""
from __future__ import annotations

from datetime import datetime, timedelta

import shared.session
from shared.contracts.kite_names import INDEX_LABELS, INDEX_SPOT_NAMES

IST = shared.session.IST
OK, SILENT, BEHIND, NOT_JUDGED = "ok", "silent", "series_behind", "not_judged"
LABEL_OF_SPOT = {spot: INDEX_LABELS[root] for root, spot in INDEX_SPOT_NAMES.items()}
SPOTS = tuple(INDEX_SPOT_NAMES.values())


def _hm(at: datetime | None) -> str | None:
    return None if at is None else at.astimezone(IST).strftime("%H:%M")


def _hms(at: datetime | None) -> str | None:
    return None if at is None else at.astimezone(IST).strftime("%H:%M:%S")


def judge(spot: str, last_tick_at: datetime | None, last_bar_open: datetime | None, now: datetime, schedule=None,
          *, silent_after_s: float | None = None, behind_min: int | None = None) -> dict:
    """The verdict of one index spot. ``last_tick_at``: when its newest tick of today was received; ``last_bar_open``: the
    open of the newest closed 1-minute bar of its series today (None: none yet)."""
    silent_after_s = shared.session.INDEX_SILENT_AFTER_S if silent_after_s is None else silent_after_s
    behind_min = shared.session.INDEX_SERIES_BEHIND_MIN if behind_min is None else behind_min
    label = LABEL_OF_SPOT.get(spot, spot)
    opened = shared.session.index_feed_judged_from(now, schedule)
    out = {"symbol": spot, "label": label, "state": NOT_JUDGED, "last_tick": _hms(last_tick_at),
           "last_tick_at": last_tick_at.isoformat() if last_tick_at else None, "last_bar": _hm(last_bar_open),
           "silent_s": None, "since": None, "since_at": None, "text": ""}
    if opened is None:
        shown = out["last_tick"] or "none today"
        out["text"] = f"{label}: market closed for the index, last tick {shown}."
        return out
    anchor = max(last_tick_at, opened) if last_tick_at is not None else opened
    silent_s = max(0.0, (now - anchor).total_seconds())
    out["silent_s"] = round(silent_s, 1)
    if silent_s >= silent_after_s:
        out.update(state=SILENT, since=_hm(anchor), since_at=anchor.isoformat(),
                   text=f"{label} has had no ticks since {_hm(anchor)}.")
        return out
    # ticks are current: does the 1-minute series keep up with them? The newest closed bar opens at or after the minute
    # before the tick's minute, less ``behind_min`` minutes of room (forming minute, close grace, a refill in flight)
    tick_minute = (last_tick_at if last_tick_at is not None else now).astimezone(IST).replace(second=0, microsecond=0)
    newest = (last_bar_open.astimezone(IST) if last_bar_open is not None else opened.astimezone(IST) - timedelta(minutes=1))
    if tick_minute - newest >= timedelta(minutes=behind_min + 1):
        ends_at = last_bar_open + timedelta(minutes=1) if last_bar_open is not None else opened
        ends = _hm(ends_at)
        out.update(state=BEHIND, since=ends, since_at=ends_at.isoformat(),
                   text=f"{label}: ticks arrive but its 1-minute series ends at {ends}.")
        return out
    out.update(state=OK, text=f"{label}: ticking, last tick {out['last_tick']}.")
    return out


def view(rows: list[dict], now: datetime, schedule=None) -> dict:
    """``rows``: [{"symbol": spot, "last_tick_at": datetime | None, "last_bar_open": datetime | None}] for every
    recorded index. The block /health carries as ``index_feed``: each index's verdict, the incident count and the
    judging thresholds (labelled UNCALIBRATED)."""
    schedule = schedule or shared.session.load()    # one load for all rows (a load stats its files)
    judged = [judge(r["symbol"], r.get("last_tick_at"), r.get("last_bar_open"), now, schedule) for r in rows]
    incidents = [j for j in judged if j["state"] in (SILENT, BEHIND)]
    return {"indices": judged, "incidents": len(incidents), "silent": [j["symbol"] for j in judged if j["state"] == SILENT],
            "behind": [j["symbol"] for j in judged if j["state"] == BEHIND],
            "silent_after_s": shared.session.INDEX_SILENT_AFTER_S,
            "series_behind_min": shared.session.INDEX_SERIES_BEHIND_MIN, "limit_status": "UNCALIBRATED",
            "at": now.astimezone(IST).isoformat()}
