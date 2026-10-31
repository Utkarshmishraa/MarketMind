from textlib import clean_label_3, format_percent, parse_duration


def test_parse_duration():
    assert parse_duration("45s") == 45
    assert parse_duration("2h") == 7200
    assert parse_duration("1h30m") == 5400
    assert parse_duration("10m5s") == 605


def test_other_helpers_still_work():
    assert clean_label_3("  a   b  ") == "a b"
    assert format_percent(0.256) == "25.6%"
