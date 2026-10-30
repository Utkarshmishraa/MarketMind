"""T-2446: the holding decision wording is facts about the evidence, never advice (decision support only)."""
import re

from src.services import position_intelligence as pi

ADVICE = re.compile(r"\b(exit|redeploy|rotate|buy|sell|accumulate|book|average|add (more|aggressively)|initiat)", re.I)


def test_labels_and_actions_carry_no_advice_verbs():
    for table in (pi._ACTION_META, pi._ACTION_META_NO_POSITION):
        assert set(table) == {"ADD_AGGRESSIVE", "ADD_ON_DIPS", "HOLD", "HOLD_WITH_STOP", "BOOK_PARTIAL", "EXIT", "ROTATE"}
        for key, meta in table.items():
            assert not ADVICE.search(meta["label"]), (key, meta["label"])
            assert not ADVICE.search(meta["action"]), (key, meta["action"])


def test_averaging_and_stretch_notes_are_facts():
    for pnl in (None, 5.0, -8.0, -30.0):
        note = pi._averaging_verdict(70.0, "bullish", pnl, 70.0, 60.0)["note"]
        assert not ADVICE.search(note), note
    stretched = pi._partial_exit(40.0, 30.0, 30.0, {})
    assert not ADVICE.search(stretched["note"]), stretched
