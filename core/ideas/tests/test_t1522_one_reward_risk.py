"""T-1522: one reward:risk per idea everywhere, from the one helper (ideas/reward_risk.py) and its basis.

Root cause (simplify review 23 Oct, section 2): the idea gate measured reward:risk on risk.yaml entry.rr_basis (t2 live),
but levels.risk_block, picks, risk_budget sizing, alert_review, paper_scores, messages, evidence, the chase fact and the
Desk (desk-model.js) each divided target distance by stop distance by hand, to T1 only, so a card, a pick and the sizing
block could show a different R:R from the one the gate judged; and the gate-error path skipped the router's _attach_rr,
so plain_facts carried its own measuring fallback. Old code: the blended test fails (picks / risk card / sizing say
1.0 to T1 while the gate says 3.0 blended), the gate-error card has no reward_risk, and the guard finds the copies.
Every figure is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import re
from pathlib import Path

from ideas import reward_risk, risk_budget
from ideas.ideas import levels, picks_scoring, plain_facts, risk_gate
from shared.contracts import risk_rules
from ideas.tests.test_t362_fail_closed import app, card, seed  # noqa: F401 - the real-app fixture

ENTRY, STOP, TARGETS = 100.0, 90.0, [110.0, 120.0, 160.0]     # R 1.0, 2.0, 6.0: t1 1.0, t2 2.0, blended 3.0
RISK = {"entry": {"min_risk_reward": 1.5, "rr_basis": "blended"}}
ROOT = Path(__file__).resolve().parents[3]


def test_one_blended_idea_shows_the_gates_figure_on_every_surface():
    subject = {"entry": ENTRY, "stop": STOP, "targets": TARGETS, "event_type": "NEW_IDEA"}
    gate = risk_gate._risk_reward(subject, {}, RISK, {})
    assert gate["status"] == "PASS" and gate["value"] == 3.0
    card_fields = reward_risk.card_fields(ENTRY, STOP, TARGETS, "blended")             # the router's card fields
    pick = picks_scoring.with_rr({"entry": ENTRY, "stop": STOP, "targets": TARGETS}, "blended")
    risk_card = levels.risk_block(ENTRY, STOP, TARGETS, 50, 50, RISK, "v-sim")          # the personal-trade risk card
    sizing = risk_budget.idea_sizing({"confirmed": True, "live_cash": 1_000_000.0}, {}, entry=ENTRY, stop=STOP,
                                     lot_size=50, targets=TARGETS, rr_basis="blended", costs={})
    assert card_fields["reward_risk"] == pick["rr"] == risk_card["reward_risk"] == sizing["reward_risk"] == 3.0
    assert card_fields["rr_used"] == pick["rr_used"] == risk_card["rr_used"] == sizing["rr_used"] == "blended"
    # a figure that is T1 by definition (paired with a hit rate counted at T1) says so in its name, same helper
    assert sizing["reward_risk_t1"] == reward_risk.value(ENTRY, STOP, TARGETS, "t1") == 1.0


def test_the_gate_error_card_carries_the_helpers_reward_risk(app, monkeypatch):  # noqa: F811
    client, store, _ = app
    seed(store, "rr-err")                                                         # entry 100, stop 85, T 115/122.5/130

    def broken(*_a, **_k):
        raise RuntimeError("SIMULATED gate failure")
    monkeypatch.setattr(risk_gate, "evaluate", broken)
    shown = card(client, "rr-err")
    assert shown["risk_gate"].get("gate_error") is True
    basis = reward_risk.basis_of(risk_rules.load_config()[0].get("entry"))
    assert shown["rr_basis"] == basis
    assert shown["reward_risk"] == reward_risk.value(100.0, 85.0, [115.0, 122.5, 130.0], basis)


def test_plain_facts_reads_the_card_and_measures_nothing():
    row = {"event_id": "e-sim1522", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA",
           "payload": {"idea_id": "i-sim1522", "kind": "OPTION", "event_type": "IDEA", "price": ENTRY,
                       "contract": {"tradingsymbol": "SIMX26NOV1400CE", "lot_size": 50},
                       "detail": {"stop": STOP, "targets": TARGETS}},
           "risk_gate": {"verdict": "ERROR", "checks": []}}
    lim = plain_facts.limits(RISK, {"max_quote_age_seconds": 60})
    q = lambda r: next(x for x in plain_facts.plain_block(r, lim, None)["questions"] if x["id"] == "gain_vs_loss")
    assert q(row)["answer_text"] == "Unknown: levels missing"        # no card figure: nothing invented here
    row.update(reward_risk.card_fields(ENTRY, STOP, TARGETS, "blended"))
    assert q(row)["colour"] == "GREEN" and "3.00" in q(row)["basis"]
    assert not re.search(r"reward_risk\.(measure|value|per_target)", Path(plain_facts.__file__).read_text("utf-8"))


def test_a_held_card_answers_gain_vs_loss_from_its_own_levels():
    """Live 29 Oct 10:47 (AXISBANK NOV 1230 CE, a HELD_BACKTEST card in queue.held): entry 24.75, stop 19.50, T1 28.50,
    T2 32.00 on the card, but "Unknown: levels missing". Old code: the held lane never got the card fields."""
    from ideas.ideas import monitor_cards
    row = {"event_id": "e-sim-held", "status": "HELD_BACKTEST", "category": "OPTION_IDEA",
           "payload": {"idea_id": "i-sim-held", "kind": "OPTION", "event_type": "ACTIVATED", "price": 24.75,
                       "contract": {"tradingsymbol": "SIMAXIS26NOV1230CE", "lot_size": 625},
                       "detail": {"stop": 19.5, "targets": [28.5, 32.0, 35.7]}}}
    monitor_cards.held_card_rr([row], {"entry": {"min_risk_reward": 1.5, "rr_basis": "t2"}})
    assert row["reward_risk"] == reward_risk.value(24.75, 19.5, [28.5, 32.0, 35.7], "t2") and row["rr_used"] == "T2"
    lim = plain_facts.limits({"entry": {"min_risk_reward": 1.5, "rr_basis": "t2"}}, {"max_quote_age_seconds": 60})
    q = next(x for x in plain_facts.plain_block(row, lim, None)["questions"] if x["id"] == "gain_vs_loss")
    assert "levels missing" not in q["answer_text"] and q["colour"] == "AMBER"       # 1.38 x: between 1.0 and 1.5
    assert "second target" in q["answer_text"] or "times" in q["answer_text"]
    bare = {"event_id": "e-sim-bare", "status": "HELD_BACKTEST", "payload": {"idea_id": "i", "event_type": "ACTIVATED"}}
    monitor_cards.held_card_rr([bare], {"entry": {"rr_basis": "t2"}})
    assert bare["reward_risk"] is None                                                # no levels: nothing invented


# ── guard: no second reward:risk formula─────────────────────────────────────────────────────────────────────────────
# a target-like operand minus a price, then a division (not a percent move: "/ price * 100"); or reward / risk
_FORMULA = re.compile(
    r"(?:\b(?:t[123]?|tgt|target\w*|first|reward)\b(?:\[-?\d\])?|\[\"target_1\"\])\s*-\s*[\w.\[\]\"']+\)?"
    r"(?:\s*\*\s*sign)?\s*/(?!/)(?!\s*[\w.\[\]\"']+\s*\*\s*100\b)|\breward\s*/\s*risk\b"
    # or anything divided by the stop distance
    r"|/\s*(?:Math\.)?abs\([\w.\[\]\"']*entry\w*\s*-\s*[\w.\[\]\"']*stop\w*\)")
_SCOPE = ("core/ideas", "core/trades", "core/broker", "core/market_data", "core/web/components",
          "core/web/lib", "core/web/app")
# backtest is a separate service that may not import orchestrator (owners.yaml import_boundaries, shrink-only): its
# model feature backtest/selection/features.py idea_features computes the raw T1 ratio for the selection model.
_ALLOWED = {"core/ideas/reward_risk.py"}


def _sources():
    for scope in _SCOPE:
        base = ROOT / scope
        for path in base.rglob("*"):
            rel = path.relative_to(ROOT).as_posix()
            if (path.suffix not in (".py", ".js", ".jsx", ".ts", ".tsx") or rel in _ALLOWED or "/tests/" in rel
                    or "/vendor/" in rel or "node_modules" in rel or "/.next/" in rel):
                continue
            yield rel, path.read_text(encoding="utf-8", errors="replace")


def find_copies(sources) -> list[str]:
    return [f"{rel}:{n}: {line.strip()}" for rel, text in sources
            for n, line in enumerate(text.splitlines(), 1) if _FORMULA.search(line)]


def test_no_second_reward_risk_formula():
    assert find_copies(_sources()) == []


def test_the_guard_catches_the_old_copies():
    old = ["    rr = round(abs(targets[0] - entry) / abs(entry - stop), 2) if targets and entry != stop else None",
           "    return round(abs(t1 - entry) / abs(entry - stop), 2)",
           "    rr = round(sign * (t1 - fill) / (sign * (fill - stop)), 2) if None not in (t1, stop) else None",
           '    rr = [abs(r["target_1"] - r["card_entry"]) / r["risk_points"] for r in decided',
           "            rr = abs(tgt - entry) / abs(entry - stop) if tgt is not None else None",
           "            rr = sum(abs(t - entry) for t in targets) / len(targets) / abs(entry - stop)",
           "    elif valid_levels and (evidence.target_1 - ctx.premium)/(ctx.premium - evidence.option_stop) < min_rr:",
           '            "reward_risk_t1": round((first - entry) / risk, 3) if first is not None else None,',
           "    return round((target - price) * sign / risk, 2)",
           "            f\"Reward:risk from this entry: {reward / risk:.2f} (risk \"",
           "    const rrT1 = num(entry) ? Math.abs(targets[0] - entry) / Math.abs(entry - stop) : null;"]
    assert len(find_copies([("old.py", "\n".join(old))])) == len(old)
