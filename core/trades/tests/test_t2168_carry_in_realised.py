"""T-2168 (live 29 Oct 07:05): RELIANCE NOV 1200 CE, opened 28 Oct and carried into 29 Oct, showed no since-entry P&L
("the realised part booked in an earlier session is unknown (carried leg)").

Root cause: the carry-in (``_mark_carried_in``, T-405) took the part booked in the earlier session from the record's
``realised``. Overnight reads that had no usable fills for the contract (before T-2158: the calendar-date fills filter;
still: a trade journal that is unavailable or not captured yet) set ``realised`` to unknown, so the 06:55 carry-in
stored ``carry_in.realised_before = None`` for good. Fixed: (a) the carry-in takes the realised figure the last FILLS
read of that session gave (kept per session, never overwritten by a no-fills read); (b) a carried-in record whose
earlier part is still unknown is repaired once from the server's stored fills of those sessions (read-only, audited),
or keeps the honest unknown with the reason when the store does not have them.

Shapes: an anonymised NRML option leg (bought 1000, sold 500 on the 28th: +2,000 booked, 500 carried); fixed clock."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import Upstream, fill, kite_row, run, sync

SYMBOL = "STKB26NOV1200CE"
D28 = datetime(2026, 10, 28, tzinfo=IST)
D29 = datetime(2026, 10, 29, tzinfo=IST)


def at(day, h, m, s=0):
    return day.replace(hour=h, minute=m, second=s)


def row(qty, avg, ltp, overnight=0, close=None):
    return {**kite_row(qty, avg, ltp, overnight=overnight, close=close), "tradingsymbol": SYMBOL,
            "instrument_token": 13, "lot_size": 500, "lots": qty // 500 if qty and qty % 500 == 0 else None,
            "underlying": "STKB", "strike": 1200.0, "option_type": "CE", "expiry": "2026-11-23"}


FILLS_28 = [fill("BUY", 1000, 30.0, at(D28, 9, 30), "b1", SYMBOL), fill("SELL", 500, 34.0, at(D28, 13, 0), "s1", SYMBOL)]


class StoreUpstream(Upstream):
    """The server's trade journal also serves a stored session: GET /kite/trade-journal?session_date=."""

    def __init__(self):
        super().__init__()
        self.stored: dict[str, list[dict]] | None = {}   # None: a stored-session read fails (404)
        self.session_reads: list[str] = []
        self.journal_reads: list[str | None] = []   # every journal read's session (T-2809)

    def handler(self, request: httpx.Request) -> httpx.Response:
        # T-2809: every journal read names its session; a session the store holds is served from it (while the journal
        # is up: ``fills`` None = the server is down for every read), any other is the live journal (``fills``)
        session = request.url.params.get("session_date")
        if request.url.path == "/kite/trade-journal":
            self.journal_reads.append(session)
        if request.url.path != "/kite/trade-journal" or not session \
                or (self.stored is not None and (session not in self.stored or self.fills is None)):
            return super().handler(request)
        assert request.method == "GET"
        self.calls.append((request.method, request.url.path, None))
        self.session_reads.append(session)
        if self.stored is None:
            return httpx.Response(404)
        items = self.stored.get(session) or []
        return httpx.Response(200, json={"status": "AVAILABLE" if items else "NO_CAPTURED_HISTORY",
                                         "session_date": session, "items": items})


