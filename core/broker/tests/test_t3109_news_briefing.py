"""T-3109: a story's briefing as the broker serves it. The price reaction comes from market-data's recorded bars with no Kite
call, each price with its data time, and no bar that had not ended at the moment it stands for (no future data). Holds no
personal data. AI off means "No briefing yet", never an error. MOCKED services, fixed clock (Friday 6 Nov 2026, a trading
day, on the session calendar); fails on the old code: no briefing read."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from src.services import ai_gateway, news_briefing as nb

IST = timezone(timedelta(hours=5, minutes=30))
FIRST = datetime(2026, 11, 5, 11, 2, 30, tzinfo=IST)         # in the session of Thu 5 Nov
AFTER_CLOSE = datetime(2026, 11, 5, 20, 0, tzinfo=IST)


def minute(h, m, close, day=5):
    return [f"2026-11-{day:02d}T{h:02d}:{m:02d}:00+0530", close, close, close, close, 100]


def ai_body(**over):
    return {"schema_version": nb.SCHEMA, "key": "a" * 32, "story_key": "a" * 32, "title": "T", "first_reported_at": FIRST.isoformat(),
            "region": "IN", "symbols": ["SBIN"],
            "known": {"status": "READY", "note": None, "label": "AI summary, local model", "provider": "local", "model": "qwen3:8b", "created_at": "2026-11-05T06:00:00+00:00", "dropped": 1,
                      "lines": [{"text": "The CBI booked the founder.", "citations": [{"ref": "R1", "key": "b" * 32, "publisher": "Mint", "url": "https://mint.example/1", "published_at": "2026-11-05T05:00:00+00:00"}]}]},
            "related": {"status": "OK", "how": "meaning", "note": None, "items": [{"key": "c" * 32, "title": "Earlier", "publisher": "BW", "url": "https://bw.example/2", "published_at": "2026-11-01T05:00:00+00:00"}]},
            "as_of": "2026-11-05T14:30:00+00:00", **over}


def test_the_move_uses_the_bar_ended_by_the_first_report_and_never_a_later_one():
    bars = nb.parse_bars({"minute": [minute(11, 1, 100.0), minute(11, 2, 104.0), minute(11, 3, 200.0), minute(15, 29, 110.0)]})
    out = nb.reaction("SBIN", bars, FIRST, AFTER_CLOSE)
    assert out["start"]["price"] == 100.0                     # the 11:02 bar ends 11:03, after the report at 11:02:30
    assert out["start"]["at"].startswith("2026-11-05T11:02:00")
    assert out["end"]["price"] == 110.0 and out["pct"] == 10.0
    assert out["end"]["at"].startswith("2026-11-05T15:30:00") and out["end"]["kind"] == "close"


def test_nothing_after_now_reaches_the_answer():
    now = datetime(2026, 11, 5, 11, 30, tzinfo=IST)
    bars = nb.parse_bars({"minute": [minute(11, 1, 100.0), minute(11, 20, 105.0), minute(11, 29, 106.0), minute(11, 30, 999.0), minute(14, 0, 999.0)],
                          "day": [["2026-11-05T00:00:00+0530", 1, 1, 1, 999.0, 1]]})
    out = nb.reaction("SBIN", bars, FIRST, now)
    assert out["end"]["price"] == 106.0 and out["end"]["kind"] == "latest"     # the session is open: not "the close"
    assert out["end"]["at"].startswith("2026-11-05T11:30:00")


def test_a_day_bar_counts_only_from_its_close():
    bars = nb.parse_bars({"day": [["2026-11-04T00:00:00+0530", 1, 1, 1, 90.0, 1], ["2026-11-05T00:00:00+0530", 1, 1, 1, 99.0, 1]]})
    out = nb.reaction("SBIN", bars, FIRST, AFTER_CLOSE)
    assert out["start"]["price"] == 90.0 and out["end"]["price"] == 99.0 and out["pct"] == 10.0
    assert nb.reaction("SBIN", bars, FIRST, datetime(2026, 11, 5, 12, 0, tzinfo=IST))["status"] == "NO_BAR_SINCE"


def test_no_recorded_price_says_so():
    assert nb.reaction("SBIN", [], FIRST, AFTER_CLOSE)["status"] == "NO_RECORD"
    late = datetime(2026, 11, 5, 16, 0, tzinfo=IST)
    out = nb.reaction("SBIN", nb.parse_bars({"minute": [minute(15, 29, 100.0)]}), late, AFTER_CLOSE)
    assert out["status"] == "NO_BAR_SINCE" and out["start"]["price"] == 100.0 and out["pct"] is None


def recorded_transport(calls, bars):
    def get(url, params=None, headers=None, timeout=None):
        calls.append(SimpleNamespace(url=url, params=params, headers=headers, timeout=timeout))
        return SimpleNamespace(status_code=200, json=lambda: {"symbol": params["symbol"], "token": 1, "bars": bars, "provider": "RECORDED", "kite_calls": 0})
    return get


def test_the_price_read_asks_only_market_datas_recorded_route_labelled_never_a_cause(monkeypatch):
    calls = []
    monkeypatch.setattr(nb.httpx, "get", recorded_transport(calls, {"minute": [minute(11, 1, 100.0), minute(15, 29, 101.0)]}))
    out = nb.price_reaction(["SBIN"], "IN", FIRST.isoformat(), AFTER_CLOSE)
    assert calls[0].url.endswith("/api/market/recorded") and "historical" not in calls[0].url and calls[0].timeout <= 2
    assert calls[0].params["to"] == "2026-11-05 20:00:00"
    assert out["status"] == "OK" and out["moves"][0]["pct"] == 1.0
    assert "does not say the news caused" in out["note"]


def test_a_market_wide_indian_story_reads_the_index_and_a_foreign_one_nothing(monkeypatch):
    calls = []
    monkeypatch.setattr(nb.httpx, "get", recorded_transport(calls, {}))
    assert nb.price_reaction([], "IN", FIRST.isoformat(), AFTER_CLOSE)["moves"][0]["symbol"] == "NIFTY 50"
    assert calls[0].params["symbol"] == "NIFTY 50"
    assert nb.price_reaction([], "US", FIRST.isoformat(), AFTER_CLOSE)["moves"] == []


def test_at_most_three_symbols_and_a_failed_read_is_labelled(monkeypatch):
    def refuse(*a, **k):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(nb.httpx, "get", refuse)
    out = nb.price_reaction(["A", "B", "C", "D"], "IN", FIRST.isoformat(), AFTER_CLOSE)
    assert [m["symbol"] for m in out["moves"]] == ["A", "B", "C"]
    assert {m["status"] for m in out["moves"]} == {"UNAVAILABLE"} and out["status"] == "NO_RECORD"


def test_the_read_carries_the_ais_lines_with_links_and_no_personal_field(monkeypatch):
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", lambda *a, **k: SimpleNamespace(status_code=200, json=lambda: ai_body()))
    monkeypatch.setattr(nb.httpx, "get", recorded_transport([], {"minute": [minute(11, 1, 100.0), minute(15, 29, 101.0)]}))
    body = nb.get_briefing("a" * 32, AFTER_CLOSE)
    assert body["known"]["lines"][0]["citations"][0]["url"] == "https://mint.example/1"
    assert body["known"]["label"] == "AI summary, local model" and body["known"]["provider"] == "local" and body["known"]["model"] == "qwen3:8b"
    assert body["related"]["items"][0]["publishedAt"] and body["price"]["moves"][0]["pct"] == 1.0
    text = str(body).lower()
    assert not any(word in text for word in ("quantity", "holding", "position", "avgprice", "pnl"))


@pytest.mark.parametrize("failure", [httpx.ConnectError("name not found"), httpx.ReadTimeout("slow")])
def test_ai_off_is_no_briefing_yet_never_an_error(monkeypatch, failure):
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    def fail(*a, **k):
        raise failure
    monkeypatch.setattr(ai_gateway, "request", fail)
    body = nb.get_briefing("a" * 32, AFTER_CLOSE)
    assert body["status"] == "NOT_YET" and body["known"]["note"] == "No briefing yet" and body["known"]["lines"] == []


def test_no_token_or_an_unknown_answer_is_no_briefing_yet(monkeypatch):
    monkeypatch.setattr(ai_gateway, "configured", lambda: False)
    assert nb.get_briefing("a" * 32, AFTER_CLOSE)["status"] == "NOT_YET"
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", lambda *a, **k: SimpleNamespace(status_code=200, json=lambda: {"schema_version": "other"}))
    assert nb.get_briefing("a" * 32, AFTER_CLOSE)["status"] == "NOT_YET"


def _down():
    raise httpx.ConnectError("x")


@pytest.fixture
def no_kept(monkeypatch):
    monkeypatch.setattr(nb, "_kept_parts", {})
    monkeypatch.setattr(nb, "_accounts", lambda: (None,))   # a one-account machine unless a test says otherwise


def test_the_watch_list_is_symbols_only_and_a_part_never_read_is_left_out(no_kept):
    out = nb.watch_list(holdings=lambda: ["SBIN", "ITC"], positions=lambda: [], ideas=lambda: ["SBIN", "NIFTY"])
    assert out == {"symbols": ["ITC", "NIFTY", "SBIN"], "kept": [], "missing": []}
    nb._kept_parts.clear()
    assert nb.watch_list(holdings=_down, positions=_down, ideas=lambda: ["SBIN"]) == {
        "symbols": ["SBIN"], "kept": [], "missing": ["holdings", "positions"]}


def test_t4079_open_positions_underlyings_are_on_the_watch_list(no_kept, monkeypatch):
    rows = [{"underlying": "RELIANCE", "quantity": 250}, {"underlying": "nifty", "quantity": -75}, {"underlying": None}]
    monkeypatch.setattr(nb.broker_positions, "positions", lambda: {"open": rows})
    assert nb._position_symbols() == ["RELIANCE", "NIFTY"]
    out = nb.watch_list(holdings=lambda: ["ITC"], ideas=lambda: [])
    assert out["symbols"] == ["ITC", "NIFTY", "RELIANCE"]


def test_t4079_a_failed_read_keeps_the_last_good_part_with_its_read_time(no_kept):
    first = datetime(2026, 11, 18, 4, 0, tzinfo=timezone.utc)
    nb.watch_list(holdings=lambda: ["ITC"], positions=lambda: ["RELIANCE"], ideas=lambda: ["SBIN"], now=first)
    out = nb.watch_list(holdings=_down, positions=_down, ideas=_down, now=first + timedelta(minutes=30))
    assert out["symbols"] == ["ITC", "RELIANCE", "SBIN"] and out["missing"] == []
    assert out["kept"] == [{"part": p, "as_of": first.isoformat()} for p in ("holdings", "positions", "ideas")]


def test_t4079_kite_and_refused_reads_count_as_failed(no_kept, monkeypatch):
    def unconfigured():
        raise nb.broker_positions.KiteUnconfigured("no key")
    monkeypatch.setattr(nb.broker_positions, "positions", unconfigured)
    assert nb.watch_list(holdings=lambda: [], ideas=lambda: [])["missing"] == ["positions"]


def _two_accounts(monkeypatch, holdings: dict, positions: dict):
    """Two registered Kite accounts (None = the primary, "second"); a value that is an exception is that read failing."""
    def read(book):
        def one(account=None):
            if isinstance(book[account], Exception):
                raise book[account]
            return book[account]
        return one
    monkeypatch.setattr(nb, "_accounts", lambda: (None, "second"))
    monkeypatch.setattr(nb, "_holding_symbols", read(holdings))
    monkeypatch.setattr(nb, "_position_symbols", read(positions))


def test_t4079_the_second_accounts_holdings_and_positions_are_on_the_watch_list(no_kept, monkeypatch):
    # live 19 Nov 2026: Account B held 13 stocks and had legs open on VBL and TECHM; only Account A's names were read
    _two_accounts(monkeypatch, {None: ["SHIPWAVES"], "second": ["SBIN", "IRFC"]},
                  {None: ["NIFTY"], "second": ["VBL", "TECHM"]})
    out = nb.watch_list(ideas=lambda: [])
    assert out == {"symbols": ["IRFC", "NIFTY", "SBIN", "SHIPWAVES", "TECHM", "VBL"], "kept": [], "missing": []}


def test_t4079_each_accounts_read_asks_for_that_account(no_kept, monkeypatch):
    asked = []
    monkeypatch.setattr(nb, "_accounts", lambda: (None, "second"))
    monkeypatch.setattr(nb.broker_positions, "positions",
                        lambda account=None: asked.append(account) or {"open": [{"underlying": account or "itc"}]})
    assert nb.watch_list(holdings=lambda: [], ideas=lambda: [])["symbols"] == ["ITC", "SECOND"]
    assert asked == [None, "second"]


def test_t4079_an_accounts_holdings_come_from_its_own_snapshot(monkeypatch, tmp_path):
    from src.services import zerodha_service

    rows = {None: [{"symbol": "itc"}], "second": [{"symbol": "sbin"}, {"symbol": None}]}
    monkeypatch.setattr(zerodha_service, "_snapshot_path", lambda account=None: tmp_path / f"holdings.{account}.json")
    monkeypatch.setattr(zerodha_service, "_load_snapshot_holdings", lambda account=None: rows[account])
    (tmp_path / "holdings.second.json").write_text("{}", encoding="utf-8")
    assert nb._holding_symbols("second") == ["SBIN"]
    with pytest.raises(FileNotFoundError):   # the primary account has no snapshot here: a failed read, never "none"
        nb._holding_symbols()


def test_t4079_one_accounts_failed_read_keeps_its_names_and_the_other_accounts_stay_fresh(no_kept, monkeypatch):
    first = datetime(2026, 11, 19, 3, 0, tzinfo=timezone.utc)
    _two_accounts(monkeypatch, {None: ["ITC"], "second": ["SBIN"]}, {None: [], "second": ["VBL"]})
    nb.watch_list(ideas=lambda: [], now=first)
    _two_accounts(monkeypatch, {None: ["ITC", "TCS"], "second": httpx.ConnectError("x")},
                  {None: [], "second": nb.broker_positions.KiteSessionInvalid("login")})
    out = nb.watch_list(ideas=lambda: [], now=first + timedelta(minutes=15))
    assert out["symbols"] == ["ITC", "SBIN", "TCS", "VBL"] and out["missing"] == []
    assert out["kept"] == [{"part": p, "as_of": first.isoformat()} for p in ("holdings", "positions")]


def test_t4079_an_account_never_read_does_not_make_its_part_missing(no_kept, monkeypatch):
    _two_accounts(monkeypatch, {None: ["ITC"], "second": FileNotFoundError("holdings snapshot")},
                  {None: [], "second": nb.broker_positions.KiteUnconfigured("no key")})
    assert nb.watch_list(ideas=lambda: []) == {"symbols": ["ITC"], "kept": [], "missing": []}


def test_t4079_nothing_read_sends_nothing_so_ai_keeps_its_list(no_kept, monkeypatch):
    sent = []
    monkeypatch.setattr(nb, "_holding_symbols", _down)
    monkeypatch.setattr(nb, "_position_symbols", _down)
    monkeypatch.setattr(nb, "_idea_symbols", _down)
    monkeypatch.setattr(ai_gateway, "request", lambda *a, **k: sent.append(k) or SimpleNamespace(status_code=200))
    nb._push_watch()
    assert sent == []


def test_the_push_goes_at_most_once_per_window_in_the_background(monkeypatch):
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    submitted = []
    monkeypatch.setattr(nb._pool, "submit", lambda fn: submitted.append(fn))
    monkeypatch.setitem(nb._watch_at, "last", None)
    now = [100.0]
    clock = lambda: now[0]
    assert nb.push_watch_soon(clock) is True and nb.push_watch_soon(clock) is False and len(submitted) == 1
    now[0] += nb.WATCH_SECONDS + 1
    assert nb.push_watch_soon(clock) is True


def test_t3870_a_part_still_unread_is_asked_again_after_a_minute_not_a_whole_window(monkeypatch):
    """17 Nov 2026: 'News watch read failed: ConnectError' while ideas restarted; its stocks stayed out of the list for the
    whole 15-minute window."""
    monkeypatch.setattr(ai_gateway, "request", lambda *a, **k: SimpleNamespace(status_code=200))
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(nb._pool, "submit", lambda fn: None)
    clock = [5000.0]
    now = lambda: clock[0]
    monkeypatch.setattr(nb.time, "monotonic", lambda: clock[0])
    monkeypatch.setitem(nb._watch_at, "last", None)
    monkeypatch.setattr(nb, "watch_list", lambda: {"symbols": ["SBIN"], "kept": [], "missing": ["ideas"]})
    assert nb.push_watch_soon(now) is True
    nb._push_watch()                                  # the push ran: ideas was still unread
    clock[0] += nb.WATCH_RETRY_SECONDS - 1
    assert nb.push_watch_soon(now) is False
    clock[0] += 2
    assert nb.push_watch_soon(now) is True                # old: False until WATCH_SECONDS had passed
    monkeypatch.setattr(nb, "watch_list", lambda: {"symbols": ["SBIN", "ITC"], "kept": [], "missing": []})
    nb._push_watch()
    clock[0] += nb.WATCH_RETRY_SECONDS + 1
    assert nb.push_watch_soon(now) is False               # all parts read: the normal window again


def test_the_pushed_body_holds_symbols_and_nothing_else(monkeypatch):
    sent = {}
    kept = [{"part": "ideas", "as_of": "2026-11-18T04:00:00+00:00"}]
    monkeypatch.setattr(nb, "watch_list", lambda: {"symbols": ["SBIN"], "kept": kept, "missing": []})
    monkeypatch.setattr(ai_gateway, "request", lambda method, path, **k: sent.update(method=method, path=path, **k) or SimpleNamespace(status_code=200))
    nb._push_watch()
    assert sent["path"] == "/v1/news/briefings/watch" and sent["json"] == {"symbols": ["SBIN"], "kept": kept}
