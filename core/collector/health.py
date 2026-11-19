"""Engine status model for ``GET /health`` (design 3.4 / 3.9). Pure: ``build_health`` turns facts into the document.

HTTP status (review 26 Oct #3): 200 unless capture is expected and off (``capture_state``: in session, engine enabled,
no collector or the ticker down beyond the grace): then 503, so the Docker healthcheck and the watchdog see it.
Status rules (the body says why):
* DISABLED: config off, a required package missing, no universe, invalid config. Nothing is collected or emitted.
* DEGRADED: the engine runs but must not be trusted for signals right now (session invalid, WebSocket down or
  silent in session, queue overflow, disk low, ticks the spool refused for a nearly full disk (T-3536), clock skew,
  GPU evidence, warm-up/back-fill in progress).
* READY: everything needed for correct signals is in place. No secret ever appears here.
"""
from __future__ import annotations

import shutil
from typing import Any

from .capabilities import status_reason

FAMILY_STATUS = "UNPROVEN"
CAPTURE_DOWN_GRACE_S = 120.0        # review 26 Oct #3: a ticker down this long in session = capture off (HTTP 503)


def clock_skew_alarm(skew_s: float | None, cfg) -> bool:
    """T-3375 (board review 12 Nov: bars close 2 s after the minute by the local clock, but the alarm tripped only at
    15 s): like with like. ``skew_s`` is the median of local receive time minus Kite exchange time, the same two clocks a
    quiet minute closes on (local now >= minute end + ``sessions.close_grace_seconds``). A median above the close grace
    means the minute's last ticks typically arrive after their bar closed (dropped as late ticks): alarm. Measured healthy
    on 6, 11, 12 and 13 Nov 2026 (archived tick tapes): median 0.37-0.77 s, 99th percentile 1.18-1.31 s (Kite delivery
    plus whole-second exchange stamps), under the 2 s grace. A local clock BEHIND the exchange loses no tick, it only
    closes bars late: alarm beyond ``clock.max_slow_s``. None (too few samples) never alarms."""
    if skew_s is None:
        return False
    return skew_s > float(cfg.sessions.close_grace_seconds) or skew_s < -float(cfg.clock.max_slow_s)


def late_ticks_view(builders) -> dict:
    """T-3375: ticks dropped because their minute's bar had already closed (``BarBuilder.late_ticks``), over the
    engine's builders of this run: the total and the 10 symbols with most. ``builders``: iterable of BarBuilder."""
    counts = {}
    for b in builders:
        if b is not None and getattr(b, "late_ticks", 0):
            counts[b.symbol] = counts.get(b.symbol, 0) + int(b.late_ticks)
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    return {"total": sum(counts.values()), "top": [{"symbol": s, "count": n} for s, n in top]}


def rss_mb() -> float | None:
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    return None


def disk_free_mb(path) -> float | None:
    try:
        probe = path
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        return round(shutil.disk_usage(probe).free / 1048576, 1)
    except OSError:
        return None


