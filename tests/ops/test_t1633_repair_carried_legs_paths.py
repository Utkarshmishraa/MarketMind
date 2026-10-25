import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "repair_carried_legs.py"
SPEC = importlib.util.spec_from_file_location("repair_carried_legs", SCRIPT)
repair = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(repair)


def test_repair_defaults_use_the_repo_local_windows_data_tree():
    data = ROOT / "local-data" / "docker"

    assert repair.DEFAULT_TRACKER_DB == data / "tracker-state" / "tracker.sqlite3"
    assert repair.DEFAULT_FILLS_DB == data / "server-state" / "news.db"
    assert repair.DEFAULT_OUT == data / "state-backups"
