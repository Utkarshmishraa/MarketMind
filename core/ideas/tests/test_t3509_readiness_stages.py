"""T-3509 / T-3519: the staged morning readiness view (ideas/system_view/readiness.py), on mocked service answers and a
fixed clock: in session, before the open, a weekend and an unverified day; a failed required warm read, a Kite token
present but not verified, a stream with no packet, the AI down (never blocks)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timezone

import pytest

from ideas.data_collection import stream_facts
from ideas.system_view import readiness

IN_SESSION = datetime(2026, 11, 16, 5, 0, tzinfo=timezone.utc)     # Mon 10:30 IST
PRE_OPEN = datetime(2026, 11, 16, 3, 10, tzinfo=timezone.utc)      # Mon 08:40 IST (after the instrument list)
WEEKEND = datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)        # Sat
TODAY = "2026-11-16"


class FakeSchedule:
    """The shared.session.Schedule methods the view reads; ``unknown`` = a day no verified calendar covers."""

    def __init__(self, unknown: bool = False, bse: str = "OPEN"):
        self.unknown, self.bse, self.special = unknown, bse, {}

    def day_state(self, day: date) -> str:
        if self.unknown:
            return "UNKNOWN"
        return "WEEKEND" if day.weekday() >= 5 else "OPEN"

    def trading_window(self, day: date, *, any_day: bool = False):
        return time(9, 15), time(15, 40)

    def bse_fo_day_state(self, day: date) -> str:
        return "WEEKEND" if day.weekday() >= 5 else self.bse

    def may_be_session(self, day: date) -> bool:
        return day.weekday() < 5


def card(cid, health="OK", **extra):
    return {"id": cid, "label": cid.replace("-", " ").capitalize(), "health": health, **extra}


def board(kite_state="connected", ai="OK", items=None, cards=None):
    kite = {"id": "kite", "title": "Kite login", "level": "info" if kite_state == "connected" else "act",
            "words": "Kite OK until 06:00", "state": kite_state}
    rest = [{"id": i, "title": i, "level": "info", "words": "fine"} for i in ("ban", "cal", "data", "market", "cash")]
    return {"header": {"readiness": {"items": [kite, *rest, *(items or [])]}},
            "cards": cards or [*(card(s) for s in readiness.SERVICES), card("ai", ai)]}


def stream(day=TODAY, connected=True, packets=1200, nfo=40000, bfo=900, kite_auth="OK"):
    return {"answered": True, "plan_day": day, "lists": {"NFO": nfo, "BFO": bfo}, "connected": connected,
            "packets_today": packets, "readiness": {"kite_auth": kite_auth}}


def warm(state="warm", reads=None):
    return {"state": state, "reads": reads or {"desk": {"outcome": "ok", "required": True, "status": 200, "attempts": 1}}}


def ready_body(service, warm_snap=None, **checks):
    if service == "broker":
        return 200, {"status": "ready", "database": {"status": "ok"}, "startup_warm": warm_snap or warm()}, None
    base = {"workers": True, "database": True, "config": True, "warm": True, **checks}
    return 200, {"checks": base, "failing_workers": [], "startup_warm": warm_snap or warm()}, None


def view(now=IN_SESSION, *, schedule=None, brd=None, strm=None, ready=None, accounts=None, collection_error=None):
    ready = {s: ready_body(s) for s in readiness.WARMED} | (ready or {})
    collection = None if collection_error else {"stream": strm if strm is not None else stream()}
    return readiness.build(board=brd if brd is not None else board(), board_error=None, collection=collection,
                           collection_error=collection_error, ready=ready,
                           accounts=accounts if accounts is not None else {"accounts": [{"account": "a", "primary": True}]},
                           accounts_error=None, schedule=schedule or FakeSchedule(), now=now)


def stage(v, sid):
    return next(s for s in v["stages"] if s["id"] == sid)


def test_all_good_in_session_reaches_market_ready():
    v = view()
    assert [s["id"] for s in v["stages"]] == list(readiness.STAGES)
    assert all(s["ok"] for s in v["stages"]), [s for s in v["stages"] if not s["ok"]]
    assert v["phase"] == "session" and v["overall"]["ready"] and v["overall"]["reached"] == "MARKET_READY"


def test_before_the_open_the_stream_is_not_required_but_the_list_is():
    v = view(PRE_OPEN, strm=stream(connected=False, packets=0))
    assert v["phase"] == "pre_open" and stage(v, "DATA_READY")["ok"] and v["overall"]["ready"]
    assert stage(v, "MARKET_READY")["glance"] == "Ready for the open"
    v = view(PRE_OPEN, strm=stream(day="2026-11-13"))
    data = stage(v, "DATA_READY")
    assert not data["ok"] and data["level"] == "act" and "instrument list" in data["words"]


def test_weekend_is_no_session_information():
    v = view(WEEKEND, strm=stream(day="2026-11-13", connected=False, packets=0))
    market = stage(v, "MARKET_READY")
    assert v["phase"] == "no_session" and market["ok"] and market["level"] == "info"
    assert "next session Mon 16 Nov" in market["words"]


def test_unknown_day_fails_closed():
    v = view(schedule=FakeSchedule(unknown=True))
    market, data = stage(v, "MARKET_READY"), stage(v, "DATA_READY")
    assert v["phase"] == "unknown" and not market["ok"] and market["level"] == "act"
    assert not data["ok"] and "not verified" in data["words"]
    assert not v["overall"]["ready"]


def test_a_required_warm_read_failed_names_the_read():
    snap = warm("failed", {"desk": {"outcome": "ok", "required": True, "attempts": 1},
                           "desk_ideas": {"outcome": "failed", "required": True, "status": None, "attempts": 21,
                                          "last_error": "HTTP 500", "retrying": True, "gave_up": True,
                                          "retry_mode": "slow"}})
    v = view(ready={"ideas": ready_body("ideas", snap, warm=False)})
    w = stage(v, "WARM_COMPLETE")
    assert not w["ok"] and w["level"] == "act" and "desk_ideas" in w["words"] and "gave up after 21 tries" in w["words"]
    assert any("HTTP 500" in line for line in w["lines"])
    row = next(r for s in v["services"] if s["id"] == "ideas" for r in s["warm"]["reads"] if r["name"] == "desk_ideas")
    assert row["gave_up"] and row["retrying"] and row["attempts"] == 21 and row["last_error"] == "HTTP 500"
    assert stage(v, "DEPENDENCIES_READY")["ok"]          # warm is its own stage
    assert not v["overall"]["ready"] and v["overall"]["blocked_by"] == "WARM_COMPLETE"


def test_warm_snapshot_missing_or_unread_fails_closed():
    v = view(ready={"trades": (None, None, "ConnectTimeout")})
    assert not stage(v, "WARM_COMPLETE")["ok"] and "ConnectTimeout" in stage(v, "WARM_COMPLETE")["words"]
    assert not stage(v, "DEPENDENCIES_READY")["ok"]


def test_kite_token_present_but_not_verified_is_not_auth_ready():
    v = view(brd=board(kite_state="unverified"))
    auth = stage(v, "AUTH_READY")
    assert not auth["ok"] and auth["level"] == "act" and "no Kite call has confirmed" in auth["words"]
    assert not v["overall"]["ready"]


def test_kite_refused_by_the_stream_is_not_auth_ready():
    assert not stage(view(strm=stream(kite_auth="INVALID")), "AUTH_READY")["ok"]


def test_collector_connected_but_no_packet_is_not_data_ready():
    data = stage(view(strm=stream(packets=0)), "DATA_READY")
    assert not data["ok"] and "no packet" in data["words"]
    assert not stage(view(strm=stream(connected=False)), "DATA_READY")["ok"]
    assert not stage(view(collection_error="ReadTimeout"), "DATA_READY")["ok"]


def test_bse_judged_only_where_the_bse_session_is_known():
    assert not stage(view(strm=stream(bfo=0)), "DATA_READY")["ok"]
    d = stage(view(strm=stream(bfo=0), schedule=FakeSchedule(bse="UNKNOWN")), "DATA_READY")
    assert d["ok"] and any("not judged" in line for line in d["lines"])


def test_bse_is_judged_on_the_list_day_before_todays_list_is_due():
    """16 Nov 2026 07:30 IST: 'BSE session hours not known for today' on a verified BSE day. Before 08:35 the list due
    is Friday's, and BSE F&O is judged on it like NSE F&O, never left unjudged."""
    early = datetime(2026, 11, 16, 2, 0, tzinfo=timezone.utc)      # Mon 07:30 IST, before the instrument list
    held = stage(view(early, strm=stream(day="2026-11-13", connected=False, packets=0)), "DATA_READY")
    assert held["ok"] and any(line.startswith("BSE F&O: 900") for line in held["lines"] + [held["words"]])
    assert not any("not judged" in line for line in held["lines"])
    empty = stage(view(early, strm=stream(day="2026-11-13", bfo=0, connected=False, packets=0)), "DATA_READY")
    assert not empty["ok"] and "BSE F&O instrument list is not loaded" in empty["words"]


