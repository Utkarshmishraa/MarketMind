from report import report_summary
from stats import mean


def test_summary_line():
    assert report_summary([1, 2, 3, 4]) == "n=4 avg=2.5 spread=3"


def test_mean_is_not_floored():
    assert mean([1, 2]) == 1.5
    assert mean([4, 4]) == 4
