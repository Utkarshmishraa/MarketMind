"""T-443 (01 F8, D12): no host-local `date.today()` in the services that file trading records; they use the one IST
helper (market_contracts.session_date.ist_today). AST check, so a new call anywhere in these packages fails here."""
import ast
from datetime import datetime, timezone
from pathlib import Path

from market_contracts.session_date import ist_today

MIA = Path(__file__).resolve().parents[2]
PACKAGES = ("orchestrator", "trade_tracker", "insight_data")


def _date_today_calls(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)):
            continue
        owner, attr = node.func.value.id, node.func.attr
        if attr == "today" and owner in ("date", "_date", "datetime", "_datetime"):
            hits.append(node.lineno)                       # date.today() / datetime.today(): host-local
        elif attr == "now" and owner in ("datetime", "_datetime") and not node.args and not node.keywords:
            hits.append(node.lineno)                       # datetime.now() without a timezone: host-local
    return hits


def test_no_host_local_date_today_in_service_code():
    bad = []
    for pkg in PACKAGES:
        for path in (MIA / pkg).rglob("*.py"):
            if "tests" in path.parts:
                continue
            bad += [f"{path.relative_to(MIA)}:{line}" for line in _date_today_calls(path)]
    assert bad == [], "use market_contracts.session_date.ist_today(): " + ", ".join(bad)


def test_ist_today_crosses_midnight_at_ist_not_utc():
    assert ist_today(datetime(2026, 10, 8, 18, 29, tzinfo=timezone.utc)).isoformat() == "2026-10-08"   # 23:59 IST
    assert ist_today(datetime(2026, 10, 8, 18, 31, tzinfo=timezone.utc)).isoformat() == "2026-10-09"   # 00:01 IST
    assert ist_today(datetime(2026, 10, 8, 18, 31)).isoformat() == "2026-10-09"                        # naive = UTC