def test_optional_ai_down_and_second_account_out_never_block():
    accounts = {"accounts": [{"account": "a", "primary": True},
                             {"account": "b", "label": "Second", "primary": False, "connected": False}]}
    v = view(brd=board(ai="UNAVAILABLE"), accounts=accounts)
    assert v["overall"]["ready"]
    opt = {o["id"]: o for o in v["optional"]}
    assert opt["ai"]["level"] == "watch" and opt["account_b"]["level"] == "watch"


def test_a_service_down_or_starting_stops_process_started():
    cards = [*(card(s) for s in readiness.SERVICES if s != "trades"), card("trades", "FAULT")]
    v = view(brd=board(cards=cards))
    assert not stage(v, "PROCESS_STARTED")["ok"] and v["overall"]["reached"] is None
    cards[-1] = card("trades", "UNAVAILABLE", starting=True)
    p = stage(view(brd=board(cards=cards)), "PROCESS_STARTED")
    assert not p["ok"] and p["level"] == "watch"


def test_ideas_database_not_ready_stops_dependencies():
    v = view(ready={"ideas": ready_body("ideas", database=False)})
    dep = stage(v, "DEPENDENCIES_READY")
    assert not dep["ok"] and "database read" in dep["words"] and v["overall"]["reached"] == "PROCESS_STARTED"


