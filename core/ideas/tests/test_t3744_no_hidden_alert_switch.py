"""T-3744 / F-23 (fable review A, 17 Nov 2026): no environment variable can change what alerts. The global ``OPTION_PAPER_ONLY``
switch (read in code, not in the settings registry, "off since 27 Oct") is deleted; the files that DECIDE whether an alert is
raised, shown as takeable or held read no environment at all (their URLs and folders live in other modules). A lane source in
paper mode stays: a visible, labelled config value of that source. Fails on the old code: paper_only read OPTION_PAPER_ONLY."""
from __future__ import annotations

import re
from pathlib import Path

from ideas.alerts import facts
from ideas.ideas import paper_only

CORE = Path(__file__).resolve().parents[2]
DECIDING = ("ideas/alerts/facts.py", "ideas/alerts/service.py", "ideas/alerts/lifecycle.py", "ideas/alerts/kinds.py",
            "ideas/alerts/config.py", "ideas/alerts/model.py", "ideas/alerts/needs_you.py", "ideas/ideas/paper_only.py",
            "ideas/ideas/desk_action.py", "ideas/alert_budget.py", "ideas/ideas/policy.py")
ENV_READ = re.compile(r"os\.environ|os\.getenv|\bgetenv\(|environ\.get")


def test_the_files_that_decide_an_alert_read_no_environment():
    reading = [name for name in DECIDING if ENV_READ.search((CORE / name).read_text(encoding="utf-8"))]
    assert reading == [], f"environment read where an alert is decided: {reading}"


def test_the_deleted_global_paper_switch_is_named_nowhere_in_code_but_its_obituary():
    hits = [str(p.relative_to(CORE)) for p in CORE.rglob("*.py")
            if "tests" not in p.parts and "node_modules" not in p.parts and p.name != "paper_only.py" and "OPTION_PAPER_ONLY" in p.read_text(encoding="utf-8", errors="replace")]
    assert hits == []


def test_an_option_idea_alerts_whatever_the_environment_says_and_a_paper_lane_row_still_does_not(monkeypatch):
    from datetime import datetime

    from ideas import alert_budget
    from shared.session import IST
    now = datetime(2026, 11, 19, 10, 30, tzinfo=IST)
    row = {"event_id": "ev1", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA", "source": "IDEAS", "symbol": "KOTAKBANK",
           "title": "x", "event_at": now.isoformat(), "payload": {"event_type": "ACTIVATED", "idea_id": "i1", "price": 12.5}}
    for value in ("true", "1", "yes", "on"):
        monkeypatch.setenv("OPTION_PAPER_ONLY", value)             # the old switch: now nothing reads it
        fact = facts.from_inbox(row, alert_budget.load_config(), now)
        assert fact is not None and fact.severity == "action"
    paper = {**row, "payload": {**row["payload"], "option_lane": {"mode": "paper"}}}
    assert paper_only.applies(paper) and facts.from_inbox(paper, alert_budget.load_config(), now) is None
