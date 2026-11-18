"""T-3127: a stock that has left today's NFO catalogue is replayed by the MODELLED layer on the lots NSE printed for its
contracts (UDiFF F&O bhavcopy NewBrdLotQty, backtest/data/fo_lots.json), never on today's lot; a session with no lot
printed yet is LOT_NOT_KNOWN and a member session without bars FO_MEMBER_NO_BARS (never made-up bars). Synthetic files,
fixed dates; no market data, no Kite, no orders."""
from __future__ import annotations

import json
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest.core import data, engine
from backtest.tests.test_t2756_monthly_list_and_stored_universe import list_without_history
from backtest.tools import fo_monthly_list as tool
from shared.contracts.session_date import IST

LOT_COLUMNS = ["TradDt", "FinInstrmTp", "TckrSymb", "XpryDt", "StrkPric", "OptnTp", "NewBrdLotQty"]


def _udiff(folder: Path, day: str, rows: list[tuple[str, str, str, int]]) -> Path:
    """rows: (instrument STF/STO, symbol, expiry, lot)."""
    lines = [",".join(LOT_COLUMNS), f"{day},IDO,NIFTY,{day},24000,CE,25"]
    lines += [f"{day},{inst},{sym},{exp},{'' if inst == 'STF' else 100},{'' if inst == 'STF' else 'CE'},{lot}"
              for inst, sym, exp, lot in rows]
    path = folder / f"BhavCopy_NSE_FO_0_0_0_{day.replace('-', '')}_F_0000.csv.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(path.name[:-4], "\n".join(lines) + "\n")
    return path


def _legacy(folder: Path) -> Path:
    path = folder / "fo05JUL2024bhav.csv.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("fo05JUL2024bhav.csv", "INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,TIMESTAMP\n"
                                           "FUTSTK,GONE,25-Jul-2024,0,XX,05-Jul-2024\n")
    return path


