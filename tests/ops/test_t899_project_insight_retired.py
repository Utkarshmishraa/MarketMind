"""T-899: the friend's "Project insight" copy (:4173) is not installed, started or probed by any launcher; only its
lightweight-charts.js stays, served by the Orchestrator for the Desk chart."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHERS = ["mia/scripts/bootstrap-wsl.sh", "scripts/marketmind.sh", "scripts/coldstart_drill.sh",
             "scripts/Update-MarketMind.ps1", "scripts/Start-MarketMind.ps1"]


def test_no_launcher_installs_starts_or_probes_the_4173_copy():
    for rel in LAUNCHERS:
        text = (ROOT / rel).read_text(encoding="utf-8-sig")
        assert "mia-insight.service.in" not in text, rel
        assert "http://127.0.0.1:4173/" not in text, rel
    boot = (ROOT / "mia/scripts/bootstrap-wsl.sh").read_text(encoding="utf-8")
    assert "mia-insight-reference.service mia-insight.service" in boot   # retired on upgrade


def test_the_folder_says_archived_and_only_the_chart_library_is_served():
    assert "ARCHIVED" in (ROOT / "mia/Project insight/ARCHIVED.md").read_text(encoding="utf-8")
    api = (ROOT / "mia/orchestrator/api.py").read_text(encoding="utf-8")
    served = [line for line in api.splitlines() if '"Project insight"' in line]
    assert served and all("lightweight-charts.js" in line for line in served)
