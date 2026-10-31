def clamp(value, low, high):
    """Limit value to the inclusive range [low, high]."""
    if value < low:
        return high
    if value > high:
        return low
    return value
