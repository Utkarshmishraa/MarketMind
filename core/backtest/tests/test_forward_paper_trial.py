"""Forward paper trials: forward sessions only, recorded once, labelled PAPER TRIAL, reported against the trial's first
variant. Old behaviour: no forward record existed, so a research result could never be checked on new sessions.
SIMULATED rows only; nothing reaches Kite or a live rule."""
import json
from datetime import date

import pytest

from backtest.tools import forward_paper_trial as fpt


def test_sessions_before_the_start_are_refused(tmp_path):
    with pytest.raises(ValueError):
        fpt.record(tmp_path / "l.jsonl", "T-2770", "2026-11-04", "MODELLED", {"x": [10.0]})
    with pytest.raises(ValueError):
        fpt.record(tmp_path / "l.jsonl", "T-9999", "2026-11-05", "MODELLED", {})
    assert not (tmp_path / "l.jsonl").exists()


def test_recorded_once_labelled_and_reported_against_the_baseline(tmp_path, monkeypatch):
    monkeypatch.setitem(fpt.TRIALS, "T-2770", {**fpt.TRIALS["T-2770"], "variants": ["A", "B"]})
    ledger = tmp_path / "l.jsonl"
    assert fpt.record(ledger, "T-2770", "2026-11-05", "MODELLED", {"A": [100.0, -50.0], "B": [120.0]}) == 2
    assert fpt.record(ledger, "T-2770", "2026-11-05", "MODELLED", {"A": [100.0, -50.0], "B": [120.0]}) == 0
    fpt.record(ledger, "T-2770", "2026-11-06", "MODELLED", {"A": [10.0], "B": [30.0]})
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert all(r["label"] == fpt.LABEL and "PAPER TRIAL" in r["label"] for r in rows)
    rep = fpt.report(ledger)["trials"]["T-2770"]["layers"]["MODELLED"]
    assert rep["A"] == {"sessions": 2, "trades": 3, "net_per_trade": 20.0}
    assert rep["B"]["session_diff_vs_baseline"] == 45.0              # (+70 + 20) / 2 sessions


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


def test_nightly_records_once_and_skips_before_start(tmp_path):
    seen = []

    def matrix(root, session, spec):
        seen.append(session)
        return {spec["variants"][0]: [5.0]}
    later = {"CUSTOM-V1": "not started"}                                      # CUSTOM v1 starts 17 Nov 2026
    assert fpt.nightly("2026-11-04", tmp_path, matrix) == {"T-2770": "not started", **later}
    assert not seen
    assert fpt.nightly("2026-11-05", tmp_path, matrix) == {"T-2770": 1, **later}
    assert fpt.nightly("2026-11-05", tmp_path, matrix) == {"T-2770": 0, **later}  # recorded once
    rows = [json.loads(x) for x in (tmp_path / "forward_trials" / "ledger.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and "PAPER TRIAL" in rows[0]["label"]


def test_t1922_nightly_without_a_data_root_is_a_config_error(tmp_path, capsys):
    assert fpt.main(["nightly", "--session", "2026-10-26", "--data-dir", str(tmp_path / "missing")]) == 2


def test_custom_trial_records_each_frozen_cell_forward_only(tmp_path, monkeypatch):
    """CUSTOM v1 (owner 16 Nov 2026 night): a "custom" trial dispatches to the CUSTOM recorder, one ledger row per frozen
    cell (an empty cell still counts its session), forward sessions only. Old behaviour: every trial went to the matrix
    recorder, so a CUSTOM cell could never be recorded."""
    spec = {"start": "2026-11-17", "kind": "custom", "cells": {"NIFTY|CE": {}, "BANKNIFTY|PE": {}},
            "variants": ["NIFTY|CE", "BANKNIFTY|PE"]}
    monkeypatch.setattr(fpt, "TRIALS", {"CUSTOM-V1": spec})

    def matrix(*_a):
        raise AssertionError("a custom trial never goes to the matrix recorder")

    def custom(root, session, sp):
        return {"NIFTY|CE": [120.0], "BANKNIFTY|PE": []}
    assert fpt.nightly("2026-11-16", tmp_path, matrix, custom) == {"CUSTOM-V1": "not started"}
    assert fpt.nightly("2026-11-17", tmp_path, matrix, custom) == {"CUSTOM-V1": 2}
    rep = fpt.report(tmp_path / "forward_trials" / "ledger.jsonl")["trials"]["CUSTOM-V1"]["layers"]["MODELLED"]
    assert rep["NIFTY|CE"]["trades"] == 1 and rep["NIFTY|CE"]["net_per_trade"] == 120.0
    assert rep["BANKNIFTY|PE"]["sessions"] == 1 and rep["BANKNIFTY|PE"]["trades"] == 0


def test_custom_v1_is_registered_paper_only_with_its_frozen_rule_and_preregistration():
    """CUSTOM v1's registered cells name a rule the CUSTOM family can rebuild, start on the first session after the
    pre-registration, and the pre-registration file freezes the same cells (a change is a new pre-registration)."""
    from pathlib import Path

    from backtest.tools import custom_family as cf
    spec = fpt.TRIALS["CUSTOM-V1"]
    assert spec["kind"] == "custom" and spec["start"] == "2026-11-17" and set(spec["variants"]) == set(spec["cells"])
    pre = json.loads((Path(fpt.__file__).resolve().parents[1] / "studies" / "custom_v1_forward_trial_preregistration.json")
                     .read_text(encoding="utf-8"))
    assert pre["mode"] == "PAPER" and pre["maturity"] == "EXPERIMENTAL" and pre["alerts"] is False
    assert {c: {"rule": v["rule"], "iv": v["iv"]} for c, v in pre["cells"].items()} == spec["cells"]
    assert all(c["rule"] in cf.TREND_DAY_RULES or c["rule"].startswith("CUSTOM_IDX|") for c in spec["cells"].values())
