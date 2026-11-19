"""The detectors of the what-changed feed (T-3755): pure functions on closed 1-minute bars and stored snapshots.

No clock, no I/O: the caller passes the closed bars (shared.session bar finality decides which bars are closed) and the
thresholds it read from core/config/changes.yaml and the nightly time-of-day profile. Every function returns a list of
candidates (a dict each) or [] and never raises on missing data: no threshold or too few bars means no item, never a
guess. A candidate is made an item by ``feed.build_item`` (headline guard, score, id).

A bar is {"t": aware datetime, "o": float, "h": float, "l": float, "c": float}, oldest first.
A subject is {"name": display name, "symbol"/"root"/"position_id": the key(s) that apply}.
Candidate: subject, tier, class, level (the dedupe key's third part), direction (+1 / -1 / 0), magnitude (1.0 = just
over the detector's threshold, capped at tiers.magnitude_cap), at, headline, facts, source.
"""
from __future__ import annotations

from datetime import timedelta

LEVEL_BREAK = "LEVEL_BREAK"
RANGE_UNUSUAL = "RANGE_UNUSUAL"
OI_WALL_SHIFT = "OI_WALL_SHIFT"
VIX_JUMP = "VIX_JUMP"
POSITION_STATE = "POSITION_STATE"
# T-3764 (v2 classes): built here as pure detectors; RS_TURN (V-13) and NEWS_OFFICIAL (needs the event study of row 15)
# are not built yet.
OI_BUILDUP_CHANGE = "OI_BUILDUP_CHANGE"
IV_SHIFT = "IV_SHIFT"
BREADTH_TURN = "BREADTH_TURN"
CLASSES = (LEVEL_BREAK, RANGE_UNUSUAL, OI_WALL_SHIFT, VIX_JUMP, POSITION_STATE, OI_BUILDUP_CHANGE, IV_SHIFT, BREADTH_TURN)


def _buildup_lean(name: str | None) -> int | None:
    """The build-up classes of market_data/atm_api.py in plain words and the way each leans for the price (+1 up, -1
    down); None for a class this table does not know."""
    if name in ("Long build-up", "Short covering"):
        return 1
    if name in ("Short build-up", "Long unwinding"):
        return -1
    return None


def _cap(cfg: dict) -> float:
    return float(cfg["tiers"]["magnitude_cap"])


def _contiguous(bars: list[dict], count: int) -> bool:
    """True when the last ``count`` bars are consecutive minutes (a gap in the tape is no basis for a window read)."""
    if len(bars) < count or count < 2:
        return False
    tail = bars[-count:]
    return tail[-1]["t"] - tail[0]["t"] == timedelta(minutes=count - 1)


def _candidate(subject: dict, tier: str, cls: str, level: str, direction: int, magnitude: float, at, headline: str,
               facts: dict, source: str) -> dict:
    return {"subject": subject, "tier": tier, "class": cls, "level": level, "direction": direction,
            "magnitude": round(magnitude, 3), "at": at, "headline": headline, "facts": facts, "source": source}


def level_break(subject: dict, tier: str, bars: list[dict], levels: dict[str, dict], cfg: dict) -> list[dict]:
    """A close that crossed a named level on the latest closed bar. ``levels`` maps a key to
    {"value": price, "break": "above" | "below", "label": plain words}: a high breaks above, a low or a stop breaks
    below. Fires once, on the bar that crosses (the previous close was still on the other side); the feed's 30-minute
    dedupe holds it back after that."""
    if len(bars) < 2:
        return []
    before, now = float(bars[-2]["c"]), float(bars[-1]["c"])
    cap = _cap(cfg)
    full = float(cfg["detectors"]["level_break"]["full_size_pct"])
    out = []
    for key, level in levels.items():
        value = level.get("value")
        if not value or value <= 0:
            continue
        up = level.get("break") == "above"
        crossed = (before <= value < now) if up else (before >= value > now)
        if not crossed:
            continue
        beyond_pct = abs(now - value) / value * 100.0
        magnitude = min(cap, 1.0 + (cap - 1.0) * min(1.0, beyond_pct / full))
        word = "above" if up else "below"
        out.append(_candidate(
            subject, tier, LEVEL_BREAK, key, 1 if up else -1, magnitude, bars[-1]["t"],
            f"{subject['name']} broke {word} {level.get('label') or key}",
            {"level": value, "price": now, "previous_close": before, "distance_pct": round(beyond_pct, 3),
             "key": key}, "closed 1-minute bars"))
    return out


