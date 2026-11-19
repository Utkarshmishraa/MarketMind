"""The what-changed feed as one service object (T-3755 slice 2): ``ingest`` turns detector candidates into stored items
(headline guard, score, 30-minute dedupe), ``view`` is the read model of GET /api/ideas/changes (the pinned top 5 and
the folded rest of one session, each line with how often that kind of change mattered before).

INFORMATION ONLY: the feed never sounds, gates, sizes, approves or silences an idea. Times come in; the clock is the
caller's (the route passes ``ideas.clock``), so a test fixes it.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from ideas import clock as clk
from ideas.changes import config as cc
from ideas.changes import feed
from ideas.changes.store import ChangeStore

_log = logging.getLogger(__name__)

LABEL = cc.STATUS   # UNCALIBRATED
NOTE = ("What moved for your positions, then the names you watch, then the market. Information only: it never sounds, "
        "never blocks and never suggests a trade. Each line says how often that kind of change followed through before.")
EMPTY_NOTE = "Nothing has moved enough to list yet."
def _session_of(at: datetime) -> str:
    """The IST trading day an instant belongs to (the session key of stored items)."""
    return at.astimezone(clk.IST).date().isoformat()


TIER_ORDER = ("position", "watch", "market")


class ChangesFeed:
    def __init__(self, store: ChangeStore, cfg: dict | None = None):
        self.store = store
        self.cfg = cfg if cfg is not None else cc.load()

    # -- write side (the worker's pass) ---------------------------------------------------------------------------------
    def ingest(self, candidates: list[dict], now: datetime) -> list[dict]:
        """Candidates -> stored items. A candidate whose headline the guard refuses is dropped and counted in the log (a
        bad line is never shown); one already said inside ``feed.dedupe_minutes`` in the same direction is not said again."""
        built, rejected = [], 0
        records: dict[str, dict] = {}
        for cand in candidates:
            cls = cand["class"]
            if cls not in records:
                records[cls] = self.store.record(cls, self.cfg)
            try:
                # every stored time is in IST, so the store's text comparison of times is a time comparison
                built.append(feed.build_item({**cand, "at": cand["at"].astimezone(clk.IST)}, self.cfg, records[cls],
                                             as_of=now.astimezone(clk.IST)))
            except feed.HeadlineRejected as exc:
                rejected += 1
                _log.warning("changes_headline_rejected class=%s reason=%s", cls, str(exc)[:80])
        if rejected:
            _log.info("changes_headlines_rejected count=%d", rejected)
        if not built:
            return []
        window = timedelta(minutes=float(self.cfg["feed"]["dedupe_minutes"]))
        recent = self.store.items(since=(min(datetime.fromisoformat(i["at"]) for i in built) - window).astimezone(clk.IST).isoformat(),
                                  limit=1000)
        fresh = feed.dedupe(built, recent, self.cfg)
        by_session: dict[str, list[dict]] = {}
        for item in fresh:
            by_session.setdefault(_session_of(datetime.fromisoformat(item["at"])), []).append(item)
        for session, items in by_session.items():
            self.store.add(items, session, now)
        return fresh

    # -- read side (GET /api/ideas/changes) -----------------------------------------------------------------------------
    def view(self, now: datetime, *, since: str | None = None, limit: int | None = None, tier: str | None = None) -> dict:
        """{status, label, session, last_session, as_of, note, pinned, folded, count}. With no ``since`` the session is
        today's, else the last one that has items (said so: ``last_session``)."""
        if tier is not None and tier not in TIER_ORDER:
            raise ValueError(f"tier must be one of {', '.join(TIER_ORDER)}")
        today = _session_of(now)
        session = None
        if not since:
            session = today if self.store.items(session=today, limit=1) else self.store.latest_session()
        since = datetime.fromisoformat(since).astimezone(clk.IST).isoformat() if since else None
        items = self.store.items(session=session, since=since, tier=tier, limit=int(self.cfg["feed"]["default_limit"]) * 4)
        ranked = feed.rank(items, self.cfg, limit)
        return {"status": "OK" if items else "EMPTY", "label": LABEL, "information_only": True,
                "session": session, "last_session": bool(session and session != today), "as_of": now.isoformat(),
                "note": NOTE if items else EMPTY_NOTE, "count": len(items),
                "pinned": ranked["pinned"], "folded": ranked["folded"]}
