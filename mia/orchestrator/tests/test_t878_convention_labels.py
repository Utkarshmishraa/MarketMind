"""T-878 (industry-standard audit 16 Oct 2026): the house minimums with no primary source and no calibration are
labelled CONVENTION where they live: ideas.yaml options.min_days_to_expiry 7 and staged.min_days_to_expiry 6, and
risk.yaml option_quality.min_days_to_expiry 1. The equity entry cut-off is 0 (the sourced CM_CAS continuous close,
T-874); a house margin above 0 would have to carry the CONVENTION label."""
from __future__ import annotations

from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[2] / "config"
LABEL = "CONVENTION (T-878): house margin, no primary source and not calibrated"


def _window(text: str, needle: str, before: int = 2) -> str:
    """The key's own line plus the `before` comment lines above it (the label may sit inline or just above)."""
    lines = text.splitlines()
    i = next(n for n, line in enumerate(lines) if line.strip().startswith(needle))
    return "\n".join(lines[max(0, i - before):i + 1])


def _block_window(text: str, block: str, needle: str, before: int = 2) -> str:
    lines = text.splitlines()
    start = next(n for n, line in enumerate(lines) if line.startswith(f"{block}:"))
    i = next(n for n in range(start + 1, len(lines)) if lines[n].strip().startswith(needle))
    return "\n".join(lines[max(0, i - before):i + 1])


def test_ideas_min_days_to_expiry_7_and_6_are_labelled_convention():
    raw = (CONFIG / "ideas.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert data["options"]["min_days_to_expiry"] == 7 and data["staged"]["min_days_to_expiry"] == 6   # values unchanged
    assert LABEL in _block_window(raw, "options", "min_days_to_expiry:")
    assert LABEL in _block_window(raw, "staged", "min_days_to_expiry:")


def test_risk_min_days_to_expiry_1_is_labelled_convention():
    raw = (CONFIG / "risk.yaml").read_text(encoding="utf-8")
    assert yaml.safe_load(raw)["option_quality"]["min_days_to_expiry"] == 1
    assert LABEL in _window(raw, "min_days_to_expiry:", before=3)


def test_equity_cutoff_has_no_house_margin_or_is_labelled_convention():
    raw = (CONFIG / "risk.yaml").read_text(encoding="utf-8")
    minutes = yaml.safe_load(raw)["idea_gate"]["equity_entry_cutoff_minutes_before_close"]
    window = _window(raw, "equity_entry_cutoff_minutes_before_close:", before=4)
    assert minutes == 0 or "CONVENTION" in window, "a house margin before the close must be labelled CONVENTION"
    assert "CONVENTION" in window   # the rule for any future margin is stated where the key lives
