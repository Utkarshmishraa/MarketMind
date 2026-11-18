"""T-4121 (v2 migration audit, 19 Nov 2026): every exchange session time a process decides on reads the one session
owner, ``core/shared/session.py`` (config/session_schedule.yaml), never a literal of its own (CLAUDE.md "Every process is
time-aware"). From 7 Dec 2026 (SEBI CAS review, era NSE-CAS-2026-12) stocks trade to 15:30, F&O to 15:45 and the
closing auction moves to 15:30-15:45, so a copied 15:15 / 15:30 / 15:40 silently goes wrong on that day.

This guard is ZERO-TOLERANCE, narrower and stricter than the T-492 ratchet (core/ideas/tests/
test_t492_session_time_literals.py, which counts every 08:00-16:59 clock literal and still lists policy times to move):
it fails on ANY exchange session time outside the session owner and its config, except the reasoned KEEP entries
below, each a fact that is not an NSE session decision (a broker's square-off time, another exchange's hours, a
recorded alert time) at its exact count. There is no "to fix later" allowance: a new hit is moved to the owner
(``grid_open``, ``bar_grid_anchor``, ``window``, ``open_time`` / ``close_time``, ``resolve_time`` anchors such as
"CM_CAS.open+15m", ``fetch_start`` / ``fetch_end``) in the change that writes it.

What a session time is: every clock time of a trading phase of a REGULAR NSE era in config/session_schedule.yaml
(pre-open and its phases, continuous, closing auction and its phases, index freeze, the official close, the expiring
index end, the option expiry instants), read from the file itself so a new era widens the set. Special sessions
(Muhurat) are left out: their afternoon times are not regular decisions. Forms counted (comments and Python docstrings
stripped):
  CLOCK   "09:15" / '15:30' in code; also unquoted in YAML / conf / shell / PowerShell
  TIME    time(9, 15) / dtime(15, 30) / datetime.time(9, 15)
  ARITH   9 * 60 + 15 minute arithmetic
  PAIR    (9, 15) / [15, 30] hour-minute pairs
  KWARG   hour=9, minute=15
  DATETIME datetime(2026, 1, 1, 9, 15) (a fixed instant carrying a session time)
  MINUTE  555 / 930 / 940 / 945 minute-of-day counts (09:15, 15:30, 15:40, 15:45)
"""
from __future__ import annotations

import os
import re
import sys
from datetime import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))

import shared.session  # noqa: E402

SCAN = ["core", "ai", "deploy", "scripts"]
OWNER_FILES = {"core/shared/session.py", "core/config/session_schedule.yaml", "core/config/market_calendar.json",
               # documentation of every value where it lives (its own guard) and rule history: they decide nothing
               "core/config/settings_registry.yaml", "core/config/rule_changelog.yaml"}
SKIP_DIRS = {"node_modules", ".next", ".venv", "venv", "__pycache__", "tests", "test", "e2e", "__tests__", "fixtures",
             "coverage", "playwright-report", "test-results", "dist", "build", ".git", "evidence", "reports", "docs"}
CODE = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
CONFIG = {".yaml", ".yml", ".conf", ".sh", ".ps1", ".psm1", ".cmd", ".toml", ".ini", ".env"}
NOT_DECISIONS = ("postclose", "trade_modification_end")   # after-trading facts nobody decides a trade on
MINUTE_COUNTS = (555, 930, 940, 945)                       # distinctive enough to count as bare numbers

# path -> (exact count, 'KEEP: reason'): only facts that are not an NSE session decision; never a "fix later" entry
KEEP: dict[str, tuple[int, str]] = {
    "core/config/broker_rules.yaml": (2, "KEEP: Zerodha MIS square-off of other stocks 15:25 (a broker fact cited in the file, regular + Muhurat rows), not an NSE session time"),
    "core/config/gift_nifty.yaml": (1, "KEEP: GIFT NIFTY session 1 close 15:40 at NSE IX (another exchange, cited in the file); config/session_schedule.yaml holds NSE segments only"),
    "core/config/research_strategies.yaml": (1, "KEEP: user_strategies latest_exit 15:20, the upper bound a user may type for a research strategy's exit (a policy bound, UNCALIBRATED), not a session decision"),
    "core/backtest/tools/locate_alerts.py": (1, "KEEP: a recorded reference alert of 30 Sep 2026 posted at 09:15 (data, not a rule)"),
}


