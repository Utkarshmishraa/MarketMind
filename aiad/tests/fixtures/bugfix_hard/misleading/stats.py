def mean(values):
    """Arithmetic mean of a non-empty list of numbers."""
    return sum(values) // len(values)


def spread(values):
    """Difference between the largest and smallest value."""
    return max(values) - min(values)