def test_stream_facts_from_the_engine_health():
    engine = {"raw_capture": {"day": TODAY, "plan": {"day": TODAY}, "updates": {"today": 5},
                              "coverage": {"by_exchange": {"NFO": {"intended": 10}, "BFO": {"intended": 2}}}},
              "capture": {"ticker_connected": True}, "readiness": {"kite_auth": "OK"}}
    facts = stream_facts(engine, None, TODAY)
    assert facts["lists"] == {"NFO": 10, "BFO": 2} and facts["connected"] and facts["packets_today"] == 5
    assert stream_facts(None, "ConnectError", TODAY) == {"answered": False, "error": "ConnectError"}


def test_the_reader_keeps_a_not_ready_body_and_fails_closed_on_errors():
    """The part's build with every read mocked: broker 503 still gives its warm snapshot."""
    from starlette.responses import JSONResponse
    answers = {"/api/ideas/operations/board": (200, board()),
               "/api/ideas/operations/data-collection": (200, {"stream": stream()}),
               "/health/ready": (503, ready_body("ideas", warm("warming"))[1])}

    async def app(scope, receive, send):   # this service's own routes, answered in process (a plain ASGI app)
        code, content = answers[scope["path"]]
        await JSONResponse(status_code=code, content=content)(scope, receive, send)

    async def http_ready(url):
        if url.endswith("/kite/accounts"):
            return 200, {"accounts": []}, None
        return 503, ready_body("broker" if "8000" in url else "trades")[1], None
    body = asyncio.run(readiness.reader(app, http_ready=http_ready, now=lambda: IN_SESSION,
                                        schedule=FakeSchedule)())
    w = stage(body, "WARM_COMPLETE")
    assert not w["ok"] and w["level"] == "watch" and "running" in w["words"]


@pytest.mark.parametrize("now", [IN_SESSION, PRE_OPEN, WEEKEND])
def test_no_internal_codes_in_the_words(now):
    v = view(now, brd=board(kite_state="expired"), strm=stream(packets=0))
    for s in v["stages"]:
        assert s["id"] not in s["words"] and "_" not in s["title"]
