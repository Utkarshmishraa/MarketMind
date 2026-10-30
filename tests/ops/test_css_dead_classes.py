"""Retired CSS-module selectors stay deleted (Codex T-1786, T-1789, T-1798, T-1807, T-1808; one shared check).

Each entry names a module and the class names its components no longer use. A selector coming back fails the test.
Comments are ignored, so a note naming an old class is fine.
"""
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "mia" / "web" / "components"

RETIRED = {
    "ResearchWorkspace.module.css": ("answer", "citation", "evidence", "fact", "heading", "pane", "paneHeading",
                                     "panes", "resultsPane", "scroll", "switcher"),
    "DevelopmentBoard.module.css": ("header",),
    "backtesting/MyStrategies.module.css": ("tabs", "tab"),
    "WorkspaceOperations.module.css": ("backdrop", "board", "boardScroll", "column", "dialog", "jobList",
                                       "jobsLayout", "tag", "ticket", "ticketMeta"),
    "system/SystemWorkspace.module.css": ("page", "header", "readOnly", "sections", "tabs", "viewPage", "viewBody",
                                          "column", "card", "summaryTitle", "freshness", "info", "body", "jobList",
                                          "warning", "quiet", "readiness", "searchLabel", "settingsGroup",
                                          "valueLines", "fold", "kiteUse"),
    "chart/LiveChart.module.css": ("keys",),
    "market-insight/InsightScreen.module.css": ("bandCard", "bandHead", "bandValue", "bandSkeleton",
                                                "bandSkeletonSub", "bandSkeletonAge"),
    "ai/AiBoard.module.css": ("page", "stats", "chips", "headerTile", "headerLabel", "headerNote", "reasons", "spark",
                              "filters", "storyHeading", "more", "newsPage", "newsScroll"),
    "personal/PersonalTrades.module.css": (
        "acts", "band", "bandLine", "bandToggle", "body", "budget", "card", "chips", "file", "fileHead",
        "flow", "foot", "gloss", "glyph", "grid", "groupHead", "k", "kind", "kpiRow", "laneSkeleton", "list",
        "listCol", "listHead", "loadingStrip", "lvK", "lvSecondary", "lvValues", "notes", "pageActs", "pop",
        "pre", "rLevels", "rMain", "rName", "rSide", "rSpot", "rSub", "rTags", "rangeBox", "reconcileContainer",
        "root", "row", "sentence", "side", "skeletonBasis", "skeletonLabel", "skeletonToggle", "skeletonValue",
        "stHead", "stN", "statusActs", "step", "strip", "sumGrid", "summary", "summaryInfo", "tour", "two",
        "viewFull", "viewSeg", "viewShort", "views",
    ),
    "desk/DeskTools.module.css": ("back",),
    "desk/Desk.module.css": ("more",),
}


@pytest.mark.parametrize("module", sorted(RETIRED))
def test_retired_selectors_are_not_shipped(module):
    css = re.sub(r"/\*.*?\*/", "", (WEB / module).read_text(encoding="utf-8"), flags=re.S)
    back = sorted(name for name in RETIRED[module] if re.search(rf"(?<![\w-])\.{name}(?![\w-])", css))
    assert back == [], f"{module}: retired selectors are back: {back}"
    if module == "market-insight/InsightScreen.module.css":
        assert "@keyframes band-shimmer" not in css
