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

def test_the_method_gives_the_lot_nse_printed_on_real_udiff_rows_also_with_legacy_truncation(tmp_path):
    text = _udiff_text("2024-07-08", UDIFF_2024)
    day, found = tool.derive_lots(_rows(text), {})
    assert day == "2024-07-08"
    assert {k: v[0] for k, v in found.items()} == {(s, e): lot for s, e, *_, lot in UDIFF_2024}
    _, cut = tool.derive_lots(_rows(text), {}, truncate_to=tool.LEGACY_VALUE_STEP)   # the legacy file's value precision
    assert {k: v[0] for k, v in cut.items()} == {(s, e): lot for s, e, *_, lot in UDIFF_2024}
    # the proof over files: raw pins and accepted lots against the printed lot
    _zip(tmp_path, "BhavCopy_NSE_FO_0_0_0_20240708_F_0000.csv.zip", text)
    wrong = [(s, e, h, lo, n, v, oi, lot * 2) for s, e, h, lo, n, v, oi, lot in UDIFF_2024[:1]]
    _zip(tmp_path, "BhavCopy_NSE_FO_0_0_0_20240709_F_0000.csv.zip", _udiff_text("2024-07-09", wrong))
    got = tool.check_derived(sorted(tmp_path.glob("*.zip")), tool.LEGACY_VALUE_STEP)
    assert (got["files"], got["pins"], got["pins_same"], got["pins_differ"]) == (2, 5, 4, 1)
    assert (got["accepted"], got["accepted_same"]) == (5, 4)
    assert got["differ"] == [["2024-07-09", "RELIANCE", "2024-07-25", 250, 500]]


def test_no_lot_is_pinned_without_a_traded_future_or_with_two_fitting_divisors_or_none():
    feb = date(2018, 2, 22)
    text = _legacy_text(date(2018, 2, 1), [
        ("FUTSTK", "NOFUT", feb, 100, 99, 0, 0, 5000),             # no trade: no band
        ("FUTSTK", "ONE", feb, 110, 90, 10, 10.0, 12000),          # band 909-1112: of 12000's divisors only 1000
        ("FUTSTK", "WIDE", feb, 200, 50, 10, 10.0, 60000),         # band 500-2002: 500, 600, 750, 1000, 1200, 1500, 2000
        ("FUTSTK", "NONE", feb, 101, 99, 10, 10.0, 7700)])         # band 990-1011: 7700 has no divisor there
    _, found = tool.derive_lots(_rows(text), {})
    assert found[("NOFUT", "2018-02-22")][0] is None
    assert found[("ONE", "2018-02-22")][0] == 1000
    assert found[("WIDE", "2018-02-22")][0] is None
    assert found[("NONE", "2018-02-22")][0] is None             # old code: 0, stored as a false UNKNOWN row


def test_the_legacy_value_is_truncated_not_rounded():
    """RELIANCE fo04OCT2016, Dec-2016 future: 2 contracts at 1115.55 of lot 500 = 11.1555 lakh, printed 11.15. Old
    code: band 499.5-499.97 around the rounded value, no lot, a false UNKNOWN."""
    text = _legacy_text(date(2016, 10, 4), [("FUTSTK", "RELIANCE", date(2016, 12, 29), 1115.55, 1115.55, 2, 11.15, 5500)])
    _, found = tool.derive_lots(_rows(text), {})
    assert found[("RELIANCE", "2016-12-29")][0] == 500


# ---- the four wrong lots of the first build (real rows of the stored NSE files, tests/data/t3806)

FIXTURES = Path(__file__).parent / "data" / "t3806"
FIXTURE_DAYS = {"ADANIENT": ["fo28MAR2019", "fo29MAR2019"], "CUMMINSIND": ["fo30OCT2020", "fo02NOV2020"],
                "APOLLOTYRE": ["fo14MAR2019", "fo15MAR2019"], "ARVIND": ["fo06MAR2019", "fo07MAR2019"],
                "RELIANCE": ["fo03OCT2016", "fo04OCT2016"]}


def _real_lots(tmp_path: Path, stock: str) -> "data.FoLots":
    inbox = tmp_path / stock
    inbox.mkdir()
    for day in FIXTURE_DAYS[stock]:   # named files only (never a folder walk)
        _zip(inbox, f"{day}bhav.csv.zip", (FIXTURES / f"{day}_{stock}.csv").read_text(encoding="utf-8"))
    out = tmp_path / f"{stock}.json"
    assert tool.main(["--dir", str(inbox), "--lots", str(out)]) == 0
    return data.FoLots(json.loads(out.read_text(encoding="utf-8")))


