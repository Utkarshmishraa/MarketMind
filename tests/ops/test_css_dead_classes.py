"""Retired CSS-module selectors stay deleted (Codex T-1786, T-1789, T-1798, T-1807, T-1808, T-2515; one shared check).

Each entry names a module and the class names its components no longer use. A selector coming back fails the test.
Comments are ignored, so a note naming an old class is fine.
"""
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "core" / "web" / "components"

RETIRED = {
    "DevelopmentBoard.module.css": ("header",),
    "backtesting/MyStrategies.module.css": ("tabs", "tab"),
    "chart/LiveChart.module.css": ("keys", "chip", "grow", "toggles"),   # T-2515: the old indicator toggle chips
    # T-2515: the old Options screen (strip, rail, question panel, index rows) and the unused fact-row tone classes
    "market-insight/InsightScreen.module.css": (
        "bandCard", "bandHead", "bandValue", "bandSkeleton", "bandSkeletonSub", "bandSkeletonAge", "answer",
        "answerTitle", "btnPri", "card", "cardHead", "controlLearn", "controlTour", "crit", "cutChip", "down",
        "footer", "indexName", "indexRow", "indexRows", "indexSpark", "kv", "lead", "main", "microMarker",
        "microTrack", "ok", "popover", "provenance", "qBtn", "qSub", "qTitle", "questionPanel", "rail", "railHead",
        "root", "screen", "sessionDots", "sr", "strip", "tableFold", "two", "up", "view", "whyBtn", "win", "wrap",
        "wrapCell", "wrapHead",
    ),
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
    # T-2507: the Dashboard's option-chain, market-news and to-approve cards and the (i) notes left; the plan card is 3 lines
    # T-2507 H: the square heatmap's map box is .heat with .heatMap inside; the old fixed-height box and skeleton left
    # T-2515: the index tiles, the old desk panel, strip, glossary card and board grid of the pre-template Dashboard
    "dashboard/Dashboard.module.css": (
        "caption", "chain", "chainHead", "chains", "news", "table", "tag", "why", "whyText", "whyWrap", "wrapCell",
        "heatScroll", "heatSkeletonTile", "board", "budget", "budgetText", "card", "cardHead", "cell", "chip",
        "chips", "contractDetails", "empty", "fillBody", "footer", "freshChip", "ghost", "glossary", "grow",
        "h3Note", "help", "helpMenu", "idxChg", "idxEmpty", "idxGroup", "idxLast", "idxMoveLabel", "idxName",
        "idxOpen", "idxRange", "idxTile", "idxTileSkeleton", "idxWhy", "kpi", "kpiHead", "loading", "marketLine",
        "marketPanels", "meter", "n", "optCol", "panel", "phoneAge", "phoneFooter", "pill", "reason", "root",
        "srOnly", "stat", "title", "top", "wide",
    ),
    "dashboard/NiftyPlanCard.module.css": ("card", "meta", "status", "text", "path", "stale", "note"),
    # T-2515 (31 Oct sweep): selectors no component, template-built name or composes reaches. The tone classes read
    # through s[tone] were proved unused too: no Facts row carries a tone (Questions.jsx), and the Stat / IconButton tones
    # are bull / bear / watch / undefined, never hold / primary (IconButton's unused tone prop is deleted with them).
    "../app/portfolio/portfolio.module.css": ("donut", "emptyHoldingsMeta", "holdingsReadMeta", "importedPanel",
                                              "kiteBroker", "kitePositionsNote", "kiteVisual", "kiteVisualHead",
                                              "portfolioContent", "section"),
    "market-insight/MarketInsight.module.css": ("header", "hold", "linkBtn", "noticeCompact", "noticeLink", "page", "rules",
                                                "strikeItem", "tab", "tabs"),
    "ui/ui.module.css": ("pill", "primary"),
    "ManualTradeJournal.module.css": ("span4",),
}


@pytest.mark.parametrize("module", sorted(RETIRED))
def test_retired_selectors_are_not_shipped(module):
    css = re.sub(r"/\*.*?\*/", "", (WEB / module).read_text(encoding="utf-8"), flags=re.S)
    # T-2515: a compound selector (.iconButton.primary) names its class too, so no look-behind before the dot
    back = sorted(name for name in RETIRED[module] if re.search(rf"\.{name}(?![\w-])", css))
    assert back == [], f"{module}: retired selectors are back: {back}"
    if module == "market-insight/InsightScreen.module.css":
        assert "@keyframes band-shimmer" not in css
