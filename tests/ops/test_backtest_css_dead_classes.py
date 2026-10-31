"""T-1787 / T-2491: every class in the Backtest screens' CSS module is used by a component that imports it (as
<alias>.<name>). T-2491 retired Backtest.module.css and PaperLedger.module.css: Idea families, Paper, Outside calls, Day
review, Test a day and Tuning share BacktestScreens.module.css (one visual language), so a class a redesign leaves
behind fails here. Old file: .stamp and .paperRows were left from removed views."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "core" / "web"
MODULE = WEB / "components" / "backtesting" / "BacktestScreens.module.css"
IMPORT = re.compile(r"import\s+(\w+)\s+from\s+'[^']*BacktestScreens\.module\.css'")


def test_every_backtest_module_class_is_used():
    css = re.sub(r"/\*.*?\*/", "", MODULE.read_text(encoding="utf-8"), flags=re.S)
    classes = set(re.findall(r"(?m)^\s*\.([A-Za-z][\w-]*)", css))
    used: set[str] = set()
    importers = 0
    paths = [p for folder in ("backtesting", "paper-ledger") for p in (WEB / "components" / folder).glob("*.jsx")]   # its importers
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for alias in IMPORT.findall(text):
            importers += 1
            used |= set(re.findall(rf"\b{alias}\.(\w+)", text))
    assert importers, "no component imports BacktestScreens.module.css"
    assert sorted(classes - used) == []


def test_the_retired_backtest_modules_stay_deleted():
    for name in ("backtesting/Backtest.module.css", "paper-ledger/PaperLedger.module.css", "backtesting/backtest-summary.js"):
        assert not (WEB / "components" / name).exists(), name
