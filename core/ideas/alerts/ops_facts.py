"""T-2126 (owner 28 Oct: "service down = a critical alert"): the watchdog's service incidents as facts of the ONE alert
service.

The host watchdog (deploy/docker/watchdog.py service_incidents) publishes one incident per service problem in
``<MARKETMIND_STATE_DIR>/service-alerts.json`` (the read-only watchdog folder decisions already mounts for restarts.json):
a container unhealthy, down, restarted, whose restart failed or whose restart budget is used, and the collector's price
stream down or silent in session. On every monitor worker pass this producer reports each incident as ONE CRITICAL
``SERVICE_DOWN`` fact (producer ``watchdog``; subject = the incident, so one problem is one alert and a later problem is
a new one, quiet-until-new included), moves the open alert's title with the incident's stage ("Trades service down -
restarted 18:02" -> "... restart failed: tap Restart"; a stage that needs the user again alerts once more), and resolves
it when the watchdog no longer lists the incident (the service is healthy again). A watchdog file that is missing,
malformed or older than WATCHDOG_STALE_SECONDS changes nothing: no incident is raised or resolved on data that old.
T-3891: in session that silence is itself one alert, with the collector's own readiness as a second signal
(``watchdog_silent``).

The alert carries what failed, whether it was restarted and whether the owner's Restart button (T-1519 request path) is
offered: never for a capture service (the collector) inside the change freeze, never for a stream incident. Nothing
here restarts anything, and nothing here touches an order.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime
from pathlib import Path

from ideas.alerts import service
from ideas.alerts.model import NOTIFYING, REFRESH, RESOLVE, Fact, parse_time
from ideas.clock import ist_hhmm
from ideas.service_restart import WATCHDOG_STALE_SECONDS
from shared.contracts.alert_types import CAPTURE_LOSS

_log = logging.getLogger(__name__)
WATCHDOG = "watchdog"
SERVICE_DOWN = "SERVICE_DOWN"
CATEGORY = "SERVICE"
ALERTS_FILE = "service-alerts.json"
SCHEMA = "mm.service_alerts.v1"
NEEDS_YOU = ("restart_failed", "budget_exhausted")   # stages that ask the user to act: they alert again
LABELS = {"web": "Web app", "broker": "Broker", "ideas": "Ideas", "trades": "Trades",
          "market-data": "Market data", "collector": "Live price collector", "jobs": "Jobs and recorder", "ai": "AI"}
# what the app shell's alert box reads (feed.service_only -> /monitor view=alerts `service`)
VIEW_KEYS = ("service", "label", "stage", "kind", "restarted", "restarted_at", "restarted_by", "since", "capture",
             "restart_offer", "what")


def _hm(raw) -> str:
    return ist_hhmm(parse_time(raw)) or ""


def title_of(inc: dict) -> str:
    """The alert's one line in plain words: what is down, whether it was restarted, what to do."""
    label = LABELS.get(str(inc.get("service")), str(inc.get("service") or "A"))
    stage, offer = inc.get("stage"), bool(inc.get("restart_offer"))
    act = "tap Restart" if offer else "restart it by hand after the session" if inc.get("capture") else "see its log"
    if stage == "stream_down":
        return "Live price stream down in session: ticks are not arriving"
    if stage == "unhealthy":
        return f"{label} service not healthy: the watchdog restarts it if it stays so"
    if stage == "restarted":
        by = " by Docker" if inc.get("restarted_by") == "docker" else ""
        return f"{label} service down - restarted{by} {_hm(inc.get('restarted_at'))}".rstrip()
    if stage == "restart_failed":
        return f"{label} service down - restart failed: {act}"
    if stage == "budget_exhausted":
        return f"{label} service still down after the watchdog's restarts: {act}"
    return f"{label} service down: {act}"


def detail_of(inc: dict) -> dict:
    return {"service": inc.get("service"), "label": LABELS.get(str(inc.get("service")), inc.get("service")),
            "stage": inc.get("stage"), "kind": inc.get("kind"), "restarted": bool(inc.get("restarted")),
            "restarted_at": inc.get("restarted_at"), "restarted_by": inc.get("restarted_by"), "since": inc.get("since"),
            "capture": bool(inc.get("capture")), "restart_offer": bool(inc.get("restart_offer")),
            "what": str(inc.get("reason") or "")[:300], "incident": inc.get("id")}


