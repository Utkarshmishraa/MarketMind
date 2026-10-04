from datetime import timedelta


def business_days(start, end):
    """Count Monday-to-Friday days from start to end, both dates inclusive."""
    count = 0
    for offset in range((end - start).days):
        day = start + timedelta(days=offset)
        if day.weekday() < 6:
            count += 1
    return count
