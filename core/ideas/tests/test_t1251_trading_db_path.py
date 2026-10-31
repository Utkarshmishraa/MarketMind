"""T-1251: the decisions trading database has ONE place rule (ideas.config.trading_db_path). Before, the service
settings, four Orchestrator CLIs and the settings CLI (scripts/settings_overview.py, an owners.yaml exception) each built
ORCHESTRATOR_DB_PATH-or-default themselves."""
from __future__ import annotations

from pathlib import Path

from ideas import config
from shared.data_dirs import IDEAS_DATA_DIR


def test_the_env_setting_wins_and_the_default_is_the_orchestrators_data_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", str(tmp_path / "x.sqlite3"))
    assert config.trading_db_path() == tmp_path / "x.sqlite3"
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", "  ")
    assert config.trading_db_path() == IDEAS_DATA_DIR / "orchestrator.sqlite3"   # T-2508: core/orchestrator/data


def test_no_cli_keeps_its_own_copy_of_the_rule():
    root = Path(config.__file__).resolve().parent
    for name in ("alert_review.py", "budget_report.py", "paper_ledger.py", "paper_replay.py"):
        src = (root / name).read_text(encoding="utf-8")
        assert '"data" / "orchestrator.sqlite3"' not in src and "trading_db_path()" in src, name   # the default copy
    cli = (root.parents[1] / "scripts" / "settings_overview.py").read_text(encoding="utf-8")
    assert "orchestrator.sqlite3" not in cli and "trading_db_path()" in cli
