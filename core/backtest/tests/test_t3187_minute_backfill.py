"""T-3187: the backfill of never-recorded 1-minute bars from Kite history. SIMULATED candles, a fake market-data, a fixed
clock; no network and no Kite."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

import shared.session
from backtest.kite_session import KiteSessionInvalid
from backtest.sandbox.ports import RecordedBars
from backtest.tools import backfill_coverage as bc
from backtest.tools import fetch_minute_history as fmh
from collector import collector as col
from data_quality import split_valid
from shared.contracts import minute_universe as mu
from shared.contracts.kite_history import history_reads_per_second

FIRST, LAST = date(2026, 11, 2), date(2026, 11, 3)
EVENING = datetime(2026, 11, 7, 20, 0, tzinfo=fmh.IST)   # a Saturday evening
IN_FREEZE = datetime(2026, 11, 3, 10, 0, tzinfo=fmh.IST)


def bars(day: str, n: int, price: float = 100.0, start=(9, 15)) -> list:
    t = datetime.fromisoformat(f"{day}T{start[0]:02d}:{start[1]:02d}:00")
    return [[(t + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S+0530"), price, price, price, price, 10] for i in range(n)]


class Response:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("refused", request=httpx.Request("GET", "http://x"), response=self)

    def json(self):
        return self.body


class FakeMarketData:
    """market-data as the shared client sees it: instrument lists and history by token, each read recorded."""
    def __init__(self, nse=None, nfo=None, candles=None, status=None):
        self.nse, self.nfo, self.candles, self.status = nse or {}, nfo or {}, candles or {}, status or {}
        self.reads, self.lists, self.headers = [], [], []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, params=None, headers=None):
        if "/instruments/" in url:
            exchange = url.rsplit("/", 1)[-1]
            self.lists.append(exchange)
            rows = self.nse if exchange == "NSE" else self.nfo
            return Response({"provider": "KITE", "exchange": exchange,
                             "instruments": [{"tradingsymbol": s, "instrument_token": t} for s, t in rows.items()]})
        token = int(url.split("/historical/")[1].split("/")[0])
        self.reads.append((token, params))
        self.headers.append(headers)
        if token in self.status:
            return Response({}, self.status[token])
        return Response({"provider": "KITE", "candles": self.candles.get(token, [])})


@pytest.fixture
def data(tmp_path):
    root = tmp_path / "data"
    (root / "universe" / "day").mkdir(parents=True)
    (root / "catalogue").mkdir()
    (root / "catalogue" / "nfo_options.json").write_text(json.dumps({"fetched_at": "x", "rows": [
        {"tradingsymbol": "RELIANCE26NOV1500CE", "instrument_token": 9, "name": "RELIANCE", "expiry": "2026-11-24",
         "strike": 1500.0, "option_type": "CE", "lot_size": 1},
        {"tradingsymbol": "NIFTY26N0924550CE", "instrument_token": 8, "name": "NIFTY", "expiry": "2026-11-09",
         "strike": 24550.0, "option_type": "CE", "lot_size": 1}]}), encoding="utf-8")
    for symbol, token in (("AAVAS", 1), ("ABLBL", 2), ("RELIANCE", 3), ("NIFTY 50", 4), ("INDIA VIX", 5)):
        (root / "universe" / "day" / f"{symbol.replace(' ', '_')}.json").write_text(json.dumps(
            {"symbol": symbol, "interval": "day", "instrument_token": token, "source": "KITE_HISTORICAL",
             "candles": [["2026-11-06T00:00:00+0530", 1, 1, 1, 1, 1]]}), encoding="utf-8")
    return root


def run(data, fake, which="non-fno", clock=lambda: EVENING, **kw):
    return asyncio.run(fmh.backfill(data, which, FIRST, LAST, client_factory=lambda: fake, clock=clock, **kw))


def stored(data, name, folder="minute_history/minute"):
    return json.loads((data / folder / f"{name}.json").read_text(encoding="utf-8"))


def ledger(data):
    return json.loads((data / "minute_history" / fmh.LEDGER_FILE).read_text(encoding="utf-8"))


def full_stock():
    return bars("2026-11-02", 375) + bars("2026-11-03", 375)


def test_the_set_is_the_recorded_universe_without_fno_or_indices(data):
    got = mu.recorded_non_fno_stocks(data / "universe" / "day", data / "catalogue" / "nfo_options.json")
    assert got == {"stocks": {"AAVAS": 1, "ABLBL": 2}, "unreadable": []}


def test_a_stock_is_stored_where_the_replay_reads_it_labelled_and_out_of_the_collectors_universe(data):
    fake = FakeMarketData(nse={"AAVAS": 1, "ABLBL": 2}, candles={1: full_stock(), 2: bars("2026-11-02", 10)})
    summary = run(data, fake)
    assert summary["read"] == 2 and summary["stopped"] is None
    body = stored(data, "AAVAS")
    assert body["source"] == "KITE_HISTORICAL" and body["kind"] == mu.NON_FNO_KIND != "STOCK"
    assert [h["X-MarketMind-Caller"] for h in fake.headers] == ["replay-lab", "replay-lab"]    # the bulk lane
    assert len(RecordedBars(data, FIRST).minute("AAVAS")) == 375
    # the collector pins every STOCK file of this folder at connect: a backfilled file must not reach the socket
    header = col._history_header(data / "minute_history" / "minute" / "AAVAS.json")
    assert header["symbol"] == "AAVAS" and header["kind"] not in ("STOCK", "INDEX")


def test_a_non_fno_stock_keeps_its_minutes_to_the_cm_noncas_close():
    rows = bars("2026-11-02", 375)
    kept, refused = split_valid(rows, kind=mu.NON_FNO_KIND)
    assert len(kept) == 375 and refused == []
    assert len(split_valid(rows, kind="STOCK")[0]) == 360      # what the old kind would have thrown away


def test_a_shorter_answer_never_overwrites_a_better_day_and_more_minutes_replace():
    held = bars("2026-11-02", 300, 100.0) + bars("2026-11-03", 50, 100.0)
    fresh = bars("2026-11-02", 200, 111.0) + bars("2026-11-03", 375, 111.0) + bars("2026-11-04", 5, 111.0)
    by_day = fmh.rows_by_session(fmh.merge_sessions(held, fresh))
    assert len(by_day["2026-11-02"]) == 300 and by_day["2026-11-02"][0][4] == 100.0
    assert len(by_day["2026-11-03"]) == 375 and by_day["2026-11-03"][0][4] == 111.0
    assert len(by_day["2026-11-04"]) == 5
    same = fmh.merge_sessions(held, bars("2026-11-02", 300, 111.0))
    assert fmh.rows_by_session(same)["2026-11-02"][0][4] == 100.0     # a tie keeps what is stored


def test_run_merges_with_a_stored_file_and_keeps_its_other_days(data):
    path = data / "minute_history" / "minute" / "AAVAS.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"symbol": "AAVAS", "kind": mu.NON_FNO_KIND, "instrument_token": 1, "from": "2026-11-02",
                                "to": "2026-11-02", "candles": bars("2026-11-02", 370, 100.0)}), encoding="utf-8")
    fake = FakeMarketData(nse={"AAVAS": 1}, candles={1: bars("2026-11-02", 300, 100.0) + bars("2026-11-03", 375, 100.0)})
    run(data, fake, only={"AAVAS"})
    body = stored(data, "AAVAS")
    days = fmh.rows_by_session(body["candles"])
    assert len(days["2026-11-02"]) == 370 and len(days["2026-11-03"]) == 375
    assert (body["from"], body["to"]) == ("2026-11-02", "2026-11-03")


def test_a_re_adjusted_history_still_replaces_the_span(data):
    path = data / "minute_history" / "minute" / "AAVAS.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"symbol": "AAVAS", "kind": mu.NON_FNO_KIND, "instrument_token": 1, "from": "2026-11-02",
                                "to": "2026-11-03", "candles": bars("2026-11-02", 370, 100.0) + bars("2026-11-03", 5, 100.0)}),
                    encoding="utf-8")
    fake = FakeMarketData(nse={"AAVAS": 1}, candles={1: bars("2026-11-02", 300, 50.0) + bars("2026-11-03", 375, 50.0)})
    run(data, fake, only={"AAVAS"})
    body = stored(data, "AAVAS")
    assert body["readjusted"] and {row[4] for row in body["candles"]} == {50.0}


ANCHORS = ("CM_CAS.open-60m", "FO.close+5m")   # deploy/ops.conf FREEZE_START / FREEZE_END


def test_refused_in_the_change_freeze_with_no_read_and_stopped_when_it_is_reached(data, monkeypatch):
    # T-3482: the window comes from ops.conf only when the checkout has scripts/ + deploy/; a core-only copy (or a
    # container without MIA_FREEZE_*) holds the whole day (fail safe), so the test pins the anchors the deploy passes
    monkeypatch.setenv("MIA_FREEZE_START", ANCHORS[0])
    monkeypatch.setenv("MIA_FREEZE_END", ANCHORS[1])
    fake = FakeMarketData(nse={"AAVAS": 1, "ABLBL": 2}, candles={1: full_stock(), 2: full_stock()})
    summary = run(data, fake, clock=lambda: IN_FREEZE)
    assert summary["stopped"].startswith("refused: change freeze") and summary["read"] == 0
    assert fake.reads == [] and fake.lists == []
    # the morning arrives during a run: it stops before the next read and the next run carries on
    day_before = datetime(2026, 11, 3, 8, 14, tzinfo=fmh.IST)
    times = iter([day_before, day_before, day_before, datetime(2026, 11, 3, 8, 15, tzinfo=fmh.IST)])
    stopped = run(data, fake, clock=lambda: next(times))
    assert stopped["read"] == 1 and stopped["stopped"] and len(fake.reads) == 1
    resumed = FakeMarketData(nse={"AAVAS": 1, "ABLBL": 2}, candles={2: full_stock()})
    assert run(data, resumed)["read"] == 1 and [t for t, _ in resumed.reads] == [2]


def test_unknown_freeze_anchors_hold_the_whole_trading_day(data, monkeypatch):
    """T-3482: no MIA_FREEZE_* and no ops.conf -> the whole session day is held (hold more, never less)."""
    monkeypatch.setattr(shared.session, "freeze_anchors", lambda env=None: (None, None))
    fake = FakeMarketData(nse={"AAVAS": 1}, candles={1: full_stock()})
    summary = run(data, fake, clock=lambda: datetime(2026, 11, 3, 8, 14, tzinfo=fmh.IST))
    assert summary["stopped"].startswith("refused: change freeze 00:00-23:59") and fake.reads == []
    assert run(data, fake, only={"AAVAS"})["read"] == 1 and len(fake.reads) == 1   # a Saturday evening: not held


def test_resume_reads_nothing_again_except_what_failed(data):
    fake = FakeMarketData(nse={"AAVAS": 1, "ABLBL": 2}, candles={1: bars("2026-11-02", 10)}, status={2: 400})
    run(data, fake)
    again = FakeMarketData(nse={"AAVAS": 1, "ABLBL": 2}, candles={2: full_stock()})
    summary = run(data, again)
    assert [t for t, _ in again.reads] == [2]    # a partial answer is settled; only the refused one is asked again
    assert summary["settled"] == 1 and summary["read"] == 1


def test_a_stored_full_file_costs_no_read(data):
    path = data / "minute_history" / "minute" / "AAVAS.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"symbol": "AAVAS", "kind": mu.NON_FNO_KIND, "instrument_token": 1, "candles": full_stock()}),
                    encoding="utf-8")
    fake = FakeMarketData(nse={"AAVAS": 1})
    summary = run(data, fake, only={"AAVAS"})
    assert summary["full"] == 1 and fake.reads == []
    assert ledger(data)["rows"][f"{fmh.NON_FNO}:AAVAS"]["outcome"] == "ALREADY_FULL"


def test_a_stock_file_of_the_nightly_path_is_left_alone(data):
    path = data / "minute_history" / "minute" / "AAVAS.json"
    path.parent.mkdir(parents=True)
    before = json.dumps({"symbol": "AAVAS", "kind": "STOCK", "instrument_token": 1, "candles": bars("2026-11-02", 360)})
    path.write_text(before, encoding="utf-8")
    fake = FakeMarketData(nse={"AAVAS": 1}, candles={1: full_stock()})
    summary = run(data, fake, only={"AAVAS"})
    assert summary["nightly"] == 1 and fake.reads == [] and path.read_text(encoding="utf-8") == before


def test_why_none_says_empty_unknown_or_refused(data):
    fake = FakeMarketData(nse={"AAVAS": 1}, candles={1: []})
    run(data, fake)     # ABLBL is not in the live list
    rows = ledger(data)["rows"]
    assert rows[f"{fmh.NON_FNO}:AAVAS"]["sessions"]["2026-11-02"]["why"] == "KITE_EMPTY"
    assert rows[f"{fmh.NON_FNO}:ABLBL"]["sessions"]["2026-11-02"]["why"] == "UNKNOWN_INSTRUMENT"
    assert not (data / "minute_history" / "minute" / "AAVAS.json").exists()
    refused = FakeMarketData(nse={"AAVAS": 1}, status={1: 400})
    (data / "minute_history" / fmh.LEDGER_FILE).unlink()
    run(data, refused, only={"AAVAS"})
    assert ledger(data)["rows"][f"{fmh.NON_FNO}:AAVAS"]["sessions"]["2026-11-03"]["why"] == "REFUSED HTTP 400"


def test_an_invalid_kite_session_stops_with_the_ledger_saved(data):
    fake = FakeMarketData(nse={"AAVAS": 1, "ABLBL": 2}, candles={1: full_stock()}, status={2: 401})
    with pytest.raises(KiteSessionInvalid):
        run(data, fake)
    assert ledger(data)["rows"][f"{fmh.NON_FNO}:AAVAS"]["outcome"] == "OK"


def _manifest(runs: Path, session: str, keys: list[str]) -> None:
    folder = runs / f"{session}_x"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"session": session, "data_gaps": [{"key": k} for k in keys]}), encoding="utf-8")


def test_options_are_the_replay_gaps_and_short_leases_only_live_ones_are_read(data, tmp_path):
    runs = tmp_path / "runs"
    _manifest(runs, "2026-11-02", ["bars:1m:RELIANCE26NOV1500CE", "bars:1m:AAVAS", "quotes:RELIANCE26NOV1500CE",
                                   "bars:1m:NIFTY26N0425000PE"])
    (data / "market_minds" / "bars_1m" / "symbol=TCS26NOV3000PE" / "date=2026-11-03").mkdir(parents=True)
    (data / "market_minds" / "bars_1m" / "symbol=INFY26NOV1500CE" / "date=2026-11-03").mkdir(parents=True)
    (data / "market_minds" / "bars_1m" / "symbol=AAVAS" / "date=2026-11-03").mkdir(parents=True)
    held = data / "universe" / "options_minute"
    held.mkdir(parents=True)
    (held / "INFY26NOV1500CE.json").write_text(json.dumps({"symbol": "INFY26NOV1500CE", "kind": "OPTION",
                                                           "candles": bars("2026-11-03", 380)}), encoding="utf-8")
    assert fmh.option_gaps(data, runs, ["2026-11-02", "2026-11-03"]) == {
        "RELIANCE26NOV1500CE": {"2026-11-02"}, "NIFTY26N0425000PE": {"2026-11-02"}, "TCS26NOV3000PE": {"2026-11-03"}}
    fake = FakeMarketData(nfo={"RELIANCE26NOV1500CE": 9, "TCS26NOV3000PE": 7},
                          candles={9: bars("2026-11-02", 385), 7: bars("2026-11-03", 20, start=(14, 0))})
    run(data, fake, which="options", runs=runs)
    assert sorted(t for t, _ in fake.reads) == [7, 9] and fake.lists == ["NFO"]   # the expired weekly is never read
    rows = ledger(data)["rows"]
    assert rows[f"{fmh.OPTIONS}:RELIANCE26NOV1500CE"]["sessions"]["2026-11-02"]["state"] == "FULL"
    assert rows[f"{fmh.OPTIONS}:TCS26NOV3000PE"]["sessions"]["2026-11-03"]["state"] == "PARTIAL"
    assert rows[f"{fmh.OPTIONS}:NIFTY26N0425000PE"]["outcome"] == "UNKNOWN_INSTRUMENT"
    assert stored(data, "RELIANCE26NOV1500CE", "universe/options_minute")["source"] == "KITE_HISTORICAL"
    assert len(RecordedBars(data, FIRST).minute("RELIANCE26NOV1500CE")) == 385


def test_dry_run_reads_nothing_writes_nothing_and_counts(data, tmp_path):
    runs = tmp_path / "runs"
    _manifest(runs, "2026-11-02", ["bars:1m:RELIANCE26NOV1500CE", "bars:1m:NIFTY26N0425000PE"])
    before = sorted(p for p in data.rglob("*"))
    plan = fmh.backfill_plan(data, "both", FIRST, LAST, runs=runs)
    text = fmh.dry_run_text(plan, data)
    assert sorted(p for p in data.rglob("*")) == before
    assert "Reads: 3 (one per symbol)" in text and "0.0 minutes" in text and f"{history_reads_per_second():g} per second" in text
    assert "AAVAS, ABLBL" in text and "RELIANCE26NOV1500CE" in text
    assert "Not asked, 1 contracts" in text and "NIFTY26N0425000PE" in text


def test_the_read_rate_is_the_limiter_budget_of_kite_limits():
    import yaml
    from pathlib import Path
    limits = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "kite_limits.yaml").read_text(encoding="utf-8"))
    assert history_reads_per_second() == pytest.approx(limits["families"]["historical"]["target_per_second"])


def test_coverage_report_says_how_much_came_back_and_what_cannot(data):
    fake = FakeMarketData(nse={"AAVAS": 1}, candles={1: bars("2026-11-02", 375) + bars("2026-11-03", 40)})
    run(data, fake)
    text = bc.render(ledger(data))
    line = next(x for x in text.splitlines() if x.strip().startswith("2026-11-02"))
    assert line.split() == ["2026-11-02", "2", "1", "1", "0", "0", "1"]     # asked, returned, full, partial, stream, none
    line = next(x for x in text.splitlines() if x.strip().startswith("2026-11-03"))
    assert line.split() == ["2026-11-03", "2", "1", "0", "1", "0", "1"]
    assert "UNKNOWN_INSTRUMENT: 2: ABLBL 2026-11-02, ABLBL 2026-11-03" in text
    assert "Bid and ask quotes" in text and "https://kite.trade/docs/connect/v3/historical/" in text
    assert "by hand" not in text and "evening budget" not in text   # the chain runs it now, on its own budget
    out = data / "report.txt"
    assert bc.main(["--out", str(out), "--data", str(data)]) == 0 and out.read_text(encoding="utf-8") == text


def test_coverage_report_before_any_run_says_so(data):
    out = data / "report.txt"
    assert bc.main(["--out", str(out), "--data", str(data)]) == 0
    assert "the backfill has not run" in out.read_text(encoding="utf-8")
