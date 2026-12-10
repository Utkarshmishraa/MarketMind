"""T-3891 (system check 17 Nov 2026): a stopped host watchdog no longer silences the price-stream alert.

The only live detection of a stalled price stream was the host watchdog's incident list (``ops_facts``), and a list that
is missing, malformed or older than WATCHDOG_STALE_SECONDS changes nothing there. So with the Windows watchdog task
stopped, a later stall of the collector raised no alert at all: the capture-loss alert only comes from the after-close
check. Two facts close that hole, both through the ONE alert service, both critical ``SERVICE_DOWN`` rows of the
watchdog producer (so the first fresh watchdog report resolves them, as it resolves any incident it no longer lists):

* in session (shared.session: F&O in continuous trading) a watchdog report that cannot be trusted raises ONE "Host
  watchdog not reporting" alert per session;
* while that holds, the Ideas service reads the collector's own readiness itself (the collector's /health read: the
  collector judges ``ticks_flowing`` against its own stale limit) as a second, independent signal: not flowing, or no
  answer, is ONE "Live price stream down" alert, cleared when ticks flow again.

Outside the session and with a fresh report nothing here is judged. Nothing here restarts anything (a capture problem is
an alert, never a restart) and nothing touches an order.
"""
from __future__ import annotations

from datetime import datetime

import shared.session
from ideas.alerts import service
from ideas.alerts.model import NOTIFYING, RESOLVE, Fact, parse_time
from ideas.clock import ist_hhmm
from ideas.service_restart import WATCHDOG_STALE_SECONDS

WATCHDOG, SERVICE_DOWN, CATEGORY = "watchdog", "SERVICE_DOWN", "SERVICE"   # as ops_facts (one producer, one kind)
NOT_REPORTING, SELF_CHECK = "not_reporting", "stream_down"
TRADING_SEGMENT = "FO"   # the stream is expected while F&O trades (the cash segments end earlier)


def silent_in_session(body, trusted: bool, now: datetime, schedule=None) -> dict | None:
    """{session, since, minutes} while the watchdog's report cannot be trusted in session; None otherwise (a fresh
    report, the market not trading, or a day the calendar does not verify: nothing is judged)."""
    sched = schedule or shared.session.load()
    if trusted or not sched.in_continuous(now, TRADING_SEGMENT):
        return None
    day = shared.session.session_of(now, sched)
    if day is None:
        return None
    checked = parse_time(body.get("checked_at")) if isinstance(body, dict) else None
    return {"session": day.isoformat(), "since": checked,
            "minutes": int((now - checked).total_seconds() // 60) if checked is not None else None}


def stream_problem(engine: dict | None, error: str | None) -> str | None:
    """Why the price stream is down by the collector's own readiness, None when ticks flow (or are not expected)."""
    if engine is None:
        return f"the live price collector did not answer its own health read ({error or 'no reply'})"
    readiness = engine.get("readiness") if isinstance(engine.get("readiness"), dict) else {}
    if readiness.get("ticks_flowing") is not False:
        return None
    age = readiness.get("last_tick_age_s")
    last = f"; the last tick is {float(age):.0f} s old" if isinstance(age, (int, float)) else ""
    return f"the collector says no tick arrived within its stale limit{last}"


def _detail(service_name: str, label: str, stage: str, what: str, since: datetime | None) -> dict:
    return {"service": service_name, "label": label, "stage": stage, "kind": "stream" if stage == SELF_CHECK else "watchdog",
            "restarted": False, "restarted_at": None, "restarted_by": None,
            "since": since.isoformat() if since is not None else None, "capture": service_name == "collector",
            "restart_offer": False, "what": what[:300], "incident": None}


def watchdog_fact(silent: dict, now: datetime) -> Fact:
    since = silent["since"]
    age = (f"Its last report is {silent['minutes']} min old (limit {WATCHDOG_STALE_SECONDS // 60} min)" if since is not None
           else "No readable report from it was found")
    title = ("Host watchdog not reporting" + (f" since {ist_hhmm(since)}" if since is not None else "")
             + ": a stopped service would raise no alert")
    what = (f"{age}. Until it reports again no service problem is alerted or restarted by it; the Ideas service checks "
            "the live price collector itself. Start the watchdog task on the PC.")
    return Fact(kind=SERVICE_DOWN, subject=f"service:watchdog#not-reporting-{silent['session']}", severity="critical",
                producer=WATCHDOG, producer_ref=f"{WATCHDOG}:not-reporting:{silent['session']}", at=now,
                category=CATEGORY, title=title, detail=_detail("watchdog", "Host watchdog", NOT_REPORTING, what, since),
                data_as_of=since, data_source="ideas self-check")


def stream_subject(silent: dict) -> str:
    return f"service:collector:stream#self-check-{silent['session']}"


def stream_fact(silent: dict, problem: str, now: datetime) -> Fact:
    what = (f"Seen by the Ideas service's own check while the host watchdog is not reporting: {problem}. "
            "Nothing was restarted.")
    return Fact(kind=SERVICE_DOWN, subject=stream_subject(silent), severity="critical", producer=WATCHDOG,
                producer_ref=f"{WATCHDOG}:self-check:{silent['session']}", at=now, category=CATEGORY,
                title="Live price stream down in session: ticks are not arriving",
                detail=_detail("collector", "Live price collector", SELF_CHECK, what, None), data_as_of=now,
                data_source="collector readiness")


def report_in(conn, silent: dict, problem: str | None, now: datetime, bus=None) -> dict:
    """The two facts of a silent watchdog inside the caller's transaction: its own alert (once per session; a repeat
    is the same open alert) and the collector's stream alert (raised while ``problem``, resolved when it is gone)."""
    out = {"fired": 0, "resolved": 0}
    facts = [watchdog_fact(silent, now)]
    if problem:
        facts.append(stream_fact(silent, problem, now))
    else:
        row = next((r for r in service.read(conn, open_only=True, now=now, limit=5000)
                    if r.get("producer") == WATCHDOG and r["subject"] == stream_subject(silent)), None)
        if row is not None:   # ticks flow again: cleared under the open alert's own firing day (its id)
            facts.append(Fact(kind=SERVICE_DOWN, subject=row["subject"], severity="critical", producer=WATCHDOG,
                              producer_ref="", at=parse_time(row.get("first_fired_at")) or now, status="cleared"))
    for fact in facts:
        decision = service.report_in(conn, fact, now, bus)["decision"]
        out["fired"] += decision in NOTIFYING
        out["resolved"] += decision == RESOLVE
    return out


COLLECTOR_TIMEOUT_S = 2.0   # one read never waits longer


def collector_health() -> tuple[dict | None, str | None]:
    """The collector's /health read (ideas.collector_health, the reader the System page uses), bounded by the alert
    producers' one read timeout; (None, why) when it does not answer."""
    from ideas import collector_health as reader
    return reader.read(COLLECTOR_TIMEOUT_S)
