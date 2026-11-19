"""T-4141: the server's candle list per range and the page's list are one list.

Root cause: chart_history_service.RANGE_INTERVALS (served in the history answer's ``limits``) left out 1-minute for the
1M range while core/web/lib/chart-history.js RANGE_TIMEFRAMES offered it (T-3987: minute candles reach 60 days back).
The page adds the week (built in the browser from day candles); every other entry must be the same."""
import re
from pathlib import Path

from src.services import chart_history_service as svc

PAGE = Path(__file__).resolve().parents[2] / "web" / "lib" / "chart-history.js"


def _page_table() -> dict[str, list[str]]:
    body = re.search(r"export const RANGE_TIMEFRAMES = \{(.*?)\n\};", PAGE.read_text(encoding="utf-8"), re.S).group(1)
    table = {}
    for key, items in re.findall(r"'?(\w+)'?:\s*\[([^\]]*)\]", body):
        table[key] = [i.strip().strip("'") for i in items.split(",") if i.strip()]
    return table


def test_the_server_list_per_range_is_the_pages_without_the_browser_built_week():
    page = {key: [t for t in frames if t != "week"] for key, frames in _page_table().items()}
    assert page == svc.RANGE_INTERVALS
    assert "minute" in svc.RANGE_INTERVALS["1M"]
