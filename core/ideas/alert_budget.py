"""R-090 alert load control: tiering, grouping, opening quiet window and flood detection (pure, no I/O besides config).

Presentation and load control only (ISA-18.2 / EEMUA 191 alarm management). It never changes a trading value, a
selection rule or an approval, and it never hides an alert: CRITICAL is always shown and never grouped, everything else
stays in the log and is expandable. All values come from config/alerts.yaml (uncalibrated defaults, documented there);
the opening quiet window length is read from config/risk.yaml and is not duplicated.
"""
from __future__ import annotations

import logging
import math
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from ideas.clock import IST
from shared.contracts.event_kinds import tier_kind
_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
ALERTS_CONFIG = CONFIG_DIR / "alerts.yaml"
from shared.contracts.risk_rules import RISK_CONFIG   # T-2144: one path of risk.yaml
CRITICAL, ACTION, INFO = "critical", "action", "info"
TIERS = (CRITICAL, ACTION, INFO)


class AlertConfigError(ValueError):
    """config/alerts.yaml is missing or invalid: the load control is off and every alert is shown (never hidden)."""


def _yaml(path: Path) -> dict:
    # lazy (config_cache imports PyYAML on first use). T-1515: parsed once per file content.
    from config_cache import load_yaml
    data = load_yaml(path) or {}
    if not isinstance(data, dict):
        raise AlertConfigError(f"{path} is not a mapping")
    return data


def _hhmm(value: Any, name: str) -> time:
    try:
        return time.fromisoformat(str(value))
    except ValueError as exc:
        raise AlertConfigError(f"{name} must be HH:MM, got {value!r}") from exc


