"""T-643: the user rule file loads, encodes V1-V3 exactly (T-634 report), and a bad file is refused with a clear message."""
import copy

import pytest

from signal_engine.user_rules import loader
from signal_engine.tests.ur_fixtures import committed_raw


@pytest.fixture
def no_override(tmp_path):
    return tmp_path / "absent.override.yaml"


def test_committed_file_loads_off_by_default_with_v1_v2_v3_exact(no_override):
    rs = loader.load(override_path=no_override)
    assert rs.enabled is False and rs.enabled_source == "file"
    by = {r.id: r for r in rs.rules}
    assert set(by) == {"v1_big_green_rising_ema44_15m", "v2_v1_above_opening_range_high", "v3_v1_wide_exits"}
    for r in by.values():
        assert r.instrument == "NIFTY 50" and r.check_on == "15m" and r.session_segment == "INDEX"
        assert (r.active_from, r.active_to) == ("INDEX.open+15m", "14:45")
        assert r.cooldown_minutes == 60 and r.alert_when == "every_bar"
        assert r.defines["ema44"].length == 44 and r.defines["atr14"].length == 14
        bg = r.defines["big_green"].params
        assert bg == {"colour": "green", "body_min_atr": 1.5, "atr": "atr14", "atr_bar": "previous",
                      "close_in_top_pct": 25}
        kinds = [(c.kind, c.left, c.op, c.right, c.bars) for c in r.conditions]
        assert ("is", "big_green", None, None, None) in kinds
        assert ("compare", "close", "above", "ema44", None) in kinds
        assert ("slope", "ema44", "rising", None, 3) in kinds
        assert r.exits.time_exit == "INDEX.close"
    v2 = by["v2_v1_above_opening_range_high"]
    assert v2.defines["orh"].kind == "or_high" and v2.defines["orh"].params == {"minutes": 15}
    assert ("compare", "close", "above", "orh") in [(c.kind, c.left, c.op, c.right) for c in v2.conditions]
    assert (by["v1_big_green_rising_ema44_15m"].exits.stop_atr, by["v1_big_green_rising_ema44_15m"].exits.targets_atr) == (1.0, (1.0, 1.5))
    assert (by["v3_v1_wide_exits"].exits.stop_atr, by["v3_v1_wide_exits"].exits.targets_atr) == (1.5, (2.0, 3.0))


def _refused(raw) -> str:
    with pytest.raises(loader.UserRulesError) as exc:
        loader.parse(raw)
    return str(exc.value)


def test_bad_files_are_refused_with_a_clear_message():
    raw = committed_raw()
    bad = copy.deepcopy(raw)
    bad["rules"][0]["define"]["ema44"]["length"] = 50
    assert "EMA length 50 is not live in the engine" in _refused(bad)
    bad = copy.deepcopy(raw)
    bad["rules"][0]["colour_typo"] = "green"
    assert "rule v1_big_green_rising_ema44_15m: unknown key 'colour_typo'" in _refused(bad)
    bad = copy.deepcopy(raw)
    bad["user_rules"]["enabled"] = "yes"
    assert "user_rules must be {enabled: true|false}" in _refused(bad)
    bad = copy.deepcopy(raw)
    bad["rules"][1]["id"] = bad["rules"][0]["id"]
    assert "is used more than once" in _refused(bad)
    bad = copy.deepcopy(raw)
    bad["rules"][0]["define"]["big_green"]["body_min_atr"] = -1
    assert "body_min_atr must be a number above 0" in _refused(bad)
    bad = copy.deepcopy(raw)
    bad["rules"][0]["when"]["all"].append({"left": "close", "op": "crosses", "right": "ema44"})
    assert "op must be one of" in _refused(bad)
    bad = copy.deepcopy(raw)
    bad["rules"][0]["define"]["st"] = {"indicator": "supertrend", "timeframe": "15m"}
    assert "unknown indicator 'supertrend'" in _refused(bad)
    bad = copy.deepcopy(raw)
    bad["rules"][0]["active_hours"] = {"from": "9.30", "to": "14:45"}
    assert "active_hours must be" in _refused(bad)
    bad = copy.deepcopy(raw)
    bad["schema_version"] = 2
    assert "schema_version must be 1" in _refused(bad)


def test_unreadable_or_invalid_yaml_is_refused(tmp_path, no_override):
    p = tmp_path / "user_rules.yaml"
    p.write_text("rules: [\n  - id: x\n    : bad", encoding="utf-8")
    with pytest.raises(loader.UserRulesError, match="not valid YAML"):
        loader.load(p, no_override)
    with pytest.raises(loader.UserRulesError, match="cannot read"):
        loader.load(tmp_path / "missing.yaml", no_override)


def test_machine_override_wins_and_a_damaged_override_means_off(tmp_path):
    src = (loader.DEFAULT_PATH).read_text(encoding="utf-8")
    p = tmp_path / "user_rules.yaml"
    p.write_text(src, encoding="utf-8")
    ov = tmp_path / "ov.yaml"
    ov.write_text("enabled: true\n", encoding="utf-8")
    rs = loader.load(p, ov)
    assert rs.enabled is True and rs.enabled_source == "override"
    ov.write_text("enabled: maybe\n", encoding="utf-8")
    assert loader.load(p, ov).enabled is False
    ov.write_text("enabled: [\n", encoding="utf-8")
    assert loader.load(p, ov).enabled is False