def test_the_four_wrong_lots_are_not_derived_any_more(tmp_path):
    # (stock, session, contract expiry, the lot the first build stored, NSE's lot (reviewer, 17 Nov 2026))
    cases = [("ADANIENT", date(2019, 3, 29), date(2019, 5, 30), 3968, 4000),
             ("CUMMINSIND", date(2020, 11, 2), date(2020, 12, 31), 1212, 1200),
             ("APOLLOTYRE", date(2019, 3, 15), date(2019, 5, 30), 2988, 3000),
             ("ARVIND", date(2019, 3, 7), date(2019, 5, 30), 2050, 2000)]
    for stock, day, expiry, wrong, real in cases:
        lots = _real_lots(tmp_path, stock)
        got = lots.lot(stock, day, expiry)
        assert got is None or got[0] == real, (stock, got)                       # old code: ``wrong``
        assert all(n != wrong for _e, _f, n, _d in lots.rows[stock]), stock
    # RELIANCE far months 2016: old code 500 -> 0 (a band miss) -> 500; the Dec-2016 contract keeps 500
    lots = _real_lots(tmp_path, "RELIANCE")
    assert lots.lot("RELIANCE", date(2016, 10, 4), date(2016, 12, 29)) == (500, data.LOT_DERIVED)
    assert all(n for _e, _f, n, _d in lots.rows["RELIANCE"])


def test_an_unconfirmed_pin_waits_and_a_confirmed_one_is_accepted():
    acceptor = tool.LotAcceptor()
    jul, aug = ("X", "2024-07-25"), ("X", "2024-08-29")
    assert acceptor.day({jul: (500, 500)}) == {}                                   # alone: waits
    assert acceptor.day({jul: (500, 1000)}) == {jul: 500}                         # its own second pin agrees
    assert acceptor.day({aug: (400, 400), jul: (500, 500)}) == {}                 # aug's pin disagrees with jul's
    assert acceptor.day({aug: (500, 1000), jul: (500, 1500)}) == {aug: 500}       # another expiry agrees that day
    assert acceptor.day({jul: (None, 1250)}) == {jul: 0}                          # 1250 no longer divides by 500
    assert acceptor.day({aug: (5000, 10000)}) == {aug: 0}                         # a pin against the accepted 500
    assert acceptor.day({aug: (5000, 10000)}) == {aug: 5000}                      # confirmed the next day


def test_a_contract_without_a_pin_follows_no_old_lot_when_the_stock_moved_to_another():
    """PIIND, 1 Nov 2024 (UDiFF, printed): every contract 250 -> 125; the Dec future pinned nothing that day. Before this
    rule the check run kept 250 for it (the only accepted lot of 358,946 that differed from NSE's printed lot)."""
    acceptor = tool.LotAcceptor()
    nov, dec, jan = ("PIIND", "2024-11-28"), ("PIIND", "2024-12-26"), ("PIIND", "2025-01-30")
    assert acceptor.day({nov: (250, 250), dec: (250, 4250)}) == {nov: 250, dec: 250}
    assert acceptor.day({nov: (125, 125), jan: (125, 125), dec: (None, 4500)}) == {nov: 125, jan: 125, dec: 0}


def test_a_standing_difference_between_expiries_is_a_revision_and_never_flaps_the_far_lot():
    """Second review (17 Nov 2026): in a periodic revision the near months keep the old lot while the far month is
    listed with the new one; old code turned the far contract UNKNOWN on every day its future did not trade (677 of 711
    UNKNOWN rows came back to the same lot). Figures of IDBI, fo06-08NOV2017 (near and Dec 8,000, Jan-2018 10,000; the
    Jan future traded 3 contracts on 7 Nov and none on 8 Nov, its open interest 40,000)."""
    acceptor = tool.LotAcceptor()
    nov, dec, jan = ("IDBI", "2017-11-30"), ("IDBI", "2017-12-28"), ("IDBI", "2018-01-25")
    acceptor.day({nov: (8000, 8000, ("a",)), dec: (8000, 8000, ("b",)), jan: (10000, 20000, ("c",))})
    assert acceptor.day({nov: (8000, 8000, ("d",)), dec: (8000, 8000, ("e",)), jan: (10000, 40000, ("f",))}) == {jan: 10000}
    assert acceptor.day({nov: (8000, 8000, ("g",)), dec: (8000, 8000, ("h",)), jan: (None, 40000, None)}) == {}
    assert acceptor.held[jan] == 10000                                            # old code: 0 (a false UNKNOWN)


