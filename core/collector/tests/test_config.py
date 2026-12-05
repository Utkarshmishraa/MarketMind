import copy

import pytest
import yaml

from collector import config as C


def raw():
    return yaml.safe_load(C.DEFAULT_CONFIG.read_text(encoding="utf-8"))


def test_default_loads_and_defaults_are_safe():
    cfg = C.load_config()
    assert cfg.gateway.mode == "observe"
    assert cfg.rules.enabled is True          # T-775 (owner, 15 Oct): evaluated again, observe-only (gateway above)
    assert cfg.ws.connections == 1
    assert cfg.rules.pullback.touch_tolerance_atr == 0.25
    assert cfg.rules.indicators.ema == (9, 21, 44, 200)
    assert cfg.service.port == 8005 and cfg.service.host == "127.0.0.1"
    assert len(cfg.hash) == 16


def test_hash_changes_with_rules_not_with_cpu():
    a = raw()
    b = copy.deepcopy(a)
    c = copy.deepcopy(a)
    b["rules"]["volume"]["ratio_min"] = 1.6
    c["cpu"]["threads"] = 4
    assert C.parse_config(a).hash != C.parse_config(b).hash
    assert C.parse_config(a).hash == C.parse_config(c).hash


def test_unknown_key_fails_closed():
    r = raw()
    r["rules"]["volume"]["ratio_mn"] = 1
    with pytest.raises(C.ConfigError, match="rules.volume.ratio_mn"):
        C.parse_config(r)


def test_missing_key_fails_closed():
    r = raw()
    del r["gateway"]["mode"]
    with pytest.raises(C.ConfigError, match="gateway.mode"):
        C.parse_config(r)


@pytest.mark.parametrize("path,val", [
    (("gateway", "mode"), "auto"),
    (("ws", "connections"), 2),
    (("cpu", "threads"), 0),
    (("rules", "volume", "ratio_min"), "1.5"),
    (("rules", "volume", "ratio_min"), True),
    (("rules", "window", "start"), "9:30"),
    (("service", "host"), "0.0.0.0"),
    (("rules", "big_candle", "close_in_range_min"), 1.5),
    (("rules", "atr", "min_abs_by_symbol"), {"X": "a"}),
])
def test_invalid_values_rejected(path, val):
    r = raw()
    d = r
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = val
    with pytest.raises(C.ConfigError):
        C.parse_config(r)


def test_window_order_checked():
    r = raw()
    r["rules"]["window"] = {"start": "14:30", "end": "09:30"}
    with pytest.raises(C.ConfigError):
        C.parse_config(r)


def test_env_data_root_and_read_only(monkeypatch, tmp_path):
    monkeypatch.delenv("MIA_SIGNAL_DATA_DIR", raising=False)
    monkeypatch.setenv("MM_SIGNAL_DATA_DIR", str(tmp_path))
    cfg = C.load_config()
    assert cfg.data_root == tmp_path
    with pytest.raises(AttributeError):
        cfg.enabled = False


def test_legacy_data_root_is_used_when_the_current_name_is_unset(monkeypatch, tmp_path):
    monkeypatch.delenv("MM_SIGNAL_DATA_DIR", raising=False)
    monkeypatch.setenv("MIA_SIGNAL_DATA_DIR", str(tmp_path))
    assert C.load_config().data_root == tmp_path


def test_current_data_root_wins_over_legacy(monkeypatch, tmp_path):
    current, legacy = tmp_path / "current", tmp_path / "legacy"
    monkeypatch.setenv("MM_SIGNAL_DATA_DIR", str(current))
    monkeypatch.setenv("MIA_SIGNAL_DATA_DIR", str(legacy))
    assert C.load_config().data_root == current


def test_disable_env(monkeypatch):
    monkeypatch.delenv("MIA_SIGNAL_ENGINE", raising=False)
    monkeypatch.setenv("MM_SIGNAL_ENGINE", "off")
    assert C.load_config().enabled_effective is False


def test_legacy_disable_switch_is_used_when_the_current_name_is_unset(monkeypatch):
    monkeypatch.delenv("MM_SIGNAL_ENGINE", raising=False)
    monkeypatch.setenv("MIA_SIGNAL_ENGINE", "off")
    assert C.load_config().enabled_effective is False


def test_current_disable_switch_wins_over_legacy(monkeypatch):
    monkeypatch.setenv("MM_SIGNAL_ENGINE", "on")
    monkeypatch.setenv("MIA_SIGNAL_ENGINE", "off")
    assert C.load_config().enabled_effective is True


@pytest.mark.parametrize("env_name", ["MM_SIGNAL_ENGINE_CONFIG", "MIA_SIGNAL_ENGINE_CONFIG"])
def test_config_path_supports_current_and_legacy_names(monkeypatch, tmp_path, env_name):
    monkeypatch.delenv("MM_SIGNAL_ENGINE_CONFIG", raising=False)
    monkeypatch.delenv("MIA_SIGNAL_ENGINE_CONFIG", raising=False)
    path = tmp_path / "signal_engine.yaml"
    path.write_text(C.DEFAULT_CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv(env_name, str(path))
    assert C.load_config().source == path


def test_current_config_path_wins_over_legacy(monkeypatch, tmp_path):
    current, legacy = tmp_path / "current.yaml", tmp_path / "legacy.yaml"
    content = C.DEFAULT_CONFIG.read_text(encoding="utf-8")
    current.write_text(content, encoding="utf-8")
    legacy.write_text(content, encoding="utf-8")
    monkeypatch.setenv("MM_SIGNAL_ENGINE_CONFIG", str(current))
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_CONFIG", str(legacy))
    assert C.load_config().source == current


def test_missing_file():
    with pytest.raises(C.ConfigError):
        C.load_config("/nonexistent/x.yaml")