def session_times() -> set[time]:
    """Every clock time of a trading phase of a regular NSE era (read from the schedule file itself)."""
    out: set[time] = set()
    for era in shared.session.load().eras:
        out |= {t for t in (era.index_option_expiry_instant, era.stock_option_expiry_instant) if t}
        for seg in era.segments.values():
            for key, value in seg.items():
                if key in NOT_DECISIONS:
                    continue
                for v in (value.values() if isinstance(value, dict) else [value]):
                    out |= {x for x in (v if isinstance(v, tuple) else (v,)) if isinstance(x, time)}
    return out


def patterns(times: set[time]) -> dict[str, re.Pattern]:
    clock = "|".join(sorted({f"{t.hour:02d}:{t.minute:02d}" for t in times}))
    pair = "|".join(sorted({rf"0?{t.hour}\s*,\s*{t.minute:02d}" if t.minute < 10 else rf"0?{t.hour}\s*,\s*{t.minute}"
                            for t in times}))
    arith = "|".join(sorted({rf"0?{t.hour}\s*\*\s*60\s*\+\s*{t.minute}" for t in times if t.minute}))
    kwarg = "|".join(sorted({rf"hour\s*=\s*{t.hour}\s*,\s*minute\s*=\s*{t.minute}" for t in times}))
    minutes = "|".join(str(t.hour * 60 + t.minute) for t in sorted(times) if t.hour * 60 + t.minute in MINUTE_COUNTS)
    out = {
        "CLOCK": re.compile(rf"(?<![\d:.T/-])(?:{clock})(?::00)?(?![\d:])"),
        "TIME": re.compile(rf"time\(\s*(?:{pair})\s*[,)]"),
        "ARITH": re.compile(rf"(?<![\w.])(?:{arith})(?!\d)"),
        "PAIR": re.compile(rf"(?<![\w\]])[(\[]\s*(?:{pair})\s*[)\]]"),
        "KWARG": re.compile(rf"(?:{kwarg})(?!\d)"),
        "DATETIME": re.compile(rf"datetime\(\s*\d{{4}}\s*,\s*\d{{1,2}}\s*,\s*\d{{1,2}}\s*,\s*(?:{pair})(?!\d)"),
    }
    if minutes:
        out["MINUTE"] = re.compile(rf"(?<![\w.:])(?:{minutes})(?![\w.:])")
    return out


_COMMENT_CONFIG = re.compile(r"<#.*?#>|(?:^|\s)(?:#|REM\s)[^\r\n]*", re.S | re.M)
_COMMENT_PY = re.compile(r"(?:^|\s)#[^\r\n]*", re.M)
_COMMENT_JS = re.compile(r"/\*.*?\*/|(?:^|\s)//[^\r\n]*", re.S | re.M)
_DOCSTRING = re.compile(r'"""(?:.|\n)*?"""|\'\'\'(?:.|\n)*?\'\'\'')


def code_of(rel: str, text: str) -> str:
    """The text a decision can live in: comments and Python docstrings removed."""
    ext = Path(rel).suffix.lower()
    if ext in CONFIG:
        return _COMMENT_CONFIG.sub("", text)
    if ext == ".py":
        return _COMMENT_PY.sub("", _DOCSTRING.sub('""', text))
    return _COMMENT_JS.sub("", text)


def hits(rel: str, text: str, pats: dict[str, re.Pattern] | None = None) -> list[str]:
    pats = pats or patterns(session_times())
    body = code_of(rel, text)
    out = []
    for name, p in pats.items():
        if name == "CLOCK" and Path(rel).suffix.lower() not in CONFIG:   # in code a clock text counts when quoted
            p = re.compile(r"""(?<=["'`])""" + p.pattern + r"""(?=["'`])""")
        out += [m.group(0) for m in p.finditer(body)]
    return out


