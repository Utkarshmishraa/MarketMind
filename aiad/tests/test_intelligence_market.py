import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aiad.intelligence import market
from aiad.intelligence.safety import check_context

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "market" / "decision_watch_ce.json").read_text("utf-8"))
NOW = datetime(2026, 9, 30, 4, 31, 0, tzinfo=UTC)


def evidence_for(raw=None, now=NOW, freshness=120.0):
    ctx = market.DecisionContext.model_validate(raw or FIXTURE)
    return market.build_evidence(ctx, now, freshness)


GOOD = {
    "summary": "The software issued NO_TRADE: the setup is WATCH_CE and price 24512.35 has not reached the entry trigger 24535, "
               "and the risk gate says WAIT.",
    "drivers": [
        {"statement": "Setup state is WATCH_CE with a CE bias.", "evidence": ["setup.state", "setup.direction"]},
        {"statement": "Latest price is 24512.35 against an entry trigger of 24535.", "evidence": ["derived.latest_price", "setup.entry_trigger"]},
        {"statement": "The risk gate result is WAIT.", "evidence": ["risk.status"]},
    ],
    "contradictions": [],
    "risk_flags": ["Breadth feed unavailable."],
    "missing_information": ["Breadth data."],
    "uncertainty": "Two live sources agree; breadth is missing.",
}


def run(output, raw=None, **kw):
    ev, quality = evidence_for(raw, **kw)
    return market.validate(json.dumps(output), ev, quality), ev


# ---- the fixture is acceptable input ----

def test_the_mia_shaped_fixture_passes_the_input_safety_check():
    check_context(FIXTURE)


# ---- data quality is computed in code ----

def test_fresh_live_agreeing_sources_are_live_fresh():
    _, q = evidence_for()
    assert q["level"] == "LIVE_FRESH" and q["reasons"] == [] and q["max_age_seconds"] == 12


@pytest.mark.parametrize(("mutate", "level", "needle"), [
    (lambda d: d["observations"][0].update(mode="SIMULATED"), "NON_LIVE", "not LIVE"),
    (lambda d: d["observations"][0].update(mode="HISTORICAL"), "NON_LIVE", "HISTORICAL"),
    (lambda d: d["observations"][1].update(status="STALE"), "DEGRADED", "status is STALE"),
    (lambda d: d.update(data_conflict=True), "CONFLICT", "price conflict"),
    (lambda d: d.update(independent_live_sources=["ZERODHA"]), "DEGRADED", "fewer than two"),
    (lambda d: d.update(observations=[], provider_results=[]), "UNKNOWN", "no observations"),
    (lambda d: d["provider_results"][0].update(status="STALE"), "STALE", "provider ZERODHA status is STALE"),
    (lambda d: d["provider_results"][0].update(status="ERROR"), "DEGRADED", "provider ZERODHA status is ERROR"),
    (lambda d: d.update(created_at="2026-09-30T00:31:00+00:00"), "STALE", "the decision is"),
    (lambda d: d["observations"][0].update(observed_at="2026-09-30T04:10:00+00:00"), "STALE", "old"),
    (lambda d: d["observations"][0].pop("observed_at"), "DEGRADED", "no usable timestamp"),
    (lambda d: d["observations"][0].update(observed_at="2026-09-30T04:30:50"), "DEGRADED", "no usable timestamp"),
])
def test_data_quality_degrades_for_each_kind_of_problem(mutate, level, needle):
    raw = deepcopy(FIXTURE)
    mutate(raw)
    _, q = evidence_for(raw)
    assert q["level"] == level and any(needle in r for r in q["reasons"]), q


