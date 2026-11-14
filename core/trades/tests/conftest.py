"""Tests never read the machine's real update flag (/var/lib/marketmind/maintenance): an update running on the same
machine as the release gate would otherwise silence the WATCH_LOST alerts these tests expect (8 Oct 2026)."""
import pytest


@pytest.fixture(autouse=True)
def _no_machine_maintenance_flag(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETMIND_MAINTENANCE_FLAG", str(tmp_path / "no-maintenance-flag"))
    monkeypatch.setenv("STARTUP_WARM_ENABLED", "false")   # T-3020: no start-up self-reads (test_t3020_startup_warm.py runs it)
    monkeypatch.setenv("KITE_CHARGES_LOG_DB", str(tmp_path / "kite-charges-checks.sqlite3"))   # T-3370: never the real log
