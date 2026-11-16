"""T-1393 (Test a day 8/8, first slice): headless candidate mode (run_day --override) on the SIMULATED fixture day of
test_run_day: a run on its own config copy that never writes core/config. Fails on the old code: run_day had no
--override."""
from __future__ import annotations

import json

import pytest
import yaml

from backtest.sandbox import run_day
from backtest.tests.test_run_day import CORE, launch, make_day

IDEAS = CORE / "config" / "ideas.yaml"


def test_candidates_override_runs_the_day_on_its_own_config_copy_and_never_writes_mia_config(tmp_path):
    day = make_day(tmp_path)
    before = IDEAS.read_bytes()
    out = day.root / "cand"
    done = launch(day, out, "--override", "option_levels.stop_atr=0.5")
    assert done.returncode == 0, done.stderr[-3000:]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["versions"]["overrides"] == {"option_levels.stop_atr": 0.5}
    assert "ideas.override.yaml" in manifest["versions"]["config"] and manifest["label"].startswith("SIMULATED")
    copy = yaml.safe_load((out / run_day.OVERRIDE_FILE).read_text(encoding="utf-8"))
    assert copy["option_levels"]["stop_atr"] == 0.5
    assert IDEAS.read_bytes() == before                     # the live config is never written
    assert manifest["guard_violations"] == []


def test_candidates_override_refuses_an_unknown_key_and_a_run_folder_in_mia_config(tmp_path):
    with pytest.raises(SystemExit, match="no such key"):
        run_day.write_override_config(IDEAS, {"option_levels.no_such_setting": 1}, tmp_path)
    with pytest.raises(SystemExit, match="inside core/config"):
        run_day.main(["--date", "2026-10-22", "--out", str(CORE / "config" / "x"), "--override", "option_levels.stop_atr=1"])
    assert not (CORE / "config" / "x").exists()
    assert run_day.parse_overrides(["a.b=0.6", "c=text", 'd=[1, 2]']) == {"a.b": 0.6, "c": "text", "d": [1, 2]}


