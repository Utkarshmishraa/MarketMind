"""T-1787: every class in the Backtest CSS module is used by a page that imports it, either as styles.<name> or as a
tone name that backtesting/model.js hands to a styles[...] lookup ('gain' / 'loss'). Old file: .stamp and .paperRows
were left from removed views (an earlier attempt wrongly deleted .gain, which the tone lookups still use)."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "mia" / "web"
FOLDER = WEB / "components" / "backtesting"
MODULE = FOLDER / "Backtest.module.css"


def test_every_backtest_module_class_is_used():
    classes = set(re.findall(r"(?m)^\s*\.([A-Za-z][\w-]*)", MODULE.read_text(encoding="utf-8")))
    sources = [p.read_text(encoding="utf-8") for p in FOLDER.glob("*.jsx")]   # its importers live in this folder
    sources = [s for s in sources if "Backtest.module.css" in s]
    assert sources, "no component imports Backtest.module.css"
    static = {m for s in sources for m in re.findall(r"styles\.(\w+)", s)}
    model = (FOLDER / "model.js").read_text(encoding="utf-8")
    tones = set(re.findall(r"'(gain|loss)'", model)) if any("styles[" in s for s in sources) else set()
    assert {"gain", "loss"} <= classes & tones, "the tone classes styles[...Tone] resolves to must stay"
    assert sorted(classes - static - tones) == []
