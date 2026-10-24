from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
CSS = ROOT / "mia/web/components/system/SystemWorkspace.module.css"
RETIRED_LAYOUT_CLASSES = (
    "page", "header", "readOnly", "sections", "tabs", "viewPage", "viewBody", "column", "card",
    "summaryTitle", "freshness", "info", "body", "jobList", "warning", "quiet", "readiness",
    "searchLabel", "settingsGroup", "valueLines", "fold", "kiteUse",
)


def test_retired_system_layout_classes_are_not_shipped():
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    selectors = {name for name in RETIRED_LAYOUT_CLASSES if re.search(rf"(?<![\w-])\.{name}\b", css)}
    assert selectors == set(), f"unused retired System layout selectors remain: {sorted(selectors)}"
