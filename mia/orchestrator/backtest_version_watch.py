"""T-1358: how many of today's backtest gate verdicts were blind because the code version changed.

The gate's config version (replay_lab/backtest/gate_store.py ``gate_config_version``) fingerprints the settings and
the implementation files of the backtest. A deploy that touches one of those files gives the running code a new
version, while the gate cache still holds cells built for the old one until the next rebuild (after 15:45, or the
night run). Until then every new entry verdict is HOLD ``CONFIG_VERSION_MISMATCH`` with no current expectancy
figure; in ``mode: enforce_negative`` the entries whose last complete (older-version) result was negative are held on
that older figure (owner, 22 Oct 2026), the others as having no backtest figure (T-2077, owner 26 Oct 2026).

This module only makes that visible (System / Operations "batch health" alerts and a startup log line):
- ``version_status``: is the gate cache built for the version this code computes (``stale_check.status``);
- ``todays_share``: of today's stored entry verdicts, how many carry CONFIG_VERSION_MISMATCH.

T-1659 (owner 24 Oct: System showed "backtest version mismatch (no further reason recorded)"): every alert carries
``plain_reason``: "rebuilding for the new version: N of M symbols" while a rebuild runs (stale_check's progress
file), otherwise which fingerprinted inputs changed since the stored run.

Read-only: it reads the idea store's event rows and the gate cache; it never changes a verdict, runs a rebuild,
calls Kite or places an order.
"""
from __future__ import annotations

import json
import logging
import threading
import time as clock
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable

MISMATCH = "CONFIG_VERSION_MISMATCH"
OK, BLIND, BLIND_EARLIER, UNKNOWN = "OK", "BLIND", "BLIND_EARLIER_TODAY", "UNKNOWN"
_CACHE_SECONDS = 60
_cache: dict = {"at": 0.0, "value": None}
_lock = threading.Lock()

log = logging.getLogger(__name__)


def is_blind(verdict: dict) -> bool:
    """True when the verdict could not use the gate cache because it was built for another config version."""
    if not isinstance(verdict, dict):
        return False
    return verdict.get("code") == MISMATCH or any(
        isinstance(r, dict) and r.get("code") == MISMATCH for r in (verdict.get("reasons") or []))


def todays_share(verdicts: Iterable[dict]) -> dict:
    """Pure counts over one session's stored verdicts. N/A verdicts (kinds the gate does not apply to) are left out:
    they never read the cache. ``held_on_older``: blind verdicts the gate held (stored ``routing: HELD_BACKTEST``, set
    by backtest_gate.holds_for on the save path) that carry the older build's NEGATIVE figure (T-1615: a mismatch
    held for another reason, e.g. mode enforce holding every non-ELIGIBLE verdict, is not 'held on the older figure')."""
    from orchestrator.ideas.backtest_gate import older_negative_expectancy
    checked = blind = with_figure = held_older = 0
    for v in verdicts:
        if not isinstance(v, dict) or v.get("verdict") == "N/A":
            continue
        checked += 1
        blind += is_blind(v)
        held_older += (is_blind(v) and v.get("routing") == "HELD_BACKTEST"
                       and older_negative_expectancy(v) is not None)
        expectancy = v.get("expectancy")
        with_figure += isinstance(expectancy, (int, float)) and not isinstance(expectancy, bool)
    return {"checked": checked, "blind": blind, "with_figure": with_figure, "held_on_older": held_older,
            "blind_share": round(blind / checked, 3) if checked else None}


def todays_verdicts(connect: Callable, session: date) -> list[dict]:
    """The backtest_gate verdicts frozen into the detail of ``session``'s (IST) idea events. ``connect`` is the idea
    store's own ``connect`` (WAL + busy_timeout); only SELECTs are run."""
    from orchestrator.ideas.series import IST
    floor = (session - timedelta(days=1)).isoformat()   # a broad text bound; the IST day is checked per row below
    out: list[dict] = []
    with connect() as conn:
        rows = conn.execute("SELECT at, detail_json FROM idea_events WHERE at >= ? AND detail_json LIKE ?",
                            (floor, '%"backtest_gate"%')).fetchall()
    for at, detail_json in rows:
        try:
            moment = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
            day = (moment.astimezone(IST) if moment.tzinfo else moment).date()
            gate = json.loads(detail_json).get("backtest_gate")
        except (TypeError, ValueError):
            continue
        if day == session and isinstance(gate, dict):
            out.append(gate)
    return out


def version_status() -> dict:
    """CURRENT / STALE: is the gate cache's latest complete run built for the version this code computes."""
    from orchestrator import backtest_freshness
    return backtest_freshness.version_status()


def gate_mode() -> str | None:
    from orchestrator.ideas import backtest_gate
    return str((backtest_gate.load_settings().get("gate") or {}).get("mode", "off"))


def _ist_clock(value) -> str | None:
    from orchestrator.ideas.series import IST
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return f"{moment.astimezone(IST):%d %b %H:%M} IST" if moment.tzinfo else None