def build_health(*, cfg, packages: dict, universe_error: str | None, config_error: str | None, session_open: bool,
                 collector: dict | None, signals: dict, cpu_guard: dict, warmup: dict, disk: dict,
                 clock_skew_s: float | None, indicator_backend: str | None, store_error: str | None,
                 gateway: dict | None, scanner: dict | None = None) -> dict:
    status, reason = "READY", "OK"
    reasons: list[str] = []

    if config_error:
        status, reason = "DISABLED", f"CONFIG_INVALID: {config_error}"
    else:
        status, reason = status_reason(cfg, packages)
        if status == "READY" and universe_error:
            status, reason = "DISABLED", universe_error
    if status == "DISABLED":
        reasons.append(reason)
    else:
        ws = (collector or {}).get("ws", {})
        wstate = ws.get("state")
        age = (collector or {}).get("last_tick_age_s")
        syms = (collector or {}).get("symbols", {})
        queue = (collector or {}).get("queue", {})
        if (collector or {}).get("reason") == "KITE_SESSION_INVALID" or wstate == "session_invalid":
            reasons.append("KITE_SESSION_INVALID")
        elif session_open and wstate != "connected":
            reasons.append(f"WEBSOCKET_{str(wstate or 'unknown').upper()}")
        elif session_open and (age is None or age > float(cfg.ws.stale_after_s)):
            reasons.append("NO_RECENT_TICKS")
        if session_open:
            affected = [f"{symbol}={row['state']}" for symbol, row in
                        (collector or {}).get("instruments", {}).items() if row.get("state") != "LIVE"]
            if affected:
                reasons.append("INSTRUMENT_DATA: " + ", ".join(affected))
        if queue.get("dropped"):
            reasons.append("QUEUE_OVERFLOW")
        if syms.get("gap_open"):   # T-2669: name the first few, so a gap that never clears says which symbols hold it
            named = ", ".join(syms.get("gap_sample") or [])
            reasons.append(f"DATA_GAP: {syms['gap_open']} symbols" + (f" ({named})" if named else ""))
        if not cpu_guard.get("ok"):
            reasons.append("CPU_GUARD_NOT_OK")
        if disk.get("low"):
            reasons.append("DISK")
        if disk.get("spool_refusing"):   # T-3536: the tick spool refused ticks for a nearly full disk in the last 10 min
            reasons.append(f"SPOOL_DISK_REFUSED: {disk['spool_refused_ticks']} ticks")
        if store_error:
            reasons.append(f"STORE: {store_error}")
        if clock_skew_alarm(clock_skew_s, cfg):
            reasons.append("CLOCK_SKEW")
        if warmup.get("state") not in ("done", "idle"):
            reasons.append(f"WARMUP: {warmup.get('state')}")
        if reasons:
            status, reason = "DEGRADED", "; ".join(reasons)

    collector = collector or {}
    instruments = collector.get("instruments", {})
    ws_state = collector.get("ws", {}).get("state")
    states = {row.get("state") for row in instruments.values()}
    if ws_state == "session_invalid" or collector.get("reason") == "KITE_SESSION_INVALID":
        data_state = "SESSION_INVALID"
    elif not session_open:
        data_state = "SESSION_CLOSED"
    elif ws_state in ("reconnecting", "disconnected", "noreconnect"):
        data_state = "RECONNECTING"
    elif ws_state != "connected":
        data_state = "UNAVAILABLE"
    elif not states or "LIVE" not in states:
        data_state = "DATA_STALE" if "STALE" in states else "UNAVAILABLE"
    elif states != {"LIVE"}:
        data_state = "PARTIAL_DATA"
    elif collector.get("symbols", {}).get("gap_open"):
        data_state = "RECOVERING_GAP"
    else:
        data_state = "MARKET_DATA_LIVE"
    return {
        "status": status, "reason": reason, "mode": cfg.gateway.mode, "strategy_enabled": bool(cfg.rules.enabled),
        "session_open": session_open,
        "market_data_state": data_state, "instruments": instruments,
        "ws": collector.get("ws", {"state": "idle", "connections": 0, "reconnects_today": 0}),
        "last_tick_age_s": collector.get("last_tick_age_s"),
        "symbols": collector.get("symbols", {"subscribed": 0, "ticking": 0, "gap_open": 0}),
        "signals_today": signals,
        "queue": collector.get("queue", {"depth": 0, "dropped": 0}),
        "instrument_capacity": collector.get("capacity"),   # T-3050: instruments on the socket against Kite's limit
        "ticks_today": collector.get("ticks_today"),   # T-2124: accepted / rejected packets today, by reason
        "ticks_latest_day": collector.get("ticks_latest_day"),   # T-2124: the same for the newest day with packets
        "raw_capture": collector.get("raw_capture"),   # MVP-008: raw capture health + subscribed-vs-intended coverage
        "disk": disk, "rss_mb": rss_mb(), "packages": packages, "cpu_guard": cpu_guard,
        "indicator_backend": indicator_backend, "warmup": warmup, "clock_skew_s": clock_skew_s,
        "gateway": gateway or {}, "scanner": scanner or {},
        "config_hash": cfg.hash if cfg is not None else None,
        "calibrated": False, "family_status": FAMILY_STATUS,
    }


