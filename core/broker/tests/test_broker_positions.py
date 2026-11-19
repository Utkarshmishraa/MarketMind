"""Personal trades: read-only Kite positions, fill history and Console tradebook import (mocked Kite)."""
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

CORE_ROOT = Path(__file__).resolve().parents[2]  # shared.observability lives at the core root
if str(CORE_ROOT) not in sys.path:
    sys.path.append(str(CORE_ROOT))

from src.controllers import broker_controller  # noqa: E402
from src.services import broker_positions as bp  # noqa: E402
from src.services import instrument_catalogue as ic, tradebook_import  # noqa: E402
from src.services import trade_journal as journal  # noqa: E402

INSTRUMENTS = ("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,"
               "instrument_type,segment,exchange\n"
               "12345,48,RELIANCE26OCT1400CE,RELIANCE,0,2026-10-27,1400,0.05,500,CE,NFO-OPT,NFO\n"
               "12346,49,RELIANCE26OCTFUT,RELIANCE,0,2026-10-27,0,0.05,500,FUT,NFO-FUT,NFO\n")
POSITIONS = {"net": [
    {"tradingsymbol": "RELIANCE26OCT1400CE", "exchange": "NFO", "instrument_token": 12345, "product": "NRML",
     "quantity": 500, "overnight_quantity": 0, "average_price": 31.5, "last_price": 34.0, "pnl": 1250,
     "unrealised": 1250, "realised": 0, "buy_quantity": 500, "sell_quantity": 0, "buy_price": 31.5, "sell_price": 0,
     "close_price": 30.25},
    {"tradingsymbol": "INFY", "exchange": "NSE", "instrument_token": 408065, "product": "CNC", "quantity": 10,
     "average_price": 0, "last_price": 1500.0, "pnl": None, "unrealised": None, "realised": 0},
    {"tradingsymbol": "SBIN", "exchange": "NSE", "instrument_token": 779521, "product": "MIS", "quantity": 0,
     "average_price": 800, "last_price": 805, "pnl": 50, "realised": 50, "unrealised": 0,
     "buy_quantity": 10, "sell_quantity": 10, "buy_price": 800, "sell_price": 805}],
    "day": []}


IN_SESSION = __import__("datetime").datetime.fromisoformat("2026-10-30T11:00:00+05:30")   # T-2434: Kite is read


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "db_path", lambda: str(tmp_path / "journal.db"))
    monkeypatch.setattr(bp.kite_auth_service, "_read_env", lambda key: "fake")
    ic._instrument_cache.clear()
    bp._kept.clear()   # T-2434: no kept positions answer from another test


def kite(status=200, calls=None, user="AB1234"):
    def respond(request):
        if calls is not None:
            calls.append((request.method, request.url.path))
        if status != 200:
            return httpx.Response(status, json={"status": "error", "message": "Incorrect api_key or access_token"})
        if request.url.path == "/portfolio/positions":
            return httpx.Response(200, json={"status": "success", "data": POSITIONS})
        if request.url.path == "/api/market/instruments/NFO":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NFO", "mode": "MONITOR_ONLY",
                "instruments": [{"instrument_token": "12345", "tradingsymbol": "RELIANCE26OCT1400CE",
                    "name": "RELIANCE", "expiry": "2026-10-27", "strike": "1400",
                    "lot_size": "500", "instrument_type": "CE", "segment": "NFO-OPT"}]})
        if request.url.path == "/user/profile":
            return httpx.Response(200, json={"status": "success", "data": {"user_id": user}})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(respond))


def test_positions_normalised_with_derived_contract_fields_and_get_only():
    calls = []
    with kite(calls=calls) as client:
        body = bp.positions(client)
    assert {method for method, _ in calls} == {"GET"}
    assert body["personal"] is True and body["source"] == "KITE"
    option = body["open"][0]
    assert option["kind"] == "OPTION" and option["underlying"] == "RELIANCE" and option["option_type"] == "CE"
    assert option["strike"] == 1400 and option["expiry"] == "2026-10-27" and option["lot_size"] == 500
    assert option["lots"] == 1 and option["side"] == "BUY"
    assert option["close_price"] == 30.25                    # T-539: previous session close passed through
    equity = body["open"][1]
    assert equity["kind"] == "EQUITY" and equity["lot_size"] == 1
    assert equity["average_price"] is None and equity["pnl"] is None and equity["unrealised"] is None  # T-154
    assert equity["close_price"] is None                     # absent, never 0 or a guess
    assert len(body["open"]) == 2 and len(body["net"]) == 3  # quantity 0 = closed today, kept in net only


