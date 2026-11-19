"""T-4238: the watcher's reads of the rest of the stack: GET only, a fixed allowlist, private addresses only, plain reasons on every failure,
nothing invented. httpx's mock transport answers; no network."""
from datetime import date

import httpx
import pytest
from tests import channel_synth as s

from aiad.channel_watch.readers import ReadFailed, Readers, parse_time

MD, IDEAS = "http://market-data:8004", "http://ideas:8001"


def readers(handler, **kw):
    return Readers(MD, IDEAS, transport=httpx.MockTransport(handler), **kw)


def test_instruments_come_from_both_exchanges_options_and_futures_only():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        rows = [{"instrument_type": "CE", "name": "NIFTY"}, {"instrument_type": "EQ", "name": "X"}] if "NFO" in request.url.path else [{"instrument_type": "PE", "name": "SENSEX"}]
        return httpx.Response(200, json={"instruments": rows})
    got = readers(handler).instruments()
    assert [r["name"] for r in got] == ["NIFTY", "SENSEX"] and seen == [("GET", "/api/market/instruments/NFO"), ("GET", "/api/market/instruments/BFO")]


def test_a_missing_second_list_is_fine_but_a_missing_first_is_a_failure():
    def handler(request):
        return httpx.Response(500) if "BFO" in request.url.path else httpx.Response(200, json={"instruments": [{"instrument_type": "CE"}]})
    assert len(readers(handler).instruments()) == 1
    with pytest.raises(ReadFailed, match="HTTP 500"):
        readers(lambda r: httpx.Response(500)).instruments()


def test_one_quote_the_minutes_the_recorded_bars_the_ideas_and_the_families_use_their_routes():
    calls = {}

    def handler(request):
        calls[request.url.path] = dict(request.url.params)
        if "option-quote" in request.url.path:
            return httpx.Response(200, json={"leg": {"lastPrice": 1}})
        if "historical" in request.url.path:
            return httpx.Response(200, json={"candles": [[1]]})
        if "recorded" in request.url.path:
            return httpx.Response(200, json={"bars": {"5minute": [[2]]}})
        if request.url.path.endswith("/list"):
            return httpx.Response(200, json={"items": [{"symbol": "NIFTY"}, "junk"]})
        return httpx.Response(200, json={"families": {"rows": []}})
    r = readers(handler)
    assert r.option_quote("NIFTY26NOV23200CE") == {"leg": {"lastPrice": 1}}
    assert r.option_minutes(111, s.at(9, 36), s.at(9, 41)) == [[1]]
    assert r.underlying_bars("NIFTY", s.at(9, 0), s.at(9, 41)) == [[2]]
    assert r.ideas_of(date(2026, 11, 19)) == [{"symbol": "NIFTY"}] and r.family_record() == {"families": {"rows": []}}
    assert calls["/api/market/historical/111/minute"] == {"from": "2026-11-19 09:36:00", "to": "2026-11-19 09:41:00", "oi": "false"}
    assert calls["/api/ideas/list"] == {"mode": "live", "session": "2026-11-19", "limit": "500", "events": "none"}
    assert calls["/api/market/recorded"]["interval"] == "5minute" and calls["/api/market/recorded"]["symbol"] == "NIFTY"


def test_bad_names_and_paths_outside_the_allowlist_are_refused_before_any_request():
    sent = []
    r = readers(lambda request: sent.append(request) or httpx.Response(200, json={}))
    for bad in ("NIFTY/../x", "a b", "", "X" * 41, "lower"):
        with pytest.raises(ReadFailed):
            r.option_quote(bad)
    with pytest.raises(ReadFailed):
        r.underlying_bars("../x", s.at(9, 0), s.at(9, 5))
    with pytest.raises(ReadFailed, match="not allowed"):
        r._get(MD, "market data", "/api/account/anything")
    with pytest.raises(ReadFailed, match="not allowed"):
        r._get(MD, "market data", "/api/market/historical/1/day")
    assert sent == []


def test_failures_are_said_in_plain_words_never_a_body_or_a_guess():
    def boom(request):
        raise httpx.ConnectError("secret-detail")
    with pytest.raises(ReadFailed, match="not reachable") as e:
        readers(boom).option_quote("NIFTY26NOV23200CE")
    assert "secret-detail" not in str(e.value)
    with pytest.raises(ReadFailed, match="did not answer in time"):
        readers(lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow"))).option_quote("NIFTY26NOV23200CE")
    with pytest.raises(ReadFailed, match="not JSON"):
        readers(lambda r: httpx.Response(200, content=b"<html>")).option_quote("NIFTY26NOV23200CE")
    with pytest.raises(ReadFailed, match="not configured"):
        Readers("", "").family_record()
    with pytest.raises(ReadFailed, match="private network|ideas service URL"):
        Readers("http://example.com:80", "").option_quote("NIFTY26NOV23200CE")
    with pytest.raises(ReadFailed, match="larger|more than"):
        readers(lambda r: httpx.Response(200, content=b"x" * (13 * 1024 * 1024))).option_quote("NIFTY26NOV23200CE")


def test_no_credential_is_sent_and_redirects_are_not_followed():
    seen = []

    def handler(request):
        seen.append(dict(request.headers))
        return httpx.Response(302, headers={"location": "http://elsewhere/"})
    with pytest.raises(ReadFailed, match="HTTP 302"):
        readers(handler).option_quote("NIFTY26NOV23200CE")
    assert "authorization" not in seen[0] and "x-marketmind-service-token" not in seen[0] and len(seen) == 1


def test_times_parse_as_ist_from_kite_and_ideas_spellings():
    assert parse_time("2026-11-19 14:05:00+05:30").isoformat() == "2026-11-19T14:05:00+05:30"
    assert parse_time("2026-11-19T09:36:00+0530").isoformat() == "2026-11-19T09:36:00+05:30"
    assert parse_time("2026-11-19T04:06:00+00:00").isoformat() == "2026-11-19T09:36:00+05:30"
    assert parse_time("2026-11-19T09:36:00").utcoffset().total_seconds() == 19800
    assert parse_time("") is None and parse_time(None) is None and parse_time("nope") is None
