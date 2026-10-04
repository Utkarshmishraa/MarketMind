from datetime import date

from workdays import business_days


def test_full_work_week():
    assert business_days(date(2024, 1, 1), date(2024, 1, 5)) == 5


def test_across_a_weekend():
    assert business_days(date(2024, 1, 1), date(2024, 1, 8)) == 6


def test_weekend_only_and_single_day():
    assert business_days(date(2024, 1, 6), date(2024, 1, 7)) == 0
    assert business_days(date(2024, 1, 1), date(2024, 1, 1)) == 1
