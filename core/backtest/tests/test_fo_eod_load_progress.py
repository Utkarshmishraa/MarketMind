"""Owner 14 Nov 2026 ("if batch jobs are running I am seeing no logs"): ``fo_bhavcopy load`` (the fo_eod_load job, a
first full load of 2,196 NSE files) writes a start line and rate-limited progress lines to the jobs log (stderr) while
it loads, not only its JSON result at the end. SIMULATED bhavcopy files; fixed fake clock."""
from __future__ import annotations

from datetime import date, timedelta

from backtest.tools import fo_bhavcopy as fb
from shared.observability.progress import Progress

HEADER = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
          "OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
          "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4")


def inbox(tmp_path, n: int):
    folder = tmp_path / "inbox"
    folder.mkdir()
    for i in range(n):
        day = (date(2025, 10, 1) + timedelta(days=i)).isoformat()
        row = (f"{day},{day},FO,NSE,IDF,1,,NIFTY,,2025-12-30,2025-12-30,,,X,100,100,100,100,100,100,24900,100,7500,75,"
               f"500,1,1,F1,75,,,,,")
        (folder / f"BhavCopy_NSE_FO_0_0_0_{day.replace('-', '')}_F_0000.csv").write_text(f"{HEADER}\n{row}\n",
                                                                                           encoding="utf-8")
    return folder


def test_load_writes_a_start_line_and_progress_lines(tmp_path):
    lines, clock = [], iter(range(0, 10_000, 7))
    progress = Progress("fo_eod load", 6, unit="file", every_n=2, every_s=3600, write=lines.append,
                        clock=lambda: float(next(clock)))
    results = fb.load_folder(inbox(tmp_path, 6), fb.Store(tmp_path / "fo_eod.sqlite3"), progress=progress)
    assert [r["status"] for r in results] == ["LOADED"] * 6
    assert lines[0] == "fo_eod load: start, 6 files, store fo_eod.sqlite3"
    steps = [x for x in lines if x.startswith("fo_eod load: file ")]
    assert [s.split(" (")[0] for s in steps] == ["fo_eod load: file 2 of 6", "fo_eod load: file 4 of 6",
                                                 "fo_eod load: file 6 of 6"]
    assert "(2025-10-02), rows 2, store " in steps[0] and "left" in steps[0]
    assert lines[-1].startswith("fo_eod load: done, 6 files, rows 6, took ")


def test_the_job_command_prints_its_progress_to_stderr(tmp_path, capsys):
    folder = inbox(tmp_path, 3)
    assert fb.main(["load", "--dir", str(folder), "--db", str(tmp_path / "fo.sqlite3")]) == 0
    err = capsys.readouterr().err.splitlines()
    assert err[0] == "fo_eod load: start, 3 files, store fo.sqlite3"
    assert any(x.startswith("fo_eod load: file 3 of 3 (2025-10-03)") for x in err)
    assert err[-1].startswith("fo_eod load: done, 3 files")