def test_positions_on_exchanges_without_a_session_schedule_are_listed_apart():
    """T-2434: MCX / CDS / BCD have no session in shared.session and never appeared in the owner's recorded trades; old
    code counted an MCX row as an open position (and fetched the MCX instrument list for it)."""
    mcx = {"tradingsymbol": "CRUDEOIL26NOVFUT", "exchange": "MCX", "instrument_token": 99, "product": "NRML",
           "quantity": 100, "average_price": 5000, "last_price": 5010, "pnl": 1000}
    body_in = {"net": [*POSITIONS["net"], mcx], "day": [mcx]}
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if request.url.path == "/portfolio/positions":
            return httpx.Response(200, json={"status": "success", "data": body_in})
        if request.url.path == "/api/market/instruments/NFO":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NFO", "instruments": []})
        return httpx.Response(404)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        body = bp.positions(client)
    assert all(r["exchange"] != "MCX" for r in body["open"] + body["net"] + body["day"])
    assert len(body["open"]) == 2 and len(body["net"]) == 3
    assert body["other_exchanges"] == [{"exchange": "MCX", "tradingsymbol": "CRUDEOIL26NOVFUT", "quantity": 100}]
    assert any("MCX" in line and "not counted" in line for line in body["limitations"])
    assert not any("MCX" in path for path in calls)                 # no MCX instrument list is read
    assert bp.SESSION_EXCHANGES == {"NSE", "BSE", "NFO", "BFO"}


def test_unresolved_derivative_keeps_numbers_null():
    row = {"tradingsymbol": "TCS26OCT4000PE", "exchange": "NFO", "quantity": -150, "last_price": 12}
    out = bp.normalise_position(row, None)
    assert out["kind"] == "OPTION" and out["option_type"] == "PE" and out["underlying"] == "TCS"
    assert out["strike"] is None and out["expiry"] is None and out["lot_size"] is None and out["lots"] is None
    assert out["side"] == "SELL" and out["average_price"] is None


def test_403_maps_to_503_session_message(monkeypatch):
    app = FastAPI()
    app.include_router(broker_controller.router)
    real = bp.positions
    monkeypatch.setattr(bp, "positions", lambda: real(kite(status=403)))
    response = TestClient(app).get("/kite/positions")
    assert response.status_code == 503
    assert response.json()["detail"] == "Kite session not valid on this machine today (T-207)"


def test_unconfigured_is_503(monkeypatch):
    monkeypatch.setattr(bp.kite_auth_service, "_read_env", lambda key: "")
    app = FastAPI()
    app.include_router(broker_controller.router)
    assert TestClient(app).get("/kite/positions").status_code == 503


CSV = ("symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,"
       "order_execution_time\n"
       "RELIANCE26OCT1400CE,,2026-10-01,NFO,FO,OPT,buy,false,500.000000,30.00,T1,O1,2026-10-01T10:00:00\n"
       "RELIANCE26OCT1400CE,,2026-10-01,NFO,FO,OPT,sell,false,500.000000,36.50,T2,O2,2026-10-01T11:30:00\n"
       "INFY,,2026-10-01,NSE,EQ,EQ,buy,false,1.5,1500,T3,O3,2026-10-01T11:31:00\n")


