from stats import mean, spread


def report_summary(values):
    """Return a one-line text summary: count, average (one decimal) and spread."""
    return f"n={len(values)} avg={mean(values):.1f} spread={spread(values)}"
