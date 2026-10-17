"""T-870 / T-872: each idea family's rule basis and latest measured edge (read model + GET route). Study numbers in the
fixtures are SIMULATED; the repo-file checks read config/family_basis.yaml as committed. Display only, never a gate."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import desk_watch
from orchestrator import family_evidence as fe

MIA = Path(__file__).resolve().parents[2]

BASIS = {
    "schema_version": 1,
    "study_results": ["reports/*.json"],
    "families": {
        "STAGED_BREAKOUT": {"label": "Staged CE", "basis": "rules fitted to an external app's alerts", "source": "ideas.yaml",
                            "status": "MEASURED_BELOW_CHANCE", "study_groups": {"stock": "STOCK_CE", "index": ["NIFTY"]}},
        "STAGED_BREAKDOWN": {"label": "Staged PE", "basis": "rules fitted to an external app's alerts", "source": "ideas.yaml",
                             "status": "MEASURED_AT_CHANCE", "study_groups": {"stock": "STOCK_PE"}},
        "BREAKOUT": {"label": "Stock breakout", "basis": "textbook breakout, UNPROVEN here", "source": "strategies.yaml", "status": "UNPROVEN"},
    },
    "study_records": [{"study": "older SIMULATED study", "source": "docs/old.md", "layer": "MODELLED", "as_of": "2026-10-09",
                       "ci_rounding": 0.005, "rows": [
                           {"group": "STOCK_CE", "split": "held_out", "n": 6200, "sessions": 121, "rate": 0.70, "ci": [0.69, 0.71], "no_skill": 0.566},
                           {"group": "NIFTY", "split": "held_out", "n": 12, "sessions": 9, "rate": 0.40, "ci": [0.2, 0.6], "no_skill": 0.52}]}],
}


def summary(rate, ns, n, sessions, ci):
    return {"n": n, "sessions": sessions, "t1_rate": rate, "t1_ci": ci, "no_skill": 0.73, "no_skill_timed": ns}


# an evaluate --json report (target_exit_study main) with the T-858 / T-869 shape; numbers SIMULATED as the study wrote them
REPORT = {"config_version": "x", "layers": {"MODELLED": {
    "candidates": 3353, "development": ["2026-09-01", "2026-09-02"], "held_out": ["2026-10-15", "2026-10-16"], "symbols": [],
    "results": {"UNDERLYING": {"B0": {
        "STOCK_CE": {"development": summary(0.538, 0.593, 1200, 25, [0.50, 0.57]),
                     "held_out": summary(0.559, 0.603, 440, 8, [0.53, 0.59])},
        "STOCK_PE": {"development": summary(0.615, 0.606, 1100, 25, [0.59, 0.64]),
                     "held_out": summary(0.650, 0.604, 400, 8, [0.60, 0.70])},
        "TIME 09:15-10:30": {"development": summary(0.9, 0.1, 50, 2, [0.8, 0.95])}},
        "C2": {"STOCK_CE": {"held_out": summary(0.99, 0.10, 440, 8, [0.98, 1.0])}}},
        "PREMIUM": {"B0": {"STOCK_CE": {"held_out": {"n": 440, "t1_rate": 0.99}}}}}}}}


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    (tmp_path / "basis.yaml").write_text(yaml.safe_dump(BASIS), encoding="utf-8")
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "target_exit_2026-10-16.json").write_text(json.dumps(REPORT), encoding="utf-8")
    (tmp_path / "validation.yaml").write_text("reporting:\n  min_n: 30\n", encoding="utf-8")
    return tmp_path


def run(root: Path) -> dict:
    return fe.build(root / "basis.yaml", root, root / "validation.yaml")


def test_verdict_rule_below_at_above_and_not_measured():
    m = lambda rate, ns, ci=None, n=None, r=0.0: {"measure": rate, "no_skill_rate": ns, "ci": ci, "n": n, "ci_rounding": r}  # noqa: E731
    assert fe.verdict(m(0.559, 0.603, [0.53, 0.59]), 30)[0] == fe.BELOW       # the whole interval under no-skill
    assert fe.verdict(m(0.650, 0.604, [0.60, 0.70]), 30)[0] == fe.AT          # point above, interval not (D-19)
    assert fe.verdict(m(0.650, 0.604, [0.61, 0.70]), 30)[0] == fe.ABOVE
    assert fe.verdict(m(0.650, 0.604, [0.608, 0.70], r=0.005), 30)[0] == fe.AT   # a rounded bound never over-claims
    assert fe.verdict(m(0.559, 0.603, [0.53, 0.598], r=0.005), 30)[0] == fe.AT   # nor under-claims (symmetric)
    v, why = fe.verdict(m(0.40, 0.60), 30)
    assert v == fe.AT and "interval not reported" in why                     # no interval: never BELOW / ABOVE
    assert fe.verdict(m(0.80, 0.60), 30)[0] == fe.AT
    assert fe.verdict(m(0.40, 0.60, [0.2, 0.6], n=12), 30)[0] == fe.NOT_MEASURED   # below validation.yaml min_n
    assert fe.verdict(None, 30)[0] == fe.NOT_MEASURED


def test_a_point_below_no_skill_with_an_interval_that_includes_it_is_at_chance():
    # T-869 stock CE held-out as the review table gives it: 55.9 % [52-60] vs 60.3 %: point below, interval includes it
    v, why = fe.verdict({"measure": 0.559, "no_skill_rate": 0.603, "ci": [0.52, 0.60], "n": None, "ci_rounding": 0.005}, 30)
    assert v == fe.AT and "no edge shown" in why


def test_read_model_takes_the_latest_study_its_numbers_and_split(root):
    out = run(root)
    ce = out["families"]["STAGED_BREAKOUT"]["edge"]
    assert ce["verdict"] == fe.BELOW and ce["measure"] == 0.559 and ce["no_skill_rate"] == 0.603
    assert (ce["n"], ce["sessions"], ce["split"], ce["layer"], ce["as_of"]) == (440, 8, "held_out", "MODELLED", "2026-10-16")
    assert ce["source"] == "reports/target_exit_2026-10-16.json" and ce["variant"] == "B0"   # never another variant (C2)
    assert ce["development"]["measure"] == 0.538 and ce["development"]["verdict"] == fe.BELOW
    assert [h["as_of"] for h in ce["history"]] == ["2026-10-09"]               # the older study is kept as history
    pe = out["families"]["STAGED_BREAKDOWN"]["edge"]
    assert pe["verdict"] == fe.AT and pe["measure"] == 0.650
    assert out["study_files"] == ["reports/target_exit_2026-10-16.json"] and out["never_a_gate"] is True


def test_not_measured_when_no_study_covers_the_family_or_group(root):
    out = run(root)
    br = out["families"]["BREAKOUT"]
    assert br["basis"] == "textbook breakout, UNPROVEN here" and br["edge"]["verdict"] == fe.NOT_MEASURED
    assert br["edge"]["measure"] is None and br["groups"] == {}
    nifty = out["families"]["STAGED_BREAKOUT"]["groups"]["NIFTY"]
    assert nifty["verdict"] == fe.NOT_MEASURED and "min_n" in nifty["verdict_reason"]   # n 12 < 30
    (root / "reports" / "target_exit_2026-10-16.json").unlink()
    again = run(root)["families"]["STAGED_BREAKDOWN"]["edge"]
    assert again["verdict"] == fe.NOT_MEASURED and again["source"] is None


def test_an_unreadable_report_never_hides_the_others(root):
    (root / "reports" / "target_exit_bad.json").write_text("{not json", encoding="utf-8")
    out = run(root)
    assert out["unreadable_study_files"] == [{"file": "reports/target_exit_bad.json", "error": "JSONDecodeError"}]
    assert out["families"]["STAGED_BREAKOUT"]["edge"]["measure"] == 0.559


def test_route_serves_the_read_model_get_only(root):
    app = FastAPI()
    app.include_router(fe.build_router(root / "basis.yaml", root))
    client = TestClient(app)
    body = client.get("/api/orchestrator/family-evidence").json()
    assert body["families"]["STAGED_BREAKOUT"]["edge"]["verdict"] == fe.BELOW
    from fastapi.routing import iter_route_contexts   # T-823: FastAPI >= 0.137 keeps included routers as a tree
    methods = {m for r in iter_route_contexts(app.routes) if r.path == "/api/orchestrator/family-evidence" for m in r.methods}
    assert methods == {"GET"}
    (root / "basis.yaml").write_text("families: {}\n", encoding="utf-8")
    assert client.get("/api/orchestrator/family-evidence").status_code == 503   # the Desk then says "Measured: unavailable"


def test_the_route_is_registered_by_the_orchestrator_app():
    src = (MIA / "orchestrator" / "api.py").read_text(encoding="utf-8")
    assert "from orchestrator.family_evidence import build_router as build_family_evidence_router" in src
    assert "app.include_router(build_family_evidence_router())" in src


# ── the committed basis file and study records ──────────────────────────────────────────────────────────────────────
def test_repo_staged_ce_shows_no_edge_on_the_t869_held_out_numbers():
    out = fe.build()
    ce = out["families"]["STAGED_BREAKOUT"]["edge"]
    assert ce["verdict"] == fe.AT and (ce["measure"], ce["no_skill_rate"]) == (0.559, 0.603)
    assert (ce["sessions"], ce["split"], ce["layer"], ce["as_of"]) == (8, "held_out", "MODELLED", "2026-10-16")
    assert ce["source"].startswith("docs/reviews/2026-10/t858-target-exit-2026-10-16.md")
    assert (ce["development"]["measure"], ce["development"]["no_skill_rate"]) == (0.538, 0.593)
    assert out["families"]["STAGED_BREAKDOWN"]["edge"]["verdict"] == fe.AT
    assert out["families"]["STAGED_BREAKOUT"]["groups"]["NIFTY"]["verdict"] == fe.AT   # T-557 46.4 % [35-58] vs 51.9 %
    assert ce["development"]["verdict"] == fe.BELOW   # T-869 development 53.8 % [50-57] vs 59.3 %: the interval is under it


def test_repo_every_emitted_family_has_a_short_factual_basis_and_an_honest_status():
    basis = fe.load_basis()
    emitted = set(yaml.safe_load((MIA / "config" / "rule_sets.yaml").read_text(encoding="utf-8"))["families"])
    emitted |= set(yaml.safe_load((MIA / "config" / "strategies.yaml").read_text(encoding="utf-8"))["families"])
    assert emitted <= set(basis["families"]), emitted - set(basis["families"])
    out = fe.build()
    for name, fam in basis["families"].items():
        line = fam["basis"]
        assert len(line.split()) <= 12, name
        assert "validat" not in line.lower() and "proven" not in line.lower().replace("unproven", ""), name
        assert not {"user", "owner"} & set(line.lower().replace(",", " ").split()), name   # T-879: no owner attribution
        verdict = out["families"][name]["edge"]["verdict"]
        assert fam["status"] == ("UNPROVEN" if verdict == fe.NOT_MEASURED else f"MEASURED_{verdict}"), name


def test_desk_watch_states_the_basis_as_a_fact_never_a_justification():
    assert "fitted to an external app's alerts" in desk_watch.RULE_LABEL and "UNPROVEN" in desk_watch.RULE_LABEL
    assert "validated" not in desk_watch.RULE_LABEL.lower()