def _names(items: list[str], limit: int = 4) -> str:
    shown = ", ".join(items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


def version_reason(version: dict) -> str:
    """Plain words for a STALE version: the running rebuild's progress, else which inputs changed (never 'no reason')."""
    rebuild = version.get("rebuild") or {}
    if rebuild.get("state") == "RUNNING":
        fo, equity = rebuild.get("fo") or {}, rebuild.get("equity") or {}
        if equity:
            done = f"F&O symbols done, {equity.get('done')} of {equity.get('total')} stocks"
        elif fo:
            done = f"{fo.get('done')} of {fo.get('total')} symbols"
        else:
            done = "starting"
        started = _ist_clock(rebuild.get("started_at"))
        text = f"rebuilding for the new version: {done}" + (f" (started {started})" if started else "")
        if rebuild.get("version") and rebuild.get("version") != version.get("version"):
            text += "; it was started for an earlier version, so one more rebuild follows"
        return text
    changed, built_for = version.get("changed"), version.get("built_for")
    after = "they are rebuilt after 15:45 or tonight"
    if rebuild.get("state") == "UNREADABLE":
        after += f" (the rebuild progress file could not be read: {rebuild.get('error')})"
    if built_for is None:
        return f"no backtest results are built yet; {after}"
    if changed:
        return f"results were built for an older version; changed since: {_names(changed)}; {after}"
    if changed is None:
        return (f"results were built for an older version ({built_for}; the running code is {version.get('version')}); "
                f"that run did not record its input files, so which file changed is not known; {after}")
    return f"results were built for an older version (the version rule itself changed); {after}"


def assess(*, session: date, version: dict | None, counts: dict | None, mode: str | None,
           observed_at: datetime, error: str | None = None) -> dict:
    """Pure: the state and the plain sentence for the Operations page."""
    counts = counts or {"checked": 0, "blind": 0, "with_figure": 0, "held_on_older": 0, "blind_share": None}
    base = {"session": session.isoformat(), "observed_at": observed_at.isoformat(), "mode": mode,
            "version_state": (version or {}).get("state"), "running_version": (version or {}).get("version"),
            "cache_built_for": (version or {}).get("built_for"), **counts,
            "source": "idea events (stored backtest_gate verdicts) + gate cache runs"}
    if error or version is None:
        return {**base, "state": UNKNOWN,
                "message": f"Whether today's backtest checks had their figures is unknown ({error or 'no version'})."}
    share = f"{counts['blind']} of {counts['checked']} of today's entry checks"
    if counts["checked"]:
        share += f" ({counts['blind_share']:.0%})"
    # T-2077 (owner 26 Oct 2026): in enforce_negative a verdict with no figure is held too
    effect = (f" {counts.get('held_on_older', 0)} of them were held on the older version's negative figure; the "
              "others were held with no backtest figure." if mode == "enforce_negative"
              else " They carry no backtest figure.")
    if version.get("state") != "CURRENT":
        reason = version_reason(version)
        return {**base, "state": BLIND, "plain_reason": reason, "changed": version.get("changed"),
                "rebuild": version.get("rebuild"),
                "message": (f"Backtest results were built for another code version ({version.get('built_for')}; the "
                            f"running code is {version.get('version')}), so every new entry check has no backtest "
                            f"figure until the rebuild: {reason}. {share} had none." + effect)}
    if counts["blind"]:
        return {**base, "state": BLIND_EARLIER,
                "plain_reason": (f"results are current again; earlier today {counts['blind']} of {counts['checked']} "
                                 "entry checks had no backtest figure (before the rebuild)"),
                "message": (f"Backtest results are current again, but earlier today {share} had no backtest figure "
                            f"(code version change before the rebuild)." + effect)}
    return {**base, "state": OK, "message": "Every backtest check today used results built for the running code."}


def current(connect: Callable | None, now: datetime | None = None) -> dict:
    """Live assessment; never raises (an unreadable input is UNKNOWN with the reason)."""
    from orchestrator.ideas.series import IST
    now = now or datetime.now(timezone.utc)
    session = now.astimezone(IST).date()
    version = counts = mode = None
    error = None
    try:
        version = version_status()
        mode = gate_mode()
        counts = todays_share(todays_verdicts(connect, session)) if connect is not None else None
    except Exception as exc:  # noqa: BLE001 - unknown is stated, never "OK"
        error = type(exc).__name__
    return assess(session=session, version=version, counts=counts, mode=mode, observed_at=now, error=error)


def current_cached(connect: Callable | None) -> dict:
    """``current()`` at most once a minute (the version hash reads every fingerprinted file)."""
    with _lock:
        if _cache["value"] is not None and clock.monotonic() - _cache["at"] < _CACHE_SECONDS:
            return dict(_cache["value"])
    value = current(connect)
    with _lock:
        _cache.update(at=clock.monotonic(), value=value)
    return dict(value)


def alert(watch: dict | None) -> dict | None:
    """The batch-health WARNING for a blind state (None when OK / unknown / absent)."""
    if not watch or watch.get("state") not in (BLIND, BLIND_EARLIER):
        return None
    return {"severity": "WARNING", "kind": "BACKTEST_VERSION_MISMATCH", "job": "backtest_run",
            "session": watch.get("session"), "at": watch.get("observed_at"), "attempts": None,
            "reason": watch.get("state"), "plain_reason": watch.get("plain_reason"), "message": watch.get("message")}


def log_at_startup(connect: Callable | None) -> dict:
    """Startup line (api.py lifespan): a warning when the running code's version has no backtest results."""
    watch = current(connect)
    if watch["state"] in (BLIND, BLIND_EARLIER, UNKNOWN):
        log.warning("backtest_version_mismatch", extra={"log_event": "backtest_version_mismatch", "log_fields": {
            k: watch.get(k) for k in ("state", "mode", "running_version", "cache_built_for", "checked", "blind",
                                      "blind_share")}})
    return watch
