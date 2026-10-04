from mathx import sum_to_n


def test_small():
    assert sum_to_n(3) == 6


def test_one_and_zero():
    assert sum_to_n(1) == 1
    assert sum_to_n(0) == 0