def subject_of(inc: dict) -> str:
    key = f"{inc.get('service')}:stream" if inc.get("kind") == "stream" else str(inc.get("service"))
    return f"service:{key}#{inc.get('id')}"


def fact_of(inc: dict, now: datetime) -> Fact:
    return Fact(kind=SERVICE_DOWN, subject=subject_of(inc), severity="critical", producer=WATCHDOG,
                producer_ref=f"{WATCHDOG}:{inc.get('id')}:{inc.get('stage')}", at=now, category=CATEGORY,
                title=title_of(inc), detail=detail_of(inc), data_as_of=parse_time(inc.get("updated_at")),
                data_source="watchdog")


def fresh_body(body, now: datetime) -> tuple[dict | None, str]:
    """(the watchdog body, '') when it can be trusted now, else (None, why)."""
    if not isinstance(body, dict) or body.get("schema") != SCHEMA or not isinstance(body.get("incidents"), list):
        return None, "no service-alerts.json from the watchdog"
    checked = parse_time(body.get("checked_at"))
    if checked is None or (now - checked).total_seconds() > WATCHDOG_STALE_SECONDS:
        return None, "the watchdog has not reported recently"
    return body, ""


def report_ops_in(conn, body, now: datetime, bus=None) -> dict:
    """Report the watchdog's incidents to the alert service inside the caller's transaction. Returns counts."""
    body, why = fresh_body(body, now)
    if body is None:
        return {"skipped": why}
    open_rows = {r["subject"]: r for r in service.read(conn, open_only=True, now=now, limit=5000)
                 if r.get("producer") == WATCHDOG}
    out = {"fired": 0, "restaged": 0, "resolved": 0}
    current = set()
    for inc in body["incidents"]:
        if not isinstance(inc, dict) or not inc.get("id") or not inc.get("service"):
            continue
        fact = fact_of(inc, now)
        current.add(fact.subject)
        res = service.report_in(conn, fact, now, bus)
        if res["decision"] in NOTIFYING:
            out["fired"] += 1
        elif res["decision"] == REFRESH:   # the same incident at a new stage
            before = (open_rows.get(fact.subject) or {}).get("detail") or {}
            again = fact.detail["stage"] in NEEDS_YOU and before.get("stage") not in NEEDS_YOU
            if service.restage(conn, res["alert_id"], fact.title, fact.detail, now, renotify=again, bus=bus):
                out["restaged"] += 1
    for subject, row in open_rows.items():   # gone from the watchdog's list: the service is healthy again
        if subject in current:
            continue
        cleared = Fact(kind=SERVICE_DOWN, subject=subject, severity="critical", producer=WATCHDOG, producer_ref="",
                       at=parse_time(row.get("first_fired_at")) or now, status="cleared")
        if service.report_in(conn, cleared, now, bus)["decision"] == RESOLVE:
            out["resolved"] += 1
    return out


# T-3186 / T-3190: a day's real capture loss (data_quality.reconcile_day, reconcile/capture-<session>.json) as ONE
# CAPTURE_LOSS alert (its own kind; it was a SERVICE_DOWN posing as a collector incident). It says in plain words which
# symbols lost data, how many minutes, and whether tonight's archive read can repair it. Severity "action" (alerts.yaml
# tiers.data: the web's urgency "watch"): the data is gone, nothing has to be done this minute. Owner rule: a capture problem
# is an alert, never an automatic restart, so the alert carries no service block and no Restart offer at all. It stays until
# the recovery fills it (owner 7 Nov) or a newer session's check replaces it.
CAPTURE_CHECK = "capture_check"
LOSS_VERDICT = "LOSS"
CAPTURE_SEVERITY = "action"
CAPTURE_CATEGORY = "DATA"
NAMES_SHOWN = 4
# what the app shell's alert box reads (feed.service_only -> /monitor view=alerts `capture`); T-3342: with its reason
# (which minutes, the source, whether a planned deploy was running when it was raised) for the Desk row's line
CAPTURE_VIEW_KEYS = ("session", "symbols", "symbol_count", "minutes", "whole_day", "repair_tonight", "repair", "spans",
                     "source", "deploying", "why")
SPANS_SHOWN = 3
STATUS_FILE = "status.json"   # the host watchdog's status: ``maintenance`` is true while a planned deploy runs
IMPACT_ACT, IMPACT_INFO = "act", "info"