def test_tradebook_import_validates_dedupes_and_feeds_history():
    account = "acct"
    first = tradebook_import.import_tradebook(CSV.encode(), account)
    assert first["inserted"] == 2 and first["rejected"] == 1 and "quantity" in first["errors"][0]
    again = tradebook_import.import_tradebook(CSV.encode(), account)
    assert again["inserted"] == 0 and again["duplicates"] == 2
    hist = tradebook_import.history(bp.date(2026, 10, 1), bp.date(2026, 10, 1), account)
    assert len(hist["fills"]) == 2 and hist["pairs"][0]["gross_pnl"] == 3250.0
    assert hist["pairs"][0]["session_date"] == "2026-10-01" and hist["unmatched_quantity"] == 0
    with pytest.raises(ValueError):
        tradebook_import.import_tradebook(b"a,b\n1,2\n", account)
    with pytest.raises(ValueError):
        tradebook_import.history(bp.date(2026, 10, 2), bp.date(2026, 10, 1), account)


def test_import_route_cross_site_guard_and_account_fallback(monkeypatch):
    from shared.contracts import kite_session
    from shared.observability.web_guard import install_cross_site_guard
    # T-3854: the one-stored-account stand-in is a one-account machine's (a named second account never gets one:
    # tests/test_t3854_tradebook_account.py)
    monkeypatch.setattr(kite_session, "ACCOUNTS", (kite_session.KiteAccount("primary", "Account A", "book"),))
    app = FastAPI()
    app.include_router(broker_controller.router)
    install_cross_site_guard(app)
    client = TestClient(app)
    files = {"file": ("tradebook.csv", CSV.encode(), "text/csv")}
    refused = client.post("/kite/tradebook/import", files=files, headers={"Origin": "https://evil.example"})
    assert refused.status_code == 403
    # Kite session invalid and nothing stored yet -> no account to attach the import to -> 503, never a guess.
    monkeypatch.setattr(bp, "_timeout", lambda: 1)
    monkeypatch.setattr(bp, "_account_from_profile", lambda c, h: (_ for _ in ()).throw(bp.KiteSessionInvalid("x")))
    assert client.post("/kite/tradebook/import", files=files).status_code == 503
    tradebook_import.import_tradebook(CSV.encode(), "only-account")
    ok = client.post("/kite/tradebook/import", files=files)
    assert ok.status_code == 200 and ok.json()["duplicates"] == 2
    hist = client.get("/kite/trades/history", params={"from": "2026-10-01", "to": "2026-10-02"})
    assert hist.status_code == 200 and len(hist.json()["pairs"]) == 1


# ── Zerodha Kite display names (user 5 Oct) ───────────────────────────────────────────────────────────────────

KITE_NAME_CASES = [
    (("NIFTY", "2026-10-06", 22400.0, "CE", "NIFTY26O0622400CE", None), "NIFTY 6th w OCT 22400 CE"),
    (("NIFTY", "2026-10-27", 22400.0, "PE", "NIFTY26OCT22400PE", None), "NIFTY OCT 22400 PE"),
    (("NIFTY", "2026-11-11", 24000, "CE", "NIFTY26N1124000CE", None), "NIFTY 11th w NOV 24000 CE"),
    (("NIFTY", "2026-12-22", 24000, "PE", "NIFTY26D2224000PE", None), "NIFTY 22nd w DEC 24000 PE"),
    (("SENSEX", "2026-09-03", 81000, "PE", "SENSEX2690381000PE", None), "SENSEX 3rd w SEP 81000 PE"),
    (("IDEA", "2026-10-27", 7.5, "CE", "IDEA26OCT7.5CE", None), "IDEA OCT 7.5 CE"),
    (("M&M", "2026-10-27", 3200.0, "CE", "M&M26OCT3200CE", None), "M&M OCT 3200 CE"),
    (("NIFTY", "2026-10-27", 22400, "CE", None, True), "NIFTY OCT 22400 CE"),
    ((None, None, None, None, "NIFTY26O0622400CE", None), "NIFTY 6th w OCT 22400 CE"),
    (("RELIANCE", "2026-10-27", None, "FUT", "RELIANCE26OCTFUT", None), "RELIANCE OCT FUT"),
    (("INFY", None, None, None, "INFY", None), "INFY"),
]


@pytest.mark.parametrize("args,expected", KITE_NAME_CASES)
def test_kite_display_name_copy_matches_shared_helper(args, expected):
    """The server's copy of kite_display_name must agree with shared/contracts/kite_names.py."""
    from shared.contracts.kite_names import kite_display_name as shared
    assert bp.kite_display_name(*args) == shared(*args) == expected