def _test_file(name: str) -> bool:
    return (name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"
            or re.search(r"\.(?:test|spec)\.[cm]?[jt]sx?$", name) is not None)


def found() -> dict[str, list[str]]:
    pats = patterns(session_times())
    out = {}
    for top in SCAN:
        for folder, dirs, files in os.walk(ROOT / top):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for name in files:
                path = Path(folder) / name
                rel = path.relative_to(ROOT).as_posix()
                if rel in OWNER_FILES or _test_file(name) or path.suffix.lower() not in CODE | CONFIG:
                    continue
                h = hits(rel, path.read_text(encoding="utf-8", errors="replace"), pats)
                if h:
                    out[rel] = h
    return out


def test_no_session_time_outside_the_session_owner():
    hit = {p: len(h) for p, h in found().items()}
    new = {p: found_hits for p, found_hits in found().items() if p not in KEEP}
    grown = {p: (n, KEEP[p][0]) for p, n in hit.items() if p in KEEP and n > KEEP[p][0]}
    assert not new, ("an exchange session time must come from shared.session (window / open_time / close_time / "
                     f"grid_open / bar_grid_anchor / resolve_time anchors such as 'FO.close'): {new}")
    assert not grown, f"a KEEP file holds more session times than its reason covers (found, kept): {grown}"


def test_keep_only_shrinks_and_names_its_reason():
    hit = {p: len(h) for p, h in found().items()}
    stale = {p: (hit.get(p, 0), n) for p, (n, _) in KEEP.items() if hit.get(p, 0) < n}
    assert not stale, f"a KEEP entry counts more than the file holds: lower or delete it (found, kept): {stale}"
    bad = [p for p, (_, why) in KEEP.items() if not why.startswith("KEEP: ") or len(why) < 40]
    assert not bad, f"each KEEP entry needs a reason (a fact that is not an NSE session decision): {bad}"


def test_the_set_is_read_from_the_schedule():
    times = session_times()
    for t in (time(9, 0), time(9, 8), time(9, 15), time(15, 15), time(15, 25), time(15, 30), time(15, 40),
              time(15, 45)):                           # 15:45: the F&O close and CAS end from 7 Dec 2026 (CAS 2.0)
        assert t in times, t
    assert time(16, 15) not in times                    # trade modification end: nothing decides a trade on it
    assert time(14, 20) not in times                    # a special session's (Muhurat) times are not regular ones


def test_the_scan_sees_each_form():
    pats = patterns(session_times())
    for snippet in ('OPEN = time(9, 15)', 'x = dtime(15, 30)', 'cut = "15:40"', "at = '09:08:00'", 'm = 9 * 60 + 15',
                    'END = (15, 30)', 'OPEN = [9, 15]', 'ts.replace(hour=9, minute=15)', 'keep = minutes >= 555',
                    'GRID = datetime(2026, 1, 1, 9, 15, tzinfo=IST)'):
        assert len(hits("core/x.py", snippet, pats)) == 1, snippet
    assert len(hits("core/web/x.js", "const close = '15:30';", pats)) == 1
    assert len(hits("core/config/x.yaml", "idle_after: 15:40", pats)) == 1
    assert len(hits("deploy/x.ps1", "[string]$Start = '09:15',", pats)) == 1


def test_the_scan_ignores_what_is_not_a_session_time():
    pats = patterns(session_times())
    for snippet in ('# opens at 09:15', '"""Kite grid 09:15 IST."""', 'stamp = "2026-10-24T09:15:00+05:30"',
                    'label = "09:15-10:30"', 'n = time(3, 0)', 'x = 15 * 60', 'rows = items[9, 15]',
                    'policy = "14:30"', 'anchor = "FO.close+5m"', 'port = 5550'):
        assert hits("core/x.py", snippet, pats) == [], snippet
    assert hits("core/web/x.js", "// closes at 15:30", pats) == []
    assert hits("core/config/x.yaml", 'idle_after: "FO.close"   # 15:40 today', pats) == []


if __name__ == "__main__":
    for rel, h in sorted(found().items()):
        print(rel, len(h), h)
