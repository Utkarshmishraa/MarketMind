from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "web"


def test_aiad_web_no_longer_mounts_or_contains_trade_desk_component():
    assert not (WEB / "components" / "TradeDesk.tsx").exists()
    market = (WEB / "components" / "Market.tsx").read_text(encoding="utf-8")
    workspace = (WEB / "app" / "page.tsx").read_text(encoding="utf-8")
    assert "TradeDesk" not in market
    assert 'label: "Trade desk"' not in workspace


def test_mia_aiad_grounded_answer_route_remains_available():
    api = (ROOT / "src" / "aiad" / "api" / "app.py").read_text(encoding="utf-8")
    orchestrator = (ROOT.parent / "mia" / "orchestrator" / "aiad_text.py").read_text(encoding="utf-8")
    assert '@app.post("/v1/intelligence/analyze"' in api
    assert '"task": "answer_question"' in orchestrator
