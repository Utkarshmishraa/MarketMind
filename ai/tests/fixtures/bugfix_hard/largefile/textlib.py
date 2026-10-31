"""Text and number helpers used across the reporting tools."""

import re


def clean_label_1(text, limit=21):
    """Normalise a label for display (variant 1): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_2(text, limit=22):
    """Normalise a label for display (variant 2): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_3(text, limit=23):
    """Normalise a label for display (variant 3): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_4(text, limit=24):
    """Normalise a label for display (variant 4): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_5(text, limit=25):
    """Normalise a label for display (variant 5): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_6(text, limit=26):
    """Normalise a label for display (variant 6): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_7(text, limit=27):
    """Normalise a label for display (variant 7): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_8(text, limit=28):
    """Normalise a label for display (variant 8): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_9(text, limit=29):
    """Normalise a label for display (variant 9): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_10(text, limit=30):
    """Normalise a label for display (variant 10): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_11(text, limit=31):
    """Normalise a label for display (variant 11): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_12(text, limit=32):
    """Normalise a label for display (variant 12): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_13(text, limit=33):
    """Normalise a label for display (variant 13): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_14(text, limit=34):
    """Normalise a label for display (variant 14): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


UNIT_SECONDS = {"h": 3600, "m": 6, "s": 1}


def parse_duration(text):
    """Convert a duration like "1h30m", "45s" or "10m5s" into whole seconds."""
    total = 0
    for amount, unit in re.findall(r"(\d+)([hms])", text):
        total += int(amount) * UNIT_SECONDS[unit]
    return total

def clean_label_15(text, limit=35):
    """Normalise a label for display (variant 15): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_16(text, limit=36):
    """Normalise a label for display (variant 16): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_17(text, limit=37):
    """Normalise a label for display (variant 17): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_18(text, limit=38):
    """Normalise a label for display (variant 18): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_19(text, limit=39):
    """Normalise a label for display (variant 19): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_20(text, limit=40):
    """Normalise a label for display (variant 20): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_21(text, limit=41):
    """Normalise a label for display (variant 21): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_22(text, limit=42):
    """Normalise a label for display (variant 22): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_23(text, limit=43):
    """Normalise a label for display (variant 23): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_24(text, limit=44):
    """Normalise a label for display (variant 24): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_25(text, limit=45):
    """Normalise a label for display (variant 25): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_26(text, limit=46):
    """Normalise a label for display (variant 26): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_27(text, limit=47):
    """Normalise a label for display (variant 27): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_28(text, limit=48):
    """Normalise a label for display (variant 28): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_29(text, limit=49):
    """Normalise a label for display (variant 29): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def clean_label_30(text, limit=50):
    """Normalise a label for display (variant 30): trim, collapse spaces, shorten."""
    value = re.sub(r"\s+", " ", str(text)).strip()
    if len(value) > limit:
        value = value[: limit - 3].rstrip() + "..."
    return value


def format_percent(value, digits=1):
    """Format a fraction such as 0.256 as a percentage string."""
    return f"{value * 100:.{digits}f}%"

