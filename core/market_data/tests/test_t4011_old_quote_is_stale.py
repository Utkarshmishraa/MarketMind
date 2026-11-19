"""T-4011 (live 17 Nov 2026, found with T-4006): market-data labelled every option quote that was not live KITE_CLOSED,
so in the middle of the session a thin contract's quote over 120 s old said the market was shut. Now KITE_CLOSED is said
only out of the F&O session (the one session owner, shared.session through chain.market_session); in session an old
quote, or one with no Kite stamp, is KITE_STALE. Each quote carries Kite's own ``timestamp``; the option-quotes answer
carries a ``freshness`` block judged as it is given (age, limit, reason), which is not stored in the held bodies
(the memory budget's measured weight of one body, T-4076). SIMULATED Kite; fixed clock; no sleeps."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from market_data import chain as chain_mod
from market_data.api import create_app
from market_data.chain import LIVE_MAX_AGE_SECONDS, InsightData
from market_data.options import IST
from market_data.snapshots import SnapshotStore

NOW = datetime(2026, 10, 5, 11, 0, tzinfo=IST)          # Monday, in session
TS = "RELIANCE26OCT1400CE"


class ThinKite:
    """SIMULATED Kite: one stock option contract whose last quote carries ``stamp`` (Kite's own format, IST)."""
    last_error = None

    def __init__(self, stamp: str | None):
        self.stamp = stamp

    async def instruments(self, exchange="NFO"):
        return [{"name": "RELIANCE", "instrument_type": "CE", "segment": "NFO-OPT", "expiry": "2026-10-27",
                 "strike": "1400.0", "tradingsymbol": TS, "instrument_token": "1", "lot_size": "500"}]

    async def quote(self, names):
        return {n: {"last_price": 21.5, "ohlc": {"close": 20.0, "open": 20.5}, "oi": 1_250_000, "volume": 3_400_000,
                    **({"timestamp": self.stamp} if self.stamp else {}),
                    "depth": {"buy": [{"price": 21.4, "quantity": 500}], "sell": [{"price": 21.6, "quantity": 1000}]}}
                for n in names}


def _client(monkeypatch, tmp_path, stamp, now=NOW) -> TestClient:
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: now)}))
    return TestClient(create_app(data=InsightData(ThinKite(stamp), ttl=0), store=SnapshotStore(tmp_path / "s.db"),
                                 record=False))


def _kite_stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def _read(client) -> tuple[dict, dict]:
    """(the one-contract answer, the batch answer) of the same contract."""
    return (client.get(f"/api/market/option-quote/{TS}").json(),
            client.get("/api/market/option-quotes", params={"ts": TS}).json())


def test_a_quote_over_the_limit_in_session_is_stale_with_its_age(monkeypatch, tmp_path):
    quoted = NOW - timedelta(seconds=187)
    one, many = _read(_client(monkeypatch, tmp_path, _kite_stamp(quoted)))
    assert one["source"] == "KITE_STALE", "old: KITE_CLOSED in the middle of the session"
    assert one["timestamp"] == quoted.isoformat()                 # Kite's own time: the age is read from it
    assert many["source"] == "KITE_STALE" and many["quotes"][TS] == one
    assert many["freshness"] == {"age_seconds": 187.0, "max_age_seconds": LIVE_MAX_AGE_SECONDS,
                                 "judged_at": NOW.isoformat(), "reason": "quote is 187 s old (limit 120 s)"}
    assert "freshness" not in one                                 # not stored in each held body (T-4076)


def test_a_quote_inside_the_limit_in_session_is_live(monkeypatch, tmp_path):
    one, many = _read(_client(monkeypatch, tmp_path, _kite_stamp(NOW - timedelta(seconds=LIVE_MAX_AGE_SECONDS))))
    assert one["source"] == "KITE_LIVE" and many["source"] == "KITE_LIVE"
    assert many["freshness"]["reason"] is None and many["freshness"]["age_seconds"] == float(LIVE_MAX_AGE_SECONDS)


def test_a_quote_with_no_kite_stamp_in_session_is_stale_never_live(monkeypatch, tmp_path):
    one, many = _read(_client(monkeypatch, tmp_path, None))
    assert one["source"] == "KITE_STALE" and one["timestamp"] is None
    assert many["source"] == "KITE_STALE" and many["freshness"]["age_seconds"] is None
    assert many["freshness"]["reason"] == "no Kite quote timestamp"


@pytest.mark.parametrize("at", [datetime(2026, 10, 5, 18, 0, tzinfo=IST),      # after the close
                                datetime(2026, 10, 5, 9, 5, tzinfo=IST),       # the cash pre-open: no F&O session yet
                                datetime(2026, 10, 4, 11, 0, tzinfo=IST)])     # Sunday
def test_out_of_session_the_label_stays_closed(monkeypatch, tmp_path, at):
    one, many = _read(_client(monkeypatch, tmp_path, _kite_stamp(at - timedelta(seconds=5)), now=at))
    assert one["source"] == "KITE_CLOSED" and many["source"] == "KITE_CLOSED"
    assert many["freshness"]["reason"] == "market closed"
