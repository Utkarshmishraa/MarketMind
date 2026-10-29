"""T-1292 (live 22 Oct 10:15, RELIANCE NOV 1190 PE): the AI assistant called a BUY PE 'a long-side idea' and said the
data was live with nothing missing while the option had no quote. The evidence now states the market view and the
quote state, and an answer naming the opposite view is not shown."""
from orchestrator.desk_ai_router import contradicts_direction
from orchestrator.explain import idea_direction, idea_evidence

PUT = {"idea_id": "i1", "symbol": "RELIANCE", "side": "BUY", "status": "ACTIVE",
       "contract": {"tradingsymbol": "RELIANCE26NOV1190PE", "option_type": "PE"}}


def test_buying_a_put_is_bearish_and_buying_a_call_bullish():
    assert idea_direction(PUT).startswith("bearish")
    assert idea_direction({**PUT, "contract": {"option_type": "CE"}}).startswith("bullish")
    assert idea_direction({"side": "BUY"}) == "bullish view (stock)"


def test_evidence_carries_direction_not_the_bare_side():
    idea = idea_evidence(PUT, {"mode": "LIVE"})["idea"]
    assert idea["direction"].startswith("bearish") and "side" not in idea
    assert "card_state.quote" in idea["data_mode_note"]


def test_an_answer_with_the_opposite_view_is_refused():
    wrong = "Why it fired: It is a long-side idea with an entry at 34.05."
    assert contradicts_direction(wrong, idea_direction(PUT))
    assert not contradicts_direction("Why it fired: a bearish view on RELIANCE.", idea_direction(PUT))
    assert not contradicts_direction(wrong, None)
