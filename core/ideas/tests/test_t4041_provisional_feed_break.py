"""T-4041 (live 16 Nov 15:10-15:14 and 17 Nov 15:10-15:21: "provisional watchlist: too few names read from the stored bars
({'read': 0, 'universe': 225, ...})"; Home: "Due at 15:10 today, not built yet"). Root cause: a live-feed break of under a
minute (16 Nov 13:09, 17 Nov 15:00: "Market data gap found ... 1 minutes", "Gap refill skipped single bar") makes the
collector mark that minute a hole in EVERY symbol's series and never refill it, so its GET /bars ``covers_from`` sits after
the break for the rest of the day; the job asked ``covers_from`` <= the open and refused all 225 names.

Old code: read_day refuses every name of such a day (no list), the failure is a printed dict and the Home card cannot say
why. Now: a series whose bars start at the open and are complete to the cut is read and its unproven minute is said on the
list; a day that still cannot be read is recorded with its reason, the card says it and the log line counts the tries.
Fixed SIMULATED bars, a fake collector, fixed clocks, the real session schedule (Thu 12 Nov 2026). No network."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

import shared.session
from ideas import tomorrow_watchlist as tw, tomorrow_watchlist_provisional as prov, tomorrow_watchlist_read as twr
from ideas.candles import Candle
from ideas.ideas.store import IdeaStore
from ideas.paper_ledger import PaperLedger, ledger_path
from shared.contracts.bar import Bar
from shared.contracts.ideas_params import load_params

IST = shared.session.IST
PREV, SESSION, TARGET = date(2026, 11, 11), date(2026, 11, 12), date(2026, 11, 13)
OPENS = datetime(2026, 11, 12, 9, 15, tzinfo=IST)
BREAK_END = datetime(2026, 11, 12, 15, 1, tzinfo=IST)     # the hole the collector keeps after a 15:00 break
CFG = tw.Settings(top_n=2)
PCFG = prov.ProvisionalSettings(bar_minutes=5, min_read_share=0.5,
                                hold_rule=prov.HoldRule(monthly_sessions=(2, 3), weekly_max_sessions=2, weekly_roots=("NIFTY",)))
TOKENS = {"MOVER": 11, "QUIET": 12, "SQUEEZE": 13, "NIFTY_50": 256265}


def _at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 11, 12, hour, minute, second, tzinfo=IST)


def _stores(tmp_path):
    days, day = [], PREV
    while len(days) < 30:
        if shared.session.is_holiday(day) is False and day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    for key, close, spread in (("MOVER", 100.0, 1.0), ("QUIET", 100.0, 1.0), ("SQUEEZE", 100.0, 1.0),
                               ("NIFTY_50", 24000.0, 50.0)):
        store.upsert_daily_bars(key, [Bar(datetime(d.year, d.month, d.day, tzinfo=IST), close - 0.2, close + spread,
                                          close - spread, close, 1_000_000.0) for d in sorted(days)])
    return store, PaperLedger(ledger_path(tmp_path / "orchestrator.sqlite3"))


def _minutes(base: float, step: float, through: datetime) -> list[Candle]:
    """The day's closed 1-minute bars from the open up to ``through`` (the collector's answer), a straight path."""
    out, at, i = [], OPENS, 0
    while at + timedelta(minutes=1) <= through:
        price = base + step * i
        out.append(Candle(at.astimezone(timezone.utc), (at + timedelta(minutes=1)).astimezone(timezone.utc),
                          price, price + 0.1, price - 0.1, price, 10_000.0, True, "1m"))
        at, i = at + timedelta(minutes=1), i + 1
    return out


class Collector:
    """GET /bars as bar_source parses it: (bars, covers_from, complete_through); ``covers`` per day: the 17 Nov case."""

    def __init__(self, covers, through=None):
        self.covers, self.through, self.asked = covers, through, []

    async def minute_bars(self, client, token, since):
        self.asked.append((token, since))
        through = self.through or _at(15, 11)
        base = {11: 100.0, 12: 100.0, 13: 100.0, 256265: 24000.0}[token]
        step = {11: 0.012, 12: 0.0, 13: 0.0, 256265: 0.0}[token]
        return _minutes(base, step, through), self.covers, through


def _run(store, ledger, now, collector):
    def read(keys, session, cut):
        return asyncio.run(prov.read_day(collector, None, keys, TOKENS, session, cut))
    return prov.run(store, ledger, now, cfg=CFG, pcfg=PCFG, params=load_params(), fno=None, events=({}, None),
                    evidence_inputs=(None, None, None), read=read)


def test_a_day_with_a_one_minute_feed_break_is_read_and_the_list_is_built_at_the_build_time(tmp_path):
    store, ledger = _stores(tmp_path)
    build = prov.build_time(SESSION, "CM_CAS.close-5m")       # the loop's own anchor, from the session owner
    collector = Collector(covers=BREAK_END)
    state, body = _run(store, ledger, build + timedelta(seconds=20), collector)
    assert state == "BUILT", body
    assert {since for _, since in collector.asked} == {OPENS}, "every name is asked for its bars from the open"
    assert sorted(t for t, _ in collector.asked) == sorted(TOKENS.values()), "the whole universe is read"
    assert body["read"] == {"names": 4, "universe": 4, "not_read": 0, "unproven": 4}
    assert body["data_to"] == "2026-11-12T15:10+05:30" and body["picks"], "ranked on the day to the last closed candle"
    assert any("live-feed break" in n and "15:01" in n for n in body["notes"]), body["notes"]
    assert twr.read_provisional(ledger)["body"]["target_session"] == TARGET.isoformat()


def test_a_series_that_starts_after_the_open_is_still_not_read():
    later = [c for c in _minutes(100.0, 0.0, _at(15, 11)) if c.open_time >= _at(10, 0)]

    class Late:
        async def minute_bars(self, client, token, since):
            return later, _at(10, 0), _at(15, 11)
    day = asyncio.run(prov.read_day(Late(), None, ["MOVER"], TOKENS, SESSION, _at(15, 10)))
    assert day.got == {} and day.why == {"late_start": ["MOVER"]}


def test_a_day_that_cannot_be_read_is_recorded_with_its_reason_for_the_card_and_one_plain_warning(tmp_path):
    store, ledger = _stores(tmp_path)
    collector = Collector(covers=None)        # a break still being refilled: nothing is proven yet
    state, record = _run(store, ledger, _at(15, 10, 20), collector)
    assert state == "UNREAD" and record["state"] == twr.NOT_BUILT and record["tries"] == 1
    assert record["why"] == ("0 of 4 names read from the collector's stored bars, fewer than the 50% needed, NIFTY 50 not "
                             "read (4 the collector is still refilling a live-feed break)")
    assert twr.read_provisional(ledger) is None, "a failed build is never shown as a list"
    state, record = _run(store, ledger, _at(15, 11, 20), collector)
    assert state == "UNREAD" and record["tries"] == 2, "the repeats are counted"
    line = prov.unread_line(record)
    assert line.startswith(f"The in-session list for {TARGET.isoformat()} is not built yet (try 2 since 15:10): 0 of 4")
    assert "{" not in line and "'read'" not in line, "plain words, not a printed dict"
    # the Home card's line carries the reason once the build time has passed
    failed = twr.read_provisional_try(ledger)
    card = twr.provisional_build(_at(15, 20), failed=failed)
    assert card["state"] == "FAILED" and card["text"] == (
        "Due at 15:10 today, not built: 0 of 4 names read from the collector's stored bars, fewer than the 50% needed, "
        "NIFTY 50 not read (4 the collector is still refilling a live-feed break) (tried 2 times)")
    assert twr.provisional_build(_at(14, 0), failed=failed)["state"] == "DUE", "before the build time nothing failed yet"
    rows = twr.read_rows(tmp_path / "orchestrator.sqlite3")
    assert twr.view_of(rows, None, _at(15, 20))["provisional_build"]["state"] == "FAILED"
    # the next try that can read the day builds the list and replaces the record
    state, body = _run(store, ledger, _at(15, 12, 20), Collector(covers=OPENS))
    assert state == "BUILT" and twr.read_provisional_try(ledger) is None
    assert twr.read_provisional(ledger)["body"]["picks"] == body["picks"]