@pytest.fixture
def env(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = StoreUpstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream, repo


def read(upstream, tracker, now, rows, fills):
    upstream.positions_body = {"open": [r for r in rows if r["quantity"]], "net": rows, "day": []}
    upstream.fills = fills
    run(sync(upstream, tracker, now, price_alerts=False))


def stored(repo) -> dict:
    with repo.connect() as conn:
        rows = [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM personal_positions").fetchall()]
    assert len(rows) == 1, rows
    return rows[0]


def session_28(tracker, upstream):
    read(upstream, tracker, at(D28, 9, 31), [row(1000, 30.0, 30.5)], FILLS_28[:1])
    read(upstream, tracker, at(D28, 15, 40), [row(500, 30.0, 33.0)], FILLS_28)


def overnight_without_fills(tracker, upstream):
    """00:20 IST: the trade journal is unavailable (a server restart before its first capture): no fills leg, so the
    record's `realised` is unknown. 06:55: Kite has reset its book; the leg shows as carried overnight."""
    read(upstream, tracker, at(D29, 0, 20), [row(500, 30.0, 33.0)], None)
    read(upstream, tracker, at(D29, 6, 55), [row(500, 30.0, 33.0, overnight=500, close=33.0)], [])


def test_a_carry_in_keeps_the_realised_part_of_the_last_fills_read_not_a_later_unknown(env):
    tracker, upstream, repo = env
    session_28(tracker, upstream)
    read(upstream, tracker, at(D29, 0, 20), [row(500, 30.0, 33.0)], None)
    # T-2804: the no-fills read of the same session rebuilds the leg from the fills it kept (was: unknown)
    assert stored(repo)["realised"] == 2000.0 and stored(repo)["fills_source"] == "STORED_FROM_EARLIER_FILLS_READ"
    read(upstream, tracker, at(D29, 6, 55), [row(500, 30.0, 33.0, overnight=500, close=33.0)], [])
    pos = stored(repo)
    assert pos["carried_into"] == "2026-10-29"
    assert pos["carry_in"]["realised_before"] == 2000.0               # old: None (copied from the unknown)
    assert upstream.session_reads == []                               # known: no store read needed
    read(upstream, tracker, at(D29, 9, 20), [row(500, 30.0, 36.0, overnight=500, close=33.0)], [])
    item = tracker.positions(at(D29, 9, 20, 30), "open")["items"][0]
    assert item["gross_since_entry"] == 2000.0 + 500 * (36.0 - 30.0)  # old: None, "realised part ... unknown"
    assert item["gross_since_entry_reason"] is None


def test_a_carry_in_after_an_exit_the_last_fills_read_did_not_see_stays_unknown(env):
    """The last fills read held 1000; Kite carried 500: an exit after that read is in no known figure -> unknown."""
    tracker, upstream, repo = env
    read(upstream, tracker, at(D28, 9, 31), [row(1000, 30.0, 30.5)], FILLS_28[:1])
    read(upstream, tracker, at(D28, 15, 40), [row(500, 30.0, 33.0)], None)          # journal down after the exit
    upstream.stored = {}                                                             # and nothing stored either
    read(upstream, tracker, at(D29, 6, 55), [row(500, 30.0, 33.0, overnight=500, close=33.0)], [])
    pos = stored(repo)
    assert pos["carry_in"]["realised_before"] is None
    assert pos["carry_in"]["realised_before_repair"]["status"] == "NOT_REPAIRABLE"


def legacy_record(repo):
    """A record stored before T-2168 (no per-session realised figure), as the live RELIANCE row."""
    with repo.connect() as conn:
        row_ = conn.execute("SELECT id, payload FROM personal_positions").fetchone()
        payload = json.loads(row_["payload"])
        payload.pop("session_realised", None)
        conn.execute("UPDATE personal_positions SET payload=? WHERE id=?", (json.dumps(payload), row_["id"]))


def test_b_an_unknown_earlier_part_is_repaired_from_the_stored_session_fills_and_audited(env):
    tracker, upstream, repo = env
    session_28(tracker, upstream)
    legacy_record(repo)
    upstream.stored = {"2026-10-28": FILLS_28}
    overnight_without_fills(tracker, upstream)
    pos = stored(repo)
    assert pos["carry_in"]["realised_before"] == 2000.0               # old: None for good
    assert pos["carry_in"]["realised_before_basis"] == "STORED_SESSION_FILLS_FIFO_V1"
    audit = pos["repair_history"][-1]
    assert (audit["type"], audit["sessions"], audit["previous"], audit["realised_before"]) == \
        ("CARRY_IN_REALISED_BEFORE", ["2026-10-28"], {"realised_before": None}, 2000.0)
    assert upstream.session_reads == ["2026-10-28"]
    read(upstream, tracker, at(D29, 9, 20), [row(500, 30.0, 36.0, overnight=500, close=33.0)], [])
    assert upstream.session_reads == ["2026-10-28"]                   # repaired once, never re-read
    item = tracker.positions(at(D29, 9, 20, 30), "open")["items"][0]
    assert item["gross_since_entry"] == 5000.0


def test_b_without_the_sessions_fills_in_the_store_the_figure_stays_unknown_with_the_reason_read_once(env):
    tracker, upstream, repo = env
    session_28(tracker, upstream)
    legacy_record(repo)
    upstream.stored = {}
    overnight_without_fills(tracker, upstream)
    read(upstream, tracker, at(D29, 9, 20), [row(500, 30.0, 36.0, overnight=500, close=33.0)], [])
    pos = stored(repo)
    assert pos["carry_in"]["realised_before"] is None                 # never guessed (never 0)
    repair = pos["carry_in"]["realised_before_repair"]
    assert repair["status"] == "NOT_REPAIRABLE" and "2026-10-28" in repair["reason"]
    assert "repair_history" not in pos
    # T-2809: a session the store does not hold is served by the live journal in this mock; the 28th was asked by the
    # two reads of the 28th, the 00:20 journal read (still the 28th's session) and ONE store read at 06:55 (the
    # carried-entry lookup and the repair share it), never again
    assert upstream.journal_reads.count("2026-10-28") == 4
    item = tracker.positions(at(D29, 9, 20, 30), "open")["items"][0]
    assert item["gross_since_entry"] is None


def test_b_stored_fills_of_another_leg_never_repair_it(env):
    """Fills that end flat (another leg) or on the other side do not identify this leg: unknown, not a figure."""
    tracker, upstream, repo = env
    session_28(tracker, upstream)
    legacy_record(repo)
    upstream.stored = {"2026-10-28": FILLS_28 + [fill("SELL", 500, 35.0, at(D28, 14, 0), "s2", SYMBOL)]}
    overnight_without_fills(tracker, upstream)
    pos = stored(repo)
    assert pos["carry_in"]["realised_before"] is None
    assert pos["carry_in"]["realised_before_repair"]["status"] == "NOT_REPAIRABLE"


def test_b_a_failed_store_read_is_retried_at_the_next_sync(env):
    tracker, upstream, repo = env
    session_28(tracker, upstream)
    legacy_record(repo)
    upstream.stored = None
    overnight_without_fills(tracker, upstream)
    assert "realised_before_repair" not in stored(repo)["carry_in"]
    upstream.stored = {"2026-10-28": FILLS_28}
    read(upstream, tracker, at(D29, 9, 20), [row(500, 30.0, 36.0, overnight=500, close=33.0)], [])
    assert stored(repo)["carry_in"]["realised_before"] == 2000.0
    # server down: the 00:20 / 06:55 journal reads (T-2809: named by session) and the 06:55 repair; at 09:20 the 28th
    # is read once (T-2809: the carried-entry lookup and the repair share it per day)
    assert upstream.session_reads == ["2026-10-28", "2026-10-29", "2026-10-28", "2026-10-28"]
