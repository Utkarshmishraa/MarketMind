"""T-3607: a CURRENT F&O member is replayed by the MODELLED layer on the lot NSE printed for each contract on or before
the session (fo_lots.json), as an exited one is (T-3127); today's catalogue lot only where no file printed one (before
8 Jul 2024), labelled CURRENT_CATALOGUE. Also the NIFTYFPI launch date from NSE/FAOP/75239 and the list file's label.
Synthetic files, fixed dates; no market data, no Kite, no orders."""
from __future__ import annotations

import json
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest.core import data, engine, load_config
from backtest.tests.test_t2756_monthly_list_and_stored_universe import list_without_history
from backtest.tools import fo_monthly_list as tool
from shared.contracts.session_date import IST

JUL, AUG = date(2024, 7, 25), date(2024, 8, 29)


def _udiff(folder: Path, day: str, rows: list[tuple[str, str, int]]) -> None:
    """rows: (symbol, expiry, lot) as stock-future rows of one UDiFF file."""
    lines = ["TradDt,FinInstrmTp,TckrSymb,XpryDt,StrkPric,OptnTp,NewBrdLotQty", f"{day},IDO,NIFTY,{day},24000,CE,25"]
    lines += [f"{day},STF,{sym},{exp},,,{lot}" for sym, exp, lot in rows]
    path = folder / f"BhavCopy_NSE_FO_0_0_0_{day.replace('-', '')}_F_0000.csv.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(path.name[:-4], "\n".join(lines) + "\n")


@pytest.fixture
def files(tmp_path, monkeypatch):
    """STAYS: on the lists from 1 Jul 2024; its Jul contract printed lot 400 from 8 Jul, revised to 450 on 10 Jul.
    Today's catalogue lot is 999."""
    inbox, lots_dir = tmp_path / "inbox", tmp_path / "lots"
    inbox.mkdir()
    lots_dir.mkdir()
    _udiff(inbox, "2024-07-01", [("STAYS", "2024-07-25", 1)])
    _udiff(lots_dir, "2024-07-08", [("STAYS", "2024-07-25", 400)])
    _udiff(lots_dir, "2024-07-10", [("STAYS", "2024-07-25", 450), ("STAYS", "2024-08-29", 450)])
    listed, lots = tmp_path / "fo_list_monthly.json", tmp_path / "fo_lots.json"
    assert tool.main(["--dir", str(inbox), "--out", str(listed)]) == 0
    list_without_history(listed)   # T-3455: the dated-list path (these sparse files bracket every change in the history)
    assert tool.main(["--dir", str(lots_dir), "--lots", str(lots)]) == 0
    monkeypatch.setattr(data, "_FO_LISTS", {})
    monkeypatch.setattr(data, "_FO_LOTS", {})
    return listed, lots


def test_session_lot_dates_a_current_members_lot_and_labels_todays_lot_where_none_was_printed(files):
    lots = data.fo_lots({"file": str(files[1])})
    model = {"lot_sizes": {"NIFTY": [{"from_expiry": "2024-05-02", "lot": 25, "status": "VALIDATED"}]}}
    assert engine.session_lot("STAYS", date(2024, 7, 9), JUL, model, 999, lots) == (400, data.LOT_EXACT)
    assert engine.session_lot("STAYS", date(2024, 7, 10), JUL, model, 999, lots) == (450, data.LOT_EXACT)
    assert engine.session_lot("STAYS", date(2024, 7, 9), AUG, model, 999, lots) == (400, data.LOT_NEAREST)
    assert engine.session_lot("STAYS", date(2024, 7, 5), JUL, model, 999, lots) == (999, engine.CURRENT_LOT)   # before 8 Jul
    assert engine.session_lot("STAYS", date(2024, 7, 9), JUL, model, 999, None) == (999, engine.CURRENT_LOT)   # no file
    assert engine.session_lot("GONE", date(2024, 7, 5), JUL, model, None, lots) is None   # exited, no lot: never today's
    assert engine.session_lot("NIFTY", date(2024, 7, 9), JUL, model, 75, lots) == (25, "DATED_LOT")   # an index's own row


