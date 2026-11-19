"""The watcher: one post in, parsed, kept, and (for an idea) checked; one day out, as a report row.

``Watcher.handle`` is the whole per-post chain (parse -> trade book -> store -> evidence). ``finalize_day`` runs after the
close, once the day's recorded bars are final: the after-day check of every trade of the day and the day's report row for
Research. Both are pure over their readers, so a replay of a recorded day runs the very same chain with a fixed clock.
"""
from __future__ import annotations

import logging
import threading
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from aiad.channel_watch import base_rates, store
from aiad.channel_watch.contracts import IST, Post
from aiad.channel_watch.evidence import LABEL, EvidenceBuilder
from aiad.channel_watch.parser import Applied, TradeBook, parse
from aiad.channel_watch.readers import Readers
from aiad.channel_watch.source import ChannelSource
from aiad.channel_watch.window import Clock

log = logging.getLogger(__name__)   # routed through shared logging by the service setup


class Watcher:
    """Holds the open trades of the last days in memory and the store behind them. ``now`` is injectable (a replay reads the post's time)."""

    def __init__(self, readers: Readers, clock: Clock, *, db: Any | None = None, now: Callable[[], datetime] | None = None,
                 replay: bool = False, table: dict[str, Any] | None = None) -> None:
        self.readers, self.clock, self.replay = readers, clock, replay
        self._now = now or (lambda: datetime.now(IST))
        self._db_path = db
        self._table = table
        self._lock = threading.Lock()
        conn = store.connect(db)
        try:
            self.book = TradeBook(store.open_trades(conn, self._now().date().isoformat()))
        finally:
            conn.close()

    def _rates(self) -> dict[str, Any] | None:
        return self._table if self._table is not None else base_rates.load_table()

    def handle(self, post: Post) -> dict[str, Any]:
        """Process one post. Returns a small summary (kind, trade id, whether evidence was built)."""
        with self._lock:
            conn = store.connect(self._db_path)
            try:
                if store.post_exists(conn, post.post_id):
                    return {"post_id": post.post_id, "kind": "duplicate"}
                applied = self.book.apply(post)
                store.save_post(conn, post, applied)
                if applied.trade is not None:
                    store.save_trade(conn, applied.trade)
                out = {"post_id": post.post_id, "kind": applied.kind, "trade_id": applied.trade.trade_id if applied.trade else None,
                       "evidence": False}
                if applied.kind == "idea" and applied.trade is not None and "post already applied" not in applied.flags:
                    now = post.at if self.replay else self._now()
                    try:
                        ev = EvidenceBuilder(self.readers, self.clock, self._rates(), now).at_idea(applied.trade, replay=self.replay)
                    except Exception as exc:  # noqa: BLE001 - one idea's failed evidence is stored as such and logged, the watch goes on
                        log.warning("channel_watch_evidence_failed error=%s", type(exc).__name__)
                        ev = {"label": LABEL, "state": "ERROR", "reason": f"the evidence could not be built ({type(exc).__name__})"}
                    store.save_evidence(conn, applied.trade.trade_id, now, at_idea=ev)
                    out["evidence"] = True
                store.set_meta(conn, "last_post_at", post.at.isoformat(timespec="seconds"))
                return out
            finally:
                conn.close()

    def edit(self, post: Post) -> dict[str, Any]:
        """The channel edited a post we kept: the new text replaces the old (the old is kept), the trade follows it, and an idea's
        evidence is built again. A post we never kept, or kept as a late read, is not touched."""
        with self._lock:
            conn = store.connect(self._db_path)
            try:
                held = store.post_row(conn, post.post_id)
                if held is None or held["kind"] == "late read":
                    return {"post_id": post.post_id, "kind": "edit_ignored", "reason": "the edited post was not kept as a new post"}
                if held["text"] == post.text:
                    return {"post_id": post.post_id, "kind": "unchanged"}
                parsed = parse(post.text)
                applied = self.book.edit(post, parsed)
                now = post.at if self.replay else self._now()
                if applied is None:   # chatter, a watchlist or an unlinked update: only the text and its kind change
                    applied = Applied(parsed.kind, flags=list(parsed.flags))
                store.save_edit(conn, post, applied, held["text"], now)
                out = {"post_id": post.post_id, "kind": "edited", "post_kind": applied.kind,
                       "trade_id": applied.trade.trade_id if applied.trade else None, "evidence": False}
                if applied.trade is not None:
                    store.save_trade(conn, applied.trade)
                    if applied.kind == "idea" and post.post_id == applied.trade.idea_post_id:
                        try:
                            ev = EvidenceBuilder(self.readers, self.clock, self._rates(), now).at_idea(applied.trade, replay=self.replay)
                        except Exception as exc:  # noqa: BLE001 - stored as such and logged, the watch goes on
                            log.warning("channel_watch_evidence_failed error=%s", type(exc).__name__)
                            ev = {"label": LABEL, "state": "ERROR", "reason": f"the evidence could not be built ({type(exc).__name__})"}
                        store.save_evidence(conn, applied.trade.trade_id, now, at_idea=ev)
                        out["evidence"] = True
                return out
            finally:
                conn.close()

    def finalize_day(self, day: date) -> dict[str, Any]:
        """After the close: the after-day check of every trade of ``day`` that has none, then the day's report row."""
        with self._lock:
            conn = store.connect(self._db_path)
            try:
                now = self._now()
                builder = EvidenceBuilder(self.readers, self.clock, self._rates(), now)
                for trade in store.trades_without_after_day(conn, day.isoformat()):
                    held = next((t for t in store.trades_of(conn, day.isoformat()) if t["trade_id"] == trade.trade_id), None)
                    contract = ((held or {}).get("evidence") or {}).get("contract") or {"state": "UNMAPPED", "reason": "no contract was mapped"}
                    try:
                        after = builder.after(trade, contract)
                    except Exception as exc:  # noqa: BLE001 - stored as not judged and logged
                        log.warning("channel_watch_after_day_failed error=%s", type(exc).__name__)
                        after = {"state": "ERROR", "reason": f"the after-day check failed ({type(exc).__name__})", "label": LABEL}
                    store.save_evidence(conn, trade.trade_id, now, after_day=after)
                report = build_report(day, store.trades_of(conn, day.isoformat()), store.post_counts(conn, day.isoformat()))
                store.save_report(conn, day.isoformat(), report, now)
                store.set_meta(conn, "last_report_day", day.isoformat())
                return report
            finally:
                conn.close()


