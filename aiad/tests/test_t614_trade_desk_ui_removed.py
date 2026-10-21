from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_mia_aiad_grounded_answer_route_remains_available():
    api = (ROOT / "src" / "aiad" / "api" / "app.py").read_text(encoding="utf-8")
    orchestrator = (ROOT.parent / "mia" / "orchestrator" / "aiad_text.py").read_text(encoding="utf-8")
    assert '@app.post("/v1/intelligence/analyze"' in api
    assert '"task": "answer_question"' in orchestrator
