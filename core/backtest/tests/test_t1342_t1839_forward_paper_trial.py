"""T-1342 / T-1839 forward paper trials: forward sessions only, recorded once, labelled PAPER TRIAL, variants exactly the
pre-registered ones. Old behaviour: no forward record existed, so the T-1590 / T-1342 replay results could never be
checked on new sessions. SIMULATED rows only; nothing reaches Kite or a live rule."""
import json
from datetime import date
from types import SimpleNamespace

import pytest

from backtest.tools import forward_paper_trial as fpt
from backtest.tools import payoff_shape_study, staged_activation_study


def test_trial_variants_are_the_pre_registered_ones():
    assert set(fpt.TRIALS["T-1839"]["variants"]) <= set(payoff_shape_study.VARIANTS)
    assert set(fpt.TRIALS["T-1342"]["variants"]) <= set(staged_activation_study.VARIANTS)
    assert fpt.TRIALS["T-1839"]["start"] == fpt.TRIALS["T-1342"]["start"] == "2026-10-26"


def test_sessions_before_the_start_are_refused(tmp_path):
    with pytest.raises(ValueError):
        fpt.record(tmp_path / "l.jsonl", "T-1839", "2026-10-23", "REAL_OPTION", {"B0 live rules": [10.0]})
    with pytest.raises(ValueError):
        fpt.record(tmp_path / "l.jsonl", "T-9999", "2026-10-26", "REAL_OPTION", {})
    assert not (tmp_path / "l.jsonl").exists()


def test_candidates_of_the_session_only_and_a_skip_is_no_trade():
    cands = [SimpleNamespace(session=date(2026, 10, 26), net=50.0), SimpleNamespace(session=date(2026, 10, 27), net=9.0)]
    fns = {"B0 live rules": lambda c: {"net": c.net}, "R1 T1 raised to 1.0R": lambda c: "no valid ladder"}
    assert fpt.from_candidates(cands, "2026-10-26", fns) == {"B0 live rules": [50.0], "R1 T1 raised to 1.0R": []}


def test_recorded_once_labelled_and_reported_against_the_baseline(tmp_path):
    ledger = tmp_path / "l.jsonl"
    day1 = {"B0 live rules": [100.0, -50.0], "R1 T1 raised to 1.0R": [120.0], "H2 static stop or 15:15 exit": [-40.0]}
    day2 = {"B0 live rules": [10.0], "R1 T1 raised to 1.0R": [30.0], "H2 static stop or 15:15 exit": [10.0]}
    assert fpt.record(ledger, "T-1839", "2026-10-26", "REAL_OPTION", day1) == 3
    assert fpt.record(ledger, "T-1839", "2026-10-26", "REAL_OPTION", day1) == 0          # idempotent
    fpt.record(ledger, "T-1839", "2026-10-27", "REAL_OPTION", day2)
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert all(r["label"] == fpt.LABEL and "PAPER TRIAL" in r["label"] for r in rows)
    rep = fpt.report(ledger)["trials"]["T-1839"]["layers"]["REAL_OPTION"]
    assert rep["B0 live rules"] == {"sessions": 2, "trades": 3, "net_per_trade": 20.0}
    assert rep["R1 T1 raised to 1.0R"]["session_diff_vs_baseline"] == 45.0              # (+70 + 20) / 2 sessions

def test_t1922_nightly_job_is_a_night_job_after_bar_finality_and_mirrored():
    """T-1922: the recorder had no batch job, so no forward session was ever recorded. The job is a NIGHT job (after
    the session's bars are final, never in the night hold) and the settings registry mirrors it."""
    from datetime import datetime
    from pathlib import Path

    import yaml
    from jobs.jobs import IST, load_settings, night_hold_reason
    settings = load_settings()
    job = next(j for j in settings.jobs if j.name == "forward_paper_trial")
    assert job.module == "backtest.tools.forward_paper_trial" and job.night_hold and job.catch_up == "each"
    assert job.argv(date(2026, 10, 26)) == ["nightly", "--session", "2026-10-26"]
    # T-2063: in the after-close chain, listed after the jobs that archive the session's bars
    names = [j.name for j in settings.jobs]
    assert names.index("minute_history") < names.index("forward_paper_trial")
    assert names.index("session_options") < names.index("forward_paper_trial")
    trading = lambda d: True  # noqa: E731
    assert night_hold_reason(settings, datetime(2026, 10, 26, 18, 5, tzinfo=IST), trading) is None
    assert night_hold_reason(settings, datetime(2026, 10, 27, 8, 50, tzinfo=IST), trading)  # held
    mia = Path(fpt.__file__).resolve().parents[2]
    reg = yaml.safe_load((mia / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    mirror = next(r for r in reg["settings"] if r["id"] == "ops.batch_jobs")["default"]
    raw = yaml.safe_load((mia / "config" / "batches.yaml").read_text(encoding="utf-8"))["jobs"]
    assert next(j for j in mirror if j["name"] == "forward_paper_trial") == next(
        j for j in raw if j["name"] == "forward_paper_trial")
    assert job.at_ist is None


def test_t1922_nightly_records_both_trials_once_and_skips_before_start(tmp_path, monkeypatch):
    extracted, staged_days = [], []
    monkeypatch.setattr(fpt, "staged_input", lambda root, session: {"symbols": 1, "session_bars": True})

    def extract(layer, path, since):
        extracted.append((layer, path.name, since))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")

    def rec(ledger, trial, session, paths, layers):
        return fpt.record(ledger, trial, session, layers[0], {v: [5.0] for v in fpt.TRIALS[trial]["variants"]})

    def staged(root, session, variants):
        staged_days.append(session)
        return {v: [1.0, -2.0] for v in variants}

    later = {"T-1350": "not started", "T-2347": "not started",   # T-1350 / T-2347 start 30 Oct
             "T-2770": "not started"}                            # T-2770 starts 5 Nov
    assert fpt.nightly("2026-10-23", tmp_path, extract, rec, staged) == {"T-1839": "not started",
                                                                          "T-1342": "not started", **later}
    assert not extracted and not staged_days
    got = fpt.nightly("2026-10-26", tmp_path, extract, rec, staged)
    assert got == {"T-1839": 3, "T-1342": 3, **later}
    assert [e[0] for e in extracted] == ["REAL_OPTION", "MODELLED"] and extracted[0][2] == date(2026, 10, 26)
    again = fpt.nightly("2026-10-26", tmp_path, extract, rec, staged)
    assert again == {"T-1839": 0, "T-1342": 0, **later}         # recorded once
    rows = [json.loads(x) for x in (tmp_path / "forward_trials" / "ledger.jsonl").read_text().splitlines()]
    assert len(rows) == 6 and all("PAPER TRIAL" in r["label"] for r in rows)


def test_t1922_nightly_without_a_data_root_is_a_config_error(tmp_path, capsys):
    assert fpt.main(["nightly", "--session", "2026-10-26", "--data-dir", str(tmp_path / "missing")]) == 2