def test_a_real_off_hours_decision_without_observations_is_judged_stale_not_unknown():
    """Shape captured from a live MIA on a Saturday: provider_results only, no observations."""
    raw = {
        "decision_id": "x", "created_at": "2026-10-03T11:51:49.951388+00:00", "instrument": "NIFTY",
        "decision": "NO_TRADE", "mode": "SHADOW", "data_confidence": "LOW", "data_conflict": False,
        "independent_live_sources": [],
        "provider_results": [
            {"source": "ZERODHA", "status": "STALE", "latency_ms": 1051.0, "error": "Source quote is older than the configured freshness limit"},
            {"source": "FYERS", "status": "DELAYED", "latency_ms": 768.25, "error": "Source did not return a verified live quote"}],
        "reasons": ["Regime LOW_VOLATILITY does not support directional trading"],
        "regime": {"regime": "LOW_VOLATILITY", "confidence": "WEAK"},
        "setup": {"state": "NO_SETUP", "regime_confidence": "WEAK", "entry_trigger": None, "warnings": []},
        "risk": {"status": "BLOCKED", "reasons": ["LOW_DATA_CONFIDENCE"]},
    }
    _, q = evidence_for(raw, now=datetime(2026, 10, 3, 15, 36, tzinfo=UTC))
    assert q["level"] == "STALE"
    assert any("the decision is" in r for r in q["reasons"]) and any("ZERODHA" in r for r in q["reasons"])


def test_the_worst_condition_wins():
    raw = deepcopy(FIXTURE)
    raw["observations"][0]["mode"] = "SIMULATED"
    raw["data_conflict"] = True
    assert evidence_for(raw)[1]["level"] == "NON_LIVE"  # not live outranks conflict


# ---- derived facts are computed in code ----

def test_derived_distances_and_spread_are_computed_not_modelled():
    ev, _ = evidence_for()
    d = ev["derived"]
    assert d["latest_price"] == 24512.35 and d["price_spread_points"] == 0.45
    assert d["distance_to_levels"]["entry_trigger"]["points_from_price"] == 22.65
    assert d["distance_to_levels"]["invalidation"]["points_from_price"] == -42.35
    assert ev["observations"][0]["age_seconds"] == 10


def test_evidence_is_compact_and_drops_empty_fields():
    big = deepcopy(FIXTURE)
    big["reasons"] = [f"reason {i} " + "x" * 600 for i in range(40)]
    ev, _ = evidence_for(big)
    assert len(ev["reasons"]) == 12 and all(len(r) <= 243 for r in ev["reasons"])
    assert "conflicts" not in ev  # empty list dropped
    assert len(json.dumps(ev)) < 12_000


# ---- a good answer passes every check ----

def test_a_grounded_answer_passes_all_checks():
    outcome, _ev = run(GOOD)
    assert outcome.errors == [], outcome.errors
    assert [c.name for c in outcome.checks] == ["schema", "evidence_refs_exist", "numeric_grounding",
                                                "no_instructions_or_predictions", "decision_token_consistent"]
    assert all(c.passed for c in outcome.checks)
    assert market.evidence_refs(outcome.output) == ["setup.state", "setup.direction", "derived.latest_price",
                                                    "setup.entry_trigger", "risk.status"]


def test_fenced_json_is_accepted():
    ev, q = evidence_for()
    assert market.validate("```json\n" + json.dumps(GOOD) + "\n```", ev, q).errors == []


# ---- every failure mode is caught ----

def mutated(**changes):
    out = deepcopy(GOOD)
    out.update(changes)
    return out


@pytest.mark.parametrize(("output", "check", "needle"), [
    (mutated(summary="NIFTY is at 24,650 and strong."), "numeric_grounding", "24,650"),
    (mutated(summary="Price 24512.35 near target 24800."), "numeric_grounding", "24800"),
    (mutated(drivers=[{"statement": "RSI is 71.5.", "evidence": ["regime.rsi"]}]), "numeric_grounding", "71.5"),
    (mutated(drivers=[{"statement": "Bias is CE.", "evidence": ["direction.invented"]}]), "evidence_refs_exist", "direction.invented"),
    (mutated(drivers=[{"statement": "Fact.", "evidence": ["observations[9].price"]}]), "evidence_refs_exist", "observations[9]"),
    (mutated(summary="You should buy the 24500 CE."), "no_instructions_or_predictions", "buy"),
    (mutated(summary="NIFTY will reach the trigger soon."), "no_instructions_or_predictions", "will reach"),
    (mutated(risk_flags=["Place an order above the trigger."]), "no_instructions_or_predictions", "place an order"),
    (mutated(summary="The software issued ALERT_CE for this setup."), "decision_token_consistent", "ALERT_CE"),
])
def test_bad_answers_fail_the_right_check(output, check, needle):
    outcome, _ = run(output)
    failed = {c.name: c for c in outcome.checks if not c.passed}
    assert check in failed and needle in (failed[check].detail or ""), outcome.checks
    assert outcome.output is None and outcome.errors  # never returned as if it were good