def test_the_contracts_own_earlier_pin_confirms_only_when_read_from_other_figures():
    """Second review: the same traded value read twice (a stale row, or one out-of-range value) proves nothing."""
    acceptor = tool.LotAcceptor()
    far = ("THIN", "2019-05-30")
    same = (6696000.0, 12, 143.4, 139.05)
    assert acceptor.day({far: (3968, 15872000, same)}) == {}
    assert acceptor.day({far: (3968, 15872000, same)}) == {}                     # old code: accepted 3968
    assert acceptor.day({far: (3968, 15872000, (8733800.0, 148, 152.0, 148.55))}) == {far: 3968}


# ---- the lots file and its reader: labelled, from the file day only

def _lots_files(tmp_path: Path) -> Path:
    inbox = tmp_path / "fo"
    inbox.mkdir()
    jul, aug = date(2024, 7, 25), date(2024, 8, 29)
    _zip(inbox, "fo03JUL2024bhav.csv.zip", _legacy_text(date(2024, 7, 3), [("FUTSTK", "GONE", jul, 101, 99, 10, 5.0, 5000),
                                                                             ("FUTSTK", "GONE", aug, 101, 99, 10, 5.0, 5000)]))
    # 4 Jul: GONE's Jul future did not trade; its open interest 4750 no longer divides by 500 (a corporate action): UNKNOWN.
    # KEEP pins 300 for the first time: it waits for a second source
    _zip(inbox, "fo04JUL2024bhav.csv.zip", _legacy_text(date(2024, 7, 4), [("FUTSTK", "GONE", jul, 101, 99, 0, 0, 4750),
                                                                             ("FUTSTK", "KEEP", jul, 101, 99, 10, 3.0, 3000)]))
    _zip(inbox, "fo05JUL2024bhav.csv.zip", _legacy_text(date(2024, 7, 5), [("FUTSTK", "KEEP", jul, 101, 99, 10, 3.01, 6000)]))
    _zip(inbox, "BhavCopy_NSE_FO_0_0_0_20240708_F_0000.csv.zip",
         _udiff_text("2024-07-08", [("KEEP", "2024-07-25", 101, 99, 1, 30000, 3000, 300)]))
    out = tmp_path / "fo_lots.json"
    assert tool.main(["--dir", str(inbox), "--lots", str(out)]) == 0
    return out


def test_derived_rows_are_labelled_and_checked_against_the_first_printed_file(tmp_path):
    payload = json.loads(_lots_files(tmp_path).read_text(encoding="utf-8"))
    assert payload["lots"]["GONE"] == [["2024-07-25", "2024-07-03", 500, "DERIVED"], ["2024-08-29", "2024-07-03", 500, "DERIVED"],
                                       ["2024-07-25", "2024-07-04", 0, "DERIVED"]]
    # KEEP: pinned 300 on 4 Jul (alone: waits), confirmed by its own pin on 5 Jul, then printed 300 from 8 Jul
    assert payload["lots"]["KEEP"] == [["2024-07-25", "2024-07-05", 300, "DERIVED"], ["2024-07-25", "2024-07-08", 300]]
    assert payload["first"] == "2024-07-08" and payload["derived"]["first"] == "2024-07-03"
    assert payload["derived"]["check"] == {"contracts": 1, "same": 1, "differ": []}
    assert payload["derived"]["basis"] == data.LOT_DERIVED
    assert "TRUNCATED" in payload["derived"]["method"]


def test_a_derived_lot_is_used_only_from_its_file_day_and_says_it_is_derived(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "_FO_LOTS", {})
    lots = data.fo_lots({"file": str(_lots_files(tmp_path))})
    jul = date(2024, 7, 25)
    assert lots.lot("GONE", date(2024, 7, 2), jul) is None                    # look-ahead: known only from 3 Jul
    assert lots.lot("GONE", date(2024, 7, 3), jul) == (500, data.LOT_DERIVED)
    # review S2: the Jul contract's own lot turned UNKNOWN; old code borrowed the Aug contract's 500 (NEAREST)
    assert lots.lot("GONE", date(2024, 7, 4), jul) is None
    assert lots.lot("GONE", date(2024, 7, 4), date(2024, 8, 29)) == (500, data.LOT_DERIVED)
    assert lots.lot("KEEP", date(2024, 7, 4), jul) is None                    # KEEP's lot is accepted from 5 Jul only
    assert lots.lot("KEEP", date(2024, 7, 5), jul) == (300, data.LOT_DERIVED)
    assert lots.lot("KEEP", date(2024, 7, 5), date(2024, 8, 29)) == (300, data.LOT_DERIVED_NEAREST)
    assert lots.lot("KEEP", date(2024, 7, 8), jul) == (300, data.LOT_EXACT)   # printed from the first UDiFF file
    model = {"fo_membership": {"lots": {"file": str(tmp_path / "fo_lots.json")}}}
    # an exited stock (no current lot): old code None = LOT_NOT_KNOWN before 8 Jul 2024
    assert engine.session_lot("GONE", date(2024, 7, 3), jul, model, None, lots) == (500, data.LOT_DERIVED)


