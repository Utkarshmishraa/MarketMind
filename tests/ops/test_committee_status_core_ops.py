"""Static guards for the 5 Oct committee ops findings (areas 1): the scripts keep the behaviour tonight relies on."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_watchdog_treats_deactivating_as_a_transition():          # F-01-06
    assert '"$state" != deactivating' in _read("scripts/watchdog.sh")


def test_restart_sets_the_maintenance_flag_and_clears_it():       # F-01-06
    line = next(l for l in _read("scripts/marketmind.sh").splitlines() if l.lstrip().startswith("restart)"))
    assert '> "$MAINT"' in line and 'rm -f "$MAINT"' in line


def test_status_and_health_cover_the_insight_services():          # F-01-10
    text = _read("scripts/marketmind.sh")
    # T-899 (17 Oct 2026): the :4173 Project insight copy is retired; Insight data (:8004) stays covered
    assert "127.0.0.1:8004/health" in text and '"${UNITS[@]}" mia-insight ' not in text and "127.0.0.1:4173/" not in text
    # T-594 (D-34): the second Insight copy (:4174) and its compare timer are retired.
    assert "mia-insight-reference" not in text and "mia-insight-compare" not in text and "4174" not in text


def test_installed_check_uses_systemctl_cat_not_list_unit_files():  # F-01-07
    assert "systemctl cat marketmind.target mia-athena.service" in _read("scripts/Start-MarketMind.ps1")
    assert 'systemctl cat "$unit.service"' in _read("scripts/watchdog.sh")


def test_recorder_restarts_after_a_crash_but_not_after_a_clean_stop():  # F-01-06
    unit = _read("mia/deploy/systemd/mia-recorder.service.in")
    assert "Restart=on-failure" in unit and "StartLimitBurst" in unit
