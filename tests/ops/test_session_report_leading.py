"""T-484: leading metrics (PMO L2, L3, L4, L5, L6, L8) in the evening session report, targets marked
"proposed (D-13 pending)". Synthetic study folder in tmp; nothing live is read."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import session_report as sr  # noqa: E402

DAY = "2026-10-08"


def _study(tmp_path: Path, snapshots: bool = True) -> Path:
    study = tmp_path / "laptop-2026-10-08"
    (study / "logs").mkdir(parents=True)
    (study / "db").mkdir()
    (study / "logs" / "journal.txt").write_text(
        "2026-10-08T10:00:00+0530 host uvicorn[1]: Exception in ASGI application\n"
        "2026-10-08T10:01:00+0530 host uvicorn[1]: Exception in ASGI application\n"
        "2026-10-08T10:02:00+0530 host uvicorn[1]: ok\n", encoding="utf-8")
    if snapshots:
        conn = sqlite3.connect(study / "db" / "snapshots-2026-10-08.db")
        conn.execute("CREATE TABLE chain_snapshots (id INTEGER PRIMARY KEY, captured_at TEXT, symbol TEXT)")
        for hm in ("09:14", "09:15", "09:16", "15:29", "15:30", "15:39", "15:40"):
            conn.execute("INSERT INTO chain_snapshots (captured_at, symbol) VALUES (?, 'NIFTY')", (f"{DAY}T{hm}:00",))
            conn.execute("INSERT INTO chain_snapshots (captured_at, symbol) VALUES (?, 'BANKNIFTY')", (f"{DAY}T{hm}:00",))
        conn.commit()
        conn.close()
    return study


def _summary() -> dict:
    return {
        "files": {"incident_files": [{"file": "20261008-101500-freeze-force-update.md"}, {"file": "20261008-1-x.md"}],
                  "batch_jobs": {"a": {"session": DAY, "status": "SUCCESS"}, "b": {"session": "2026-10-07", "status": "SUCCESS"},
                                 "c": {"session": DAY, "status": "FAILED"}}},
        "scoreboard": {"ran": True, "rows": [{"system": "MIA all", "entered": 20, "labelled": 19}]},
        "inbox": {"available": True, "by_category_status_today": {
            "OPTION_IDEA": {"PENDING_APPROVAL": 4}, "PERSONAL_TRADE": {"PENDING_APPROVAL": 3, "APPROVED": 2}}},
    }


def test_leading_metrics_values(tmp_path):
    lm = sr.leading_section(_summary(), _study(tmp_path), DAY)
    assert lm["targets"] == "proposed (D-13 pending)"
    assert lm["L2_deploys_in_freeze"]["value"] == 1 and lm["L2_deploys_in_freeze"]["met"] is False
    assert lm["L3_unhandled_exceptions"]["value"] == 2 and lm["L3_unhandled_exceptions"]["alarm"] is False
    # T-906 (SSOT-07): the F&O session of 8 Oct 2026 is 09:15-15:40 (closing-auction era), 385 minutes; 15:30-15:39
    # snapshots count (the old 09:15-15:29 / 375 literal dropped them)
    assert lm["L4_snapshot_minutes"]["value"] == 5 and lm["L4_snapshot_minutes"]["of"] == 385
    assert lm["L4_snapshot_minutes"]["window"] == "09:15-15:40" and lm["L4_snapshot_minutes"]["target"] == ">= 381 of 385"
    assert lm["L4_snapshot_minutes"]["met"] is False
    assert (lm["L5_batch_same_session"]["value"], lm["L5_batch_same_session"]["of"]) == (1, 3)
    assert lm["L6_ideas_labelled"]["percent"] == 95.0 and lm["L6_ideas_labelled"]["met"] is True
    assert lm["L8_non_idea_queue_rows"]["value"] == 5
    assert lm["L8_non_idea_queue_rows"]["by_category"] == {"PERSONAL_TRADE": 5}


def test_unmeasurable_metrics_say_so(tmp_path):
    study = _study(tmp_path, snapshots=False)
    (study / "logs" / "journal.txt").unlink()
    lm = sr.leading_section({"scoreboard": {"ran": False, "reason": "--no-scoreboard"}}, study, DAY)
    for key in ("L3_unhandled_exceptions", "L4_snapshot_minutes", "L5_batch_same_session", "L6_ideas_labelled",
                "L8_non_idea_queue_rows"):
        assert lm[key]["value"] is None and lm[key]["met"] is None and lm[key]["note"].startswith("not measured"), key
    assert lm["L2_deploys_in_freeze"]["value"] == 0


def test_rendered_table_marks_every_target_proposed(tmp_path):
    lm = sr.leading_section(_summary(), _study(tmp_path), DAY)
    text = "\n".join(sr.render_leading(lm))
    assert "## Leading metrics" in text
    rows = [l for l in text.splitlines() if l.startswith("| L")]
    assert len(rows) == 6
    assert all("proposed (D-13 pending)" in r for r in rows)
    assert "MISSED" in text and "met" in text


def test_report_wires_the_section():
    src = (ROOT / "scripts" / "session_report.py").read_text(encoding="utf-8")
    assert 'summary["leading_metrics"] = leading_section(summary, study, day)' in src
    assert 'render_leading(s.get("leading_metrics"))' in src
    sr.assert_private({"leading_metrics": sr.leading_section(_summary(), Path("/nonexistent"), DAY)})


def test_session_window_and_alert_slots_come_from_the_schedule():
    # T-906: CAS era F&O 09:15-15:40; before 3 Aug 2026 09:15-15:30 (both from mia/config/session_schedule.yaml)
    assert sr.fo_session(DAY) == ("09:15", "15:40") and sr.fo_session("2026-07-07") == ("09:15", "15:30")
    slots = sr.session_slots(DAY)
    assert slots[0] == "09:00" and slots[-1] == "15:30" and len(slots) == 14
    assert sr.session_slots("2026-07-07")[-1] == "15:00"
    assert not hasattr(sr, "SESSION_MINUTES") and not hasattr(sr, "SESSION_SLOTS")
