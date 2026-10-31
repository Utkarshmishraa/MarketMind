from seqs import unique


def test_removes_duplicates():
    assert sorted(unique([1, 1, 2])) == [1, 2]


def test_keeps_first_appearance_order():
    assert unique([3, 1, 3, 2, 1]) == [3, 1, 2]
    assert unique(["b", "a", "b"]) == ["b", "a"]