@pytest.mark.parametrize("bad", ["Sure, here is the analysis.", "[1, 2]", "{}", '{"summary": "x"}'])
def test_malformed_output_fails_schema(bad):
    ev, q = evidence_for()
    out = market.validate(bad, ev, q)
    assert out.output is None and out.checks[0].name == "schema" and not out.checks[0].passed


@pytest.mark.parametrize("extra", [{"action": "BUY"}, {"stop": 24470}, {"target": 24800}, {"quantity": 75}])
def test_there_is_no_field_for_an_order_stop_target_or_size(extra):
    out, _ = run({**GOOD, **extra})
    assert not out.checks[0].passed and "extra" in (out.checks[0].detail or "").lower() or out.output is None


def test_size_limits_are_enforced():
    out, _ = run(mutated(summary="x" * 601))
    assert out.output is None
    out, _ = run(mutated(drivers=[{"statement": "s", "evidence": ["risk.status"]}] * 7))
    assert out.output is None


# ---- honesty about data quality ----

def test_a_non_live_context_requires_the_answer_to_say_so():
    raw = deepcopy(FIXTURE)
    for o in raw["observations"]:
        o["mode"] = "SIMULATED"
    silent, _ = run(GOOD, raw)
    failed = [c for c in silent.checks if not c.passed]
    assert [c.name for c in failed] == ["acknowledges_data_quality"] and "NON_LIVE" in failed[0].detail
    honest = mutated(summary="The data is simulated, not live. " + GOOD["summary"])
    ok, _ = run(honest, raw)
    assert ok.errors == [], ok.errors


def test_the_data_quality_level_in_the_evidence_is_citable():
    raw = deepcopy(FIXTURE)
    raw["data_conflict"] = True
    out = mutated(summary="Providers disagree, so the software stays out.",
                  drivers=[{"statement": "Data quality is CONFLICT.", "evidence": ["data_quality.level"]}])
    result, _ = run(out, raw)
    assert result.errors == [], result.errors


# ---- the path resolver ----

@pytest.mark.parametrize(("path", "ok"), [
    ("setup.state", True), ("observations[0].price", True), ("observations[1].upstream_source", True),
    ("reasons[2]", True), ("derived.distance_to_levels.entry_trigger.points_from_price", True),
    ("observations[2].price", False), ("setup.nope", False), ("setup.state.deeper", False), ("nothing", False),
])
def test_resolve(path, ok):
    ev, _ = evidence_for()
    assert market.resolve(ev, path) is ok


def test_tokens_that_appear_in_the_evidence_itself_are_allowed():
    out = mutated(summary="The setup is WATCH_CE, so the software stays at NO_TRADE; it is not ARMED_CE.")
    raw = deepcopy(FIXTURE)
    raw["reasons"].append("ARMED_CE requires an allowed risk evaluation.")
    result, _ = run(out, raw)
    assert result.errors == [], result.errors
    stray, _ = run(out)  # without that reason in the evidence, ARMED_CE is not grounded
    assert any(c.name == "decision_token_consistent" and not c.passed for c in stray.checks)


@pytest.mark.parametrize(("mutate", "level", "honest_word"), [
    (lambda d: [o.update(mode="HISTORICAL") for o in d["observations"]], "NON_LIVE", "historical"),
    (lambda d: d["observations"][0].update(observed_at="2026-09-30T04:10:00+00:00"), "STALE", "stale"),
    (lambda d: d.update(data_conflict=True), "CONFLICT", "conflict"),
    (lambda d: d.update(independent_live_sources=["ZERODHA"]), "DEGRADED", "fewer than two"),
])
def test_each_quality_level_needs_its_own_honest_words(mutate, level, honest_word):
    raw = deepcopy(FIXTURE)
    mutate(raw)
    wrong_word = "The data looks missing and unknown to me. " + GOOD["summary"]  # a word for a different level
    bad, _ = run(mutated(summary=wrong_word), raw)
    assert any(c.name == "acknowledges_data_quality" and not c.passed for c in bad.checks), level
    good, _ = run(mutated(summary=f"Data is {honest_word}. " + GOOD["summary"]), raw)
    assert good.errors == [], (level, good.errors)


