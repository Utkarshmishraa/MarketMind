"""T-3837: the AI service's company-name rebuild in plain words. Old line (17 Nov 11:02): 'News universe refresh failed:
error URLError', which named neither the cause nor what happens next, and a rebuild that worked said nothing."""
from __future__ import annotations

from shared.observability import console_text


def test_a_failed_rebuild_says_the_cause_what_is_used_and_what_next():
    text = console_text.sentence("news_names_not_rebuilt error=ConnectionRefusedError held=the list built 23 h ago")
    assert text == ("News: company names for matching stories could not be rebuilt (connection refused"
                    " [ConnectionRefusedError]); the list built 23 h ago is used and the next news run tries again")


def test_a_rebuild_says_how_many_names():
    assert console_text.sentence("news_names_rebuilt stocks=209 names=1342") == (
        "News: company names for matching stories rebuilt from the instrument list: 209 traded stocks, 1342 names")
