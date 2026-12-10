"""Owner, 10 Dec 2026: the big local model is switched off (AI_PREFERRED_LOCAL_MODEL=off). Nothing picks a model, the
morning warm-up is a normal "off" (not a failed load) and the reason is said in plain words."""
from aiad.core import preferred
from aiad.core.local_run import pick_model
from aiad.core.warm import warm


def test_off_picks_no_model_and_says_so(monkeypatch):
    monkeypatch.setenv("AI_PREFERRED_LOCAL_MODEL", "off")
    assert preferred.configured_model_id() == preferred.OFF
    assert pick_model([]) is None
    assert preferred.not_available_reason("off") == "the local AI model is switched off"
    assert warm("http://127.0.0.1:1") == {"status": "off", "detail": preferred.OFF_REASON}   # Ollama is not even asked
