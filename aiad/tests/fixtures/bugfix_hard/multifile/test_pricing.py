from pricing import order_total


def test_no_discount():
    assert order_total([(10.0, 2), (5.0, 1)]) == 25.0


def test_percentage_discount():
    assert order_total([(10.0, 2), (5.0, 1)], 20) == 20.0
    assert order_total([(100.0, 1)], 50) == 50.0
