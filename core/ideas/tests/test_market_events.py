"""T-012 market event calendar: parsers, polite client, store merge/as-of, failure keeps last good file.
No network: every HTTP call goes through httpx.MockTransport."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from market_events import service, sources as src
from market_events.dto import IST
from market_events.repository import EventStore
from market_events.service import events_between, merge_events

FETCHED = datetime(2026, 10, 4, 21, 15, tzinfo=timezone.utc)  # 02:45 IST 5 Oct

EVENT_CALENDAR = [
    {"symbol": "RELIANCE", "company": "Reliance Industries Limited", "purpose": "Financial Results",
     "bm_desc": "To consider and approve the financial results for the period ended Sep 30, 2026", "date": "17-Oct-2026"},
    {"symbol": "SMALLCO", "company": "Small Co", "purpose": "Financial Results", "bm_desc": "", "date": "06-Oct-2026"},
    {"symbol": "TCS", "company": "TCS", "purpose": "Dividend", "bm_desc": "Interim dividend", "date": "09-Oct-2026"},
]
BOARD_MEETINGS = [
    {"bm_symbol": "SOUTHBANK", "bm_date": "15-Oct-2026", "bm_purpose": "Board Meeting Intimation",
     "bm_desc": "to consider and approve the Unaudited Financial results for the quarter ended September 2026",
     "bm_timestamp": "03-Oct-2026 18:45:23", "sm_name": "The South Indian Bank Limited",
     "attachment": "https://nsearchives.nseindia.com/corporate/xbrl/x.xml"},
    {"bm_symbol": "TCS", "bm_date": "09-Oct-2026", "bm_purpose": "Board Meeting Intimation",
     "bm_desc": "Buyback proposal", "bm_timestamp": "garbage"},
]
CORPORATE_ACTIONS = [   # T-3552: the shape NSE served on 14 Nov 2026
    {"symbol": "RELIANCE", "comp": "Reliance Industries Limited", "series": "EQ", "subject": "Bonus 1:1",
     "exDate": "28-Oct-2026", "recDate": "28-Oct-2026", "caBroadcastDate": None, "faceVal": "10"},
    {"symbol": "771GS2066", "comp": "Government of India", "series": "GS", "subject": "Interest Payment",
     "exDate": "17-Oct-2026", "recDate": "17-Oct-2026", "caBroadcastDate": None},
]
BAN_CSV = "Securities in Ban For Trade Date 05-OCT-2026:\n1,AMBUJACEM\n2,BANDHANBNK\n3,SAIL\n"
UNIVERSE = {"RELIANCE", "TCS", "SOUTHBANK", "AMBUJACEM", "NIFTY"}


def config(tmp_path, **overrides):
    base = {
        "data_dir": str(tmp_path / "events"), "cache_dir": str(tmp_path / "cache"), "cache_ttl_minutes": 60,
        "retention_days": 400, "fo_universe_only": True, "kite_catalogue_file": str(tmp_path / "nfo.json"),
        "http": {"user_agent": "test-agent", "min_interval_seconds": 0, "retries": 1},
        "sources": {
            "nse_event_calendar": {"enabled": True, "url": "https://www.nseindia.com/api/event-calendar?index=equities",
                                   "handshake_url": "https://www.nseindia.com/", "page_url": "https://nse/page"},
            "nse_board_meetings": {"enabled": True, "url": "https://www.nseindia.com/api/corporate-board-meetings?index=equities",
                                   "handshake_url": "https://www.nseindia.com/"},
            "nse_corporate_actions": {"enabled": True, "handshake_url": "https://www.nseindia.com/",
                                      "url": "https://www.nseindia.com/api/corporates-corporateActions?index=equities"},
            "nse_fo_ban": {"enabled": True, "url": "https://nsearchives.nseindia.com/content/fo/fo_secban.csv",
                           "push_url": "http://127.0.0.1:8001/api/ideas/ban-list"},
            "rbi_mpc": {"enabled": True, "source_url": "https://rbi/press", "published_on": "2026-03-23",
                        "reviewed_on": "2026-10-05", "decision_time_ist": "10:00",
                        "meetings": [["2026-10-05", "2026-10-06", "2026-10-07"], ["2026-12-02", "2026-12-03", "2026-12-04"]]},
            "kite_expiries": {"enabled": True, "underlyings": ["NIFTY"], "source_url": "https://api.kite.trade/instruments/NFO"},
        },
    }
    base.update(overrides)
    (tmp_path / "nfo.json").write_text(json.dumps({"fetched_at": "2026-10-04T03:00:00+00:00", "rows": [
        {"name": n, "expiry": e} for n, e in [("NIFTY", "2026-10-06"), ("NIFTY", "2026-10-06"), ("NIFTY", "2026-10-27"),
                                               ("RELIANCE", "2026-10-27"), ("TCS", "2026-10-27"),
                                               ("SOUTHBANK", "2026-10-27"), ("AMBUJACEM", "2026-10-27")]]}))
    return base


class Nse:
    """Mock NSE: JSON endpoints answer 403 until the home page has set a cookie."""

    def __init__(self, block_api=False):
        self.calls, self.block_api = [], block_api

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        # Every NSE host gets a browser UA (NSE's edge never answers the MarketMind tokens: the archive CSV since
        # 0ad0325, the cookie-handshake JSON path since T-411); other hosts keep the configured UA.
        nse = src.is_nse_host(request.url.host)
        assert request.headers["user-agent"] == (src.STATIC_USER_AGENT if nse else "test-agent")
        if request.url.path == "/":
            return httpx.Response(200, text="<html>", headers={"set-cookie": "nsit=abc; Path=/"})
        if request.url.path.startswith("/api/"):
            if self.block_api or "nsit=abc" not in request.headers.get("cookie", ""):
                return httpx.Response(403, text="Access Denied")
            data = (EVENT_CALENDAR if "event-calendar" in request.url.path else
                    CORPORATE_ACTIONS if "corporateActions" in request.url.path else BOARD_MEETINGS)
            return httpx.Response(200, json=data)
        if request.url.path.endswith("fo_secban.csv"):
            return httpx.Response(200, text=BAN_CSV)
        return httpx.Response(404)


def http_for(handler, tmp_path, ttl=60):
    return src.PoliteHttp({"user_agent": "test-agent", "min_interval_seconds": 0, "retries": 1},
                          tmp_path / "cache", ttl, transport=httpx.MockTransport(handler), now=lambda: FETCHED,
                          sleep=lambda seconds: None)  # T-216: spaced ban-list attempts must not really wait


def test_parsers_classify_filter_and_use_publication_time():
    events = src.parse_event_calendar(EVENT_CALENDAR, fetched_at=FETCHED, source_url="u", universe=UNIVERSE)
    assert [(e["symbol"], e["event_type"], e["date"]) for e in events] == [
        ("RELIANCE", "RESULTS", "2026-10-17"), ("TCS", "BOARD_MEETING", "2026-10-09")]
    meetings = src.parse_board_meetings(BOARD_MEETINGS, fetched_at=FETCHED, source_url="u", universe=UNIVERSE)
    south = next(e for e in meetings if e["symbol"] == "SOUTHBANK")
    assert south["event_type"] == "RESULTS"
    assert south["known_at"] == datetime(2026, 10, 3, 18, 45, 23, tzinfo=IST).isoformat()
    tcs = next(e for e in meetings if e["symbol"] == "TCS")
    assert tcs["known_at"] == FETCHED.isoformat()  # unparsable timestamp falls back to first-seen


def test_fo_ban_parse_and_empty_list():
    day, symbols, events = src.parse_fo_ban(BAN_CSV, fetched_at=FETCHED, source_url="u")
    assert day == date(2026, 10, 5) and symbols == ["AMBUJACEM", "BANDHANBNK", "SAIL"]
    assert all(e["event_type"] == "FO_BAN" and e["date"] == "2026-10-05" for e in events)
    assert src.parse_fo_ban("Securities in Ban For Trade Date 06-OCT-2026:\n", fetched_at=FETCHED, source_url="u")[1] == []
    with pytest.raises(src.SourceUnavailable):
        src.parse_fo_ban("<html>blocked</html>", fetched_at=FETCHED, source_url="u")


def test_rbi_and_kite_expiries_are_data_not_inference(tmp_path):
    cfg = config(tmp_path)["sources"]
    rbi = src.rbi_mpc_events(cfg["rbi_mpc"], fetched_at=FETCHED)
    decision = [e for e in rbi if e["event_type"] == "RBI_MPC_DECISION"]
    assert [e["date"] for e in decision] == ["2026-10-07", "2026-12-04"]
    assert decision[0]["time"] == "10:00" and decision[0]["details"]["time_assumed"] is True
    assert decision[0]["known_at"].startswith("2026-03-23") and decision[0]["symbol"] is None
    catalogue = json.loads((tmp_path / "nfo.json").read_text())
    expiries = src.kite_expiry_events(catalogue, ["NIFTY"], source_url="k", fetched_at=FETCHED)
    assert [e["date"] for e in expiries] == ["2026-10-06", "2026-10-27"]


def test_polite_client_handshakes_caches_and_reports_blocking(tmp_path):
    nse = Nse()
    http = http_for(nse, tmp_path)
    url = "https://www.nseindia.com/api/event-calendar?index=equities"
    body, fetched = http.get(url, handshake_url="https://www.nseindia.com/")
    assert json.loads(body)[0]["symbol"] == "RELIANCE" and fetched == FETCHED
    assert nse.calls[0] == "https://www.nseindia.com/"
    count = len(nse.calls)
    http.get(url, handshake_url="https://www.nseindia.com/")  # served from cache
    assert len(nse.calls) == count
    blocked = Nse(block_api=True)
    with pytest.raises(src.SourceUnavailable, match="403"):
        http_for(blocked, tmp_path / "b").get(url, handshake_url="https://www.nseindia.com/")
    assert sum(c.endswith("/api/event-calendar?index=equities") for c in blocked.calls) == 2  # 1 + 1 retry


def test_rate_limit_waits_between_requests_to_same_host(tmp_path):
    waits, clock = [], [0.0]
    http = src.PoliteHttp({"min_interval_seconds": 3, "retries": 0}, None, 0,
                          transport=httpx.MockTransport(lambda r: httpx.Response(200, text="ok")),
                          sleep=waits.append, monotonic=lambda: clock[0])
    http.get("https://a.example/1")
    clock[0] = 1.0
    http.get("https://a.example/2")
    assert waits == [2.0]


def test_download_stores_pushes_ban_and_keeps_last_good_on_failure(tmp_path):
    cfg = config(tmp_path)
    pushed = []

    def orchestrator(request):
        if request.url.path.endswith("/attempts"):   # T-396 attempt record (test_ban_list_t396.py)
            return httpx.Response(200, json={"recorded": {}})
        pushed.append(json.loads(request.content))
        return httpx.Response(200, json={"set": 3})

    results = service.download(cfg, http=http_for(Nse(), tmp_path), now=lambda: FETCHED,
                           push_transport=httpx.MockTransport(orchestrator))
    # the T-377 constituent source and the T-3611 release sources are not in this test config (covered by
    # test_t377_rules_verification.py and test_t3611_macro_releases.py)
    assert {k: v["status"] for k, v in results.items()} == dict.fromkeys(
        [n for n in service.SOURCE_ORDER if n != "nifty50_constituents" and n not in service.rel.RELEASE_SOURCES], "OK")
    assert service.exit_code(results) == 0
    assert pushed == [{"symbols": ["AMBUJACEM", "BANDHANBNK", "SAIL"], "as_of": "2026-10-05", "source": "NSE"}]
    store = EventStore(tmp_path / "events")
    first = store.read("nse_board_meetings")
    assert first["status"] == "OK" and len(first["events"]) == 2

    later = FETCHED + timedelta(days=1)
    results = service.download(cfg, only=["nse_board_meetings"], http=http_for(Nse(block_api=True), tmp_path / "x"),
                           now=lambda: later)
    assert results["nse_board_meetings"]["status"] == "UNAVAILABLE" and service.exit_code(results) == 2
    kept = store.read("nse_board_meetings")
    assert kept["status"] == "UNAVAILABLE" and kept["events"] == first["events"]
    assert kept["last_success_at"] == first["last_success_at"]
    assert {r["source"]: r["status"] for r in store.status()}["nse_board_meetings"] == "UNAVAILABLE"


def test_push_failure_is_reported(tmp_path):
    results = service.download(config(tmp_path), only=["nse_fo_ban"], http=http_for(Nse(), tmp_path),
                           now=lambda: FETCHED, push_transport=httpx.MockTransport(lambda r: httpx.Response(503)),
                           push_sleep=lambda s: None)   # T-1465: the push retries a 5xx
    assert results["nse_fo_ban"]["status"] == "OK" and results["nse_fo_ban"]["push_error"]
    assert service.exit_code(results) == 2


def test_merge_keeps_earliest_known_at():
    a = {"event_type": "RESULTS", "symbol": "TCS", "date": "2026-10-09", "title": "x", "source_url": "u",
         "known_at": "2026-10-01T10:00:00+05:30", "fetched_at": "2026-10-01T10:00:00+05:30"}
    b = {**a, "title": "y", "known_at": "2026-10-03T10:00:00+05:30", "fetched_at": "2026-10-03T10:00:00+05:30"}
    [merged] = merge_events([], [a, b])
    assert merged["title"] == "y" and merged["known_at"] == a["known_at"]
    assert merged["last_seen_at"] == b["fetched_at"]
    assert merge_events(merge_events([], [a]), [], prune_before=date(2026, 10, 10)) == []


def test_events_between_as_of_symbols_and_dedupe(tmp_path):
    cfg = config(tmp_path)
    service.download(cfg, http=http_for(Nse(), tmp_path), now=lambda: FETCHED, push=False)
    directory = tmp_path / "events"
    rows = events_between("2026-10-05", "2026-10-31", directory=directory)
    tcs = [r for r in rows if r["symbol"] == "TCS" and r["event_type"] == "BOARD_MEETING"]
    assert len(tcs) == 1 and sorted(tcs[0]["sources"]) == ["nse_board_meetings", "nse_event_calendar"]
    # As of 4 Oct 00:00 IST: SOUTHBANK (told NSE 3 Oct) and RBI (March) known; first-seen-at-fetch items not.
    early = events_between("2026-10-05", "2026-10-31", as_of="2026-10-04", directory=directory)
    kinds = {(r["event_type"], r["symbol"]) for r in early}
    assert ("RESULTS", "SOUTHBANK") in kinds and ("RBI_MPC_DECISION", None) in kinds
    assert ("RESULTS", "RELIANCE") not in kinds and ("FO_BAN", "SAIL") not in kinds
    only = events_between(date(2026, 10, 5), date(2026, 10, 31), symbols=["reliance"], directory=directory,
                          include_market_wide=False)
    assert {r["symbol"] for r in only} == {"RELIANCE"}
    with_macro = events_between("2026-10-05", "2026-10-31", symbols=["RELIANCE"], directory=directory)
    assert any(r["symbol"] is None for r in with_macro)
    expiry = events_between("2026-10-01", "2026-10-31", event_types=["EXPIRY"], directory=directory)
    assert [r["date"] for r in expiry] == ["2026-10-06", "2026-10-27"]


def test_universe_missing_keeps_everything(tmp_path):
    cfg = config(tmp_path, kite_catalogue_file=str(tmp_path / "missing.json"))
    cfg["sources"]["kite_expiries"]["enabled"] = False
    results = service.download(cfg, only=["nse_event_calendar"], http=http_for(Nse(), tmp_path), now=lambda: FETCHED)
    assert results["nse_event_calendar"]["universe"] == "UNFILTERED" and results["nse_event_calendar"]["fetched"] == 3


def test_shipped_config_is_complete():
    from market_events.repository import load_config
    shipped = load_config()
    # T-2284: nse_combined_oi is its own job (market_events.combined_oi), not part of `download`
    assert set(shipped["sources"]) == set(service.SOURCE_ORDER) | {"nse_combined_oi"}
    assert all(s.get("url") or s.get("source_url") or s.get("url_template") for s in shipped["sources"].values())
    assert shipped["sources"]["rbi_mpc"]["meetings"] and shipped["sources"]["rbi_mpc"]["published_on"]


# ------------------------------------------------------------------ T-342: robust NSE fetching

def resilient_http(handler, tmp_path, *, sleeps=None, rand=lambda: 0.0, clock=None, **http):
    sleeps = sleeps if sleeps is not None else []
    state = clock if clock is not None else [0.0]

    def sleep(seconds):
        sleeps.append(seconds)
        state[0] += seconds
    cfg = {"user_agent": "test-agent", "min_interval_seconds": 0, "retries": 3, **http}
    return src.PoliteHttp(cfg, None, 0, transport=httpx.MockTransport(handler), now=lambda: FETCHED,
                          sleep=sleep, monotonic=lambda: state[0], rand=rand)


def test_cookie_then_api_with_browser_headers(tmp_path):
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers.get("cookie"), request.headers.get("referer"),
                     request.headers.get("accept-language")))
        if request.url.path == "/":
            return httpx.Response(200, text="<html>", headers={"set-cookie": "nsit=abc; Path=/"})
        return httpx.Response(200, json=BOARD_MEETINGS)
    http = resilient_http(handler, tmp_path)
    http.get("https://www.nseindia.com/api/x", handshake_url="https://www.nseindia.com/",
             referer="https://www.nseindia.com/")
    assert seen[0][0] == "/" and seen[0][1] is None             # home page first, no cookie yet
    assert seen[1][0] == "/api/x" and "nsit=abc" in seen[1][1]   # then the API with the cookie
    assert seen[1][2] == "https://www.nseindia.com/" and seen[1][3].startswith("en-US")


def test_backoff_grows_with_jitter_and_honours_retry_after(tmp_path):
    answers = [httpx.Response(503), httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(503),
               httpx.Response(200, json=[])]
    sleeps = []
    http = resilient_http(lambda r: answers.pop(0), tmp_path, sleeps=sleeps, rand=lambda: 1.0)
    http.get("https://a.example/x")
    # base 2s*2^n with +50% jitter: 3.0, then Retry-After 7 beats 6.0, then 12.0
    assert sleeps == [3.0, 7.0, 12.0]


def test_retry_budget_caps_total_time_and_names_reason(tmp_path):
    sleeps = []
    http = resilient_http(lambda r: httpx.Response(503), tmp_path, sleeps=sleeps, retries=10, max_total_seconds=10)
    with pytest.raises(src.SourceUnavailable) as err:
        http.get("https://a.example/x")
    assert sum(sleeps) <= 10 and "HTTP 503" in str(err.value) and "budget" in str(err.value)
    long_wait = resilient_http(lambda r: httpx.Response(429, headers={"retry-after": "600"}), tmp_path, max_total_seconds=90)
    with pytest.raises(src.SourceUnavailable, match="budget"):
        long_wait.get("https://a.example/x")   # a 10 minute Retry-After is not waited for


def test_polite_download_caps_streamed_body_and_does_not_cache_oversize(tmp_path):
    limit = 5 * 1024 * 1024
    calls = []

    def response_for(size):
        def handler(request):
            calls.append(request.url.path)
            return httpx.Response(200, content=b"x" * size, headers={"content-length": "1"})
        return handler

    exact = src.PoliteHttp({"min_interval_seconds": 0, "retries": 0}, tmp_path / "exact-cache", 60,
                           transport=httpx.MockTransport(response_for(limit)), now=lambda: FETCHED)
    body, _ = exact.get("https://a.example/exact")
    assert len(body) == limit
    assert len(next((tmp_path / "exact-cache").glob("*.body")).read_bytes()) == limit
    exact.close()

    normal = src.PoliteHttp({"min_interval_seconds": 0, "retries": 0}, tmp_path / "normal-cache", 60,
                            transport=httpx.MockTransport(response_for(100_000)), now=lambda: FETCHED)
    body, _ = normal.get("https://a.example/normal")
    assert len(body) == 100_000
    assert len(next((tmp_path / "normal-cache").glob("*.body")).read_bytes()) == 100_000
    normal.close()

    paths = tmp_path / "large-cache"
    large = src.PoliteHttp({"min_interval_seconds": 0, "retries": 3}, paths, 60,
                           transport=httpx.MockTransport(response_for(limit + 1)), now=lambda: FETCHED)
    with pytest.raises(src.SourceUnavailable, match="5 MiB"):
        large.get("https://a.example/large")
    assert calls.count("/large") == 1  # an oversized response is not retried
    assert not list(paths.glob("*.body"))
    assert not list(paths.glob("*.meta.json"))
    large.close()


def test_static_download_also_obeys_five_mib_limit():
    limit = 5 * 1024 * 1024
    http = src.PoliteHttp({"min_interval_seconds": 0, "retries": 0}, None, 0,
                          transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * limit)),
                          now=lambda: FETCHED)
    body, _ = http.get_static("https://a.example/exact")
    assert len(body) == limit
    http.close()

    large = src.PoliteHttp({"min_interval_seconds": 0, "retries": 0}, None, 0,
                           transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * (limit + 1))),
                           now=lambda: FETCHED)
    with pytest.raises(src.SourceUnavailable, match="5 MiB"):
        large.get_static("https://a.example/large")
    large.close()


def test_timeout_and_failed_handshake_are_retried_and_reported(tmp_path):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        raise httpx.ReadTimeout("slow", request=request)
    http = resilient_http(handler, tmp_path, retries=2)
    with pytest.raises(src.SourceUnavailable, match="handshake failed: ReadTimeout.*3 attempt"):
        http.get("https://www.nseindia.com/api/x", handshake_url="https://www.nseindia.com/")
    assert calls == ["/", "/", "/"]


def test_last_good_copy_is_kept_with_age_and_last_success(tmp_path):
    cfg = config(tmp_path)
    service.download(cfg, only=["nse_board_meetings"], http=http_for(Nse(), tmp_path), now=lambda: FETCHED)
    later = FETCHED + timedelta(days=2, hours=1)
    results = service.download(cfg, only=["nse_board_meetings"], http=http_for(Nse(block_api=True), tmp_path / "x"),
                           now=lambda: later)
    row = results["nse_board_meetings"]
    assert row["status"] == "UNAVAILABLE" and row["age_days"] == 2 and "HTTP 403" in row["reason"]
    assert "last good copy as of 2026-10-04 (2 day(s) old)" in row["error"]
    stored = EventStore(tmp_path / "events").read("nse_board_meetings")
    assert len(stored["events"]) == 2 and stored["last_success_at"] == FETCHED.isoformat()
    (tmp_path / "n").mkdir()
    never = service.download(config(tmp_path / "n"), only=["nse_event_calendar"],
                         http=http_for(Nse(block_api=True), tmp_path / "y"), now=lambda: later)
    assert never["nse_event_calendar"]["age_days"] is None and "no earlier good copy" in never["nse_event_calendar"]["error"]


def test_exit_code_advisory_only_nse_failures_exit_zero():
    nse_down = {"nse_fo_ban": {"status": "UNAVAILABLE"}, "nse_board_meetings": {"status": "UNAVAILABLE"},
                "rbi_mpc": {"status": "OK"}}
    assert service.exit_code(nse_down) == 2                       # non-advisory job: still a failure
    assert service.exit_code(nse_down, advisory=True) == 0        # advisory: warning only
    assert service.exit_code({"kite_expiries": {"status": "UNAVAILABLE"}}, advisory=True) == 2   # not an NSE source
