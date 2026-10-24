"""T-443 / F4 (time-awareness audit, 24 Oct 2026): no host-local or UTC "today" in service code.

The containers run on UTC (no TZ in compose, on purpose: data timestamps stay explicit), so a bare ``date.today()`` /
``datetime.now()`` is the PREVIOUS IST day from 00:00 to 05:30 IST, and ``datetime.now(timezone.utc).date()`` is the
UTC day. "Today" is the exchange's date in Asia/Kolkata: ``market_contracts.session_date.ist_today()`` (or
``orchestrator.clock.today()`` on the engine's clock seam). AST check over every Python file of mia (all packages, the
server and the top-level modules) and aiad/src, so a new call anywhere fails here.

KNOWN: files another work group of batch 3 is fixing right now (each may only go DOWN; remove the row when it is 0).
Never add a row to make a new call pass: use the helper."""
import ast
from datetime import datetime, timezone
from pathlib import Path

from market_contracts.session_date import ist_today

MIA = Path(__file__).resolve().parents[2]
ROOTS = (MIA, MIA.parent / "aiad" / "src")
SKIP_PARTS = {"tests", "node_modules", ".venv", "venv", "__pycache__", "web", ".next"}

# file (relative to the repo root) -> calls still allowed (owner group, why)
KNOWN = {
    "mia/server/src/services/data_fetcher.py": 16,         # G2 (time-awareness #13): IST date instead of date.today()
    "mia/server/src/services/candle_sync.py": 2,           # G2 (#13)
    "mia/server/src/controllers/broker_controller.py": 1,  # G2 (item 8): broker_controller.py:247 IST date
}

_UTC_NAMES = {"utc", "UTC", "_UTC"}


def _aliases(tree: ast.AST) -> tuple[set[str], set[str], set[str]]:
    """Local names bound to the datetime module, datetime.datetime and datetime.date (any import alias)."""
    mods, dts, dates = set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "datetime":
                    mods.add(a.asname or "datetime")
        elif isinstance(node, ast.ImportFrom) and node.module == "datetime":
            for a in node.names:
                if a.name == "datetime":
                    dts.add(a.asname or "datetime")
                elif a.name == "date":
                    dates.add(a.asname or "date")
    return mods, dts, dates


def _is(node: ast.AST, names: set[str], mods: set[str], attr: str) -> bool:
    """``node`` is a local alias in ``names`` or ``<datetime module alias>.<attr>``."""
    if isinstance(node, ast.Name):
        return node.id in names
    return (isinstance(node, ast.Attribute) and node.attr == attr and isinstance(node.value, ast.Name)
            and node.value.id in mods)


def _is_utc(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id in _UTC_NAMES
    return isinstance(node, ast.Attribute) and node.attr in _UTC_NAMES


def bare_today_calls(source: str, filename: str = "<src>") -> list[int]:
    tree = ast.parse(source, filename=filename)
    mods, dts, dates = _aliases(tree)
    hits = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        owner, attr = node.func.value, node.func.attr
        is_dt, is_date = _is(owner, dts, mods, "datetime"), _is(owner, dates, mods, "date")
        if attr == "today" and (is_dt or is_date):
            hits.append(node.lineno)                       # date.today() / datetime.today(): host-local
        elif attr == "now" and is_dt and not node.args and not node.keywords:
            hits.append(node.lineno)                       # datetime.now() without a timezone: host-local
        elif attr == "utcnow" and is_dt:
            hits.append(node.lineno)                       # datetime.utcnow(): naive UTC
        elif (attr == "date" and not node.args and isinstance(owner, ast.Call)
              and isinstance(owner.func, ast.Attribute) and owner.func.attr == "now"
              and _is(owner.func.value, dts, mods, "datetime")
              and any(_is_utc(a) for a in list(owner.args) + [k.value for k in owner.keywords])):
            hits.append(node.lineno)                       # datetime.now(timezone.utc).date(): the UTC day
    return hits


def _service_files():
    for root in ROOTS:
        for path in root.rglob("*.py"):
            if SKIP_PARTS.intersection(path.relative_to(root).parts) or path.name.startswith("test_"):
                continue
            yield path


def test_no_host_local_or_utc_today_in_service_code():
    repo = MIA.parent
    bad, over = [], []
    for path in _service_files():
        rel = path.relative_to(repo).as_posix()
        lines = bare_today_calls(path.read_text(encoding="utf-8"), rel)
        if not lines:
            continue
        if rel in KNOWN:
            if len(lines) > KNOWN[rel]:
                over.append(f"{rel}: {len(lines)} > {KNOWN[rel]} ({lines})")
            continue
        bad += [f"{rel}:{line}" for line in lines]
    assert bad == [] and over == [], ("use market_contracts.session_date.ist_today() (or orchestrator.clock.today()): "
                                      + ", ".join(bad + over))


def test_known_rows_name_existing_files():
    repo = MIA.parent
    assert all((repo / rel).is_file() for rel in KNOWN), "a KNOWN row names a file that no longer exists: delete it"


def test_the_scan_catches_every_form():
    src = """
import datetime as dtm
from datetime import date as _d, datetime as DT, timezone
a = _d.today()
b = DT.now()
c = DT.today()
d = dtm.date.today()
e = dtm.datetime.now()
f = DT.utcnow()
g = DT.now(timezone.utc).date()
h = DT.now(tz=timezone.utc).date()
ok1 = DT.now(timezone.utc)
ok2 = DT.now(IST).date()
"""
    assert bare_today_calls(src) == [4, 5, 6, 7, 8, 9, 10, 11]


def test_ist_today_crosses_midnight_at_ist_not_utc():
    assert ist_today(datetime(2026, 10, 8, 18, 29, tzinfo=timezone.utc)).isoformat() == "2026-10-08"   # 23:59 IST
    assert ist_today(datetime(2026, 10, 8, 18, 31, tzinfo=timezone.utc)).isoformat() == "2026-10-09"   # 00:01 IST
    assert ist_today(datetime(2026, 10, 8, 18, 31)).isoformat() == "2026-10-09"                        # naive = UTC
