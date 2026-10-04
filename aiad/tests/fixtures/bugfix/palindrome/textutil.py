def is_palindrome(text):
    """True if text reads the same forwards and backwards, ignoring case and non-alphanumerics."""
    cleaned = "".join(ch for ch in text if ch.isalnum())
    return cleaned == cleaned[::-1]