def test_kite_display_name_copy_agrees_on_every_day_and_month():
    from datetime import date
    from shared.contracts.kite_names import kite_display_name as shared
    codes = "123456789OND"
    for month in range(1, 13):
        for day in range(1, 29):
            when = date(2026, month, day)
            weekly = f"NIFTY26{codes[month - 1]}{day:02d}22450.5CE"
            mon = when.strftime("%b").upper()
            for args in (("NIFTY", when, 22450.5, "CE", weekly), ("NIFTY", when.isoformat(), 22450, "PE",
                                                                   f"NIFTY26{mon}22450PE"),
                         (None, None, None, None, weekly), ("NIFTY", when, 100.0, "CE", None, True),
                         ("NIFTY", when, None, "FUT", f"NIFTY26{mon}FUT")):
                assert bp.kite_display_name(*args) == shared(*args), args


def test_positions_carry_kite_display_names():
    with kite() as client:
        body = bp.positions(client)
    assert body["open"][0]["display_name"] == "RELIANCE OCT 1400 CE"
    assert body["open"][0]["tradingsymbol"] == "RELIANCE26OCT1400CE" and body["open"][0]["exchange"] == "NFO"
    assert body["open"][1]["display_name"] == "INFY"
    weekly = bp.normalise_position({"tradingsymbol": "NIFTY26O0622400CE", "exchange": "NFO", "quantity": 75}, None)
    assert weekly["display_name"] == "NIFTY 6th w OCT 22400 CE" and weekly["strike"] is None
    future = bp.normalise_position({"tradingsymbol": "TCS26OCTFUT", "exchange": "NFO", "quantity": 150}, None)
    assert future["display_name"] == "TCS OCT FUT"


