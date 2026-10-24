from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]


def test_my_strategies_module_has_no_retired_tab_selectors():
    css = (ROOT / "mia/web/components/backtesting/MyStrategies.module.css").read_text(encoding="utf-8")
    for name in ("tabs", "tab"):
        assert not re.search(rf"(?<![\w-])\.{name}(?![\w-])", css), f"retired selector remains: .{name}"
