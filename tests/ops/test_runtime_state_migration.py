import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("runtime_state", ROOT / "scripts" / "runtime_state.py")
runtime_state = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = runtime_state
SPEC.loader.exec_module(runtime_state)


def _fixture_paths(tmp_path):
    repo = tmp_path / "checkout"
    state = tmp_path / "var-lib-mia"
    paths = runtime_state.Paths(repo, state)
    paths.orchestrator_db.parent.mkdir(parents=True)
    paths.tracker_db.parent.mkdir(parents=True)
    paths.athena_data.mkdir(parents=True)
    for db in (paths.orchestrator_db, paths.tracker_db):
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE sample (value TEXT)")
            conn.execute("INSERT INTO sample VALUES ('preserve-me')")
    (paths.athena_data / "holdings.json").write_text('{"holdings": []}\n')
    paths.kite_source.parent.mkdir(parents=True, exist_ok=True)
    paths.kite_source.write_text("FAKE_TEST_CREDENTIAL=do-not-print\n")
    paths.kite_source.chmod(0o600)
    return paths


def test_migration_moves_runtime_data_and_rollback_restores_it(tmp_path):
    paths = _fixture_paths(tmp_path)
    backup = tmp_path / "backup"

    runtime_state.migrate(paths, backup)

    destinations = paths.destinations()
    assert all(path.exists() for path in destinations.values())
    assert all(not path.exists() for path in (
        paths.orchestrator_db, paths.tracker_db, paths.athena_data, paths.kite_source
    ))
    assert destinations["kite_env"].stat().st_mode & 0o777 == 0o600
    runtime_env = paths.runtime_env.read_text()
    assert f"ORCHESTRATOR_DB_PATH={destinations['orchestrator_db']}" in runtime_env
    assert f"TRACKER_DB_PATH={destinations['tracker_db']}" in runtime_env
    assert f"ATHENA_DATA_DIR={destinations['athena_data']}" in runtime_env
    assert f"ATHENA_KITE_ENV_FILE={destinations['kite_env']}" in runtime_env
    assert "FAKE_TEST_CREDENTIAL" not in runtime_env
    assert "do-not-print" not in (backup / "manifest.json").read_text()
    with sqlite3.connect(destinations["orchestrator_db"]) as conn:
        assert conn.execute("SELECT value FROM sample").fetchone()[0] == "preserve-me"

    runtime_state.rollback(paths, backup)

    assert not paths.runtime_env.exists()
    assert all(path.exists() for path in (
        paths.orchestrator_db, paths.tracker_db, paths.athena_data, paths.kite_source
    ))
    assert paths.kite_source.stat().st_mode & 0o777 == 0o600
    assert (paths.athena_data / "holdings.json").read_text() == '{"holdings": []}\n'


def test_migration_refuses_preexisting_destination_without_deleting_source(tmp_path):
    paths = _fixture_paths(tmp_path)
    paths.destinations()["tracker_db"].parent.mkdir(parents=True, exist_ok=True)
    paths.destinations()["tracker_db"].write_text("occupied")

    with pytest.raises(FileExistsError):
        runtime_state.migrate(paths, tmp_path / "backup")

    assert paths.tracker_db.exists()
    assert paths.kite_source.exists()


def test_rollback_refuses_runtime_data_changed_after_migration(tmp_path):
    paths = _fixture_paths(tmp_path)
    backup = tmp_path / "backup"
    runtime_state.migrate(paths, backup)
    external_data = paths.destinations()["athena_data"]
    (external_data / "new-file.txt").write_text("runtime changed")

    with pytest.raises(RuntimeError, match="changed since migration"):
        runtime_state.rollback(paths, backup)

    # Validation happens before restoring any checkout paths or removing config.
    assert not paths.orchestrator_db.exists()
    assert paths.runtime_env.exists()


def test_python_service_templates_load_external_runtime_paths():
    for unit in ("mia-orchestrator", "mia-athena", "mia-tracker", "mia-insight-data"):
        text = (ROOT / "mia" / "deploy" / "systemd" / f"{unit}.service.in").read_text()
        assert "EnvironmentFile=-/var/lib/mia/runtime-state.env" in text


def test_athena_uses_configured_external_kite_file_for_load_and_writes():
    import re

    factory = (ROOT / "mia" / "athena" / "app" / "ai" / "src" / "app_factory.py").read_text()
    auth = (ROOT / "mia" / "athena" / "app" / "ai" / "src" / "services" / "kite_auth_service.py").read_text()
    configured_path = r'os\.environ\.get\(\s*["\']ATHENA_KITE_ENV_FILE["\']'
    assert re.search(configured_path, factory)
    assert re.search(configured_path, auth)


def test_migrated_athena_path_environment_keeps_all_persistent_stores_external(tmp_path, monkeypatch):
    paths = _fixture_paths(tmp_path)
    destinations = paths.destinations()
    env_text = runtime_state._runtime_env(destinations).decode()
    values = dict(line.split("=", 1) for line in env_text.splitlines())
    for key, value in values.items():
        monkeypatch.setenv(key, value)

    import importlib.util

    platform_path = ROOT / "mia" / "athena" / "app" / "ai" / "src" / "services" / "platform_service.py"
    spec = importlib.util.spec_from_file_location("platform_service_t286", platform_path)
    platform = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(platform)

    resolved = (
        platform.get_data_dir(), platform.get_db_path(), platform.get_chroma_dir(),
        platform.get_uploads_dir(), platform.get_models_dir(), platform.get_logs_dir(),
        platform.get_tickers_dir(), platform.get_zerodha_dir(),
    )
    assert all(path == destinations["athena_data"] or destinations["athena_data"] in path.parents
               for path in resolved)