def read_capture(data_dir: Path | None) -> dict | None:
    """The newest session's capture check, or None."""
    return read_newest_report(data_dir, "capture-")


def read_newest_report(data_dir: Path | None, prefix: str) -> dict | None:
    """The newest session's ``reconcile/<prefix><session>.json``, or None."""
    if data_dir is None:
        return None
    try:
        newest = max((data_dir / "reconcile").glob(f"{prefix}*.json"), default=None)
        body = json.loads(newest.read_text(encoding="utf-8")) if newest else None
        return body if isinstance(body, dict) else None
    except (OSError, ValueError):
        return None


def _day_text(session: str) -> str:
    try:
        day = date.fromisoformat(session)
    except ValueError:
        return session
    return f"{day:%a} {day.day} {day:%b}"


def _names(symbols: list[str]) -> str:
    shown = symbols[:NAMES_SHOWN]
    more = len(symbols) - len(shown)
    if more:
        return f"{', '.join(shown)} and {more} more"
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"


def _repair(recovery: dict) -> tuple[bool, str]:
    """(can tonight's archive read repair it, the plain line). capture_recover writes the recovery block after close."""
    state = recovery.get("state")
    if state == "PARTLY":
        left = len(recovery.get("not_recovered") or [])
        return False, (f"Cannot be repaired from the archive tonight: Kite's history returned nothing for {left} of them. "
                       "Those minutes stay missing in replays.")
    if state == "KITE_GAP":   # T-3407: Kite's own answer: it keeps no history of these names
        gaps = sorted(recovery.get("gaps") or {})
        return False, (f"Cannot be repaired: Kite keeps no history of {_names(gaps) if gaps else 'them'}. "
                       "Those minutes stay missing in replays.")
    if state == "WAITING":
        return True, "Can be repaired tonight: the archive read waits for the Kite login or the session's end, then runs again."
    return True, "Can be repaired tonight: the after-close run reads Kite's minutes for them into the archive."


def _spans(minutes) -> str:
    """'10:01-10:03, 10:05' of a set of "HH:MM" minutes, at most SPANS_SHOWN runs (then 'and N more')."""
    def at(m: str) -> int:
        h, _, mm = m.partition(":")
        return int(h) * 60 + int(mm)
    try:
        order = sorted({str(m) for m in minutes}, key=at)
    except ValueError:
        return ""
    runs: list[list[str]] = []
    for m in order:
        if runs and at(m) == at(runs[-1][-1]) + 1:
            runs[-1].append(m)
        else:
            runs.append([m])
    shown = [r[0] if len(r) == 1 else f"{r[0]}-{r[-1]}" for r in runs[:SPANS_SHOWN]]
    more = len(runs) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more else "")


def _source(body: dict, whole: list[str], lost: dict) -> str:
    """T-3342: where the loss came from, from the check's own evidence (never a guess)."""
    outage = sorted({m for cls in ("indices", "stocks") for m in ((body.get(cls) or {}).get("outage_minutes") or [])})
    if outage:
        return f"a stream outage: most names lost the same minutes ({_spans(outage)})"
    if lost:
        return "gaps in those names' own ticks; the stream itself kept running"
    if whole:
        return "the collector stored no minute of it that day"
    return "the day's capture check against Kite's minute archive"


def capture_loss_of(body: dict, deploying: bool = False) -> dict:
    """The capture block of a LOSS check: which symbols, how many minutes (and which), the source, whether tonight's
    archive read repairs it, and (T-3342) whether a planned deploy was running when it was raised."""
    lost, gone_at, whole, minutes = {}, set(), [], 0
    for cls in ("indices", "stocks"):
        rows = body.get(cls) or {}
        for symbol, gone in (rows.get("lost") or {}).items():
            lost[str(symbol)] = len(gone or [])
            gone_at |= {str(m) for m in gone or []}
        for symbol in rows.get("absent") or []:
            whole.append(str(symbol))
            minutes += int(rows.get("minutes_each") or 0)
    minutes += sum(lost.values())
    symbols = [*sorted(whole), *sorted(lost, key=lambda s: (-lost[s], s))]
    tonight, repair = _repair(body.get("recovery") or {})
    view = {"session": body["session"], "symbols": symbols, "symbol_count": len(symbols), "minutes": minutes,
            "whole_day": sorted(whole), "repair_tonight": tonight, "repair": repair,
            "spans": ", ".join(x for x in ("the whole session" if whole else "", _spans(gone_at)) if x),
            "source": _source(body, whole, lost), "deploying": bool(deploying)}
    return {**view, "why": capture_why(view)}


