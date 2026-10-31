"""T-500 / review E-06: the trade-desk prompt fits the local model's cap by whole evidence sections. The old
`build_prompt(ctx)[:12000]` ended the evidence JSON mid-object and dropped the tail first, so the user's own trades
went missing ("no user trades", rehearsal 9 Oct). SIMULATED evidence only."""
import json

from aiad.intelligence import trade_desk as td


def ctx(evidence, question="What happened with my trades today?"):
    return td.DeskContext.model_validate({"question": question, "evidence": evidence})


def evidence_of(prompt: str):
    return json.loads(prompt.rsplit("EVIDENCE JSON:\n", 1)[1])


def big_evidence():
    return {"note": "Orchestrator evidence (SIMULATED)", "data_mode": "SIMULATED", "session": "2026-10-15",
            "focus": {"idea_id": "i-1", "entry": 100, "stop": 80},
            "session_totals": {"ideas_total": 120, "ideas_complete": True, "ideas_by_status": {"LAPSED": 120},
                               "decisions_total": 60, "decisions_complete": True,
                               "decisions_by_decision": {"NO_TRADE": 60}},
            "entry_decisions_sample": [{"decision_id": f"d{i}", "time": f"10:{i:02d}", "decision": "NO_TRADE",
                                         "blocks": ["WEAK_DIRECTION_SIGNAL"] * 3} for i in range(60)],
            "ideas_sample": [{"sampled_as": "latest", "idea_id": f"i-{i}", "symbol": f"SIM{i}", "kind": "OPTION",
                              "family": "SIM_BREAKOUT", "side": "BUY", "status": "LAPSED", "outcome": "not entered",
                              "reasons": ["x" * 150] * 3} for i in range(120)],
            "no_trade_summary": {"count": 60, "latest": [{"decision_id": f"d{i}", "decision": "NO_TRADE"}
                                                            for i in range(2)]},
            "personal_trades": {"available": True, "open": [{"symbol": "NIFTY26OCT25100CE", "qty": 65, "avg": 101.5}],
                                "realised_net": 13747.4}}


def test_a_large_evidence_fits_keeps_the_users_trades_and_stays_valid_json():
    ev = big_evidence()
    prompt = td.build_prompt(ctx(ev))
    assert len(prompt) <= td.PROMPT_CHARS
    got = evidence_of(prompt)                                                      # parses: never cut mid-object
    assert got["personal_trades"] == ev["personal_trades"] and got["focus"] == ev["focus"]
    assert "EVIDENCE NOTE" in prompt and ("ideas_sample" in prompt.rsplit("EVIDENCE JSON:\n", 1)[0])


def test_the_old_character_cut_broke_the_json_and_lost_the_trades():
    raw = (f"{td.SYSTEM}\n\nQUESTION: q\n\nEVIDENCE JSON:\n"
           + json.dumps(big_evidence(), separators=(",", ":")))[:12000]           # what runner.py used to send
    try:
        json.loads(raw.split("EVIDENCE JSON:\n", 1)[1])
        broken = False
    except ValueError:
        broken = True
    assert broken and "realised_net" not in raw


def test_small_evidence_is_sent_unchanged_without_a_note():
    ev = {"note": "small", "personal_trades": {"available": False, "reason": "not read"}}
    prompt = td.build_prompt(ctx(ev))
    assert evidence_of(prompt) == ev and "EVIDENCE NOTE" not in prompt


def test_the_runner_no_longer_cuts_the_prompt_by_characters():
    from pathlib import Path
    src = (Path(td.__file__).with_name("runner.py")).read_text(encoding="utf-8")
    assert "build_prompt(ctx)[:12000]" not in src and "trade_desk.build_prompt(ctx)" in src