def _positive(value: Any, name: str, *, integer: bool = False, allow_zero: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AlertConfigError(f"{name} must be a number, got {value!r}")
    if not math.isfinite(value):
        # T375-F9: NaN compares False with every bound and inf passes them all (an infinite flood threshold never flags)
        raise AlertConfigError(f"{name} must be a finite number, got {value!r}")
    if value < 0 or (value == 0 and not allow_zero) or (integer and int(value) != value):
        raise AlertConfigError(f"{name} out of range: {value!r}")
    return float(value)



def _market_open(value):
    """T-873: risk.yaml idea_gate.market_open_ist is a session-schedule anchor ('CM_CAS.open') or 'HH:MM'. Works when this
    module is loaded on its own by path: the schedule module is found from this file's location and IST is a fixed
    +05:30 offset."""
    import sys
    text = str(value).strip()
    if len(text) == 5 and text[2] == ":":
        return _hhmm(text, "risk.yaml idea_gate.market_open_ist")
    try:
        import shared.session
        from ideas import clock as clk   # T-1388 clock seam; lazy, so the file still loads on its own by path
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import shared.session
        from ideas import clock as clk
    try:
        resolved = shared.session.resolve_time(value, clk.now(IST).date())
    except Exception as exc:  # noqa: BLE001 - a bad value is a config error
        raise AlertConfigError(f"risk.yaml idea_gate.market_open_ist: not HH:MM or a schedule anchor ({value!r})") from exc
    if resolved is None:
        raise AlertConfigError(f"risk.yaml idea_gate.market_open_ist: no schedule anchor {value!r} for today")
    return resolved

def _alert_confidence(raw: dict) -> bool:
    """T-3200: the confidence label on every option idea alert (ideas/alerts/alert_confidence.py): a label only, on unless the block says off."""
    block = raw.get("alert_confidence")
    return not isinstance(block, dict) or block.get("enabled") is not False


def _second_opinion(raw: dict) -> dict:
    """T-3651: the second-opinion badge and Act now tilt (ideas/alerts/second_opinion.py): a label and a tie-break only, on
    unless the block says off. A bad margin costs the badge only (off), never an alert."""
    block = raw.get("second_opinion")
    if block is None:
        return {"enabled": True, "agree_margin": 0.05, "explainer": "owner"}
    try:
        margin = float(block.get("agree_margin_pct", 5)) / 100.0
        if not 0 < margin < 0.5:
            raise ValueError(margin)
    except (AttributeError, TypeError, ValueError) as exc:
        _log.warning("second_opinion_invalid: badge off: %r", exc)
        return {"enabled": False, "agree_margin": 0.05, "explainer": "off"}
    # T-3656: who sees the Round 3 explainer's words on the Ideas AI note: owner (the default until the 50-case human
    # review passes), off, or all. Anything else: owner (never wider than the default).
    who = str(block.get("explainer", "owner")).strip().lower()
    return {"enabled": block.get("enabled") is not False, "agree_margin": margin,
            "explainer": who if who in ("owner", "off", "all") else "owner"}


def _signal_groups(raw: dict) -> dict | None:
    """Owner 7 Nov 2026 ("control the flow but dont block them all"): My strategy signals on one stock and side within the window
    are one alert (ideas/alerts/signal_groups.py). Read on its own: a bad or missing block costs the grouping only (None: every signal is
    its own alert)."""
    try:
        return {"window_seconds": _positive(raw["signal_groups"]["window_seconds"], "signal_groups.window_seconds")}
    except (KeyError, TypeError, ValueError, AttributeError) as exc:   # AlertConfigError is a ValueError
        _log.warning("signal_groups_invalid: every signal is its own alert: %r", exc)
        return None


def _idea_flow(raw: dict) -> dict | None:
    """T-3092: how loudly ideas arrive, never whether they are listed. T-3114: read on its own: a bad or missing block costs
    the flow control only (None: every idea rings), never the tiers, the feed or the monitor build."""
    try:
        flow = raw["idea_flow"]
        return {"window_seconds": _positive(flow["window_seconds"], "idea_flow.window_seconds"),
                "rings_per_window": int(_positive(flow["rings_per_window"], "idea_flow.rings_per_window",
                                                  integer=True, allow_zero=True)),
                "shown_last_from": str(flow["shown_last_from"]),
                "low_cost_half_spread_pct": _positive(flow["low_cost_half_spread_pct"], "idea_flow.low_cost_half_spread_pct"),
                "rank_weights": {str(k): float(v) for k, v in flow["rank_weights"].items()}}
    except (KeyError, TypeError, ValueError, AttributeError) as exc:   # AlertConfigError is a ValueError
        _log.warning("idea_flow_invalid: every idea rings: %r", exc)
        return None


def load_config(alerts_path: Path | None = None, risk: dict | None = None) -> dict:
    """The validated alerts config with the opening quiet window resolved. Raises AlertConfigError."""
    try:
        raw = _yaml(alerts_path or ALERTS_CONFIG)
    except (OSError, ValueError) as exc:
        if isinstance(exc, AlertConfigError):
            raise
        raise AlertConfigError(f"alerts config unreadable: {exc}") from exc
    if risk is None:
        try:
            risk = _yaml(RISK_CONFIG)
        except (OSError, ValueError):
            risk = {}
    try:
        tiers, held = raw["tiers"], raw["tiers"]["held"]
        critical = {str(e).upper() for e in tiers["critical"]["events"]}
        action = {str(e).upper() for e in tiers["action"]["events"]}
        idea_action = {str(e).upper() for e in tiers["idea_action"]["events"]}
        idea_categories = {str(c) for c in tiers["idea_action"]["categories"]}
        system = {str(e).upper() for e in tiers["system"]["events"]}   # T-2132: CRITICAL whatever the user holds
        data = {str(e).upper() for e in tiers["data"]["events"]}   # T-3190: ACTION whatever the user holds (data lost)
        new_idea = {str(e).upper() for e in tiers["new_idea"]["events"]}   # T-3092: ACTION whatever the user holds
        grouping, sound, quiet = raw["grouping"], raw["sound"], raw["opening_quiet"]
        queue, load = raw["queue"], raw["load"]
        cfg = {
            "critical_events": critical, "action_events": action,
            "held_categories": {str(c) for c in held["categories"]},
            "idea_action_events": idea_action, "idea_categories": idea_categories, "system_events": system,
            "data_events": data,
            "new_idea_events": new_idea,
            "group_window_seconds": _positive(grouping["window_seconds"], "grouping.window_seconds"),
            "sound_min_gap_seconds": _positive(sound["min_gap_seconds"], "sound.min_gap_seconds", allow_zero=True),
            "tab_title_counts": str(sound["tab_title_counts"]).lower(),
            "queue_visible_max": int(_positive(queue["visible_max"], "queue.visible_max", integer=True)),
            "queue_fold": bool(queue["fold_per_symbol_direction"]),
            "window_minutes": _positive(load["window_minutes"], "load.window_minutes"),
            "count_tiers": {str(t).lower() for t in load["count_tiers"]},
            "green_max": _positive(load["green_max"], "load.green_max", allow_zero=True),
            "amber_max": _positive(load["amber_max"], "load.amber_max"),
            "flood_threshold": _positive(load["flood_threshold"], "load.flood_threshold"),
            "stats_scan_limit": int(_positive(load["stats_scan_limit"], "load.stats_scan_limit", integer=True)),
        }
        quiet_minutes = quiet["minutes"]
        cfg["idea_flow"] = _idea_flow(raw)
        cfg["signal_groups"] = _signal_groups(raw)
        cfg["alert_confidence"] = _alert_confidence(raw)
        cfg["second_opinion"] = _second_opinion(raw)
    except (KeyError, TypeError) as exc:
        raise AlertConfigError(f"alerts config incomplete or invalid: {exc!r}") from exc
    if critical & action:
        raise AlertConfigError(f"event types in both critical and action: {sorted(critical & action)}")
    if system & (critical | action | idea_action):
        raise AlertConfigError(f"system event types also in another tier: {sorted(system & (critical | action | idea_action))}")
    if data & (critical | action | idea_action | system):
        raise AlertConfigError(f"data event types also in another tier: {sorted(data & (critical | action | idea_action | system))}")
    # T-905 / SSOT-04: the one retired list (retired.events) may not also be a live tier (LIMIT_STOP_ADVISED was both)
    block = raw.get("retired")
    listed = block.get("events") if isinstance(block, dict) else None
    if not isinstance(listed, list):
        raise AlertConfigError("retired.events must be a list (the one retired alert-type list, T-905)")
    cfg["retired_events"] = {str(e).upper() for e in listed}
    if cfg["retired_events"] & (critical | action | idea_action | system | data):
        raise AlertConfigError(f"retired event types in a live tier: {sorted(cfg['retired_events'] & (critical | action | idea_action | system | data))}")
    if not critical:
        raise AlertConfigError("tiers.critical.events must not be empty (stop hit / exit must stay CRITICAL)")
    if not idea_action or not idea_categories:
        # T-502: an activated idea's stop / invalidation must stay visible; an empty list would silently drop it to INFO
        raise AlertConfigError("tiers.idea_action.events and .categories must not be empty")
    if idea_categories & cfg["held_categories"]:
        raise AlertConfigError(f"idea_action categories overlap held categories: {sorted(idea_categories & cfg['held_categories'])}")
    if cfg["tab_title_counts"] != CRITICAL:
        raise AlertConfigError("sound.tab_title_counts supports only 'critical'")
    if not cfg["count_tiers"] <= set(TIERS) or not cfg["count_tiers"]:
        raise AlertConfigError(f"load.count_tiers must be a non-empty subset of {TIERS}")
    if not cfg["green_max"] < cfg["amber_max"] <= cfg["flood_threshold"]:
        raise AlertConfigError("load thresholds need green_max < amber_max <= flood_threshold")
    gate = risk.get("idea_gate") or {}
    if isinstance(quiet_minutes, bool) or not isinstance(quiet_minutes, (int, float)) or quiet_minutes < 0:
        raise AlertConfigError("opening quiet minutes unavailable: set alerts.yaml opening_quiet.minutes")
    cfg["entry_events"] = {str(e).upper() for e in gate.get("entry_events") or []}
    cfg["opening_quiet_minutes"] = float(quiet_minutes)
    # T-874: only a configured quiet window needs the open (the live config has none: minutes 0)
    cfg["market_open"] = (_market_open(gate.get("market_open_ist"))
                          if gate.get("market_open_ist") is not None and cfg["opening_quiet_minutes"] else None)
    if cfg["opening_quiet_minutes"] and cfg["market_open"] is None:
        raise AlertConfigError("risk.yaml idea_gate.market_open_ist is needed for the opening quiet window")
    return cfg


# ── time ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def ist_day(value: Any) -> date | None:
    at = parse_time(value)
    return at.astimezone(IST).date() if at else None


# ── tiering ───────────────────────────────────────────────────────────────────────────────────────────────────────

def is_held(alert: dict, cfg: dict) -> bool:
    """About a position the user holds: a Tracker position id, a held category, or (T-502) an idea lifecycle row whose
    idea the user had entered when the event happened (``held_link_id``, stamped by ``mark_held_ideas``)."""
    return (bool(alert.get("position_id")) or alert.get("category") in cfg["held_categories"]
            or bool(alert.get("held_link_id")))


def mark_held_ideas(alerts: Iterable[dict], links: Iterable[dict]) -> None:
    """T-502: stamp ``held_link_id`` on each idea alert whose idea had an ENTERED idea <-> position link at the event
    time (entered, and not closed before the event). The idea's own TIME_EXIT / EXPIRY_EXIT / STOP_HIT is then about a
    position the user holds, so it tiers like the Tracker's own alerts. A link that never entered (WAITING_ENTRY,
    SKIPPED, LAPSED without entry) or closed before the event does not count. Presentation only."""
    links = list(links)
    by_idea: dict[str, list[dict]] = defaultdict(list)
    tracked: dict[str, list[dict]] = defaultdict(list)
    for link in links:
        if link.get("idea_id") and link.get("entered_at"):
            by_idea[str(link["idea_id"])].append(link)
        # AT-8 (T-1042): a link you approved (waiting for your buy, or bought) means you are tracking the idea
        if link.get("idea_id") and (link.get("entered_at") or str(link.get("state") or "").upper() in TRACKED_LINK_STATES):
            tracked[str(link["idea_id"])].append(link)
    for alert in alerts:
        at = parse_time(alert.get("event_at"))
        for link in by_idea.get(str(alert.get("idea_id") or ""), []):
            closed = parse_time(link.get("closed_at"))
            if closed is None or at is None or closed >= at:   # unknown event time: held (fails toward visibility)
                alert["held_link_id"] = link.get("link_id") or True
                break
        for link in tracked.get(str(alert.get("idea_id") or ""), []):
            closed = parse_time(link.get("closed_at"))
            if closed is None or at is None or closed >= at:
                alert["tracked_link_id"] = link.get("link_id") or True
                break


def mark_held_contracts(alerts: Iterable[dict], active: Iterable[dict] | None, cfg: dict) -> int:
    """T-2927 / T-2944 (live 5 Nov 15:15, IDFCFIRSTB NOV 77 CE, 9275 qty: TIME_EXIT filed INFO because two alerted
    ideas on that exact contract left the position unlinked): an idea's exit or stop alert (a critical-tier kind:
    TIME_EXIT, EXPIRY_EXIT, STOP_HIT, ...) on a contract the user holds OPEN is about that position, linked or not. The
    position is picked by contract: the open row whose link or not-linked hint names the idea first, else the first
    open row on the same tradingsymbol (and exchange when both say); a row linked to another idea is left to that
    idea's own alerts. Stamps ``position_id``, ``held_contract`` True
    and ``held_link_id`` so tier_of (CRITICAL), the Desk effects (sound, banner: alerts-fx.js needs the position) and
    every reader agree. Never drops or lowers an alert. Returns the alerts stamped. Presentation only."""
    rows = [r for r in (active or []) if isinstance(r, dict) and str(r.get("status") or "OPEN").upper() == "OPEN"
            and not r.get("closing") and r.get("tradingsymbol") and (r.get("position_id") or r.get("key"))]
    if not rows:
        return 0
    stamped = 0
    for alert in alerts:
        symbol, idea = str(alert.get("tradingsymbol") or ""), str(alert.get("idea_id") or "")
        if (not symbol or not idea or is_held(alert, cfg)
                or tier_kind(alert.get("event_type")) not in cfg["critical_events"]):
            continue
        # a row linked to ANOTHER idea follows that idea's plan (its own exit alerts are held already): not this one
        same = [r for r in rows if str(r["tradingsymbol"]) == symbol
                and not (alert.get("exchange") and r.get("exchange") and alert["exchange"] != r["exchange"])
                and str((r.get("link") or {}).get("idea_id") or idea) == idea]
        if not same:
            continue
        named = [r for r in same if str((r.get("link") or {}).get("idea_id") or "") == idea
                 or idea in [str(i) for i in ((r.get("hint") or {}).get("idea_ids") or [])]]
        row = (named or same)[0]
        alert["position_id"] = str(row.get("position_id") or row.get("key"))
        alert["held_contract"] = True
        alert["held_link_id"] = alert.get("held_link_id") or f"contract:{alert['position_id']}"
        stamped += 1
    return stamped


# AT-8 (T-1042, owner 18 Oct: "a stop hit on an alert you didn't take stays quiet"): the link states that mean the trader
# is tracking an idea (approved: waiting for the buy, or bought). Only then is an unheld idea's STOP_HIT an ACTION alert;
# on an idea nobody took it is INFO, the same tier as that idea's TARGET_HIT (wins and losses treated alike).
TRACKED_LINK_STATES = frozenset({"WAITING_ENTRY", "ENTERED"})


def is_activated_idea_alert(alert: dict, cfg: dict) -> bool:
    """T-502 (desk 7 Oct #5): a lifecycle row of a core idea that the user does not hold, of a type that only an
    ACTIVATED idea can emit (STOP_HIT: the premium stop or the underlying invalidation, reason UNDERLYING_INVALIDATION;
    ideas/lifecycle.py emits it only while the idea is ACTIVE)."""
    return (alert.get("category") in cfg["idea_categories"] and bool(alert.get("idea_id"))
            and str(alert.get("event_type") or "").upper() in cfg["idea_action_events"])


def is_new_idea_alert(alert: dict, cfg: dict) -> bool:
    """T-3092 (owner decision 6 Nov 2026, reversing T-2953): an idea's notification: new, entry reached (a late one too) or
    Ready, verified (alerts.yaml tiers.new_idea)."""
    return (alert.get("category") in cfg["idea_categories"] and bool(alert.get("idea_id"))
            and str(alert.get("event_type") or "").upper() in cfg["new_idea_events"])


def tier_of(alert: dict, cfg: dict) -> str:
    """CRITICAL / ACTION for an alert about a position the user holds; ACTION (visible, no sound) for an activated
    idea's stop / invalidation the user does not hold (T-502); ACTION (sound and banner) for every idea notification,
    verified or not (T-3092); CRITICAL for a system event (T-2132: a service down is about the machine, not a position);
    ACTION for a data event (T-3190: live data lost); everything else, and every unknown event type, is INFO."""
    if str(alert.get("event_type") or "").upper() in cfg["system_events"]:
        return CRITICAL
    if str(alert.get("event_type") or "").upper() in cfg["data_events"]:
        return ACTION
    if is_new_idea_alert(alert, cfg):
        return ACTION
    if not is_held(alert, cfg):
        return ACTION if is_activated_idea_alert(alert, cfg) and alert.get("tracked_link_id") else INFO
    event = tier_kind(alert.get("event_type"))   # T-2921: an extended target hit (T4+) tiers like T1-T3
    if event in cfg["critical_events"]:
        return CRITICAL
    if event in cfg["action_events"]:
        return ACTION
    return INFO


def is_alert_row(row: dict, cfg: dict) -> bool:
    """Inbox row -> does it belong in the alerts feed? Own / approved positions and ALERT_ONLY rows do; so does a
    lifecycle notice of an idea (any event that is not an entry event). Entry ideas, watchlists and index plans are the
    approval queue / watch card, not alerts. Mirrors ideas/ideas/monitor.queue_kind + the feed sources."""
    event = str(row.get("event_type") or "").upper()
    if row.get("category") in cfg["held_categories"] or row.get("status") == "ALERT_ONLY":
        return True
    if row.get("category") in ("INDEX_PLAN", "WATCHLIST") or event == "WATCHLIST":
        return False
    return bool(event) and event not in cfg["entry_events"]


def alert_key(alert: dict) -> str:
    return f"{alert.get('position_id') or alert.get('tradingsymbol') or alert.get('symbol')}|{alert.get('event_type')}"


def group_alerts(alerts: Iterable[dict], cfg: dict) -> list[dict]:
    """Newest group first. ACTION repeats of the same symbol + type inside the window fold into one group with a count;
    CRITICAL is never grouped (every stop / exit stays its own row); INFO is grouped like ACTION (it is collapsed in
    the UI anyway). Nothing is dropped: ``ids`` lists every member."""
    window = cfg["group_window_seconds"]
    ordered = sorted(alerts, key=lambda a: (parse_time(a.get("event_at")) or datetime.min.replace(tzinfo=timezone.utc),
                                            str(a.get("event_id"))))
    open_groups: dict[str, dict] = {}
    out: list[dict] = []
    for alert in ordered:
        tier, at = tier_of(alert, cfg), parse_time(alert.get("event_at"))
        key = alert_key(alert)
        group = open_groups.get(key)
        if (tier != CRITICAL and group and group["tier"] == tier and at and group["last"]
                and (at - group["last"]).total_seconds() <= window):
            group["count"] += 1
            group["last"], group["latest"] = at, alert
            group["ids"].append(alert.get("event_id"))
            continue
        group = {"tier": tier, "count": 1, "first": at, "last": at, "latest": alert, "ids": [alert.get("event_id")]}
        out.append(group)
        if tier != CRITICAL:
            open_groups[key] = group
    return sorted(out, key=lambda g: (g["first"] or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)


# ── opening quiet window ──────────────────────────────────────────────────────────────────────────────────────────

def quiet_window(day: date, cfg: dict) -> tuple[datetime, datetime] | None:
    """[market open, market open + opening_quiet_minutes) on ``day`` in IST, or None when the window is 0 minutes."""
    if not cfg["opening_quiet_minutes"] or cfg["market_open"] is None:
        return None
    start = datetime.combine(day, cfg["market_open"], IST)
    return start, start + timedelta(minutes=cfg["opening_quiet_minutes"])


def in_quiet_window(at: Any, cfg: dict) -> bool:
    """True from market open (inclusive) until the end of the window (exclusive). Used for NEW IDEA alerts and queue
    arrivals only: a CRITICAL alert for a held position is never quiet."""
    moment = parse_time(at)
    window = quiet_window(moment.astimezone(IST).date(), cfg) if moment else None
    return bool(window and window[0] <= moment < window[1])


# ── load statistics ───────────────────────────────────────────────────────────────────────────────────────────────

def window_counts(times: list[datetime], minutes: float) -> list[int]:
    """For each event time (sorted), the number of events in (t - window, t]. Two-pointer, O(n)."""
    span, counts, left = timedelta(minutes=minutes), [], 0
    for right, at in enumerate(times):
        while times[left] <= at - span:
            left += 1
        counts.append(right - left + 1)
    return counts


def level_of(count: int, cfg: dict) -> str:
    return "green" if count <= cfg["green_max"] else "amber" if count <= cfg["amber_max"] else "red"


def flood_minutes(times: list[datetime], cfg: dict) -> int:
    """Whole minutes (from the first loaded event to 10 minutes after the last) in which the trailing window count was
    above the flood threshold. Evidence for the evening review."""
    if not times:
        return 0
    times = sorted(times)
    span = timedelta(minutes=cfg["window_minutes"])
    minute, end, flooded, left, right = times[0].replace(second=0, microsecond=0), times[-1] + span, 0, 0, 0
    while minute <= end:
        while right < len(times) and times[right] <= minute:
            right += 1
        while left < right and times[left] <= minute - span:
            left += 1
        flooded += (right - left) > cfg["flood_threshold"]
        minute += timedelta(minutes=1)
    return flooded


def compute_stats(alerts: Iterable[dict], now: datetime, cfg: dict) -> dict:
    """Today's alert load (IST day of ``now``): counts per tier, visible groups per tier, the peak and the current
    count in the rate window (events of the counted tiers), the colour level and the flood flag."""
    today = now.astimezone(IST).date()
    todays = [a for a in alerts if ist_day(a.get("event_at")) == today]
    by_tier = Counter(tier_of(a, cfg) for a in todays)
    groups = Counter(g["tier"] for g in group_alerts(todays, cfg))
    # T-3092: idea notifications are not capped and do not load the flood count: however many ideas arrive, the alerts on
    # your own trades keep their sound
    times = sorted(t for a in todays if tier_of(a, cfg) in cfg["count_tiers"] and not is_new_idea_alert(a, cfg)
                   and (t := parse_time(a.get("event_at"))))
    counts = window_counts(times, cfg["window_minutes"])
    span = timedelta(minutes=cfg["window_minutes"])
    current = sum(1 for t in times if now - span < t <= now)
    return {
        "day": today.isoformat(), "total": len(todays),
        "by_tier": {t: by_tier.get(t, 0) for t in TIERS}, "groups_by_tier": {t: groups.get(t, 0) for t in TIERS},
        "window_minutes": cfg["window_minutes"], "count_tiers": sorted(cfg["count_tiers"]),
        "peak_window": max(counts, default=0), "current_window": current, "level": level_of(current, cfg),
        "flood": current > cfg["flood_threshold"], "flood_threshold": cfg["flood_threshold"],
        "green_max": cfg["green_max"], "amber_max": cfg["amber_max"],
    }


def public_policy(cfg: dict, now: datetime) -> dict:
    """The active values the dashboard needs (config-driven UI). Quiet window bounds are absolute timestamps."""
    window = quiet_window(now.astimezone(IST).date(), cfg)
    return {"sound_min_gap_seconds": cfg["sound_min_gap_seconds"], "group_window_seconds": cfg["group_window_seconds"],
            "queue_visible_max": cfg["queue_visible_max"], "queue_fold": cfg["queue_fold"],
            "quiet_from": window[0].isoformat() if window else None, "quiet_until": window[1].isoformat() if window else None,
            "opening_quiet_minutes": cfg["opening_quiet_minutes"], "window_minutes": cfg["window_minutes"],
            "green_max": cfg["green_max"], "amber_max": cfg["amber_max"], "flood_threshold": cfg["flood_threshold"],
            "idea_flow": ({k: cfg["idea_flow"][k] for k in ("window_seconds", "rings_per_window")}
                          if cfg.get("idea_flow") else None)}


def by_hour(alerts: Iterable[dict], day: date, cfg: dict) -> dict[str, dict[str, int]]:
    """IST hour -> tier -> count for ``day`` (evening report)."""
    table: dict[str, Counter] = defaultdict(Counter)
    for alert in alerts:
        at = parse_time(alert.get("event_at"))
        if at and at.astimezone(IST).date() == day:
            table[f"{at.astimezone(IST).hour:02d}:00"][tier_of(alert, cfg)] += 1
    return {hour: {t: counts.get(t, 0) for t in TIERS} for hour, counts in sorted(table.items())}

