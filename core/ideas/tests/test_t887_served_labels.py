"""T-882 / T-887 (review 17 Oct 2026): no personal risk percent, daily loss budget or capital cap exists any more, so
the labels served by /api/orchestrator/risk-budget, /risk-budget/size, /risk-day and the premarket risk block state
facts only. Guard: no served string uses the removed personal-budget vocabulary."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from ideas import capital_snapshot, premarket_plan, risk_budget as rb
from shared.contracts import daily_budget
from ideas.tests.test_risk_budget import CFG, _router_client, cap

REMOVED_VOCABULARY = re.compile(
    r"your settings?\b|daily loss budget|your risk percent|your kite capital|proposed sizing|\brisk ?%", re.I)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def _offending(body) -> list[str]:
    return [s for s in _strings(body) if REMOVED_VOCABULARY.search(s)]


def test_module_labels_state_facts_only():
    assert not REMOVED_VOCABULARY.search(rb.LABEL) and "Kite margins" in rb.LABEL
    assert not REMOVED_VOCABULARY.search(daily_budget.LABEL) and "realised result" in daily_budget.LABEL


def test_served_risk_budget_size_and_risk_day_have_no_removed_vocabulary(monkeypatch):
    monkeypatch.setattr(capital_snapshot, "preopen_start", lambda day: datetime(2000, 1, 1).time())
    c = _router_client(monkeypatch, {"opening_balance": 100000.0, "live_balance": 90000.0, "collateral": 0.0,
                                     "fetched_at": "2026-10-08T09:05:00+05:30"})
    try:
        budget = c.get("/api/orchestrator/risk-budget").json()
        size = c.post("/api/orchestrator/risk-budget/size", json={"entry": 100, "stop": 95, "lot_size": 100}).json()
        day = c.get("/api/orchestrator/risk-day").json()
    finally:
        capital_snapshot.reset_memory()
    assert budget["label"] == rb.LABEL and day["label"] == daily_budget.LABEL
    for body in (budget, size, day):
        assert _offending(body) == []
    # T-2509 (owner 31 Oct 2026): the one personal figure is the warning-only daily-loss limit; it is served as a
    # warning (advisory, never blocking) and the removed 1R / daily-budget vocabulary stays gone
    room = day["room_today"]
    assert room["enforcement"] == "ADVISORY" and room["blocking"] is False and room["state"] == "NO_LIMIT"
    assert "warning only" in room["source"]


def test_dead_your_setting_helper_is_gone():
    # T-924: risk_budget.your_setting() held the old "your setting: 2 % (recommended ...)" wording with no caller left
    assert not hasattr(rb, "your_setting") and not hasattr(rb, "_recommended")


# T-924: the Desk's code (the shared modules core/web/lib/desk-logic/*.js and, T-1645, the React Desk in
# core/web/components/desk; the old dashboard and its coach text are deleted) states
# facts only. A personal budget, 1R, risk percent or "your setting" no longer exists (T-882), so the served page code
# never words a figure as one. Comments are skipped (they record history); string literals and JSON are checked.
DASHBOARD = Path(__file__).resolve().parents[2] / "web" / "lib" / "desk-logic"
REACT_DESK = Path(__file__).resolve().parents[2] / "web" / "components" / "desk"
DESK_REMOVED = re.compile(
    r"daily (loss )?budget used|daily loss budget|budget used|budget left|your settings?\b|risk percent|\brisk ?%|"
    r"\b1R\b|1 R =|your planned risk|personal trade count|personal rules\b", re.I)
# (file, text on the same line, reason): genuine uses that are not a personal budget
DESK_ALLOWED = (
    ("desk-format.js", "no personal 1R exists", "the glossary says no personal 1R exists (a negation, T-882)"),
    ("desk-view.js", "const forbidden=", "the Desk view's own guard regex listing the removed words"),
)


def _code_lines(path: Path):
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if path.suffix in (".js", ".jsx"):
            stripped = line.strip()
            if stripped.startswith(("//", "*", "/*")):
                continue
            line = re.sub(r"/\*.*?\*/", "", line)
            line = re.sub(r"(^|\s)//.*$", "", line)
        yield i, line


def desk_vocabulary_offences(root: Path = DASHBOARD) -> list[str]:
    files = sorted(root.rglob("*.js")) + [p for p in [root / "coach-content.json"] if p.is_file()]
    if root == DASHBOARD:
        files += sorted(REACT_DESK.glob("*.js*"))
    out = []
    for path in files:
        for i, line in _code_lines(path):
            for m in DESK_REMOVED.finditer(line):
                if any(path.name == f and text in line for f, text, _ in DESK_ALLOWED):
                    continue
                out.append(f"{path.name}:{i}: {m.group(0)!r} in {line.strip()[:140]}")
    return out


def test_desk_dashboard_and_coach_text_have_no_personal_budget_vocabulary():
    assert desk_vocabulary_offences() == []


def test_desk_vocabulary_guard_catches_the_old_wording(tmp_path):
    # the pre-T-924 strings, verbatim: each one is caught
    old = {"dashboard.js": "set('loss', x, p, `Daily loss budget used: ${p}%`);",
           "desk-model.js": "const why = 'alert budget, your setting in Settings';",
           "ideas-view.js": "const t = ` · within your 1R available ${money(avail)} (advisory)`;",
           "desk-format.js": "const s = ` (1 R = your planned risk per trade, ${money(or)})`;",
           "coach-content.json": '{"why": "Compare it with your 1R (Kite start-of-day cash x your risk percent)."}'}
    for name, text in old.items():
        (tmp_path / name).write_text(text + "\n", encoding="utf-8")
    hits = desk_vocabulary_offences(tmp_path)
    assert {h.split(":")[0] for h in hits} == set(old), hits
    # a comment is history, not served text
    (tmp_path / "dashboard.js").write_text("// T-400: the Daily loss budget used meter (removed, T-924)\n", encoding="utf-8")
    assert not any(h.startswith("dashboard.js") for h in desk_vocabulary_offences(tmp_path))


def test_unavailable_paths_and_premarket_block_have_no_removed_vocabulary():
    none = rb.build_budget(CFG, None, "Kite margins unavailable: MarketMind server unreachable")
    sizing = rb.idea_sizing(none, CFG, entry=None, stop=95, lot_size=100)
    day = daily_budget.compute(None, None, None, {}, "Trade Tracker unreachable")
    known = rb.build_budget(CFG, cap(100000.0))
    for body in (none, sizing, day, known, premarket_plan.risk_block(None, known, {}),
                 premarket_plan.risk_block(None, None, {})):
        assert _offending(body) == []


# T-950: the sizing block kept dead 1R fields after T-882 ("unit_r": "1R (budget unit)", one_r, one_r_available, ...).
# No reader needs them (Desk desk-model.js / ideas-view.js, the Next.js client and AIAD read the cash / margin facts only).
DEAD_SIZING_KEYS = {"unit_r", "one_r", "one_r_available", "budget", "loss_per_lot_all_in_r", "worst_case_r",
                    "lots_that_fit_by_risk", "lots_that_fit_by_capital", "capital_cap_rupees"}


def _keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _keys(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _keys(v)


def test_t950_served_sizing_has_no_dead_1r_fields(monkeypatch):
    monkeypatch.setattr(capital_snapshot, "preopen_start", lambda day: datetime(2000, 1, 1).time())
    c = _router_client(monkeypatch, {"opening_balance": 100000.0, "live_balance": 90000.0, "collateral": 0.0,
                                     "fetched_at": "2026-10-08T09:05:00+05:30"})
    try:
        size = c.post("/api/orchestrator/risk-budget/size",
                      json={"entry": 100, "stop": 95, "lot_size": 100, "targets": [110]}).json()
    finally:
        capital_snapshot.reset_memory()
    known = rb.build_budget(CFG, cap(100000.0))
    card = rb.item_sizing(known, CFG, {"kind": "OPTION", "entry": 100, "stop": 95, "targets": [110], "side": "BUY",
                                       "contract": {"lot_size": 75, "exchange": "NFO", "tradingsymbol": "NIFTY26O2125000CE"}})
    missing = rb.idea_sizing(known, CFG, entry=None, stop=95, lot_size=100)
    for body in (size, card, missing):
        assert set(_keys(body)) & DEAD_SIZING_KEYS == set(), body
        assert not any("1R" in text for text in _strings(body)), body
    assert size["fit"] in {"FITS", "DOES_NOT_FIT", "UNAVAILABLE"} and "lots_that_fit_by_cash" in size
