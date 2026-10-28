"""T-1767 group G3 (docs/designs/time-awareness-audit.md): market-data's instrument list, option quotes and labels follow
the one quiet-market rule (market_schedule.quiet_since). SIMULATED Kite only, fixed clocks, no network, no orders.

#6 (root cause of the 6-12 s catalogue / members hang after a weekend restart): the instrument list was keyed by the
calendar day, so a Saturday never had "today's" file and every restart asked Kite; logged out there was no fallback to
the last session's file; N concurrent readers made N downloads; a read queued behind the 403 still sent the token; the
rejection was forgotten on restart.
#4: option quotes ignored the quiet market: Kite was asked every OPTION_QUOTE_TTL s all night, readers waited up to 2 s,
and a logged-out Kite answered an error instead of Friday's last quote."""
from __future__ import annotations

import asyncio
import gzip
from datetime import datetime, timedelta

import pytest

from insight_data import chain as chain_mod
from insight_data import kite as kite_mod
from insight_data.chain import OPTION_QUOTE_TTL, InsightData
from insight_data.domain.chain_view import last_session_boundary
from insight_data.kite import KiteClient, KiteError, instrument_day
from insight_data.options import IST
from insight_data.tests.test_option_quote import StockKite
from insight_data.tests.test_rejected_kite_token import TOKEN_REJECTED, Transport
from insight_data.tests.test_t1175_chain_freshness import clock  # noqa: F401 - fixture

THU = datetime(2026, 10, 22, 12, 0, tzinfo=IST)
FRI_LIVE = datetime(2026, 10, 23, 11, 0, tzinfo=IST)
FRI_EVENING = datetime(2026, 10, 23, 15, 50, tzinfo=IST)    # after the F&O close (15:40)
SAT = datetime(2026, 10, 24, 12, 0, tzinfo=IST)
MON_EARLY = datetime(2026, 10, 26, 8, 0, tzinfo=IST)        # trading day, before the 09:00 pre-open
MON_PREOPEN = datetime(2026, 10, 26, 9, 5, tzinfo=IST)
DUMP = "instrument_token,tradingsymbol,name,lot_size\n1,NIFTY26OCT25000CE,NIFTY,{lot}\n"


# ── #6 instrument list ───────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("now, day", [(SAT, "2026-10-23"), (MON_EARLY, "2026-10-23"), (FRI_EVENING, "2026-10-23"),
                                      (FRI_LIVE, "2026-10-23"), (MON_PREOPEN, "2026-10-26"),
                                      (datetime(2027, 1, 4, 12, 0, tzinfo=IST), "2027-01-04")])   # unverified: today
def test_the_instrument_list_belongs_to_the_session_day(now, day):
    assert instrument_day(now).isoformat() == day


@pytest.fixture
def instruments(monkeypatch, tmp_path):
    """A KiteClient on a fixed clock whose /instruments answers are scripted; returns (client, clock, calls, answer)."""
    state = {"now": SAT, "answer": DUMP.format(lot=65)}

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return state["now"].astimezone(tz) if tz else state["now"]
    monkeypatch.setattr(kite_mod, "datetime", Clock)
    client = KiteClient(tmp_path, client=object())
    calls = []

    async def fake_get(path, params=None, *, raw=False):
        calls.append(path)
        await asyncio.sleep(0.01)                      # a real download takes time: concurrent readers overlap
        if isinstance(state["answer"], Exception):
            raise state["answer"]
        return state["answer"]
    monkeypatch.setattr(client, "_get", fake_get)
    return client, state, calls, tmp_path


def test_a_weekend_read_uses_the_last_sessions_file_without_kite(instruments):
    """Old code: Saturday's key was 2026-10-24, no such file, so every restart downloaded the list from Kite."""
    client, state, calls, cache = instruments
    (cache / "instruments-NFO-2026-10-23.csv").write_text(DUMP.format(lot=75), encoding="utf-8")
    rows = asyncio.run(client.instruments("NFO"))
    assert rows[0]["lot_size"] == "75" and calls == []
    assert client.instruments_list["NFO"] == {"day": "2026-10-23", "fallback_reason": None}
    state["now"] = MON_EARLY                           # still the quiet spell: the same list, no Kite call
    assert asyncio.run(client.instruments("NFO")) is rows and calls == []
    state["now"] = MON_PREOPEN                         # the new session: Monday's list from Kite, stored by its day
    assert asyncio.run(client.instruments("NFO"))[0]["lot_size"] == "65" and len(calls) == 1
    assert (cache / "instruments-NFO-2026-10-26.csv").is_file()
    assert (cache / "instruments-NFO-2026-10-23.csv.gz").is_file()    # DF-1: the older day kept, compressed