def capture_state(cfg, in_session: bool, collector: dict | None) -> dict:
    """Review 26 Oct #3: is market data being captured? ``in_session`` is the shared.session answer (service.session_open).
    In session, with the engine enabled in config, capture is expected: no collector, or a ticker not connected for
    longer than ``CAPTURE_DOWN_GRACE_S`` (a reconnect takes seconds, the back-off tops at 60 s), is unhealthy and
    ``GET /health`` answers 503. Off-market the ticker idles by design: healthy, and the last tick age is the last good
    data. ``spool_lag_ticks``: spooled ticks the bar path has not taken yet (held during warm-up / restart replay)."""
    cap = (collector or {}).get("capture")
    age = (collector or {}).get("last_tick_age_s")
    expected = bool(in_session and (cfg is None or cfg.enabled_effective))
    down_s = cap.get("down_s") if cap else None
    if not expected:
        state = "OFF_MARKET" if not in_session else "CONFIG_DISABLED"
    elif cap is None:
        state = "NO_COLLECTOR"
    elif cap.get("connected"):
        state = "CAPTURING"
    elif down_s is not None and down_s <= CAPTURE_DOWN_GRACE_S:
        state = "TICKER_RECONNECTING"
    else:
        state = "TICKER_DOWN"
    return {"state": state, "healthy": state not in ("NO_COLLECTOR", "TICKER_DOWN"), "in_session": in_session,
            "ticker_connected": bool(cap and cap.get("connected")), "down_s": down_s, "grace_s": CAPTURE_DOWN_GRACE_S,
            "last_tick_age_s": age,
            "ticks_stale": bool(expected and (age is None or age > float(cfg.ws.stale_after_s))) if cfg else None,
            "held": bool(cap and cap.get("held")), "spool_lag_ticks": cap.get("spool_lag_ticks") if cap else None}


# T-4046: the segments whose own update age is JUDGED against ws.stale_after_s while they trade: the engine's stocks and
# index spots (hundreds of instruments) and futures and options (the index futures tick every second). The stream-only
# stocks and index spots are reported with their age and phase but not judged: how often the quietest of them updates
# is not measured (UNCALIBRATED), and a false "no updates" must never be shown.
JUDGED_SEGMENTS = ("CM_CAS", "FO")


def segment_view(collector: dict | None, phases: dict, stale_after_s: float) -> dict:
    """T-4046: each stream segment judged in its OWN session. ``phases``: {segment: phase} from the session owner
    (shared.session.Schedule.segment_phase). A segment is judged only while it trades continuously and the socket
    holds instruments of it; then ``updates_flowing`` says whether its own newest update is within ``stale_after_s``
    (``last_update_age_s``: the collector's per-segment age). Outside its continuous session a segment is never late:
    its age is the last good data (stocks in the closing auction, 15:15-15:35 on a CAS-era day, while F&O trades on)."""
    from shared.session import SEGMENT_WORDS
    rows = (collector or {}).get("segments") or {}
    out = {}
    for segment, phase in phases.items():
        row = rows.get(segment) or {}
        age, held = row.get("last_update_age_s"), row.get("instruments")
        judged = phase == "continuous" and bool(held) and segment in JUDGED_SEGMENTS
        out[segment] = {"label": SEGMENT_WORDS.get(segment, segment), "phase": phase, "judged": judged,
                        "instruments": held, "last_update_age_s": age,
                        "updates_flowing": (age is not None and age <= float(stale_after_s)) if judged else None}
    return out