@pytest.fixture
def files(tmp_path, monkeypatch):
    """GONE: on the lists 1-12 Jul 2024, out from 15 Jul; its Jul contract printed lot 500 from 8 Jul, revised to 600
    on 10 Jul; its Aug contract lot 600 from 10 Jul."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    _legacy(inbox)
    _udiff(inbox, "2024-07-01", [("STF", "GONE", "2024-07-25", 1), ("STF", "STAYS", "2024-07-25", 10)])
    _udiff(inbox, "2024-07-15", [("STF", "STAYS", "2024-07-25", 10)])
    lots_dir = tmp_path / "lots"
    lots_dir.mkdir()
    _legacy(lots_dir)
    _udiff(lots_dir, "2024-07-08", [("STF", "GONE", "2024-07-25", 500), ("STO", "GONE", "2024-07-25", 500)])
    _udiff(lots_dir, "2024-07-10", [("STF", "GONE", "2024-07-25", 600), ("STF", "GONE", "2024-08-29", 600)])
    listed, lots = tmp_path / "fo_list_monthly.json", tmp_path / "fo_lots.json"
    assert tool.main(["--dir", str(inbox), "--out", str(listed)]) == 0
    list_without_history(listed)   # T-3455: the dated-list path (these sparse files bracket every change in the history)
    assert tool.main(["--dir", str(lots_dir), "--lots", str(lots)]) == 0
    monkeypatch.setattr(data, "_FO_LISTS", {})
    monkeypatch.setattr(data, "_FO_LOTS", {})
    return listed, lots


def _spec(listed: Path, lots: Path | None) -> dict:
    spec = {"missing_history": "exclude", "monthly_list": {"file": str(listed), "until": "2024-07-31"}}
    if lots is not None:
        spec["lots"] = {"file": str(lots)}
    return spec


# ---- the lots file

def test_the_tool_keeps_each_contracts_printed_lot_and_its_revisions_from_udiff_files_only(files):
    payload = json.loads(files[1].read_text(encoding="utf-8"))
    assert payload["basis"] == data.LOT_EXACT and payload["first"] == "2024-07-08" and payload["files"] == 2   # legacy skipped
    assert payload["lots"]["GONE"] == [["2024-07-25", "2024-07-08", 500], ["2024-07-25", "2024-07-10", 600],
                                       ["2024-08-29", "2024-07-10", 600]]
    assert "nseindia.com" in payload["source"]["url"] and payload["source"]["retrieved"]


def test_one_contract_printed_with_two_lots_refuses_the_file(tmp_path):
    _udiff(tmp_path, "2024-07-08", [("STF", "GONE", "2024-07-25", 500), ("STO", "GONE", "2024-07-25", 550)])
    with pytest.raises(ValueError, match="two lots"):
        tool.build_lots(sorted(tmp_path.glob("*.zip")))


def test_a_lot_is_point_in_time_and_never_before_the_first_file(files):
    lots = data.fo_lots({"file": str(files[1])})
    jul, aug = date(2024, 7, 25), date(2024, 8, 29)
    assert lots.lot("GONE", date(2024, 7, 5), jul) is None                    # before the first UDiFF file
    assert lots.lot("GONE", date(2024, 7, 9), jul) == (500, data.LOT_EXACT)   # the 10 Jul revision is not read yet
    assert lots.lot("GONE", date(2024, 7, 10), jul) == (600, data.LOT_EXACT)
    assert lots.lot("GONE", date(2024, 7, 9), aug) == (500, data.LOT_NEAREST)  # Aug not listed on 9 Jul: nearest live
    assert lots.lot("GONE", date(2024, 7, 26), jul) == (600, data.LOT_NEAREST)  # Jul expired; Aug still live
    assert lots.lot("GONE", date(2024, 9, 2), aug) is None                     # nothing live any more
    assert lots.lot("NEVER", date(2024, 7, 9), jul) is None


# ---- the MODELLED replay of an exited stock

def _bars(day: date) -> list:
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [engine.Bar(t0 + timedelta(minutes=5 * i), 100, 101, 99, 100, 10) for i in range(3)]


def test_an_exited_stock_replays_on_its_dated_lots_and_counts_every_other_member_session(files, monkeypatch):
    held = [date(2024, 7, 3), date(2024, 7, 9), date(2024, 7, 11)]
    bars = [b for d in held for b in _bars(d)]
    daily = [engine.Bar(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST), 100, 101, 99, 100, 0)
             for d in [date(2024, 5, 1) + timedelta(days=k) for k in range(72)]]

    class Cache:   # GONE is in no catalogue, today's or a snapshot
        def bars(self, interval, symbol):
            return bars if interval == "5minute" else []

        def daily(self, symbol):
            return daily

        def contracts(self, as_of=None):
            return {}

    chains: list = []

    def contracts(underlying, session, spot, step, model, lot_of, tick=None):   # T-4125: the contract tick
        chains.append((session, lot_of(date(2024, 7, 25))))
        return []

    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, rows: [SimpleNamespace(session=b.session, atr=1) for b in rows])
    monkeypatch.setattr(engine, "previous_held", lambda a, b: True)
    monkeypatch.setattr(engine, "modelled_iv", lambda *a: (0.2, "test"))
    monkeypatch.setattr(engine, "iv_inputs", lambda ctx, s: ([], []))
    monkeypatch.setattr(engine, "strike_step", lambda *a: (5.0, "test"))
    monkeypatch.setattr(engine, "trial_day_ideas", lambda *a: [])
    monkeypatch.setattr(engine, "modelled_contracts", contracts)
    monkeypatch.setattr(engine.ema44, "signals_by_session", lambda *a: {})
    ctx = SimpleNamespace(cache=Cache(), model={"fo_membership": _spec(*files)}, config={}, families=set(), horizon=1,
                          costs={}, labelling={}, lots=1, rate=0.065, params={}, history_from=date(2018, 1, 1))
    sink: dict = {}
    assert engine.modelled_trades(ctx, "GONE", "5minute", lambda _: None, not_evaluated=sink) == []   # old code: raised
    assert chains == [(date(2024, 7, 9), (500, data.LOT_EXACT)), (date(2024, 7, 11), (600, data.LOT_EXACT))]
    rows = {r["reason_code"]: r for r in sink.values()}
    assert rows[engine.LOT_NOT_KNOWN]["sessions"] == 1 and rows[engine.LOT_NOT_KNOWN]["from"] == "2024-07-03"
    no_bars = rows[engine.FO_MEMBER_NO_BARS]   # the 10 member sessions 1-12 Jul less the 3 with bars
    assert no_bars["sessions"] == 7 and (no_bars["from"], no_bars["to"]) == ("2024-07-01", "2024-07-12")
    assert "FO_MEMBER_NOT_REPLAYED" not in {r["reason_code"] for r in sink.values()}


class _Files:
    """A cache whose only files are GONE's daily and 5-minute bars; today's catalogue holds STAYS."""

    def __init__(self, tmp_path: Path, daily: bool = True) -> None:
        self.real = tmp_path / "bars.json"
        self.real.write_text("[]", encoding="utf-8")
        self.has_daily = daily

    def contracts(self, as_of=None):
        return {} if as_of is not None else {"STAYS": []}

    def _paths(self, kind, symbol):
        held = symbol == "GONE" and (kind == "5minute" or (kind == "day" and self.has_daily))
        return [self.real if held else self.real.with_name("missing.json")]


def test_the_run_replays_exited_members_with_bars_and_counts_the_rest_under_their_reason(files, tmp_path):
    ctx = SimpleNamespace(cache=_Files(tmp_path), model={"fo_membership": _spec(*files)}, history_from=date(2018, 1, 1))
    assert engine.exited_fo_members(ctx) == ["GONE"]
    assert engine.replayable_exited(ctx, ["5minute"]) == ["GONE"]
    assert engine.replayable_exited(ctx, ["minute"]) == []
    gaps: dict = {}
    engine.record_unreplayed_fo_members(ctx, ["STAYS", "GONE"], gaps)
    assert gaps == {}   # replayed: its own unit counts its sessions
    engine.record_unreplayed_fo_members(ctx, ["STAYS"], gaps)
    assert [(r["symbol"], r["reason_code"], r["sessions"]) for r in gaps.values()] == [("GONE", engine.FO_MEMBER_NO_BARS, 10)]


def test_without_a_lots_file_nothing_exited_is_replayed_and_each_stock_says_why(files, tmp_path):
    for daily, reason in ((True, engine.LOT_NOT_KNOWN), (False, engine.FO_MEMBER_NO_BARS)):
        ctx = SimpleNamespace(cache=_Files(tmp_path, daily=daily), model={"fo_membership": _spec(files[0], None)},
                              history_from=date(2018, 1, 1))
        assert engine.replayable_exited(ctx, ["5minute"]) == []
        gaps: dict = {}
        engine.record_unreplayed_fo_members(ctx, ["STAYS"], gaps)
        assert [(r["symbol"], r["reason_code"], r["sessions"]) for r in gaps.values()] == [("GONE", reason, 10)]


def test_the_committed_lots_file_is_configured_and_part_of_the_backtest_version():
    from backtest.core import gate_store, load_config
    spec = engine.modelled_settings(load_config())["fo_membership"]
    lots = data.fo_lots(spec["lots"])
    # T-3806: printed lots from the first UDiFF file, derived ones from the legacy files before it (from history_from on)
    assert lots is not None and lots.first <= date(2018, 1, 1)
    payload = json.loads((Path(engine.__file__).resolve().parents[1] / spec["lots"]["file"]).read_text(encoding="utf-8"))
    assert payload["first"] == "2024-07-08" and payload["derived"]["check"]["differ"] == []
    assert "backtest/data/fo_lots.json" in gate_store.IMPLEMENTATION_FILES   # a rebuilt lots file changes the fingerprint