def test_logged_out_the_newest_list_on_disk_is_served_labelled_and_kite_is_not_asked_every_read(instruments):
    """Old code: a TOKEN_EXPIRED error (503) for every catalogue, chain and OI read until a login."""
    client, state, calls, cache = instruments
    with gzip.open(cache / "instruments-NFO-2026-10-21.csv.gz", "wt", encoding="utf-8") as fh:
        fh.write(DUMP.format(lot=50))
    with gzip.open(cache / "instruments-NFO-2026-10-22.csv.gz", "wt", encoding="utf-8") as fh:
        fh.write(DUMP.format(lot=75))
    state["answer"] = KiteError(kite_mod.SESSION_EXPIRED, "TOKEN_EXPIRED")
    rows = asyncio.run(client.instruments("NFO"))     # Sat: Friday's list wanted, only Thursday's (and older) held
    assert rows[0]["lot_size"] == "75" and len(calls) == 1
    assert client.instruments_list["NFO"] == {"day": "2026-10-22", "fallback_reason": kite_mod.SESSION_EXPIRED}
    for _ in range(5):
        assert asyncio.run(client.instruments("NFO")) is rows
    assert len(calls) == 1                             # Kite asked again only after INSTRUMENTS_RETRY_S
    client._instruments_retry_at["NFO"] = 0.0          # the retry window has passed and the owner logged in
    state["answer"] = DUMP.format(lot=65)
    assert asyncio.run(client.instruments("NFO"))[0]["lot_size"] == "65" and len(calls) == 2
    assert client.instruments_list["NFO"] == {"day": "2026-10-23", "fallback_reason": None}


def test_with_no_list_held_or_on_disk_kites_error_is_raised(instruments):
    client, state, calls, _ = instruments
    state["answer"] = KiteError(kite_mod.SESSION_EXPIRED, "TOKEN_EXPIRED")
    with pytest.raises(KiteError) as err:
        asyncio.run(client.instruments("NFO"))
    assert err.value.status == "TOKEN_EXPIRED"


def test_concurrent_readers_share_one_download(instruments):
    """Old code: five readers after a restart made five 3.5 MB NFO downloads, one after another at the limiter."""
    client, _, calls, _ = instruments

    async def run():
        return await asyncio.gather(*(client.instruments("NFO") for _ in range(5)))
    results = asyncio.run(run())
    assert len(calls) == 1 and all(r is results[0] for r in results)


def test_instrument_facts_say_which_days_list_they_come_from(instruments):
    client, state, _, cache = instruments
    (cache / "instruments-NFO-2026-10-22.csv").write_text(
        "instrument_token,tradingsymbol,name,instrument_type,segment,expiry,strike,lot_size,tick_size\n"
        "1,RELIANCE26OCT1400CE,RELIANCE,CE,NFO-OPT,2099-12-31,1400,500,0.05\n", encoding="utf-8")
    state["answer"] = KiteError(kite_mod.SESSION_EXPIRED, "TOKEN_EXPIRED")
    facts = asyncio.run(InsightData(client, ttl=0).instrument_facts("RELIANCE"))
    assert facts["list_day"] == "2026-10-22" and facts["list_fallback_reason"] == kite_mod.SESSION_EXPIRED


# ── #6 rejected token ────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def rejecting(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("key", "token-a"))
    import kite_limiter

    async def queued(_family):
        await asyncio.sleep(0)                         # the limiter slot is granted after a wait
    monkeypatch.setattr(kite_limiter, "acquire", queued)
    return tmp_path


def test_a_read_queued_behind_the_rejected_call_does_not_send_the_token(rejecting):
    """Old code: the rejection was checked before the limiter queue only, so the queued read sent the same token."""
    transport = Transport(TOKEN_REJECTED)
    client = KiteClient(rejecting, client=transport)

    async def run():
        return await asyncio.gather(client._get("/quote"), client._get("/quote"), return_exceptions=True)
    results = asyncio.run(run())
    assert [r.status for r in results] == ["TOKEN_EXPIRED", "TOKEN_EXPIRED"]
    assert transport.calls == 1 and client.rejected_skips == 1


