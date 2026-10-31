from textutil import is_palindrome


def test_plain():
    assert is_palindrome("level")
    assert not is_palindrome("hello")


def test_ignores_case_and_punctuation():
    assert is_palindrome("RaceCar")
    assert is_palindrome("A man, a plan, a canal: Panama")