def range_unusual(subject: dict, tier: str, bars: list[dict], profile: dict[str, float], cfg: dict) -> list[dict]:
    """The last window's high-low range above the instrument's percentile for that time of day. ``profile`` maps the
    window's end minute ("HH:MM", IST) to the range threshold in percent of price (the nightly seasonality profile); no
    entry for the minute means no read."""
    n = int(cfg["detectors"]["range_unusual"]["window_minutes"])
    if not _contiguous(bars, n):
        return []
    tail = bars[-n:]
    slot = tail[-1]["t"].strftime("%H:%M")
    threshold = profile.get(slot)
    last = float(tail[-1]["c"])
    if not threshold or threshold <= 0 or last <= 0:
        return []
    high, low = max(float(b["h"]) for b in tail), min(float(b["l"]) for b in tail)
    range_pct = (high - low) / last * 100.0
    if range_pct <= threshold:
        return []
    move = last - float(tail[0]["o"])
    direction = 1 if move > 0 else -1 if move < 0 else 0
    return [_candidate(
        subject, tier, RANGE_UNUSUAL, "range", direction, min(_cap(cfg), range_pct / threshold), tail[-1]["t"],
        f"{subject['name']} moved {range_pct:.1f}% in {n} minutes, more than it usually does by now",
        {"range_pct": round(range_pct, 3), "usual_pct": threshold, "minutes": n, "high": high, "low": low,
         "slot": slot, "percentile": cfg["detectors"]["range_unusual"]["percentile"]}, "closed 1-minute bars")]


def vix_jump(subject: dict, bars: list[dict], threshold_pct: float | None, cfg: dict, tier: str = "market") -> list[dict]:
    """India VIX moved more than its percentile 15-minute change (``threshold_pct``, percent, from the stored history)."""
    n = int(cfg["detectors"]["vix_jump"]["window_minutes"])
    if not threshold_pct or threshold_pct <= 0 or not _contiguous(bars, n + 1):
        return []
    then, now = float(bars[-(n + 1)]["c"]), float(bars[-1]["c"])
    if then <= 0:
        return []
    change = (now / then - 1.0) * 100.0
    if abs(change) <= threshold_pct:
        return []
    word = "jumped" if change > 0 else "dropped"
    return [_candidate(
        subject, tier, VIX_JUMP, "vix", 1 if change > 0 else -1, min(_cap(cfg), abs(change) / threshold_pct),
        bars[-1]["t"], f"India VIX {word} {abs(change):.1f}% in {n} minutes",
        {"from": then, "to": now, "change_pct": round(change, 3), "usual_pct": threshold_pct, "minutes": n,
         "percentile": cfg["detectors"]["vix_jump"]["percentile"]}, "closed 1-minute bars")]


def oi_wall_shift(subject: dict, tier: str, before: dict | None, now: dict | None, at, cfg: dict) -> list[dict]:
    """The call or put wall (the strike with the most open interest on that side) moved between two chain snapshots.
    ``before`` and ``now`` are {"call": strike, "put": strike}; a side missing in either snapshot is not compared."""
    out = []
    for side, word in (("call", "resistance"), ("put", "support")):
        a, b = (before or {}).get(side), (now or {}).get(side)
        if a is None or b is None or a == b:
            continue
        out.append(_candidate(
            subject, tier, OI_WALL_SHIFT, f"{side}_wall", 1 if b > a else -1, 1.0, at,
            f"{subject['name']} option {word} wall moved from {a:g} to {b:g}",
            {"side": side, "from": a, "to": b, "points": b - a}, "stored option chain snapshots"))
    return out


