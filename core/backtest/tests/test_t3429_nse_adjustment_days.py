"""T-3429: detected split / bonus days of the continuous futures checked against NSE's F&O bhavcopy record (SIMULATED files
and bars; the committed record is read only by the last test)."""
import io
import zipfile
from datetime import date

from backtest.core import continuous, nse_adjustments as nse
from backtest.tools import fo_adjustment_days as fad
from test_t3411_continuous_futures_study import bars, weekdays

LEGACY = "INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP,\n"


def legacy_file(folder, day: date, strikes: dict[str, list[float]]):
    tag = day.strftime("%d-%b-%Y").upper()
    rows = [LEGACY]
    for sym, ladder in strikes.items():
        rows.append(f"FUTSTK,{sym},28-Feb-2019,0,XX,1,1,1,1,1,5,1,10,0,{tag},\n")
        rows += [f"OPTSTK,{sym},28-Feb-2019,{k},CE,1,1,1,1,1,0,0,0,0,{tag},\n" for k in ladder]
    rows.append(f"OPTIDX,NIFTY,28-Feb-2019,10000,CE,1,1,1,1,1,0,0,0,0,{tag},\n")
    path = folder / f"fo{day:%d}{day.strftime('%b').upper()}{day:%Y}bhav.csv.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(path.name[:-4], "".join(rows))
    return path


def test_a_replaced_strike_ladder_is_an_adjustment_day_and_a_normal_day_is_not():
    prev = {"ABC": {"E": {100.0, 110.0, 120.0, 130.0}}, "DEF": {"E": {50.0, 55.0, 60.0, 65.0}}}
    cur = {"ABC": {"E": {50.0, 55.0, 60.0, 65.0}}, "DEF": {"E": {50.0, 55.0, 60.0, 65.0, 70.0}}}
    out = fad.compare(prev, cur)
    assert out["ABC"]["overlap"] == 0 and out["ABC"]["factor_estimate"] == 2.0     # a 1:1 bonus halves every strike
    assert out["DEF"]["overlap"] == 1.0                                             # a new strike added, none replaced


def test_build_reads_nse_files_into_days_and_spans(tmp_path):
    ladder = [100.0, 110.0, 120.0, 130.0]
    files = [legacy_file(tmp_path, date(2019, 2, 1), {"ABC": ladder, "DEF": ladder}),
             legacy_file(tmp_path, date(2019, 2, 4), {"ABC": [k / 2 for k in ladder], "DEF": ladder}),
             legacy_file(tmp_path, date(2019, 2, 5), {"ABC": [k / 2 for k in ladder]})]
    rec = fad.build(files)
    assert list(rec["days"]) == ["ABC"] and rec["days"]["ABC"][0]["day"] == "2019-02-04"
    assert rec["days"]["ABC"][0]["source"].endswith("fo04FEB2019bhav.csv.zip")
    assert rec["spans"] == {"ABC": [["2019-02-01", "2019-02-05"]], "DEF": [["2019-02-01", "2019-02-04"]]}
    assert "NIFTY" not in rec["spans"] and rec["inbox"] == {"first": "2019-02-01", "last": "2019-02-05", "files": 3}


RECORD = {"days": {"ABC": [{"day": "2019-02-04"}]}, "spans": {"ABC": [["2019-01-01", "2019-12-31"]]}}


def test_verdicts():
    assert nse.verdict("ABC", date(2019, 2, 4), RECORD) == nse.CONFIRMED
    assert nse.verdict("ABC", date(2019, 6, 3), RECORD) == nse.NOT_A_CORPORATE_ACTION
    assert nse.verdict("ABC", date(2019, 1, 1), RECORD) == nse.UNKNOWN          # no session before it in the record
    assert nse.verdict("ABC", date(2017, 9, 7), RECORD) == nse.UNKNOWN          # before the inbox
    assert nse.verdict("NIFTY", date(2019, 6, 3), RECORD) == nse.UNKNOWN


def test_adjust_skips_a_step_nse_did_not_adjust_and_keeps_a_confirmed_one(monkeypatch):
    from backtest.core import load_config
    model = load_config()["engine"]["modelled"]
    days = weekdays(date(2019, 5, 1), 40)
    spot = [100.0] * 40
    fut = [100.5] * 20 + [50.25] * 20                      # an unadjusted 1:1 halving in the futures bars only
    step_day = days[20]
    monkeypatch.setattr(nse, "load", lambda path=None: RECORD)
    noise = continuous.adjust("ABC", bars(days, fut), bars(days, spot), model)["adjustment"]
    assert noise["corporate_actions"] == [] and noise["corporate_action_checks"] == [
        {"day": step_day.isoformat(), "verdict": nse.NOT_A_CORPORATE_ACTION}]
    confirmed = {"days": {"ABC": [{"day": step_day.isoformat()}]}, "spans": RECORD["spans"]}
    monkeypatch.setattr(nse, "load", lambda path=None: confirmed)
    kept = continuous.adjust("ABC", bars(days, fut), bars(days, spot), model)["adjustment"]
    assert [a["day"] for a in kept["corporate_actions"]] == [step_day.isoformat()]
    assert kept["corporate_action_checks"][0]["verdict"] == nse.CONFIRMED


def test_the_committed_record_cites_nse_and_covers_the_inbox():
    rec = nse.load()
    assert rec["inbox"]["first"] <= "2018-01-01" and rec["sources"]["LEGACY"]["url"].startswith("https://nsearchives.nseindia.com/")
    assert all(r["source"].startswith("https://nsearchives.nseindia.com/") for rows in rec["days"].values() for r in rows)
    assert nse.verdict("HCLTECH", date(2019, 12, 5), rec) == nse.CONFIRMED                 # NSE 1:1 bonus ex-date
    assert nse.verdict("RELIANCE", date(2024, 10, 28), rec) == nse.CONFIRMED               # NSE 1:1 bonus ex-date
    assert nse.verdict("YESBANK", date(2020, 3, 6), rec) == nse.NOT_A_CORPORATE_ACTION     # crash, no NSE adjustment
    assert nse.verdict("RELIANCE", date(2017, 9, 7), rec) == nse.UNKNOWN                   # before the inbox (2018)
