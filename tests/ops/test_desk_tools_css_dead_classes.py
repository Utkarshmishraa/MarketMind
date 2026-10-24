from pathlib import Path
import re


CSS = Path(__file__).resolve().parents[2] / "mia/web/components/desk/DeskTools.module.css"


def test_retired_desk_back_style_is_not_shipped():
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    assert re.search(r"(?<![\w-])\.back\b", css) is None
