"""T-508 (live, 9 Oct 2026): a desk answer that wrote a date in words ("9 Oct 2026") was refused because "2026" was not
in the evidence. Written dates are calendar references, not market figures; bare numbers are still checked."""
from aiad.intelligence.grounding import figures_in, ungrounded


def test_written_dates_are_not_figures():
    for text in ("On 9 Oct 2026 the stop was 95.5", "Oct 9, 2026: stop 95.5", "13th Oct expiry, stop 95.5",
                 "since October 2026 the stop is 95.5", "on 9 October the stop was 95.5"):
        assert [f.raw for f in figures_in(text)] == ["95.5"], text


def test_the_live_failure_now_passes_and_invented_figures_still_fail():
    assert ungrounded(["On 9 Oct 2026 the stop was 95.5"], {"stop": 95.5}) == []
    assert ungrounded(["entry 2026"], {"stop": 95.5}) == ["2026"]            # a bare number is still checked
    assert ungrounded(["On 9 Oct 2026 the stop was 97"], {"stop": 95.5}) == ["97"]


def test_a_four_digit_strike_after_a_month_is_still_checked():
    assert ungrounded(["buy the DEC 2400 CE"], {"strike": 2500}) == ["2400"]
    assert ungrounded(["Oct 9 2500 is the level"], {"x": 1}) == ["2500"]       # no comma: not read as a year


def test_t516_month_words_do_not_hide_unrelated_figures():
    probes = (
        ("RSI at 72 may signal overbought", "72"),
        ("A move of 35 March higher", "35"),
        ("premium 85 June expiry", "85"),
        ("RSI near 72 May 2026", "72"),
    )
    for text, expected in probes:
        assert expected in ungrounded([text], {"price": 1}), text


def test_t516_recognizes_exchange_and_numeric_date_forms():
    for text in ("On 9-Oct-2026 the stop was 95.5", "On 09/10/2026 the stop was 95.5",
                 "On 09-10-2026 the stop was 95.5", "On Oct 9 2026 the stop was 95.5",
                 "On 9.10.2026 the stop was 95.5"):
        assert [f.raw for f in figures_in(text)] == ["95.5"], text