def test_trades_are_counted_per_lot_basis():
    from backtest.core import stats
    rows = [{"lot_size_basis": data.LOT_DERIVED}, {"lot_size_basis": data.LOT_DERIVED}, {"lot_size_basis": "CURRENT_CATALOGUE"},
            {"fo_membership_basis": "FO_HISTORY_DAILY"}]
    assert stats.evidence_basis_counts(rows) == {"FO_HISTORY_DAILY": 1, "lot:CURRENT_CATALOGUE": 1,
                                                 f"lot:{data.LOT_DERIVED}": 2}


# ---- REAL_OPTION: history_from and the layer's own data span

D0, D1, D2 = date(2026, 9, 1), date(2026, 9, 2), date(2026, 9, 3)
OLD = date(2017, 12, 28)


def _minute(day: date) -> Bar:
    return Bar(datetime.combine(day, time(9, 15), IST), 100, 101, 99, 100, 10)

def _option_ctx(monkeypatch, option_bars: list):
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
            return option_bars

        def contracts(self, as_of=None):
            return {"T": [contract]} if as_of is not None and as_of.date() >= D1 else {}

    seen = []
    monkeypatch.setattr(engine, "nse_symbol", lambda underlying, config: underlying)
    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, bars: [SimpleNamespace(session=b.session) for b in bars])
    monkeypatch.setattr(engine, "previous_held", lambda a, b: True)
    monkeypatch.setattr(engine, "_has_file", lambda cache, tradingsymbol: True)
    monkeypatch.setattr(engine, "trial_day_ideas", lambda ctx, u, session, *rest: seen.append(session) or [])
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), cache=Cache(), config={}, families=set(), horizon=1, params={})
    return ctx, seen


def test_real_option_sessions_before_its_data_and_before_history_from_are_counted_apart(monkeypatch):
    ctx, seen = _option_ctx(monkeypatch, [_minute(D2)])      # the first real option bar: D2
    gaps: dict = {}
    engine.real_option_trades(ctx, "T", lambda s: None, [], gaps)
    assert seen == [D2]
    rows = list(gaps.values())
    # old code: OLD and D0 both NO_POINT_IN_TIME_CATALOGUE (OLD is before history_from; D0 before any option bar)
    assert sorted((r["reason_code"], r["from"], r["sessions"]) for r in rows) == [
        (engine.BEFORE_HISTORY_FROM, "2017-12-28", 1), (engine.BEFORE_LAYER_DATA, "2026-09-01", 1)]
    summary = engine.not_evaluated_summary(rows)
    assert summary["symbol_sessions"] == 0 and summary["by_reason"] == {} and summary["rows"] == []
    block = summary["before_layer_data"]["REAL_OPTION"]
    assert (block["symbol_sessions"], block["symbols"], block["until"], block["late_start"]) == (1, 1, "2026-09-01", [])
    assert summary["before_history_from"]["REAL_OPTION"]["symbol_sessions"] == 1


def test_an_underlying_with_no_option_bar_at_all_stays_an_unknown(monkeypatch):
    """Review S3: a capture that never ran must not read as "before the layer's data"."""
    ctx, seen = _option_ctx(monkeypatch, [])
    gaps: dict = {}
    assert engine.real_option_trades(ctx, "T", lambda s: None, [], gaps) == []
    reasons = {r["reason_code"]: r["sessions"] for r in gaps.values()}
    assert reasons == {engine.BEFORE_HISTORY_FROM: 1, engine.NO_OPTION_BARS_CAPTURED: 1}
    assert engine.not_evaluated_summary(list(gaps.values()))["by_reason"] == {engine.NO_OPTION_BARS_CAPTURED: 1}


def test_an_option_capture_that_started_late_is_listed():
    def row(symbol, to):
        return {"layer": "REAL_OPTION", "symbol": symbol, "reason_code": engine.BEFORE_LAYER_DATA, "sessions": 5,
                "from": "2018-01-01", "to": to}
    summary = engine.not_evaluated_summary([row("NIFTY", "2026-08-31"), row("LATE", "2026-10-30"), row("ON", "2026-09-20")])
    assert summary["before_layer_data"]["REAL_OPTION"]["late_start"] == [{"symbol": "LATE", "data_from_after": "2026-10-30"}]