def build_report(day: date, trades: list[dict[str, Any]], counts: dict[str, int]) -> dict[str, Any]:
    """The day's report row for Research: counts, the channel's own outcomes, how many ideas were takeable at the post, how
    many had a family of ours near them, and what our recorded bars say after their entry. Measured on the day's N."""
    n = len(trades)
    takeable = Counter((t.get("evidence") or {}).get("takeable", {}).get("verdict", "NOT_BUILT") for t in trades)
    channel = Counter(t.get("outcome") for t in trades)
    priced = [t for t in trades if t.get("claimed_points_final") is not None]
    ours = Counter((t.get("after_day") or {}).get("first_event") for t in trades if (t.get("after_day") or {}).get("state") == "OK")
    judged = sum(ours.values())
    posts = sum(counts.values())
    return {"day": day.isoformat(), "label": LABEL, "measured_on": n,
            "posts": {"total": posts, "by_kind": counts, "unknown": counts.get("unknown", 0),
                      "unknown_share": round(counts.get("unknown", 0) / posts, 4) if posts else None},
            "ideas": {"total": n, "index": sum(1 for t in trades if (t.get("evidence") or {}).get("contract", {}).get("is_index")),
                      "mapped": sum(1 for t in trades if (t.get("evidence") or {}).get("contract", {}).get("state") == "OK")},
            "takeable": {"takeable_at_post": takeable.get("TAKEABLE", 0), "by_verdict": dict(takeable)},
            "our_families_near": sum(1 for t in trades if (t.get("evidence") or {}).get("our_families")),
            "channel_outcomes": {k: v for k, v in channel.items() if k},
            "channel_result": {"priced": len(priced), "ended_up": sum(1 for t in priced if t["claimed_points_final"] > 0),
                               "target_reached": sum(1 for t in trades if t.get("target_hits"))},
            "our_bars": {"judged": judged, "target_first": ours.get("target_first", 0), "stop_first": ours.get("stop_first", 0),
                         "neither": ours.get("neither", 0), "same_bar": ours.get("same_bar", 0),
                         "source": "our recorded 1-minute candles, bar level"},
            "words": f"Measured on {n} idea{'s' if n != 1 else ''} of one day: a count, not a rate worth acting on."}


def run_source(source: ChannelSource, watcher: Watcher, should_stop: Callable[[], bool]) -> int:
    """Feed a source into a watcher until it ends or is stopped; returns the number of posts handled."""
    handled = [0]

    def on_post(post: Post) -> None:
        watcher.handle(post)
        handled[0] += 1

    source.run(on_post, should_stop)
    return handled[0]


def replay_day(source: ChannelSource, readers: Readers, clock: Clock, day: date, *, db: Any | None = None,
               table: dict[str, Any] | None = None) -> dict[str, Any]:
    """A past day through the whole chain: every post in time order with the clock at the post's own time, then the after-day
    check and the report. Uses the recorded bars for the price at the post (never a live quote)."""
    current: list[datetime] = [datetime.combine(day, datetime.min.time(), IST)]
    watcher = Watcher(readers, clock, db=db, now=lambda: current[0], replay=True, table=table)

    def on_post(post: Post) -> None:
        current[0] = post.at
        watcher.handle(post)

    source.run(on_post, lambda: False)
    final = clock.session_open(day, any_day=True)
    current[0] = (final.replace(hour=23, minute=59) if final else current[0])
    return watcher.finalize_day(day)