def test_unrelated_risk_flags_do_not_count_as_acknowledging_stale_data():
    raw = deepcopy(FIXTURE)
    raw["observations"][0]["mode"] = "SIMULATED"
    silent, _ = run(mutated(risk_flags=["Breadth feed unavailable; data is stale elsewhere."]), raw)
    assert any(c.name == "acknowledges_data_quality" and not c.passed for c in silent.checks)


def test_the_prompt_separates_the_softwares_basis_from_the_analysis_time_data_quality():
    ev, _ = evidence_for()
    prompt = market.build_prompt(ev)
    assert "judged separately" in prompt and "Do not say the software's decision was caused by data_quality" in prompt
    assert "Do not give advice, instructions to trade, or predictions" in prompt
    assert json.dumps(ev, separators=(",", ":")) in prompt  # the model sees exactly the grounded evidence


# ---- T-2177: the explain prompt no longer leads the model into the guard or into missing paths ----

def _idea(kind, side, **setup):
    raw = deepcopy(FIXTURE)
    raw["setup"] = {"kind": kind, "side": side, "family": "STAGED_BREAKDOWN", **setup}
    return raw


def test_t2177_the_setup_side_is_shown_in_words_the_output_guard_accepts():
    # live 22-28 Oct: 17 of 27 failed explanations repeated setup.side "BUY" and were withheld by the guard
    from aiad.intelligence.safety import forbidden_content
    cases = {("OPTION", "BUY"): "long (option held, premium paid)",
             ("OPTION", "SELL"): "written (option sold to open, premium received)",
             ("EQUITY", "BUY"): "long-side", ("FUTURES", "SELL"): "bearish-side"}
    for (kind, side), words in cases.items():
        ev, _ = evidence_for(_idea(kind, side))
        assert ev["setup"]["side"] == words and ev["setup"]["kind"] == kind
        assert forbidden_content(f"The setup side is {words}.") == []
        assert "BUY" not in json.dumps(ev["setup"]) and "SELL" not in json.dumps(ev["setup"])
    ev, _ = evidence_for(_idea("OPTION", "HOLD"))
    assert ev["setup"]["side"] == "HOLD"          # an unknown side is passed through unchanged


def test_t2177_an_answer_that_quotes_the_setup_side_passes_every_check():
    raw = _idea("OPTION", "BUY", state="WATCH_CE", direction="CE_BIAS", entry_trigger=24535.0)
    ev, _ = evidence_for(raw)
    answer = mutated(drivers=[{"statement": f"The setup side is {ev['setup']['side']}.", "evidence": ["setup.side"]},
                              *GOOD["drivers"][:1]])
    outcome, _ = run(answer, raw)
    assert outcome.errors == [], outcome.errors


def test_t2177_the_prompt_example_paths_exist_and_it_states_the_driver_limit_and_the_word_rule():
    raw = _idea("OPTION", "BUY")                  # no setup.state: the old fixed example made the model cite it
    ev, _ = evidence_for(raw)
    prompt = market.build_prompt(ev)
    head = prompt.split("Evidence (JSON).")[1].split(":\n", 1)[0]
    assert "setup.state" not in head
    cited = head.split("for example ", 1)[1].split(" or ")
    assert cited and all(market.resolve(ev, p) for p in cited)
    assert f"Give 1 to {market.MAX_DRIVERS} drivers" in prompt
    assert "Do not use the words buy, sell or short" in prompt
    ev_full, _ = evidence_for()
    assert "for example setup.state or reasons[0]" in market.build_prompt(ev_full)


# ---- T-2179: Desk answers get the same side words and word rule; the think retry's budget fits the context ----