def readiness(collector: dict | None, capture: dict, segments: dict | None = None) -> dict:
    """Readiness, reported apart from liveness (``/health/live`` only says the process answers; 4 Nov 2026: a healthy
    container said nothing about Kite or ticks). Two plain facts and one state, REPORTING ONLY (no healthcheck and no
    restart reads it; a capture problem is an alert, never a restart):

    * ``kite_auth``: OK (the ticker is connected, so Kite accepted the session), INVALID (Kite refused it, or no
      access token yet: the morning login is missing), WAITING (in session, not connected yet, no refusal seen),
      NOT_CHECKED (off-market: the ticker idles by design, nothing asks Kite) or UNKNOWN (no collector);
    * ``ticks_flowing``: in session True / False (connected and the newest tick within ``ws.stale_after_s``);
      off-market None (no ticks are expected; ``last_tick_age_s`` is the last good data);
    * ``state``: READY, NOT_READY (with ``reasons``) or OFF_MARKET."""
    collector = collector or {}
    ws_state = (collector.get("ws") or {}).get("state")
    in_session = bool(capture.get("in_session"))
    expected = capture.get("state") not in ("OFF_MARKET", "CONFIG_DISABLED")
    if not collector:
        kite = "UNKNOWN"
    elif ws_state == "session_invalid" or collector.get("reason") == "KITE_SESSION_INVALID":
        kite = "INVALID"
    elif capture.get("ticker_connected") or ws_state == "connected":
        kite = "OK"
    elif not in_session:
        kite = "NOT_CHECKED"
    else:
        kite = "WAITING"
    flowing = (bool(capture.get("ticker_connected")) and not capture.get("ticks_stale")) if expected else None
    reasons = []
    if expected:
        if kite == "INVALID":
            reasons.append("KITE_SESSION_INVALID: log in to Kite (System > Kite)")
        elif kite in ("WAITING", "UNKNOWN"):
            reasons.append(f"KITE_{kite}: {capture.get('state')}")
        if not flowing:
            reasons.append("NO_TICKS: no tick within the stale limit" if capture.get("ticker_connected")
                           else f"NO_TICKS: ticker {capture.get('state')}")
        else:   # T-4046: ticks flow overall, but a segment in its own session has none of its own (F&O by F&O ticks)
            reasons.extend(f"NO_TICKS: no {row['label']} update within the stale limit"
                           for row in (segments or {}).values() if row.get("updates_flowing") is False)
    state = "OFF_MARKET" if not expected else ("NOT_READY" if reasons else "READY")
    return {"state": state, "kite_auth": kite, "ticks_flowing": flowing, "in_session": in_session,
            "segments": segments or {},
            "last_tick_age_s": capture.get("last_tick_age_s"), "reasons": reasons,
            "note": "reporting only: the container healthcheck is /health/live; nothing restarts on this"}


def disabled_config_health(error: str, cpu_guard: dict) -> dict:
    """Health document when even the configuration could not be loaded (no ``cfg`` exists)."""
    return {"status": "DISABLED", "reason": f"CONFIG_INVALID: {error}"[:300], "mode": "observe",
            "strategy_enabled": False, "session_open": False,
            "ws": {"state": "idle", "connections": 0, "reconnects_today": 0}, "last_tick_age_s": None,
            "symbols": {"subscribed": 0, "ticking": 0, "gap_open": 0},
            "signals_today": {"triggered": 0, "submitted": 0, "observed": 0, "blocked": 0, "failed": 0},
            "queue": {"depth": 0, "dropped": 0}, "disk": {}, "rss_mb": rss_mb(), "packages": {},
            "cpu_guard": cpu_guard, "config_hash": None, "calibrated": False, "family_status": FAMILY_STATUS}


def count_signals(rows: list[dict]) -> dict[str, Any]:
    """From StateStore.signals(): triggered = all, submitted = ACCEPTED, observed = OBSERVED, blocked = BLOCKED."""
    out = {"triggered": len(rows), "submitted": 0, "observed": 0, "blocked": 0, "failed": 0}
    for row in rows:
        d = str(row.get("delivery") or "")
        if d == "ACCEPTED":
            out["submitted"] += 1
        elif d == "OBSERVED":
            out["observed"] += 1
        elif d in ("BLOCKED", "REFUSED"):
            out["blocked"] += 1
        elif d in ("FAILED", "STALE"):
            out["failed"] += 1
    return out
