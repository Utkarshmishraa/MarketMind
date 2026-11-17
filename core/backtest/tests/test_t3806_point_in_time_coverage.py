"""T-3806 (owner 17 Nov 2026: "it says unknown alot"): the backtest tests every session it honestly can.

- Lots before 8 Jul 2024 are DERIVED from the stored legacy F&O bhavcopy (open interest is a whole number of lots; the
  future's traded value pins the size), labelled NSE_FO_BHAVCOPY_LOT_DERIVED, used only from their file day (no look-ahead),
  so an exited stock's pre-2024 session is no longer LOT_NOT_KNOWN. The method is pinned on real NSE rows.
- REAL_OPTION: a session before history_from is never counted; one before the underlying's first real option bar is
  BEFORE_LAYER_DATA, reported apart, never an unknown and never a pass.
- The night fetch asks Kite for the exited-but-listed F&O stocks (``fo_exited``) and once more for a held day series'
  holes (the history_gaps rule: a settled empty answer is never asked again).
- ``cm_bhavcopy fetch``: the CM files with the F&O fetch's own politeness, each file's URL and retrieved time recorded.

Synthetic files and real NSE rows copied into the test, fixed dates and clock; no network, no Kite, no orders."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

from backtest.core import data, engine
from backtest.tools import cm_bhavcopy as cm
from backtest.tools import fo_bhavcopy as fb
from backtest.tools import fo_monthly_list as tool
from shared.contracts import history_gaps
from shared.contracts.bar import Bar
from shared.contracts.option_contract import Contract
from shared.session import IST

LEGACY_HEADER = "INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP,"
# real rows of NSE's fo01FEB2018bhav.csv.zip (local-data/bhavcopy-inbox/fo, read 17 Nov 2026)
RELIANCE_2018 = """FUTSTK,RELIANCE,22-Feb-2018,0,XX,966.85,975,941.65,949,949,18792,179892.87,41105000,-122000,01-FEB-2018,
FUTSTK,RELIANCE,28-Mar-2018,0,XX,973.75,978.75,945.7,952.95,952.95,498,4786.36,647000,104000,01-FEB-2018,
FUTSTK,RELIANCE,26-Apr-2018,0,XX,977.5,981,951,959,959,17,164.34,14000,11000,01-FEB-2018,
OPTSTK,RELIANCE,22-Feb-2018,600,CE,0,0,0,372,346.05,0,0,28000,0,01-FEB-2018,
OPTSTK,RELIANCE,22-Feb-2018,620,CE,0,0,0,339.25,326.15,0,0,4000,0,01-FEB-2018,
OPTSTK,RELIANCE,22-Feb-2018,640,CE,0,0,0,325.55,306.2,0,0,5000,0,01-FEB-2018,
OPTSTK,RELIANCE,22-Feb-2018,660,CE,0,0,0,302,286.3,0,0,2000,0,01-FEB-2018,"""
# real STF rows of NSE's BhavCopy_NSE_FO_0_0_0_20240708_F_0000.csv.zip, with the lot NSE printed (NewBrdLotQty)
UDIFF_2024 = [("RELIANCE", "2024-07-25", "3224.30", "3172.00", "39175", "31353890650.00", "28804250", 250),
              ("RELIANCE", "2024-08-29", "3235.30", "3187.00", "1708", "1371651900.00", "6395750", 250),
              ("SBIN", "2024-07-25", "869.40", "848.00", "36244", "23440335225.00", "98117250", 750),
              ("SBIN", "2024-08-29", "875.00", "859.00", "1680", "1093673962.50", "3218250", 750)]


def _rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def _legacy_text(day: date, rows: list[tuple]) -> str:
    """rows: (instrument, symbol, expiry, high, low, contracts, value in lakh, open interest)."""
    stamp = day.strftime("%d-%b-%Y").upper()
    lines = [LEGACY_HEADER] + [f"{i},{s},{e.strftime('%d-%b-%Y')},0,XX,1,{h},{lo},1,1,{n},{v},{oi},0,{stamp},"
                               for i, s, e, h, lo, n, v, oi in rows]
    return "\n".join(lines) + "\n"


def _zip(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(name[:-4], text)
    return path


def _udiff_text(day: str, rows: list[tuple]) -> str:
    head = "TradDt,FinInstrmTp,TckrSymb,XpryDt,HghPric,LwPric,TtlTradgVol,TtlTrfVal,OpnIntrst,NewBrdLotQty"
    return "\n".join([head] + [f"{day},STF,{s},{e},{h},{lo},{n},{v},{oi},{lot}" for s, e, h, lo, n, v, oi, lot in rows]) + "\n"


# ---- the derivation, pinned on real NSE rows

def test_the_lot_is_derived_from_a_real_legacy_file():
    day, found = tool.derive_lots(_rows(LEGACY_HEADER + "\n" + RELIANCE_2018), {})
    assert day == "2018-02-01"
    assert {k: v[0] for k, v in found.items()} == {("RELIANCE", "2018-02-22"): 1000, ("RELIANCE", "2018-03-28"): 1000,
                                                    ("RELIANCE", "2018-04-26"): 1000}
    assert found[("RELIANCE", "2018-02-22")][1] == 1000   # the open-interest gcd of the future and its options


def test_the_method_gives_the_lot_nse_printed_on_real_udiff_rows(tmp_path):
    text = _udiff_text("2024-07-08", UDIFF_2024)
    day, found = tool.derive_lots(_rows(text), {})
    assert day == "2024-07-08"
    assert {k: v[0] for k, v in found.items()} == {(s, e): lot for s, e, *_, lot in UDIFF_2024}
    # the proof over files (run on all 586 stored UDiFF files, 17 Nov 2026: 354,343 contract-days pinned, 0 differ)
    _zip(tmp_path, "BhavCopy_NSE_FO_0_0_0_20240708_F_0000.csv.zip", text)
    wrong = [(s, e, h, lo, n, v, oi, lot * 2) for s, e, h, lo, n, v, oi, lot in UDIFF_2024[:1]]
    _zip(tmp_path, "BhavCopy_NSE_FO_0_0_0_20240709_F_0000.csv.zip", _udiff_text("2024-07-09", wrong))
    got = tool.check_derived(sorted(tmp_path.glob("*.zip")))
    assert (got["files"], got["pinned"], got["same"]) == (2, 5, 4)
    assert got["differ"] == [["2024-07-09", "RELIANCE", "2024-07-25", 250, 500]]


def test_no_lot_is_pinned_without_a_traded_future_or_with_two_fitting_divisors_and_zero_when_none_fits():
    feb = date(2018, 2, 22)
    text = _legacy_text(date(2018, 2, 1), [
        ("FUTSTK", "NOFUT", feb, 100, 99, 0, 0, 5000),             # no trade: no band
        ("FUTSTK", "ONE", feb, 110, 90, 10, 10.0, 12000),          # band 909-1111: of 12000's divisors only 1000
        ("FUTSTK", "WIDE", feb, 200, 50, 10, 10.0, 60000),         # band 500-2000: 500, 600, 750, 1000, 1200, 1500, 2000
        ("FUTSTK", "NONE", feb, 101, 99, 10, 10.0, 7700)])         # band 990-1010: 7700 has no divisor there
    _, found = tool.derive_lots(_rows(text), {})
    assert found[("NOFUT", "2018-02-22")][0] is None
    assert found[("ONE", "2018-02-22")][0] == 1000
    assert found[("WIDE", "2018-02-22")][0] is None
    assert found[("NONE", "2018-02-22")][0] == 0


# ---- the lots file and its reader: labelled, from the file day only

def _lots_files(tmp_path: Path) -> Path:
    inbox = tmp_path / "fo"
    inbox.mkdir()
    jul = date(2024, 7, 25)
    _zip(inbox, "fo03JUL2024bhav.csv.zip", _legacy_text(date(2024, 7, 3), [("FUTSTK", "GONE", jul, 101, 99, 10, 5.0, 5000)]))
    # 4 Jul: GONE's future did not trade; its open interest 4750 no longer divides by 500 (a corporate action): UNKNOWN
    _zip(inbox, "fo04JUL2024bhav.csv.zip", _legacy_text(date(2024, 7, 4), [("FUTSTK", "GONE", jul, 101, 99, 0, 0, 4750),
                                                                             ("FUTSTK", "KEEP", jul, 101, 99, 10, 3.0, 3000)]))
    _zip(inbox, "fo05JUL2024bhav.csv.zip", _legacy_text(date(2024, 7, 5), [("FUTSTK", "KEEP", jul, 101, 99, 0, 0, 6000)]))
    _zip(inbox, "BhavCopy_NSE_FO_0_0_0_20240708_F_0000.csv.zip",
         _udiff_text("2024-07-08", [("KEEP", "2024-07-25", 101, 99, 1, 30000, 3000, 300)]))
    out = tmp_path / "fo_lots.json"
    assert tool.main(["--dir", str(inbox), "--lots", str(out)]) == 0
    return out


def test_derived_rows_are_labelled_and_checked_against_the_first_printed_file(tmp_path):
    payload = json.loads(_lots_files(tmp_path).read_text(encoding="utf-8"))
    assert payload["lots"]["GONE"] == [["2024-07-25", "2024-07-03", 500, "DERIVED"], ["2024-07-25", "2024-07-04", 0, "DERIVED"]]
    # KEEP: derived 300 on 4 Jul, carried on 5 Jul (6000 still divides by 300), then printed 300 from 8 Jul
    assert payload["lots"]["KEEP"] == [["2024-07-25", "2024-07-04", 300, "DERIVED"], ["2024-07-25", "2024-07-08", 300]]
    assert payload["first"] == "2024-07-08" and payload["derived"]["first"] == "2024-07-03"
    assert payload["derived"]["check"] == {"contracts": 1, "same": 1, "differ": []}
    assert payload["derived"]["basis"] == data.LOT_DERIVED


def test_a_derived_lot_is_used_only_from_its_file_day_and_says_it_is_derived(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "_FO_LOTS", {})
    lots = data.fo_lots({"file": str(_lots_files(tmp_path))})
    jul = date(2024, 7, 25)
    assert lots.lot("GONE", date(2024, 7, 2), jul) is None                    # look-ahead: known only from 3 Jul
    assert lots.lot("GONE", date(2024, 7, 3), jul) == (500, data.LOT_DERIVED)
    assert lots.lot("GONE", date(2024, 7, 4), jul) is None                    # the figures no longer allow 500
    assert lots.lot("KEEP", date(2024, 7, 3), jul) is None                    # KEEP's lot is known from 4 Jul only
    assert lots.lot("KEEP", date(2024, 7, 5), jul) == (300, data.LOT_DERIVED)
    assert lots.lot("KEEP", date(2024, 7, 5), date(2024, 8, 29)) == (300, data.LOT_DERIVED_NEAREST)
    assert lots.lot("KEEP", date(2024, 7, 8), jul) == (300, data.LOT_EXACT)   # printed from the first UDiFF file
    model = {"fo_membership": {"lots": {"file": str(tmp_path / "fo_lots.json")}}}
    # an exited stock (no current lot): old code None = LOT_NOT_KNOWN before 8 Jul 2024
    assert engine.session_lot("GONE", date(2024, 7, 3), jul, model, None, lots) == (500, data.LOT_DERIVED)


# ---- REAL_OPTION: history_from and the layer's own data span

D0, D1, D2 = date(2026, 9, 1), date(2026, 9, 2), date(2026, 9, 3)
OLD = date(2017, 12, 28)


def _minute(day: date) -> Bar:
    return Bar(datetime.combine(day, time(9, 15), IST), 100, 101, 99, 100, 10)


def test_real_option_sessions_before_its_data_are_reported_apart_and_before_history_from_never(monkeypatch):
    sessions = [OLD, D0, D1, D2]
    minutes = [_minute(s) for s in sessions]
    daily = sorted([Bar(datetime.combine(s - timedelta(days=k), time(15, 30), IST), 100, 101, 99, 100, 1)
                    for s in sessions for k in range(0, 3)], key=lambda b: b.ts)
    contract = Contract("T26SEP100CE", 1, "T", date(2026, 9, 29), 100, "CE", 50)

    class Cache:
        def bars(self, interval, symbol):
            return minutes if interval == "minute" else []

        def daily(self, symbol):
            return daily

        def option_minutes(self, tradingsymbol):
            return [_minute(D2)]              # the first real option bar: D2

        def contracts(self, as_of=None):
            return {"T": [contract]} if as_of is not None and as_of.date() >= D1 else {}

    seen = []
    monkeypatch.setattr(engine, "nse_symbol", lambda underlying, config: underlying)
    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, bars: [SimpleNamespace(session=b.session) for b in bars])
    monkeypatch.setattr(engine, "previous_held", lambda a, b: True)
    monkeypatch.setattr(engine, "_has_file", lambda cache, tradingsymbol: True)
    monkeypatch.setattr(engine, "trial_day_ideas", lambda ctx, u, session, *rest: seen.append(session) or [])
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), cache=Cache(), config={}, families=set(), horizon=1, params={})
    gaps: dict = {}
    engine.real_option_trades(ctx, "T", lambda s: None, [], gaps)
    assert seen == [D2]
    rows = list(gaps.values())
    # old code: OLD and D0 both NO_POINT_IN_TIME_CATALOGUE (OLD is before history_from; D0 before any option bar)
    assert [(r["reason_code"], r["from"], r["sessions"]) for r in rows] == [(engine.BEFORE_LAYER_DATA, "2026-09-01", 1)]
    summary = engine.not_evaluated_summary(rows)
    assert summary["symbol_sessions"] == 0 and summary["by_reason"] == {} and summary["rows"] == []
    block = summary["before_layer_data"]["REAL_OPTION"]
    assert (block["symbol_sessions"], block["symbols"], block["until"]) == (1, 1, "2026-09-01")
    assert block["rows"][0]["symbol"] == "T"


# ---- the night fetch: exited F&O stocks and day-series holes

def test_the_fetch_universe_fo_exited_asks_for_the_exited_f_and_o_stocks(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(data, "exited_fo_stocks", lambda cache, monthly, first: calls.append((monthly, first)) or ["GONE"])
    config = {"history_from": "2018-01-01", "fetch": {"universes": {"day": ["fo", "fo_exited"], "5minute": ["fo"]}},
              "engine": {"modelled": {"fo_membership": {"monthly_list": {"file": "x.json", "until": "2026-10-13"}}}}}
    assert data.kind_symbols(tmp_path, config, "day", ["NIFTY"]) == [("NIFTY", "NIFTY"), ("GONE", "GONE")]
    assert data.kind_symbols(tmp_path, config, "5minute", ["NIFTY"]) == [("NIFTY", "NIFTY")]
    assert calls == [({"file": "x.json", "until": "2026-10-13"}, date(2018, 1, 1))]


def test_the_backtest_yaml_fetches_exited_stocks_for_the_modelled_intervals():
    from backtest.core import load_config
    universes = load_config()["fetch"]["universes"]
    assert all("fo_exited" in universes[k] for k in ("day", "5minute", "minute"))


WEEK = [date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6)]
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=IST)


def _day_store(tmp_path: Path, held: list[date], meta: dict | None = None) -> tuple[Path, dict]:
    directory = tmp_path / "day" / "TEST"
    rows = [[datetime.combine(d, time(9, 15), IST).isoformat(), 1, 1, 1, 1, 1] for d in held]
    data.write_partitioned(directory, rows, {"asked": [], **(meta or {})})
    state = {"held_to": held[-1].isoformat(), "sessions": WEEK, "asked": set(WEEK)}
    return directory, state


def test_a_hole_in_a_held_day_series_is_asked_once_more_and_a_settled_empty_answer_never_again(tmp_path):
    directory, state = _day_store(tmp_path, [WEEK[0], WEEK[1], WEEK[3], WEEK[4]])
    due, keep = data.day_holes(directory, {}, state, NOW)
    assert due == [WEEK[2]]                                  # old code: never asked again (it was "asked")
    assert keep["hole_days"] == ["2026-11-04"] and keep["holes_checked_to"] == "2026-11-06"
    empty = history_gaps.note_answers("day", [WEEK[2]], set(), NOW)   # asked on the 17th: settled, Kite had nothing
    due, _ = data.day_holes(directory, {**keep, "hole_answers": empty}, state, NOW)
    assert due == []
    same_evening = {"2026-11-04": {"state": history_gaps.KITE_EMPTY, "asked_at": "2026-11-04T19:00:00+05:30"}}
    due, _ = data.day_holes(directory, {**keep, "hole_answers": same_evening}, state, NOW)
    assert due == [WEEK[2]]                                  # an answer before the day settled counts for nothing
    filled = history_gaps.note_answers("day", [WEEK[2]], {WEEK[2]}, NOW)
    due, again = data.day_holes(directory, {**keep, "hole_answers": filled}, state, NOW)
    assert due == [] and again["hole_days"] == []


def test_no_hole_before_the_first_or_after_the_newest_held_bar(tmp_path):
    directory, state = _day_store(tmp_path, [WEEK[2], WEEK[3]])      # listed on the 4th: the 2nd and 3rd are no holes
    state["held_to"] = WEEK[3].isoformat()
    due, keep = data.day_holes(directory, {}, state, NOW)
    assert due == [] and keep["hole_days"] == []


def test_the_night_fetch_asks_an_asked_hole_once_and_then_never_again(tmp_path):
    """Old code: a session the store had asked (and Kite answered without it) was never asked again, so the day after it
    stayed PREVIOUS_SESSION_MISSING for good."""
    from backtest.tests.test_t2797_t2798_night_fetch import HOLE, WINDOW, Market, root_with, run
    asked = {"asked": [[WINDOW[0].isoformat(), WINDOW[-1].isoformat()]], "held_to": WINDOW[-1].isoformat()}
    cache = root_with(tmp_path, [d for d in WINDOW if d != HOLE], meta=asked)
    market = Market()
    run(tmp_path, market)
    assert market.windows and market.windows[0][0].date() <= HOLE <= market.windows[0][1].date()
    held = {r[0][:10] for r in data._partition_rows(cache.partition_dir("day", "AAA"))}
    meta = cache.own_meta("day", "AAA")
    assert HOLE.isoformat() in held and meta["hole_answers"][HOLE.isoformat()]["state"] == history_gaps.BARS
    assert meta["hole_days"] == [] and meta["holes_checked_to"] == WINDOW[-1].isoformat()
    again = Market()
    run(tmp_path, again)
    assert again.windows == []                                   # nothing left to ask: no Kite call


# ---- the CM fetch command (no download in tests)

def test_cm_file_names_and_urls_follow_the_two_nse_layouts():
    assert cm.file_url(date(2018, 2, 1)) == (
        "cm01FEB2018bhav.csv.zip", "https://nsearchives.nseindia.com/content/historical/EQUITIES/2018/FEB/cm01FEB2018bhav.csv.zip")
    assert cm.file_url(date(2024, 7, 8)) == (
        "BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip",
        "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip")


def test_the_cm_fetch_is_polite_resumable_and_records_each_files_url_and_time(tmp_path):
    asked, sleeps = [], []
    days = [date(2018, 2, 1), date(2018, 2, 2), date(2018, 2, 5)]

    def get(url):
        asked.append(url)
        return (404, b"") if "02FEB" in url else (200, b"PK\x03\x04 cm file")

    inbox = tmp_path / "cm"
    inbox.mkdir()
    (inbox / "cm05FEB2018bhav.csv.zip").write_bytes(b"PK held")               # already there: never asked
    off_market = datetime(2026, 11, 15, 21, 0, tzinfo=IST)                   # a Sunday night
    result = fb.fetch(days[0], days[-1], inbox, get=get, pause=3.0, sleep=sleeps.append,
                      may_be_session=lambda d: d in days, now=off_market, name_url=cm.file_url,
                      manifest=inbox / cm.MANIFEST)
    assert result == {"status": "DONE", "fetched": 1, "already": 1, "no_file": ["2018-02-02"]}
    assert len(asked) == 2 and sleeps == [3.0]
    rows = [json.loads(line) for line in (inbox / cm.MANIFEST).read_text(encoding="utf-8").splitlines()]
    assert [(r["file"], r["url"]) for r in rows] == [cm.file_url(days[0])]
    assert rows[0]["retrieved"] and rows[0]["sha256"] and rows[0]["bytes"] == len(b"PK\x03\x04 cm file")
    assert (inbox / "cm05FEB2018bhav.csv.zip").read_bytes() == b"PK held"


def test_the_cm_fetch_stops_at_the_first_refusal(tmp_path):
    result = fb.fetch(date(2018, 2, 1), date(2018, 2, 2), tmp_path, get=lambda url: (429, b""), sleep=lambda s: None,
                      may_be_session=lambda d: True, now=datetime(2026, 11, 15, 21, 0, tzinfo=IST), name_url=cm.file_url)
    assert result["status"] == "STOPPED" and "429" in result["reason"]