def test_the_run_report_reconciles_the_totals():
    """Review S4: old total = new total + the counts kept apart; the owner log and the detail file say each once."""
    from backtest.core import run_report
    rows = [{"layer": "REAL_OPTION", "symbol": "T", "reason_code": code, "reason": "", "sessions": n,
             "from": "2017-01-02", "to": to, "status": "NOT_EVALUATED"}
            for code, n, to in ((engine.BEFORE_LAYER_DATA, 456, "2026-10-02"), (engine.BEFORE_HISTORY_FROM, 62, "2017-12-29"),
                                (engine.NO_POINT_IN_TIME_CATALOGUE, 7, "2026-10-09"))]
    summary = engine.not_evaluated_summary(rows)
    apart = run_report.apart_counts(summary)
    assert summary["symbol_sessions"] + sum(apart.values()) == 456 + 62 + 7
    assert "456 before recorded option prices start" in run_report.not_tested_line(summary)
    lines = run_report.not_tested_lines(summary)
    assert any("before the first day any backtest tests: 62" in line for line in lines)
    detail = run_report.apart_line(summary)
    assert "before_layer_data REAL_OPTION 456" in detail and "before_history_from REAL_OPTION 62" in detail


def test_history_gaps_is_a_fetch_only_input_of_the_backtest_version():
    from backtest.core import gate_store
    assert "shared/contracts/history_gaps.py" in gate_store.NOT_RESULT_INPUTS
    assert "shared/contracts/history_gaps.py" not in gate_store.IMPLEMENTATION_FILES


# ---- the night fetch: the backfill lane (exited F&O stocks, day-series holes) runs after the regular kinds

def test_the_fetch_universe_fo_exited_asks_for_the_exited_f_and_o_stocks(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(data, "exited_fo_stocks", lambda cache, monthly, first: calls.append((monthly, first)) or ["GONE"])
    config = {"history_from": "2018-01-01", "fetch": {"universes": {"day": ["fo"]}},
              "engine": {"modelled": {"fo_membership": {"monthly_list": {"file": "x.json", "until": "2026-10-13"}}}}}
    assert data.kind_symbols(tmp_path, config, "day", ["NIFTY"]) == [("NIFTY", "NIFTY")]
    assert data.kind_symbols(tmp_path, config, "day", ["NIFTY"], sources=["fo_exited"]) == [("GONE", "GONE")]
    assert calls == [({"file": "x.json", "until": "2026-10-13"}, date(2018, 1, 1))]


def test_the_backtest_yaml_puts_the_exited_stocks_in_the_backfill_lane_only():
    from backtest.core import load_config
    fetch = load_config()["fetch"]
    assert all("fo_exited" not in v for v in fetch["universes"].values())
    lane = fetch["backfill"]
    assert lane["enabled"] and lane["holes"] and lane["budget_minutes"] > 0
    assert all("fo_exited" in lane["universes"][k] for k in ("day", "5minute", "minute"))


class _LaneMarket:
    """market-data in small: every NSE symbol listed, one day candle per request; requests recorded in order."""

    def __init__(self, symbols):
        self.symbols, self.asked = symbols, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        if url.endswith("/api/market/instruments/NSE"):
            return _Answer({"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": str(100 + i), "tradingsymbol": s, "segment": "NSE"} for i, s in enumerate(self.symbols)]})
        if "/api/market/instruments/" in url:
            return _Answer({"provider": "KITE", "exchange": url.rsplit("/", 1)[-1], "instruments": []})
        token = url.split("/historical/")[1].split("/")[0]
        self.asked.append(token)
        end = datetime.strptime(params["to"], "%Y-%m-%d %H:%M:%S")
        return _Answer({"provider": "KITE", "candles": [[f"{end.date()}T00:00:00+0530", 1, 2, 0.5, 1.5, 10]]})


class _Answer:
    def __init__(self, body):
        self.status_code, self._body, self.headers = 200, body, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        return None


