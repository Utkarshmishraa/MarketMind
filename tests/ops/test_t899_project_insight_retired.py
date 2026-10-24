"""T-899: the friend's "Project insight" copy (:4173) is not installed, started or probed by any launcher; only its
lightweight-charts.js stays, served by the Orchestrator for the Desk chart."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHERS = ["mia/scripts/bootstrap-wsl.sh"]


def test_no_launcher_installs_starts_or_probes_the_4173_copy():
    for rel in LAUNCHERS:
        text = (ROOT / rel).read_text(encoding="utf-8-sig")
        assert "mia-insight.service.in" not in text, rel
        assert "http://127.0.0.1:4173/" not in text, rel
    boot = (ROOT / "mia/scripts/bootstrap-wsl.sh").read_text(encoding="utf-8")
    assert "mia-insight" not in boot   # 21 Oct 2026: bootstrap installs no systemd units at all


def test_the_friends_copies_are_deleted():
    """T-901 / R-107: both copies of the friend's site and the remote compare tool are deleted. T-1645: the old Desk's
    vendored chart library went with the old Desk (the web app's charts use the lightweight-charts npm package)."""
    for gone in ("mia/Project insight", "mia/insight-reference", "mia/insight_data/compare.py", "mia/orchestrator/dashboard/vendor"):
        assert not (ROOT / gone).exists(), gone
    api = (ROOT / "mia/orchestrator/api.py").read_text(encoding="utf-8")
    assert '"Project insight"' not in api and "lightweight-charts.js" not in api