def _bars(day: date) -> list:
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [engine.Bar(t0 + timedelta(minutes=5 * i), 100, 101, 99, 100, 10) for i in range(3)]


def test_a_current_member_replays_on_the_lot_printed_by_each_session_not_todays(files, monkeypatch):
    held = [date(2024, 7, 3), date(2024, 7, 9), date(2024, 7, 11)]
    bars = [b for d in held for b in _bars(d)]
    daily = [engine.Bar(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST), 100, 101, 99, 100, 0)
             for d in [date(2024, 5, 1) + timedelta(days=k) for k in range(72)]]

    class Cache:   # STAYS is in today's catalogue (lot 999), no point-in-time snapshot
        def bars(self, interval, symbol):
            return bars if interval == "5minute" else []

        def daily(self, symbol):
            return daily

        def contracts(self, as_of=None):
            return {} if as_of is not None else {"STAYS": [SimpleNamespace(lot_size=999)]}

    chains: list = []

    def contracts(underlying, session, spot, step, model, lot_of, tick=None):   # T-4125: the contract tick
        chains.append((session, lot_of(JUL)))
        return []

    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, rows: [SimpleNamespace(session=b.session, atr=1) for b in rows])
    monkeypatch.setattr(engine, "previous_held", lambda a, b: True)
    monkeypatch.setattr(engine, "modelled_iv", lambda *a: (0.2, "test"))
    monkeypatch.setattr(engine, "iv_inputs", lambda ctx, s: ([], []))
    monkeypatch.setattr(engine, "strike_step", lambda *a: (5.0, "test"))
    monkeypatch.setattr(engine, "trial_day_ideas", lambda *a: [])
    monkeypatch.setattr(engine, "modelled_contracts", contracts)
    monkeypatch.setattr(engine.ema44, "signals_by_session", lambda *a: {})
    spec = {"missing_history": "exclude", "monthly_list": {"file": str(files[0]), "until": "2024-07-31"},
            "lots": {"file": str(files[1])}}
    ctx = SimpleNamespace(cache=Cache(), model={"fo_membership": spec}, config={}, families=set(), horizon=1,
                          costs={}, labelling={}, lots=1, rate=0.065, params={}, history_from=date(2018, 1, 1))
    assert engine.modelled_trades(ctx, "STAYS", "5minute", lambda _: None, not_evaluated={}) == []
    # old code: lot_of was None for a stock in today's catalogue (today's lot 999 on every session)
    assert chains == [(date(2024, 7, 3), (999, engine.CURRENT_LOT)), (date(2024, 7, 9), (400, data.LOT_EXACT)),
                      (date(2024, 7, 11), (450, data.LOT_EXACT))]


def test_niftyfpi_is_an_fo_member_from_its_nse_launch_date():
    spec = engine.modelled_settings(load_config())["fo_membership"]
    row = spec["index_since"]["NIFTYFPI"]
    assert row["from"] == "2026-08-12" and row["status"] == "VALIDATED"
    assert row["source"]["url"] == "https://nsearchives.nseindia.com/content/circulars/FAOP75239.pdf"
    ctx = SimpleNamespace(model={"fo_membership": spec})
    assert engine.fo_member(ctx, "NIFTYFPI", date(2026, 8, 11)) == (False, engine.FO_INDEX)
    assert engine.fo_member(ctx, "NIFTYFPI", date(2026, 8, 12)) == (True, engine.FO_INDEX)


def test_the_committed_list_label_says_exited_and_current_members_are_replayed_on_dated_lots():
    committed = json.loads(Path(tool.DEFAULT_OUT).read_text(encoding="utf-8"))
    assert "is not replayed" not in tool.LABEL and committed["label"] == tool.LABEL
    assert "fo_lots.json" in committed["label"] and "CURRENT_CATALOGUE" in committed["label"]
