from aiad.intelligence.trade_desk import DeskContext, grounding_check


def test_t516_small_integer_stop_must_match_a_stop_level():
    context = DeskContext(question="Explain the stop", evidence={"idea": {"initial_stop": 3.95}})

    check, errors = grounding_check("The stop is 4.", context)

    assert not check.passed
    assert errors and "4" in errors[0]