def test_a_position_change_shortens_the_trade_journal_cache(monkeypatch):
    """Live 8 Oct 2026 ("UI shows my trades late"): the journal cached fills for 15 s whatever happened, so the Tracker
    saw a new or closed position without its fill (15 of 22 entries, 11 of 21 exits). A changed quantity or day buy/sell
    quantity in Kite's positions now makes the next journal read go to Kite."""
    import copy
    from datetime import datetime
    from zoneinfo import ZoneInfo
    monkeypatch.setattr(journal, "_changed_until", 0.0)
    monkeypatch.setattr(journal, "_kite_wait", lambda family: None)
    monkeypatch.setattr(bp, "_fills_signature", None)
    monkeypatch.setenv("TRADE_JOURNAL_CHANGE_CACHE_SECONDS", "0")
    journal._snapshots.clear()
    fills, trades_calls = [], []
    stamp = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat()

    def respond(request):
        if request.url.path == "/trades":
            trades_calls.append(1)
            return httpx.Response(200, json={"status": "success", "data": list(fills)})
        return httpx.Response(200, json={"status": "success", "data": {"user_id": "AB1234"}})
    monkeypatch.setattr(journal, "_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))

    assert journal.capture()["items"] == [] and len(trades_calls) == 1
    with kite() as client:
        bp.positions(client, now=IN_SESSION)                    # first read after start: a baseline, nothing marked
    assert journal.capture()["items"] == [] and len(trades_calls) == 1   # cached (15 s)

    fills.append({"trade_id": "t1", "order_id": "o1", "quantity": 500, "average_price": 31.5,
                  "transaction_type": "BUY", "tradingsymbol": "RELIANCE26OCT1400CE", "exchange": "NFO",
                  "product": "NRML", "fill_timestamp": stamp})
    changed = copy.deepcopy(POSITIONS)
    changed["net"][0]["quantity"] = 1000
    changed["net"][0]["buy_quantity"] = 1000
    monkeypatch.setitem(POSITIONS, "net", changed["net"])
    with kite() as client:
        bp.positions(client, now=IN_SESSION)                    # Kite shows a new fill
    body = journal.capture()
    assert len(trades_calls) == 2 and [f["trade_id"] for f in body["items"]] == ["t1"]

    with kite() as client:
        bp.positions(client, now=IN_SESSION)                    # unchanged: no new mark
    monkeypatch.setattr(journal, "_changed_until", 0.0)
    journal.capture()
    assert len(trades_calls) == 2                 # back on the 15 s cache


def test_trade_journal_cache_seconds_defaults(monkeypatch):
    for name in ("TRADE_JOURNAL_CACHE_SECONDS", "TRADE_JOURNAL_CHANGE_CACHE_SECONDS", "TRADE_JOURNAL_CHANGE_WINDOW_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(journal, "_changed_until", 0.0)
    assert journal.cache_seconds() == 15
    journal.mark_changed()
    assert journal.cache_seconds() == 1
    monkeypatch.setattr(journal, "_changed_until", 0.0)


def _counting_kite(calls):
    def respond(request):
        calls.append(request.url.path)
        if request.url.path == "/portfolio/positions":
            return httpx.Response(200, json={"status": "success", "data": POSITIONS})
        if request.url.path == "/api/market/instruments/NFO":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NFO", "instruments": []})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(respond))


def _ist(text):
    from datetime import datetime
    return datetime.fromisoformat(text + "+05:30")


def test_off_market_the_last_answer_read_since_the_close_is_served_without_kite():
    """T-2434 step 2 (fixed clock, the real session schedule): Friday 30 Oct 2026 after the F&O close, then Sunday.
    Old code: every call read Kite, also when no position can change."""
    calls = []
    with _counting_kite(calls) as client:
        first = bp.positions(client, now=_ist("2026-10-30T16:30:00"))
        reads = calls.count("/portfolio/positions")
        again = bp.positions(client, now=_ist("2026-11-01T12:00:00"))
    assert first["kept"] is False and reads == 1
    assert calls.count("/portfolio/positions") == 1                     # no second Kite read
    assert again["kept"] is True and again["as_of"] == first["as_of"] and "markets closed since" in again["kept_reason"]
    assert again["open"] == first["open"]


def test_a_read_from_before_the_close_is_not_served_after_it_and_in_session_every_call_reads():
    calls = []
    with _counting_kite(calls) as client:
        bp.positions(client, now=_ist("2026-10-30T15:00:00"))            # in session
        bp.positions(client, now=_ist("2026-10-30T15:10:00"))            # in session: read again
        bp.positions(client, now=_ist("2026-10-30T16:00:00"))            # after the close: the 15:10 read is too old
        kept = bp.positions(client, now=_ist("2026-10-30T20:00:00"))
    assert calls.count("/portfolio/positions") == 3 and kept["kept"] is True


def test_t3180_a_kept_answer_stands_for_kite_s_book_only_on_its_session_s_day():
    """Owner 7 Nov 07:15: the page said "match" on the 01:32 answer while Kite's own book had reset. Old: no such word."""
    calls = []
    with _counting_kite(calls) as client:
        first = bp.positions(client, now=_ist("2026-10-30T16:30:00"))
        evening = bp.positions(client, now=_ist("2026-10-30T20:00:00"))
        morning = bp.positions(client, now=_ist("2026-10-31T07:15:00"))
    assert calls.count("/portfolio/positions") == 1
    assert first["book_current"] is True and first["book_session"] == "2026-10-30"
    assert evening["kept"] is True and evening["book_current"] is True
    assert morning["kept"] is True and morning["book_current"] is False and morning["book_session"] == "2026-10-30"


def test_t3180_a_new_login_reads_kite_again_off_market(monkeypatch):
    """Old: the answer kept since Friday's close was served after Monday's early login, so the reset book stayed unseen."""
    calls = []
    with _counting_kite(calls) as client:
        bp.positions(client, now=_ist("2026-10-30T16:30:00"))
        monkeypatch.setattr(bp.kite_auth_service, "_read_env", lambda key: "new-login")
        fresh = bp.positions(client, now=_ist("2026-11-02T08:30:00"))
        kept = bp.positions(client, now=_ist("2026-11-02T08:31:00"))
    assert calls.count("/portfolio/positions") == 2
    assert fresh["kept"] is False and fresh["book_current"] is True
    assert kept["kept"] is True and kept["book_current"] is True    # that read IS the morning's book