def capture_why(view: dict) -> str:
    """T-3342: the alert's one reason line: what was lost, which minutes, the source, the repair. Plain words; it also
    reads a block stored before T-3342 (no spans / source)."""
    symbols = list(view.get("symbols") or [])
    who = _names(symbols) if symbols else "Some symbols"
    n = int(view.get("minutes") or 0)
    parts = [f"{_day_text(str(view.get('session') or ''))}: {who} lost {n} minute{'' if n == 1 else 's'}"
             + (f" ({view['spans']})" if view.get("spans") else "")]
    if view.get("source"):
        parts.append(f"Source: {view['source']}")
    if view.get("deploying"):
        parts.append("Raised while a planned deploy was running")
    if view.get("repair"):
        parts.append(str(view["repair"]).rstrip("."))
    return ". ".join(parts) + ". Nothing was restarted."


def capture_impact(view: dict, at: datetime | None, schedule=None) -> str:
    """T-3342: how urgent a capture loss is at ``at``: act only while the lost session is still trading (shared.session)
    with real minutes lost and no planned deploy recorded; a past session's loss (the after-close check, read off-market
    or the next day) or one raised during a planned deploy is info: nothing can be done about it now, and the repair
    runs by itself after the close. An unverified calendar day fails closed (act: never hidden on a guess)."""
    if view.get("deploying") or int(view.get("minutes") or 0) <= 0:
        return IMPACT_INFO
    if at is None:
        return IMPACT_ACT
    import shared.session
    sched = schedule or shared.session.load()
    current = shared.session.session_of(at, sched)
    if current is None:
        return IMPACT_ACT
    if str(view.get("session") or "") != current.isoformat():
        return IMPACT_INFO
    return IMPACT_ACT if sched.in_continuous(at, "CM_CAS") else IMPACT_INFO