def test_the_rejection_survives_a_restart_without_the_token_on_disk(rejecting):
    """Old code: the rejection lived in memory only, so every restart sent the rejected token to Kite again."""
    first = Transport(TOKEN_REJECTED)
    with pytest.raises(KiteError):
        asyncio.run(KiteClient(rejecting, client=first)._get("/quote"))
    stored = (rejecting / kite_mod.REJECTED_FILE).read_text(encoding="utf-8")
    assert "token-a" not in stored and "key" not in stored.replace('"fingerprint"', "")
    second = Transport(TOKEN_REJECTED)
    with pytest.raises(KiteError) as err:
        asyncio.run(KiteClient(rejecting, client=second)._get("/quote"))
    assert err.value.status == "TOKEN_EXPIRED" and second.calls == 0


# ── #4 option quotes ─────────────────────────────────────────────────────────────────────────────────────────
class FlakyStockKite(StockKite):
    fail = False

    async def quote(self, names):
        if self.fail:
            self.quotes.append(list(names))
            raise KiteError(kite_mod.SESSION_EXPIRED, "TOKEN_EXPIRED")
        return await super().quote(names)


def _quotes(data, wait=0.5):
    return asyncio.run(data.option_quotes(["RELIANCE26OCT1400CE"], wait=wait))


def _data(kite):
    data = InsightData(kite, ttl=3.0)
    data.engine_ticks = None                           # REST only: no engine in a unit test
    return data


def test_after_the_close_the_last_quote_is_held_all_night_without_kite(clock):  # noqa: F811
    """Old code: 2 h later the body was past OPTION_QUOTE_SERVE_STALE (60 s), so the read asked Kite and, logged out,
    raised TOKEN_EXPIRED (a 503) instead of Friday's last quote."""
    kite = FlakyStockKite()
    data = _data(kite)
    clock.now = FRI_EVENING
    first = _quotes(data)
    assert len(kite.quotes) == 1 and first["quotes"]
    kite.fail = True                                   # Kite logged out overnight
    clock.now, clock.t = SAT, clock.t + 2 * 3600
    held = _quotes(data, wait=0.0)
    assert held["quotes"] == first["quotes"] and held["pending"] == [] and held["source"] == "KITE_CLOSED"
    assert len(kite.quotes) == 1                       # no Kite call: nothing can change until the next pre-open


def test_in_session_the_quote_is_refetched_after_its_ttl(clock):  # noqa: F811
    kite = FlakyStockKite()
    data = _data(kite)
    clock.now = FRI_LIVE
    _quotes(data)
    clock.t += OPTION_QUOTE_TTL + 1
    clock.now += timedelta(seconds=OPTION_QUOTE_TTL + 1)
    _quotes(data)
    assert len(kite.quotes) == 2


def test_a_quote_from_the_moving_market_is_refetched_once_after_the_close(clock):  # noqa: F811
    kite = FlakyStockKite()
    data = _data(kite)
    clock.now = datetime(2026, 10, 23, 15, 30, tzinfo=IST)      # before the F&O close: its values moved after it
    _quotes(data)
    clock.now, clock.t = SAT, clock.t + 3600
    _quotes(data)
    clock.t += 3600
    _quotes(data)
    assert len(kite.quotes) == 2                       # one refetch after the close, then held


def test_a_failed_refetch_answers_with_the_recent_quote_instead_of_an_error(clock):  # noqa: F811
    """In session, a refetch that fails while every contract still has a recent quote (<= 60 s) serves it."""
    kite = FlakyStockKite()
    data = _data(kite)
    clock.now = FRI_LIVE
    first = _quotes(data)
    kite.fail = True
    clock.t += OPTION_QUOTE_TTL + 1
    assert _quotes(data)["quotes"] == first["quotes"]
    assert _quotes(data)["quotes"] == first["quotes"]   # the remembered failure is not raised either
    clock.t += 120                                     # nothing recent left: the failure is the answer
    with pytest.raises(KiteError):
        _quotes(data)


# ── item 5 last completed session ────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("now, boundary", [(FRI_LIVE, "2026-10-23"), (FRI_EVENING, "2026-10-24"), (SAT, "2026-10-24"),
                                           (MON_EARLY, "2026-10-24"), (MON_PREOPEN, "2026-10-26"), (THU, "2026-10-22")])
def test_the_last_completed_session_is_todays_once_its_close_has_passed(now, boundary):
    """Old code: Friday 15:50 still treated Thursday as the last completed session (calendar day before today)."""
    assert last_session_boundary(now).isoformat() == boundary
    assert chain_mod.market_schedule.quiet_since is not None
