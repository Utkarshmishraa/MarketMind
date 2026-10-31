"""Session review: decisions, AI statuses, idea outcomes and direction-adjusted moves (SIMULATED data)."""
import json
import sqlite3
from pathlib import Path

from backtest.tools import session_review as sr


def _db(path: Path) -> None:
    c = sqlite3.connect(path)
    c.executescript("""
      CREATE TABLE decisions (id TEXT, created_at TEXT, payload_json TEXT);
      CREATE TABLE ai_validations (decision_id TEXT, status TEXT, error_code TEXT, model_used TEXT, latency_ms INTEGER);
      CREATE TABLE ideas (idea_id TEXT, opened_session TEXT, payload_json TEXT);
      CREATE TABLE idea_events (idea_id TEXT, type TEXT, at TEXT, price REAL);""")
    for i, (kind, reasons) in enumerate((("NO_TRADE", ["Two sources required"]), ("WATCH_CE", []))):
        d = {"decision_id": f"d{i}", "created_at": f"2026-10-05T04:0{i}:00+00:00", "decision": kind, "reasons": reasons,
             "data_confidence": "HIGH", "data_conflict": False}
        c.execute("INSERT INTO decisions VALUES (?,?,?)", (d["decision_id"], d["created_at"], json.dumps(d)))
    c.execute("INSERT INTO ai_validations VALUES ('d1','SUPPORTED',NULL,'qwen3:14b',42000)")
    idea = {"idea_id": "i1", "kind": "OPTION", "symbol": "NIFTY", "side": "BUY", "entry": 100.0, "stop": 80.0, "targets": [120.0],
            "entry_at": "2026-10-05 09:30:00+05:30", "contract": {"option_type": "PE"}}
    c.execute("INSERT INTO ideas VALUES ('i1','2026-10-05',?)", (json.dumps(idea),))
    c.executemany("INSERT INTO idea_events VALUES ('i1',?,?,?)", [("ACTIVATED", "2026-10-05T09:30:00+05:30", 100.0),
                                                                   ("TARGET_HIT", "2026-10-05T10:05:00+05:30", 120.0)])
    c.commit(); c.close()


def test_review_reports_reasons_ai_outcomes_and_put_direction(tmp_path):
    db = tmp_path / "o.sqlite3"; _db(db)
    minute = tmp_path / "minute"; minute.mkdir()
    candles = [[f"2026-10-05T09:{m:02d}:00+0530", 0, 25000 - m + 2, 25000 - m - 2, 25000 - m, 1] for m in range(30, 60)]
    candles += [[f"2026-10-05T10:{m:02d}:00+0530", 0, 24970 - m + 2, 24970 - m - 2, 24970 - m, 1] for m in range(0, 31)]
    (minute / "NIFTY_50.json").write_text(json.dumps({"candles": candles}))
    d = sr.decisions_for(sr._ro(db), "2026-10-05")
    assert d["by_decision"] == {"NO_TRADE": 1, "WATCH_CE": 1} and d["ai"]["by_status"] == {"SUPPORTED": 1}
    assert d["no_trade_reasons"][0][0] == "Two sources required" and d["ai"]["median_latency_s"] == 42.0
    i = sr.ideas_for(sr._ro(db), "2026-10-05", minute)
    x = i["items"][0]
    assert x["outcome"] == "TARGET_HIT" and x["result_pct"] == 20.0 and i["by_kind"]["OPTION"]["hit_rate"] == 1.0
    assert x["underlying_path"]["move_15m_pct"] > 0  # NIFTY fell after a PE entry: favourable
    report = sr.render("2026-10-05", "LIVE", d, i, sr.operator_evidence(tmp_path / "none", "2026-10-05"))
    assert "Why no idea was signalled" in report and "TARGET_HIT" in report
