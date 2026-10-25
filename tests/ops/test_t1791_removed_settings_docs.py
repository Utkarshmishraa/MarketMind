from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DOCS = (
    ROOT / "docs/RTX5070TI_SETUP.md",
    ROOT / "docs/designs/time-awareness-audit.md",
    ROOT / "docs/reviews/2026-10/15-defect-batch-2.md",
    ROOT / "docs/reviews/2026-10/ai-resource-panel-2026-10-08.md",
)
REMOVED_SETTINGS = (
    "SESSION_PRE_OPEN_FROM", "AIAD_MARKET_WINDOW_IST", "AI_WARM_WINDOW", "live_window_start",
    "blackout_weekdays", "SESSION_RECORDER_STOP_IST", "INSTRUMENTS_READY",
)


def test_current_docs_do_not_present_removed_settings_as_current():
    text = "\n".join(path.read_text(encoding="utf-8") for path in DOCS)
    for name in REMOVED_SETTINGS:
        assert name not in text, f"stale setting reference remains in current docs: {name}"