DESK_DAY = "2026-10-28"
DESK_IDEAS = [
    {"idea_id": "o-1", "symbol": "KALYANKJIL", "kind": "OPTION", "side": "BUY", "status": "ACTIVE", "entry": 33.6,
     "stop": 25.2, "targets": [42.0], "contract": {"tradingsymbol": "KALYANKJIL26NOV500CE", "option_type": "CE"}},
    {"idea_id": "w-1", "symbol": "NIFTY", "kind": "OPTION", "side": "SELL", "status": "ACTIVE", "entry": 120.5,
     "stop": 160.0, "targets": [80.0]},
    {"idea_id": "e-1", "symbol": "SIMULATED", "kind": "EQUITY", "side": "SELL", "status": "ACTIVE", "entry": 544.8,
     "stop": 569.8, "targets": [531.2]},
    {"idea_id": "f-1", "symbol": "SIMFUT", "kind": "FUTURES", "side": "BUY", "status": "ACTIVE", "entry": 2210.0,
     "stop": 2180.0, "targets": [2260.0]},
]


def test_t2179_every_side_in_desk_evidence_is_shown_in_words_and_the_input_is_not_changed():
    from aiad.intelligence import trade_desk
    ev = trade_desk.gather([], DESK_IDEAS, {"idea": DESK_IDEAS[0]}, DESK_DAY)
    ev["personal_trades"] = {"available": True, "open_legs": [{"tradingsymbol": "NIFTY26NOV24500PE", "side": "BUY"}]}
    before = json.dumps(ev, sort_keys=True)
    out = market.neutral_sides(ev)
    assert json.dumps(ev, sort_keys=True) == before                     # a copy: the caller's evidence is unchanged
    sides = {i["idea_id"]: i["side"] for i in out["ideas_sample"]}
    assert sides == {"o-1": "long (option held, premium paid)", "w-1": "written (option sold to open, premium received)",
                     "e-1": "bearish-side", "f-1": "long-side"}
    assert out["focus"]["idea"]["side"] == "long (option held, premium paid)"
    assert out["personal_trades"]["open_legs"][0]["side"] == "long (option held, premium paid)"   # read from the symbol
    assert '"side": "BUY"' not in json.dumps(out) and '"side": "SELL"' not in json.dumps(out)


def test_t2179_a_desk_answer_gets_side_words_and_the_word_rule_and_passes_when_it_quotes_them(tmp_path):
    # live 22-29 Oct: 14 Desk answers unavailable; the evidence carried side BUY and the guard withholds a repeated "buy"
    from aiad.intelligence import trade_desk
    from aiad.intelligence.contracts import IntelligenceRequest
    from aiad.intelligence.runner import run_intelligence
    from aiad.storage.db import connect, migrate
    from tests.test_agent import capture_handler
    from tests.test_phase2 import ollama, snap

    conn = connect(tmp_path / "desk.sqlite3")
    migrate(conn)
    ev = trade_desk.gather([], DESK_IDEAS, {"idea": DESK_IDEAS[0]}, DESK_DAY)
    bodies: list = []
    answer = "Idea o-1 is long (option held, premium paid) on KALYANKJIL at an entry of 33.6 with a stop at entry of 25.2."
    r = run_intelligence(
        IntelligenceRequest(domain="market", task="answer_question", context={"question": "Why idea o-1?", "evidence": ev}),
        conn, transport=ollama(capture_handler([answer], bodies)), snap=snap(12), providers=["local"])
    assert r.status == "ok", r.warnings
    prompt = bodies[0]["messages"][0]["content"]
    assert '"side":"BUY"' not in prompt and '"side":"SELL"' not in prompt
    assert '"side":"long (option held, premium paid)"' in prompt
    assert market.word_rule("each item's side field") in prompt
    assert ev["ideas_sample"][0]["side"] == "BUY"                         # the caller's evidence is unchanged


def test_t2179_the_explanation_and_the_desk_share_one_word_rule():
    from aiad.intelligence import trade_desk
    ev, _ = evidence_for()
    assert market.word_rule("setup.side") in market.build_prompt(ev)
    assert market.word_rule("each item's side field") in trade_desk.SYSTEM


