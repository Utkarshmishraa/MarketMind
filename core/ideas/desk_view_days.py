"""T-3293 (owner 10 Nov 2026): the Desk's prepared read for another day, keyed by a Test a day run or a session.

GET /api/ideas/desk/view?testRun=<run id> and ?review=<today|alerts|YYYY-MM-DD> (ideas/desk_view_router.py) answer from
here: the body is built on demand off the event loop (ideas/desk_view_day.py) and kept (DAYS_KEPT, oldest dropped
first). A finished run never changes, so it is kept as it is; the review of the session in hand is read again after
REVIEW_TODAY_SECONDS, an older session is kept. The live Desk view (desk_view_router.DeskView) is untouched: nothing
here runs on its path. A failed read is served with its reason and not kept, so the next read tries again. The inputs
are read through the service's own routes, in-process (the Test a day report route and the session's end-of-day read),
so their owners keep their reads and gates.
Decision support only: nothing here approves, sizes or orders anything.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import date, datetime

from ideas import desk_view_day

monotonic = time.monotonic       # tests replace it
DAYS_KEPT = 16                   # replay runs and reviewed sessions kept
REVIEW_TODAY_SECONDS = 60.0      # the review of the session in hand is read again after this
RUN_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
REVIEW_WORDS = ("today", "alerts")
STORY_PATH = "/api/ideas/list/why-quiet/day"
REPORT_PATH = "/api/ideas/test-day/runs/{run_id}/report"


class ReviewValueError(ValueError):
    """A ``review`` value that is neither a word the links use nor a date."""


def _reason(exc: BaseException) -> str:
    detail = getattr(exc, "detail", None)
    if isinstance(detail, str) and detail:
        return detail
    return exc.args[0] if exc.args and isinstance(exc.args[0], str) else type(exc).__name__


def _raw(body: dict) -> bytes:
    return json.dumps(body, separators=(",", ":"), default=str).encode()


class DayViews:
    """The kept bodies of the other days the Desk was asked for."""

    def __init__(self, replay=None, story=None) -> None:
        self.replay = replay                    # (run_id) -> (report, lane rows) | raises (sync: file reads)
        self.story = story                      # (session ISO date) -> the day story | raises (sync: store reads)
        self.kept: dict[tuple, tuple[float, bytes]] = {}
        self.stats = {"builds": 0, "served": 0}

    def _keep(self, key: tuple, raw: bytes) -> bytes:
        self.kept.pop(key, None)
        self.kept[key] = (monotonic(), raw)
        while len(self.kept) > DAYS_KEPT:
            self.kept.pop(next(iter(self.kept)))
        return raw

    async def run(self, run_id: str) -> bytes:
        """The replayed day of one Test a day run (labelled SIMULATED)."""
        key = ("run", run_id)
        if key in self.kept:
            self.stats["served"] += 1
            return self.kept[key][1]
        self.stats["builds"] += 1
        try:
            if self.replay is None:
                raise LookupError("the Test a day runs are not available here")
            report, lane = await asyncio.to_thread(self.replay, run_id)
            body = await asyncio.to_thread(desk_view_day.replay_body, run_id, report, lane)
        except Exception as exc:  # noqa: BLE001 - the page says why; a later read tries again
            return _raw(desk_view_day.replay_body(run_id, None, None, error=f"this replay could not be read: {_reason(exc)}"))
        return self._keep(key, _raw(body))

    async def review(self, session: str, today: str) -> bytes:
        """One session's ideas and alerts."""
        key = ("review", session)
        kept = self.kept.get(key)
        if kept is not None and (session != today or monotonic() - kept[0] < REVIEW_TODAY_SECONDS):
            self.stats["served"] += 1
            return kept[1]
        self.stats["builds"] += 1
        try:
            if self.story is None:
                raise LookupError("the session's read is not available here")
            story = await asyncio.to_thread(self.story, session)
            body = desk_view_day.review_body(session, story)
        except Exception as exc:  # noqa: BLE001
            return _raw(desk_view_day.review_body(session, None, error=f"this session could not be read: {_reason(exc)}"))
        return self._keep(key, _raw(body))


def _body_of(answer) -> dict:
    """A route's answer as a dict (an encoded Response of an off-loop route, or the dict itself)."""
    if isinstance(answer, dict):
        return answer
    return json.loads(getattr(answer, "body", b"") or b"{}")


def _route(app, path: str):
    return next(r for r in app.routes if getattr(r, "path", None) == path)


def replay_reader(app):
    """(run_id) -> (report, the lane's decisions) through the Test a day API's own report route (GET REPORT_PATH,
    in-process: its owner reads the run folder, and its TEST gate refuses while the market session is live). The
    decisions are the report's per-trigger table: each carries the facts the lane judged it on (NIFTY's regime, the
    rule)."""
    def read(run_id: str) -> tuple[dict, list[dict]]:
        report = _body_of(_route(app, REPORT_PATH).endpoint(run_id=run_id))
        return report, [r for r in (report.get("option_lane") or {}).get("rows") or [] if isinstance(r, dict)]
    return read


def review_session(value: str, now: datetime) -> str:
    """The session a ``review`` value names: 'today' / 'alerts' = the session in hand, else the last one (the session
    calendar, shared.session); a date as it is."""
    if value in REVIEW_WORDS:
        import shared.session
        from ideas.ideas.series import IST
        return shared.session.previous_session(now.astimezone(IST).date(), inclusive=True).isoformat()
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ReviewValueError("review must be today, alerts or a date YYYY-MM-DD") from None


def story_reader(app):
    """(session) -> the session's end-of-day read through the ideas service's own route (GET STORY_PATH), in-process:
    no copy of its store access here."""
    def read(session: str) -> dict:
        return _body_of(_route(app, STORY_PATH).endpoint(session=date.fromisoformat(session)))
    return read
