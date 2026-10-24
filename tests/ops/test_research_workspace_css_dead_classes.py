from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
DEAD_CLASSES = (
    "answer", "citation", "evidence", "fact", "heading", "pane", "paneHeading",
    "panes", "resultsPane", "scroll", "switcher",
)


def test_research_workspace_has_no_retired_layout_classes():
    css = (ROOT / "mia/web/components/ResearchWorkspace.module.css").read_text(encoding="utf-8")
    component = (ROOT / "mia/web/components/ResearchWorkspace.jsx").read_text(encoding="utf-8")

    for name in DEAD_CLASSES:
        assert not re.search(rf"(?<![\w-])\.{name}(?![\w-])", css), f"dead selector remains: .{name}"
        assert not re.search(rf"\bstyles\.{name}\b", component), f"component unexpectedly uses styles.{name}"