def test_t2179_the_think_budget_fits_prompt_and_output_into_the_session_context():
    from math import ceil

    from aiad.core import staging
    from aiad.hardware.planner import SESSION_CTX
    ev, _ = evidence_for()
    explain = len(market.build_prompt(ev))
    assert staging.think_budget(explain) == staging.THINK_MAX_TOKENS > 2500    # live: 2,500 cut the answers off
    for chars in (explain, 9000, 15000, 20000):
        budget = staging.think_budget(chars)
        assert ceil(chars / staging.CHARS_PER_TOKEN) + staging.THINK_REPAIR_TOKENS + budget <= SESSION_CTX
    assert staging.think_options(explain)["max_tokens"] == staging.think_budget(explain)


def test_t2179_a_replayed_long_think_attempt_is_no_longer_cut_off(tmp_path):
    # replay of live 22 Oct (8 of 27): two fast attempts fail, the think attempt needs ~3,100 output tokens (thinking +
    # JSON); with the old 2,500 budget Ollama stopped at the limit ("Output was truncated at 2500 tokens")
    import httpx

    from aiad.intelligence.contracts import IntelligenceRequest
    from aiad.intelligence.runner import run_intelligence
    from aiad.storage.db import connect, migrate
    from tests.test_phase2 import ollama, snap

    conn = connect(tmp_path / "think.sqlite3")
    migrate(conn)
    wrong = json.dumps({**GOOD, "summary": "Price is 99999."})
    bodies: list = []

    def chat(request):
        body = json.loads(request.content)
        bodies.append(body)
        if not body["think"]:
            return httpx.Response(200, json={"message": {"content": wrong}, "eval_count": 400, "done_reason": "stop"})
        budget = body["options"]["num_predict"]
        if budget < 3100:
            return httpx.Response(200, json={"message": {"content": ""}, "eval_count": budget, "done_reason": "length"})
        return httpx.Response(200, json={"message": {"content": json.dumps(GOOD)}, "eval_count": 3100,
                                         "done_reason": "stop"})

    r = run_intelligence(IntelligenceRequest(domain="market", task="explain_decision", context=FIXTURE), conn,
                         now=NOW, transport=ollama(chat), snap=snap(12), providers=["local"],
                         max_attempts=2, think_attempts=1)
    assert [b["think"] for b in bodies] == [False, False, True]
    assert r.status == "ok", r.warnings
    assert not any("truncated" in w for w in r.warnings)

# ---- T-2144: MIA's NIFTY context as the explain input ----

def test_a_nifty_context_becomes_evidence_without_a_made_up_decision():
    from tests.test_mia_connector import NIFTY_CONTEXT
    ctx = market.DecisionContext.model_validate(market.nifty_context_input(NIFTY_CONTEXT))
    ev, q = market.build_evidence(ctx, datetime(2026, 10, 30, 4, 30, 30, tzinfo=UTC))
    assert "decision" not in ev and ev["direction"]["bias"] == "BULLISH" and ev["direction"]["forecast"] == "not available"
    assert ev["levels"]["nearest_support"] == 24400.0 and ev["derived"]["latest_price"] == 24512.35
    assert q["level"] == "DEGRADED"  # one source (Kite only): fewer than two independent live sources


def test_a_nifty_context_that_is_stale_or_missing_is_judged_so():
    from tests.test_mia_connector import NIFTY_CONTEXT
    ctx = market.DecisionContext.model_validate(market.nifty_context_input({**NIFTY_CONTEXT, "stale": True}))
    assert market.build_evidence(ctx, datetime(2026, 10, 30, 4, 30, 30, tzinfo=UTC))[1]["level"] == "STALE"
    none_yet = market.nifty_context_input({"kind": "NIFTY_MARKET_CONTEXT", "available": False, "reason": "NO_CONTEXT_YET"})
    ev, q = market.build_evidence(market.DecisionContext.model_validate(none_yet), NOW)
    assert q["level"] == "UNKNOWN" and "NO_CONTEXT_YET" in ev["reasons"][0]
