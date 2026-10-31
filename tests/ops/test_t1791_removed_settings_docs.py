from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
# T-2529: the four docs this scanned were retired into the homes; every home doc is scanned instead
DOCS = tuple(ROOT / rel for rel in (
    "README.md", "CLAUDE.md", "AGENTS.md", "core/AGENTS.md", "ai/AGENTS.md", "docs/ARCHITECTURE.md", "docs/COMMANDS.md",
    "docs/OPERATIONS.md", "docs/DECISIONS.md", "docs/PROCESS.md", "docs/CURRENT_STATE.md", "docs/CODEX_PROMPT.md",
    "docs/MIGRATION_CHECKLIST.md", "docs/AI_MIGRATION_PLAN.md", "docs/designs/T-2507-one-job-per-page.md",
))
REMOVED_SETTINGS = (
    "SESSION_PRE_OPEN_FROM", "AIAD_MARKET_WINDOW_IST", "AI_WARM_WINDOW", "live_window_start",
    "blackout_weekdays", "SESSION_RECORDER_STOP_IST", "INSTRUMENTS_READY",
)


def test_current_docs_do_not_present_removed_settings_as_current():
    text = "\n".join(path.read_text(encoding="utf-8") for path in DOCS)
    for name in REMOVED_SETTINGS:
        assert name not in text, f"stale setting reference remains in current docs: {name}"