def read_deploying(state_dir: Path | None) -> bool:
    """True while the host watchdog's status says a planned deploy runs (its maintenance flag); unreadable: False."""
    if state_dir is None:
        return False
    try:
        body = json.loads((state_dir / STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(body, dict) and body.get("maintenance") is True


def capture_title(view: dict) -> str:
    """One line: the day, which symbols, how many minutes. Plain words, no codes."""
    who = _names(view["symbols"]) if view["symbols"] else "Some symbols"
    whole = f" ({len(view['whole_day'])} missing the whole day)" if view["whole_day"] else ""
    minutes = f"{view['minutes']} minute{'' if view['minutes'] == 1 else 's'}" if view["minutes"] else "minutes"
    return f"Live data lost on {_day_text(view['session'])}: {who}, {minutes} in all{whole}. Nothing was restarted."


def report_capture_in(conn, body: dict | None, now: datetime, bus=None, deploying: bool = False) -> dict:
    """One CAPTURE_LOSS alert per session with a real loss; its words follow the recovery (one report per recovery state);
    an older session's alert, or one stored under an older kind, resolves. ``deploying`` (T-3342): the watchdog's
    maintenance flag at this pass, kept on the alert so the Desk bands it as info. Nothing here restarts anything."""
    out = {"fired": 0, "resolved": 0}
    if not body or not body.get("session"):
        return out
    subject = f"capture:{body['session']}"
    recovery = body.get("recovery") or {}
    # owner 7 Nov: filled from Kite history (backtest.tools.capture_recover) ends it; what cannot be recovered stays an alert
    loss = body.get("verdict") == LOSS_VERDICT and recovery.get("state") != "RECOVERED"
    rows = [r for r in service.read(conn, open_only=True, now=now, limit=5000) if r.get("producer") == CAPTURE_CHECK]
    mine = next((r for r in rows if loss and r["subject"] == subject and r["kind"] == CAPTURE_LOSS), None)
    if loss:
        view = capture_loss_of(body, deploying)
        # the open alert's own firing day keeps its id: a later pass (the recovery moves overnight) restages it, never a second
        at = (parse_time(mine.get("first_fired_at")) if mine else None) or now
        fact = Fact(kind=CAPTURE_LOSS, subject=subject, severity=CAPTURE_SEVERITY, producer=CAPTURE_CHECK,
                    producer_ref=f"{CAPTURE_LOSS}:{body['session']}:{recovery.get('state') or 'CHECKED'}", at=at,
                    category=CAPTURE_CATEGORY, title=capture_title(view)[:200],
                    detail={**view, "what": str(body.get("plain") or "")[:300]}, data_source=CAPTURE_CHECK)
        res = service.report_in(conn, fact, now, bus)
        if res["decision"] in NOTIFYING:
            out["fired"] += 1
        elif res["decision"] == REFRESH:   # the recovery moved on (repairable tonight or not): the words follow it
            service.restage(conn, res["alert_id"], fact.title, fact.detail, now, renotify=False, bus=bus)
    for row in rows:
        if row is mine:
            continue
        # a resolved session, or a row of the old kind (SERVICE_DOWN before T-3190): cleared under its own kind and id
        cleared = Fact(kind=row["kind"], subject=row["subject"], severity=row.get("severity") or CAPTURE_SEVERITY,
                       producer=CAPTURE_CHECK, producer_ref="", at=parse_time(row.get("first_fired_at")) or now,
                       status="cleared")
        if service.report_in(conn, cleared, now, bus)["decision"] == RESOLVE:
            out["resolved"] += 1
    return out


def read_body(state_dir: Path | None) -> dict | None:
    if state_dir is None:
        return None
    try:
        with open(state_dir / ALERTS_FILE, "rb") as handle:
            body = json.loads(handle.read(262144).decode("utf-8"))
        return body if isinstance(body, dict) else None
    except (OSError, ValueError, UnicodeDecodeError):
        return None


INDEX_FEED_CHECK = "index_feed_check"


def index_feed_incidents(health: dict | None) -> list[dict]:
    """T-4232: the collector's ``index_feed`` rows (collector/index_feed.view) that are an incident now: an index spot with
    no tick for the silence limit in its own continuous session, or whose 1-minute series trails its ticks."""
    block = (health or {}).get("index_feed") or {}
    return [r for r in block.get("indices") or [] if r.get("state") in ("silent", "series_behind")]


def index_feed_fact(row: dict, session: str, silent_s_limit: float, now: datetime) -> Fact:
    """One CAPTURE_LOSS alert per index and session ("BANKEX has had no ticks since 11:14"), worded from the verdict the
    collector built; the repair is the collector's own refill from Kite's candles."""
    label = str(row.get("label") or row.get("symbol"))
    minutes = max(1, int(float(row.get("silent_s") or 0) // 60)) if row.get("state") == "silent" else 1
    why = (f"{row.get('text') or label} The collector refills the missing minutes from Kite's candles by itself once the "
           f"index ticks again (silence limit {int(silent_s_limit)} s, UNCALIBRATED). Nothing was restarted.")
    view = {"session": session, "symbols": [label], "symbol_count": 1, "minutes": minutes, "whole_day": [],
            "repair_tonight": False, "repair": "Refilled from Kite's candles by the collector",
            "spans": f"since {row.get('since')}", "source": "the collector's own per-index tick check",
            "deploying": False, "why": why}
    return Fact(kind=CAPTURE_LOSS, subject=f"index-feed:{session}:{row.get('symbol')}", severity=CAPTURE_SEVERITY,
                producer=INDEX_FEED_CHECK, producer_ref=f"{INDEX_FEED_CHECK}:{session}:{row.get('symbol')}:{row.get('state')}",
                at=now, category=CAPTURE_CATEGORY, title=str(row.get("text") or label)[:200], detail=view,
                data_source=INDEX_FEED_CHECK)


def report_index_feed_in(conn, health: dict | None, now: datetime, bus=None) -> dict:
    """T-4232: every index spot in an incident is ONE open alert; one that ticks (and whose series is current) again
    resolves its alert. ``health``: the collector's /health body; None (not read, resting, not in session) changes
    nothing: no alert is raised or resolved on a read that did not happen. Nothing here restarts anything."""
    from ideas.clock import IST
    out = {"fired": 0, "resolved": 0}
    if not isinstance(health, dict) or not isinstance(health.get("index_feed"), dict):
        return out
    block = health["index_feed"]
    session = now.astimezone(IST).date().isoformat()
    now_bad = {r["symbol"]: r for r in index_feed_incidents(health)}
    for row in now_bad.values():
        res = service.report_in(conn, index_feed_fact(row, session, float(block.get("silent_after_s") or 0), now), now, bus)
        out["fired"] += res["decision"] in NOTIFYING
    for row in service.read(conn, open_only=True, now=now, limit=5000):
        if row.get("producer") != INDEX_FEED_CHECK:
            continue
        if row["subject"] in {f"index-feed:{session}:{symbol}" for symbol in now_bad}:
            continue
        cleared = Fact(kind=row["kind"], subject=row["subject"], severity=row.get("severity") or CAPTURE_SEVERITY,
                       producer=INDEX_FEED_CHECK, producer_ref="", at=parse_time(row.get("first_fired_at")) or now,
                       status="cleared")
        out["resolved"] += service.report_in(conn, cleared, now, bus)["decision"] == RESOLVE
    return out


def read_index_feed(now: datetime, collector=None) -> dict | None:
    """The collector's /health, asked only while an index is judged (its own continuous session, shared.session): off
    that window nothing is read, so a resting collector is never asked. None: not read or not answered."""
    import shared.session
    if shared.session.index_feed_judged_from(now) is None:
        return None
    if collector is None and not os.getenv("SIGNAL_ENGINE_URL", "").strip():
        return None                     # a machine or a test with no collector configured: nothing to ask
    from ideas.alerts import watchdog_silent
    body, _why = (collector or watchdog_silent.collector_health)()
    return body


def report_from_watchdog(store, now: datetime, state_dir: Path | None = None, collector=None, index_feed=None) -> dict:
    """The monitor worker pass's call (ideas/monitor_build._monitor_prepare, writes only). Never raises into the pass.
    ``collector``: the collector's health read (default watchdog_silent.collector_health), asked only while the
    watchdog is silent in session. ``index_feed`` (T-4232): the same read for the per-index silence check, asked only
    while an index is judged (its own continuous session); default the real reader when SIGNAL_ENGINE_URL is set."""
    if state_dir is None:
        raw = os.getenv("MARKETMIND_STATE_DIR", "").strip()
        state_dir = Path(raw) if raw else None
    try:
        body = read_body(state_dir)
        from ideas.alerts import watchdog_silent   # T-3891: a silent watchdog in session is itself an alert
        # (a machine with no watchdog folder configured has no watchdog to miss: nothing is judged there)
        silent = (watchdog_silent.silent_in_session(body, fresh_body(body, now)[0] is not None, now)
                  if state_dir is not None else None)
        # the collector's own readiness, read before the store's transaction (the second signal while it is silent)
        problem = watchdog_silent.stream_problem(*(collector or watchdog_silent.collector_health)()) if silent else None
        feed = read_index_feed(now, index_feed)   # T-4232: per-index silence, read only while an index is judged
        with store.connect() as conn:
            if not service.has_tables(conn):
                return {"skipped": "no alert tables"}
            out = report_ops_in(conn, body, now, getattr(store, "change_bus", None))
            out["index_feed"] = report_index_feed_in(conn, feed, now, getattr(store, "change_bus", None))
            if silent:
                out["watchdog"] = watchdog_silent.report_in(conn, silent, problem, now, getattr(store, "change_bus", None))
            raw = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
            out["capture"] = report_capture_in(conn, read_capture(Path(raw) if raw else None), now,
                                               getattr(store, "change_bus", None), read_deploying(state_dir))
            from ideas.alerts import backup_drive   # T-3353: the external backup drive, from the same watchdog folder
            out["drive"] = backup_drive.report_drive_in(conn, backup_drive.read_drive(state_dir), now,
                                                        getattr(store, "change_bus", None))
        if out.get("fired") or out.get("resolved"):
            _log.info("service_alerts fired=%s restaged=%s resolved=%s", out["fired"], out["restaged"], out["resolved"])
        return out
    except Exception:  # noqa: BLE001 - retried on the next pass; the watchdog keeps the incident until it is healthy
        _log.warning("service_alert_report_failed", exc_info=True)
        return {"skipped": "report failed"}


def feed_view(detail: dict) -> dict:
    """The compact ``service`` block of a feed row (the alert box's Restart button and wording)."""
    return {k: detail.get(k) for k in VIEW_KEYS}


def capture_view(detail: dict) -> dict:
    """T-3190: the compact ``capture`` block of a CAPTURE_LOSS feed row (symbols, minutes, repair; never a restart)."""
    return {k: detail.get(k) for k in CAPTURE_VIEW_KEYS}
