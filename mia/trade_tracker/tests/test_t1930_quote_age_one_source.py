"""T-1930: the personal price-alert quote age has ONE source, config/tracker.yaml (registry alerts.personal_quote_age),
with the environment PERSONAL_QUOTE_MAX_AGE_SECONDS as the one machine override. Old behaviour: the code held its own
30 s default and the registry documented 180 s, so the live policy check compared against a value nothing ran, and an
edit of the documented value changed nothing."""
from pathlib import Path

import pytest

from config_cache import load_yaml
from trade_tracker import account_reads
from trade_tracker.personal_trades import PersonalConfig

REGISTRY = Path(account_reads.CONFIG_PATH).with_name("settings_registry.yaml")


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv(account_reads.QUOTE_AGE_ENV, raising=False)


def test_registry_file_and_code_agree_on_one_value():
    entry = next(e for e in load_yaml(REGISTRY)["settings"] if e["id"] == "alerts.personal_quote_age")
    assert entry["source"] == {"kind": "yaml", "file": "mia/config/tracker.yaml",
                               "path": "tracker.personal_quote_max_age_seconds"}
    file_value = load_yaml(account_reads.CONFIG_PATH)["tracker"]["personal_quote_max_age_seconds"]
    assert float(entry["default"]) == float(file_value) == PersonalConfig().quote_max_age_seconds == 30.0


def _tracker_yaml(tmp_path, body: str) -> Path:
    path = tmp_path / "tracker.yaml"
    path.write_text("schema_version: 1\ntracker:\n" + body, encoding="utf-8")
    return path


def test_the_file_value_is_the_one_acted_on(tmp_path, monkeypatch):
    monkeypatch.setattr(account_reads, "CONFIG_PATH", _tracker_yaml(tmp_path, "  personal_quote_max_age_seconds: 45\n"))
    cfg = PersonalConfig()
    assert cfg.quote_max_age_seconds == 45.0      # old code: 30 whatever the file said
    assert account_reads.load_config().positions_reconcile_seconds == 20   # 20 s is under 2/3 of 45 s


def test_the_environment_overrides_and_a_bad_one_is_ignored(monkeypatch):
    monkeypatch.setenv(account_reads.QUOTE_AGE_ENV, "60")
    assert PersonalConfig().quote_max_age_seconds == 60.0
    monkeypatch.setenv(account_reads.QUOTE_AGE_ENV, "soon")
    assert PersonalConfig().quote_max_age_seconds == 30.0   # the file value, never a code default


@pytest.mark.parametrize("body", ["  account_reads: poll\n", "  personal_quote_max_age_seconds: 0\n"])
def test_no_value_in_the_file_fails_closed(tmp_path, monkeypatch, body):
    monkeypatch.setattr(account_reads, "CONFIG_PATH", _tracker_yaml(tmp_path, body))
    with pytest.raises((KeyError, ValueError)):
        PersonalConfig()