def _lane_config(budget_minutes: float = 15) -> dict:
    import copy
    from backtest.core import load_config
    config = copy.deepcopy(load_config())
    config["data"]["storage"] = "gzip_yearly"
    config["fetch"].update({"rate_limit_per_second": 1000, "order": ["day", "options"], "retries": 0,
                            "universes": {"day": ["fo"]}, "intervals": {"day": {"days": 30, "chunk_days": 100}}})
    config["fetch"]["options"] = {**(config["fetch"].get("options") or {}), "enabled": True, "days": 2, "chunk_days": 55,
                                  "interval": "minute"}
    config["fetch"]["backfill"] = {"enabled": True, "budget_minutes": budget_minutes, "holes": True,
                                   "universes": {"day": ["fo_exited"]}}
    return config


def _lane_root(tmp_path: Path) -> Path:
    rows = [{"tradingsymbol": "AAA26NOV100CE", "instrument_token": 7, "name": "AAA", "expiry": "2026-11-24",
             "strike": 100.0, "option_type": "CE", "lot_size": 50}]
    (tmp_path / "catalogue").mkdir(parents=True)
    (tmp_path / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    return tmp_path


def test_option_contracts_are_fetched_before_any_backfill_request_whatever_its_size(tmp_path, monkeypatch):
    """Review B1: old code put the exited stocks inside the regular day / 5-minute / minute kinds, before options, so a
    big backfill could spend the night's budget and a contract expiring that day was never fetched."""
    import asyncio
    exited = [f"EX{i}" for i in range(60)]
    monkeypatch.setattr(data, "exited_fo_stocks", lambda cache, monthly, first: exited)
    contract = Contract("AAA26NOV100CE", 7, "AAA", date(2026, 11, 24), 100.0, "CE", 50)
    monkeypatch.setattr(data, "option_jobs", lambda *a, **k: [contract])
    market = _LaneMarket(["AAA"] + exited)
    night = datetime(2026, 11, 13, 1, 30, tzinfo=IST)
    result = asyncio.run(data.fetch(_lane_config(), _lane_root(tmp_path), now=lambda: night,
                                    client_factory=lambda: market))
    assert result["status"] == "COMPLETE" and result["written"]["options"] == 1
    first_backfill = min(i for i, token in enumerate(market.asked) if int(token) >= 101)
    assert market.asked.index("7") < first_backfill                            # the option contract came first
    assert result["backfill"]["status"] == "COMPLETE" and result["backfill"]["written"]["day"] == 60


def test_a_regular_pass_stopped_by_its_budget_never_reaches_the_backfill(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setattr(data, "exited_fo_stocks", lambda cache, monthly, first: ["EX0"])
    monkeypatch.setattr(data, "option_jobs", lambda *a, **k: [Contract("AAA26NOV100CE", 7, "AAA", date(2026, 11, 24),
                                                                        100.0, "CE", 50)])
    real_wait = data.Pacer.wait

    async def budget_after_two(self):
        if self.requests >= 2:
            raise data.BlackoutReached("max_runtime_minutes reached")
        await real_wait(self)

    monkeypatch.setattr(data.Pacer, "wait", budget_after_two)
    market = _LaneMarket(["AAA", "EX0"])
    night = datetime(2026, 11, 13, 1, 30, tzinfo=IST)
    result = asyncio.run(data.fetch(_lane_config(), _lane_root(tmp_path), now=lambda: night,
                                    client_factory=lambda: market))
    assert result["status"] == "STOPPED" and "backfill" not in result
    assert "101" not in market.asked                                             # EX0 never asked


def test_the_backfill_lane_stops_at_its_own_budget_and_the_night_stays_complete(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setattr(data, "exited_fo_stocks", lambda cache, monthly, first: ["EX0", "EX1"])
    monkeypatch.setattr(data, "option_jobs", lambda *a, **k: [])
    market = _LaneMarket(["AAA", "EX0", "EX1"])
    night = datetime(2026, 11, 13, 1, 30, tzinfo=IST)
    result = asyncio.run(data.fetch(_lane_config(budget_minutes=0), _lane_root(tmp_path), now=lambda: night,
                                    client_factory=lambda: market))
    assert result["status"] == "COMPLETE" and result["backfill"]["status"] == "STOPPED"
    assert "101" not in market.asked and "102" not in market.asked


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
    assert [(r["file"], r["url"], r["status"]) for r in rows] == [(*cm.file_url(days[0]), "FETCHED"),
                                                                  (*cm.file_url(days[1]), "NO_FILE")]
    assert rows[0]["retrieved"] and rows[0]["sha256"] and rows[0]["bytes"] == len(b"PK\x03\x04 cm file")
    assert (inbox / "cm05FEB2018bhav.csv.zip").read_bytes() == b"PK held"
    assert not list(inbox.glob("*.part"))


def test_the_cm_fetch_stops_at_the_first_refusal(tmp_path):
    result = fb.fetch(date(2018, 2, 1), date(2018, 2, 2), tmp_path, get=lambda url: (429, b""), sleep=lambda s: None,
                      may_be_session=lambda d: True, now=datetime(2026, 11, 15, 21, 0, tzinfo=IST), name_url=cm.file_url)
    assert result["status"] == "STOPPED" and "429" in result["reason"]


def test_a_wrong_url_pattern_stops_after_five_days_without_a_file(tmp_path):
    """Review S6: old code walked the whole span (about 1,950 requests) on a pattern that answers 404 every day."""
    asked = []
    result = fb.fetch(date(2018, 2, 1), date(2018, 3, 31), tmp_path, get=lambda url: asked.append(url) or (404, b""),
                      sleep=lambda s: None, may_be_session=lambda d: True, now=datetime(2026, 11, 15, 21, 0, tzinfo=IST),
                      name_url=cm.file_url, max_missing_in_row=cm.MAX_MISSING_IN_ROW)
    assert result["status"] == "STOPPED" and len(asked) == cm.MAX_MISSING_IN_ROW


def test_the_cm_fetch_asks_one_known_session_first_and_stops_when_it_has_no_file(tmp_path):
    asked = []
    off_market = datetime(2026, 11, 15, 21, 0, tzinfo=IST)
    code = cm.fetch_main(["--from", "2018-02-01", "--to", "2018-02-28", "--dir", str(tmp_path)],
                         get=lambda url: asked.append(url) or (404, b""), sleep=lambda s: None, now=off_market)
    assert code == 1 and asked == [cm.file_url(date(2018, 2, 1))[1]]          # one request, then stop
    good = []
    code = cm.fetch_main(["--from", "2018-02-01", "--to", "2018-02-02", "--dir", str(tmp_path / "ok")],
                         get=lambda url: good.append(url) or (200, b"PK\x03\x04"), sleep=lambda s: None, now=off_market)
    assert code == 0 and len(good) == 2 and (tmp_path / "ok" / "cm02FEB2018bhav.csv.zip").is_file()


def test_a_file_never_appears_without_its_provenance_row(tmp_path, monkeypatch):
    import os

    class Stopped(Exception):
        pass

    def stopped(src, dst):   # the process stops between the row and the file
        raise Stopped()

    monkeypatch.setattr(os, "link", stopped)
    manifest = tmp_path / cm.MANIFEST
    try:
        fb._write_new_noted(tmp_path / "cm01FEB2018bhav.csv.zip", b"PK body", manifest, "https://x")
    except Stopped:
        pass
    assert not (tmp_path / "cm01FEB2018bhav.csv.zip").exists() and not list(tmp_path.glob("*.part"))
    assert json.loads(manifest.read_text(encoding="utf-8"))["file"] == "cm01FEB2018bhav.csv.zip"


def test_a_drive_without_hard_links_still_gets_the_file(tmp_path, monkeypatch):
    """Second review: an exFAT E: drive refuses os.link; old code crashed the fetch."""
    import os

    def no_hard_links(src, dst):
        raise PermissionError("hard links are not supported")

    monkeypatch.setattr(os, "link", no_hard_links)
    path = tmp_path / "cm01FEB2018bhav.csv.zip"
    assert fb._write_new_noted(path, b"PK body", tmp_path / cm.MANIFEST, "https://x") is True
    assert path.read_bytes() == b"PK body" and not list(tmp_path.glob("*.part"))
    assert fb._write_new_noted(path, b"PK other", tmp_path / cm.MANIFEST, "https://x") is False   # never replaced


def test_the_universe_build_refuses_a_session_gap_the_fetch_did_not_answer(tmp_path):
    for name in ("cm01FEB2018bhav.csv.zip", "cm05FEB2018bhav.csv.zip"):
        (tmp_path / name).write_bytes(b"PK")
    between = lambda a, b: [date(2018, 2, 1), date(2018, 2, 2), date(2018, 2, 5)]   # noqa: E731
    files = sorted(tmp_path.glob("*.zip"))
    assert cm.file_gaps(tmp_path, files, between) == ["2018-02-02"]           # old code: bridged silently
    fb._note(tmp_path / cm.MANIFEST, {"file": "cm02FEB2018bhav.csv.zip", "url": "u", "status": "NO_FILE"})
    assert cm.file_gaps(tmp_path, files, between) == []                       # NSE said: no file that day


def test_the_fetch_and_the_build_share_one_default_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("MM_CM_BHAVCOPY_INBOX", str(tmp_path / "inbox"))
    assert cm.cm_inbox() == tmp_path / "inbox"
    monkeypatch.delenv("MM_CM_BHAVCOPY_INBOX")
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "root"))
    assert cm.cm_inbox({"engine": {"equity": {"point_in_time_universe": {"bhavcopy_dir": "cm_bhavcopy"}}}}) == \
        tmp_path / "root" / "cm_bhavcopy"


def test_the_build_lists_the_no_file_days_that_fall_on_sessions(tmp_path):
    """Second review: a 404 on a verified session (a transient, or a holiday the calendar missed) must be visible."""
    for name in ("cm01FEB2018bhav.csv.zip", "cm05FEB2018bhav.csv.zip"):
        (tmp_path / name).write_bytes(b"PK")
    fb._note(tmp_path / cm.MANIFEST, {"file": "cm02FEB2018bhav.csv.zip", "url": "u", "status": "NO_FILE"})
    fb._note(tmp_path / cm.MANIFEST, {"file": "cm03FEB2018bhav.csv.zip", "url": "u", "status": "NO_FILE"})   # a Saturday
    between = lambda a, b: [date(2018, 2, 1), date(2018, 2, 2), date(2018, 2, 5)]   # noqa: E731
    assert cm.no_file_sessions(tmp_path, sorted(tmp_path.glob("*.zip")), between) == ["2018-02-02"]


def test_fetch_only_backfill_is_accepted_and_reaches_the_fetch(tmp_path, monkeypatch):
    from backtest.core import cli
    seen = {}

    async def fake_fetch(config, root, symbols, only, **kw):
        seen["only"] = only
        return {"status": "COMPLETE", "requests": 0}

    monkeypatch.setattr(data, "fetch", fake_fetch)
    monkeypatch.setattr(cli, "_root", lambda config: tmp_path)
    monkeypatch.setattr(cli, "_report_fetch", lambda summary, config, args: 0)
    import shared.observability.client as client
    monkeypatch.setattr(client, "configure", lambda name: SimpleNamespace(close=lambda: None))
    assert cli.main(["fetch", "--only", "backfill"]) == 0                      # old code: argparse refused it
    assert seen["only"] == ["backfill"]


def test_the_fetch_result_always_says_what_the_backfill_lane_did():
    from backtest.core import run_report
    assert run_report.backfill_line(None) == "backfill: not reached (the regular fetch did not finish)"
    assert run_report.backfill_line({"status": "COMPLETE", "requests": 12}) == "backfill: COMPLETE, 12 requests"
    assert run_report.backfill_line({"status": "STOPPED", "requests": 1}).startswith("backfill: STOPPED at its budget")
    assert run_report.backfill_line({"status": "OFF"}) == "backfill: off"


def test_the_fetch_job_result_carries_the_backfill_line(tmp_path, monkeypatch):
    from argparse import Namespace

    from backtest.core import cli
    from shared.contracts import batch_result as job_result
    out = tmp_path / "result.json"
    monkeypatch.setenv(job_result.ENV, str(out))
    monkeypatch.setattr(data, "plan", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no plan in this test")))
    monkeypatch.setattr(cli, "_root", lambda config: tmp_path)
    args = Namespace(session=None, symbols=None, only=None, budget_minutes=None, since=None)
    summary = {"status": "COMPLETE", "requests": 3, "backfill": {"status": "STOPPED", "requests": 7}}
    assert cli._report_fetch(summary, {"fetch": {}}, args) == 0
    assert "backfill: STOPPED at its budget (continues next night), 7 requests" in job_result.read(out)["detail"]


def test_the_plan_counts_the_backfill_lane_on_its_own_budget():
    from backtest.core import cli
    plan = {"rate_limit_per_second": 2.0, "backfill_budget_minutes": 15.0, "rows": [
        {"kind": "day", "symbols": 10, "already_complete": 10, "requests": 0},
        {"kind": "backfill 5minute", "lane": "backfill", "symbols": 99, "already_complete": 0, "requests": 3861}]}
    got = cli.backfill_progress(plan, 75)
    assert got["series_total"] == 109 and got["requests_remaining"] == 0
    assert got["lane_requests_remaining"] == 3861 and got["lane_nights_remaining"] == 3   # 1,800 reads a night
    assert "backfill lane 3,861 requests left, 3 night(s)" in got["line"]


def test_the_detail_file_says_the_totals_reconcile_per_layer_and_reason():
    from backtest.core import run_report
    line = run_report.apart_line({"before_layer_data": {}, "before_history_from": {}})
    assert "per layer and per reason, not on the grand total" in line and "NO_OPTION_BARS_CAPTURED" in line