def position_state(subject: dict, before: str | None, now: str | None, at, cfg: dict) -> list[dict]:
    """A state change of a held position, mirrored from the trades service (never re-alerted: the feed's dedupe key
    carries the new state). ``before`` None = first sight, which says nothing."""
    if not before or not now or before == now:
        return []
    return [_candidate(subject, "position", POSITION_STATE, now, 0, 1.0, at,
                       f"{subject['name']} changed from {before} to {now}",
                       {"from": before, "to": now}, "trades service")]


def oi_buildup_change(subject: dict, tier: str, band: str, before: str | None, now: str | None, at, cfg: dict) -> list[dict]:
    """The build-up class at a strike band flipped (Long build-up, Short build-up, Short covering, Long unwinding), from
    two stored chain reads. ``band`` = plain words for where ("the strikes around the money"). A class the table does
    not know, or a first sight, says nothing."""
    lean = _buildup_lean(now)
    if _buildup_lean(before) is None or lean is None or before == now:
        return []
    return [_candidate(
        subject, tier, OI_BUILDUP_CHANGE, f"buildup:{band}", lean, 1.0, at,
        f"{subject['name']}: {band} flipped from {before.lower()} to {now.lower()}",
        {"band": band, "from": before, "to": now}, "stored option chain snapshots")]


def iv_shift(subject: dict, tier: str, readings: list[dict], threshold_points: float | None, cfg: dict) -> list[dict]:
    """At-the-money implied volatility moved more than its percentile 15-minute change, in volatility points
    (``threshold_points`` from the time-of-day history). ``readings`` = {"t", "c": ATM IV in percent}, one a minute."""
    n = int(cfg["detectors"]["iv_shift"]["window_minutes"])
    if not threshold_points or threshold_points <= 0 or not _contiguous(readings, n + 1):
        return []
    then, now = float(readings[-(n + 1)]["c"]), float(readings[-1]["c"])
    change = now - then
    if abs(change) <= threshold_points:
        return []
    word = "rose" if change > 0 else "fell"
    return [_candidate(
        subject, tier, IV_SHIFT, "atm_iv", 1 if change > 0 else -1, min(_cap(cfg), abs(change) / threshold_points),
        readings[-1]["t"], f"{subject['name']} option volatility {word} {abs(change):.1f} points in {n} minutes",
        {"from": then, "to": now, "change_points": round(change, 3), "usual_points": threshold_points, "minutes": n,
         "percentile": cfg["detectors"]["iv_shift"]["percentile"]}, "stored option chain snapshots")]


def breadth_turn(subject: dict, tier: str, shares: list[dict], cfg: dict) -> list[dict]:
    """The share of the index's names above their VWAP crossed 50 % and stayed on the new side for the persistence
    window. ``shares`` = {"t", "c": share 0..1}, one a minute; the minute before the window is on the other side."""
    spec = cfg["detectors"]["breadth_turn"]
    persist = int(spec["persistence_minutes"])
    mid = float(spec["cross_share"])
    if not _contiguous(shares, persist + 1):
        return []
    before, window = float(shares[-(persist + 1)]["c"]), [float(r["c"]) for r in shares[-persist:]]
    if before < mid and all(v > mid for v in window):
        direction = 1
    elif before > mid and all(v < mid for v in window):
        direction = -1
    else:
        return []
    gap = abs(sum(window) / persist - mid)
    magnitude = 1.0 + (_cap(cfg) - 1.0) * min(1.0, gap / float(spec["full_size_gap"]))
    side = "above" if direction > 0 else "below"
    return [_candidate(
        subject, tier, BREADTH_TURN, "vwap_share", direction, magnitude, shares[-1]["t"],
        f"{subject['name']}: most names are now {side} their day average price",
        {"share_now": window[-1], "share_before": before, "persistence_minutes": persist}, "closed 1-minute bars")]
