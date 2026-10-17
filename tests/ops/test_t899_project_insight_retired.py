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


def test_the_friends_copies_are_deleted_and_the_chart_library_is_vendored():
    """T-901 / R-107: both copies of the friend's site and the remote compare tool are deleted; the Desk's chart
    library (TradingView Lightweight Charts, Apache-2.0 header kept) is served from the dashboard's vendor folder."""
    for gone in ("mia/Project insight", "mia/insight-reference", "mia/insight_data/compare.py"):
        assert not (ROOT / gone).exists(), gone
    lib = ROOT / "mia/orchestrator/dashboard/vendor/lightweight-charts.js"
    assert "Apache License 2.0" in lib.read_text(encoding="utf-8")[:400]
    api = (ROOT / "mia/orchestrator/api.py").read_text(encoding="utf-8")
    assert '_DASHBOARD_DIR / "vendor" / "lightweight-charts.js"' in api and '"Project insight"' not in api
