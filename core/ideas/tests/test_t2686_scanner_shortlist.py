"""T-2686 (user review 2 Nov 2026: "alerts are late; stock selection is delayed; first a scanner that filters the stocks,
then analyse only those"). Stage 1: the scanner shortlist ranks the F&O universe each minute on the fast pass's one
batch quote (+ the collector's tags) with plain-words reasons. Stage 2: the deep analysis (the fast pass's screen lane)
takes the shortlist first, every cycle; the rest of the universe follows with the leftover budget.

Live 2 Nov (before): the screen lane's oldest symbol waited 8,461 s (2.3 h); it worked through the wide universe in
staleness order, so a stock moving now could wait hours for its first deep look. Fixed clock, SIMULATED quotes."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from ideas import clock as clk
from ideas.ideas import scanner_shortlist as sl
from ideas.ideas.pacing import PassTuning
from ideas.ideas.series import IST
from ideas.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc
AT = datetime(2026, 10, 6, 11, 0, tzinfo=IST)   # Tue 6 Oct 2026, in session
CFG = sl.ShortlistSettings(top_n=3, gap_pct=1.0, volume_x=1.5, rs_pct=1.0)


def prev(high=101.0, low=99.0, close=100.0, avg_volume20=100_000.0):
    return SimpleNamespace(high=high, low=low, close=close, avg_volume20=avg_volume20)


def quote(last, open_=100.0, close=100.0, volume=None, average_price=None):
    return {"last_price": last, "open": open_, "close": close, "volume": volume, "average_price": average_price}


def rank(quotes, prevs, *, collector=None, near=None, vwaps=None, cfg=CFG, nifty=0.0, elapsed=0.5):
    return sl.rank(list(quotes) + ["NOQUOTE"], quotes, prevs, nifty_change=nifty, collector=collector or {},
                   near=near or {}, hot_atr=0.25, vwaps=vwaps or {}, elapsed=elapsed, cfg=cfg, as_of=AT,
                   collector_state="OK")


def test_the_shortlist_ranks_on_cheap_filters_with_plain_reasons():
    quotes = {"GAPPER": quote(102.5, open_=102.2),                       # gap 2.2 %, above PDH, +2.5 % vs NIFTY
              "VOLUME": quote(100.3, volume=150_000),                    # 1.5x the day's average by half the session
              "WEAK": quote(98.4),                                       # below PDL and 1.6 % weaker than NIFTY
              "QUIET": quote(100.1),                                     # nothing: never picked
              "NOPREV": quote(103.0)}
    prevs = {s: prev() for s in quotes if s != "NOPREV"}
    block = rank(quotes, prevs, vwaps={"GAPPER": 101.0, "WEAK": 99.0})
    picked = {p["symbol"]: p for p in block["picked"]}
    assert [p["symbol"] for p in block["picked"]] == ["GAPPER", "WEAK", "VOLUME"]   # best first; QUIET not picked
    assert picked["GAPPER"]["reasons"] == ["opened 2.2% higher", "above yesterday's high", "2.5% stronger than NIFTY",
                                           "above the day's average price (VWAP)"]
    assert picked["WEAK"]["reasons"] == ["below yesterday's low", "1.6% weaker than NIFTY",
                                         "below the day's average price (VWAP)"]
    assert picked["VOLUME"]["reasons"] == ["volume 3.0x its usual"]
    assert block["universe"] == 6 and block["skipped"] == {"no_price": 1, "no_previous_day": 1, "total": 2}
    assert block["candidates"] == 3 and block["settings"]["status"] == "UNCALIBRATED"
    assert all(isinstance(p["score"], float) and p["score"] > 0 for p in block["picked"])
    assert not any("_" in r for p in block["picked"] for r in p["reasons"])          # plain words, no codes


def test_the_collectors_closed_bar_tag_and_relative_volume_are_used_and_a_stale_answer_is_not():
    payload = {"stale": False, "rising": [{"symbol": "TAGGED", "tags": ["BREAKOUT_PDH"], "rel_volume": 2.4}],
               "falling": [], "breakouts": ["TAGGED"], "breakdowns": ["DOWNER"]}
    collector = sl.collector_index(payload)
    block = rank({"TAGGED": quote(100.8), "DOWNER": quote(99.6)}, {"TAGGED": prev(), "DOWNER": prev()},
                 collector=collector)
    picked = {p["symbol"]: p["reasons"] for p in block["picked"]}
    assert picked["TAGGED"] == ["volume 2.4x its usual", "closed above yesterday's high"]   # the price is back inside
    assert picked["DOWNER"] == ["closed below yesterday's low"]
    assert sl.collector_index({**payload, "stale": True}) == {} and sl.collector_index(None) == {}


def test_a_symbol_near_its_trigger_is_a_reason_and_ties_break_by_symbol():
    block = rank({"BBB": quote(100.9), "AAA": quote(100.9)}, {"BBB": prev(), "AAA": prev()},
                 near={"AAA": 0.1, "BBB": 0.1})
    assert [(p["symbol"], p["reasons"]) for p in block["picked"]] == [("AAA", ["near yesterday's high"]),
                                                                        ("BBB", ["near yesterday's high"])]


def test_closed_market_says_so_with_the_last_scan_time():
    block = rank({"GAPPER": quote(102.5, open_=102.2)}, {"GAPPER": prev()})
    block["as_of"] = datetime(2026, 10, 6, 15, 29, 10, tzinfo=IST).isoformat()
    closed = sl.view(block, session_open=False, now=datetime(2026, 10, 6, 18, 0, tzinfo=IST))
    assert closed["state"] == "CLOSED" and closed["label"] == "Closed - last scan 15:29"
    assert closed["picked"] == block["picked"]                                      # the last list, labelled
    live = sl.view(block, session_open=True, now=AT)
    assert live["state"] == "LIVE" and live["label"] == "Scanner: 1 stock picked"
    assert sl.view(None, session_open=False, now=AT)["label"] == "Closed - no scan yet"


def test_the_service_view_reads_session_state_from_the_schedule(tmp_path, monkeypatch):
    service, _, _ = build_service(tmp_path, symbols=3, watch=1, monkeypatch=monkeypatch)
    service.state["scanner"] = rank({"GAPPER": quote(102.5, open_=102.2)}, {"GAPPER": prev()})
    assert service.scanner_view(at_ist(SESSION, "11:00").astimezone(UTC))["state"] == "LIVE"
    after = service.scanner_view(at_ist(SESSION, "16:10").astimezone(UTC))
    assert after["state"] == "CLOSED" and after["label"] == "Closed - last scan 11:00"


# -- stage 2: the deep lane order ---------------------------------------------------------------------------------------
def tuned(service, **overrides):
    values = dict(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    values.update(overrides)
    service.tuning = PassTuning(**values)


def test_the_shortlist_leads_the_screen_lane_even_when_not_hot(tmp_path, monkeypatch):
    service, _, names = build_service(tmp_path, symbols=12, watch=2, monkeypatch=monkeypatch)
    tuned(service)
    targets = [("NIFTY 50", 256265, "NIFTY")] + [(n, i + 1, n) for i, n in enumerate(names)]
    now = clk.monotonic()
    # S006.. seen recently; the older ones inside the cold window, so none is due yet (test_t3007 covers the window)
    older = service.tuning.cold_refresh_s - 10.0
    service._staged_seen = {n: now - (older if n < "S006" else 10.0) for n in names}
    distance = {n: (0.1 if n in ("S000", "S001") else 2.0) for n in names}             # S000, S001 hot
    armed, screen = service._fast_lanes(targets, [], distance, True, shortlist=("S009", "S007"))
    assert [t[0] for t in armed] == ["NIFTY 50"]
    # old code: S007 / S009 (not hot, seen 10 s ago) were not in the lane at all; now they lead it, best first
    # (equal last check: the shortlist's own order); then the hot ones; the rest is not due yet (cold_refresh_s)
    assert [t[0] for t in screen] == ["S009", "S007", "S000", "S001"]


def gap_quotes(gappers: set[str]):
    async def quotes(client, api_base, api_key, access_token, symbols):
        rows = []
        for name in symbols:
            symbol = name.split(":", 1)[-1]
            gap = symbol in gappers
            rows.append({"symbol": symbol, "last_price": 100.6, "close": 100.0, "open": 102.0 if gap else 100.0,
                         "volume": None, "average_price": None, "status": "VALID"})
        return rows
    return quotes


def test_a_busy_pass_reaches_every_shortlisted_symbol_within_one_cycle(tmp_path, monkeypatch):
    """120 stocks all near their trigger (every one in the screen lane) and a budget for only part of them. The ten
    gappers were checked most recently, so the old staleness order put them LAST and the budget never reached them."""
    from ideas.ideas import service as service_module
    service, kite, names = build_service(tmp_path, symbols=120, watch=0, scale=100.0, monkeypatch=monkeypatch)
    gappers = set(names[40:50])
    monkeypatch.setattr(service_module, "fetch_zerodha_batch_quotes", gap_quotes(gappers))
    tuned(service, fast_budget_s=0.8, concurrency=2, scanner_top_n=10)    # 80 production seconds: a busy pass
    asyncio.run(service.fast_pass(at_ist(SESSION, "10:59").astimezone(UTC)))   # the day's first pass (day state)
    mono = clk.monotonic()
    service._staged_seen = {n: mono - (30.0 if n in gappers else 3600.0) for n in names}
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    view = service.state["timeliness"]
    assert {p["symbol"] for p in service.state["scanner"]["picked"]} == gappers
    assert all(p["reasons"][0] == "opened 2.0% higher" for p in service.state["scanner"]["picked"])
    assert view["fast_skipped"] > 0, view                       # busy: the budget did not reach the whole universe
    assert view["scanner_listed"] == 10 and view["scanner_checked"] == 10, view
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:01").astimezone(UTC)))
    view = service.state["timeliness"]
    assert view["scanner_checked"] == 10 and view["fast_skipped"] > 0
    assert view["scanner_oldest_wait_s"] is not None and view["scanner_oldest_wait_s"] < 60.0   # under one cycle
    assert view["screen_oldest_wait_s"] >= 3600.0               # the rest waits in the background, not dropped
    assert view["fast_screen"] >= 100


def test_no_quote_means_no_shortlist_and_the_old_order(tmp_path, monkeypatch):
    from ideas.ideas import service as service_module
    service, _, _ = build_service(tmp_path, symbols=10, watch=2, scale=100.0, monkeypatch=monkeypatch)

    async def broken(*args, **kwargs):
        return []
    monkeypatch.setattr(service_module, "fetch_zerodha_batch_quotes", broken)
    tuned(service)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert service.state["scanner"]["picked"] == [] and "no batch quote" in service.state["scanner"]["note"]
    assert service.state["timeliness"]["fast_checked"] == 11       # every symbol, as before (T-252 rule)
    assert service.state["scanner"]["collector"] == "OFF"            # unit tests never read a live collector


def test_the_collector_scanner_read_backs_off_when_unreachable():
    from ideas.bar_source import EngineBars

    class Client:
        calls = 0

        async def get(self, url, timeout=None):
            Client.calls += 1
            raise OSError("refused")
    t = {"now": 0.0}
    engine = EngineBars(base="http://127.0.0.1:8005", clock=lambda: t["now"])
    assert asyncio.run(engine.scanner(Client())) == ("UNREACHABLE", None)
    assert asyncio.run(engine.scanner(Client())) == ("UNREACHABLE", None) and Client.calls == 1   # backing off
    t["now"] = 61.0

    class Ok:
        async def get(self, url, timeout=None):
            assert url.endswith("/scanner")
            return SimpleNamespace(status_code=200, json=lambda: {"stale": False, "rising": []})
    assert asyncio.run(engine.scanner(Ok()))[0] == "OK"


def test_the_scanner_settings_come_from_the_environment():
    tuning = PassTuning.from_env({"IDEAS_SCANNER_TOP_N": "15", "IDEAS_SCANNER_GAP_PCT": "1.5",
                                  "IDEAS_SCANNER_VOLUME_X": "2", "IDEAS_SCANNER_RS_PCT": "0.8"})
    assert (tuning.scanner_top_n, tuning.scanner_gap_pct, tuning.scanner_volume_x, tuning.scanner_rs_pct) == \
        (15, 1.5, 2.0, 0.8)
    assert PassTuning.from_env({}).scanner_top_n == 20
