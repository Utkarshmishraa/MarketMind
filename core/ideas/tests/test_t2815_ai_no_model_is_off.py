"""T-2815: a Desk AI note with no local model shows the plain 'AI is off' state, never the raw runtime reason."""
import ai_state
from ideas.desk_ai_explain import is_ai_off


def test_no_local_model_reads_as_off():
    assert is_ai_off("generation unavailable: no installed local model..LOCAL_ONLY")


def test_ai_stopped_reads_as_off():
    assert is_ai_off(ai_state.AI_OFF_TEXT)


def test_other_reasons_stay_reasons():
    assert not is_ai_off("Answer withheld: the model's answer contained a trade instruction")
    assert not is_ai_off(None)
