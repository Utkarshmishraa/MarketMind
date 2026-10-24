from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
CSS = ROOT / "mia/web/components/ai/AiBoard.module.css"
RETIRED_CLASSES = (
    "page", "stats", "chips", "headerTile", "headerLabel", "headerNote", "reasons", "spark",
    "filters", "storyHeading", "more", "newsPage", "newsScroll",
)
ACTIVE_CLASSES = ("note", "command", "copy", "story", "storyMeta", "storyLink", "sourceLink", "why2")


def test_ai_stylesheet_only_keeps_classes_used_by_its_components():
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    selectors = {name for name in (*RETIRED_CLASSES, *ACTIVE_CLASSES) if re.search(rf"(?<![\w-])\.{name}\b", css)}
    assert selectors == set(ACTIVE_CLASSES), f"unexpected AI style classes: {sorted(selectors ^ set(ACTIVE_CLASSES))}"
