"""T-1528: the NIFTY index plan's inbox id, its 09:30 window and the 15-bar minimum are defined once
(orchestrator/ideas/index_plan.py) and used by the live pass, the premarket read model and the staged replay.

Old behaviour: ideas/service.py built f"INDEX_PLAN:NIFTY:{today}" and parsed "09:30" twice per pass, premarket_plan.py had
its own id builder and staged_replay.py a third; a drift made the plan card say "no plan recorded".
"""
import re
from datetime import date
from pathlib import Path

from orchestrator import premarket_plan
from orchestrator.ideas import index_plan

MIA = Path(__file__).resolve().parents[2]
USERS = ("orchestrator/ideas/service.py", "orchestrator/premarket_plan.py", "replay_lab/staged_replay.py")


def test_one_id_builder_and_window():
    day = date(2026, 10, 26)
    assert index_plan.index_plan_event_id(day) == "INDEX_PLAN:NIFTY:2026-10-26"
    assert premarket_plan.index_plan_event_id is index_plan.index_plan_event_id
    assert index_plan.plan_at(day).isoformat() == "2026-10-26T09:30:00+05:30"


def test_no_second_copy_of_the_id_or_the_window():
    for rel in USERS:
        text = (MIA / rel).read_text(encoding="utf-8")
        assert "index_plan." in text or "from orchestrator.ideas.index_plan import" in text, rel
        assert not re.search(r"""f["']INDEX_PLAN:""", text), f"{rel} builds the INDEX_PLAN id itself"
        assert '"09:30", "%H:%M"' not in text and "time(9, 30)" not in text, f"{rel} hard-codes the 09:30 window"
