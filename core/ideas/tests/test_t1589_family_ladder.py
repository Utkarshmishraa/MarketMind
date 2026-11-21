"""T-1589 family ladder: automatic demotion on forward decay; promotion only by certification + the owner's approval.
SIMULATED data only; nothing reaches Kite, nothing places orders."""
import random
import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from ideas import family_ladder as fl
from shared.contracts.cusum import cusum_breach
from shared.contracts.risk_rules import load_config as risk_config
from ideas.tests.test_backtest_gate import LIBRARY, bundle, codes, verdict
from backtest.core import gate_store

CFG = fl.ladder_config(risk_config()[0])
FAMILY = "INTRADAY_BREAKDOWN"      # PUBLISHED_PRIOR in the test library
APPROVED_AT = "2026-06-30T12:00:00+00:00"


def _first_alarm(series):
    out = cusum_breach(series, CFG["drift_r"], CFG["cusum_h"], CFG["min_sessions"])
    return out["index"] + 1 if out["breached"] else None


def _noise(seed, mean, n):
    rnd = random.Random(seed)
    return [rnd.gauss(mean, 0.3) for _ in range(n)]


def test_simulated_break_even_noise_rarely_demotes():
    runs = [_first_alarm(_noise(k, 0.0, 60)) for k in range(400)]
    assert sum(r is not None for r in runs) / len(runs) < 0.10


def test_a_minus_0_2_r_drift_demotes_within_about_30_sessions():
    runs = [_first_alarm(_noise(10_000 + k, -0.2, 120)) or 999 for k in range(400)]
    assert sum(r <= 30 for r in runs) / len(runs) >= 0.75
    assert sorted(runs)[len(runs) // 2] <= 25


def test_a_positive_edge_is_never_demoted_and_too_few_sessions_never_decide():
    assert all(_first_alarm(_noise(k, 0.2, 120)) is None for k in range(100))
    assert cusum_breach([-5.0] * (CFG["min_sessions"] - 1), CFG["drift_r"], CFG["cusum_h"],
                           CFG["min_sessions"])["breached"] is False


def _cert(approval_ref="SIMULATED-OWNER-OK", approved_at=APPROVED_AT, regime="ALL"):
    return {"family": FAMILY, "side": "PE", "market_regime": regime, "layer": "REAL_OPTION|5minute",
            "verdict": "CERTIFIED", "repeat": 0, "approval_ref": approval_ref, "approved_at": approved_at}


def _rows(mean_r, sessions=40, start=date(2026, 7, 1)):
    out = []
    for n in range(sessions):
        day = (start + timedelta(days=n)).isoformat()
        for k in range(3):
            out.append({"idea_id": f"{day}-{k}", "session": day, "provenance": "LIVE", "family": FAMILY,
                        "kind": "OPTION", "side": "BUY", "tradingsymbol": "NIFTY26JUL24000PE", "status": "CLOSED",
                        "net_r": mean_r + (0.3 if (n + k) % 2 else -0.3)})
    return out


def test_ladder_steps_research_paper_eligible():
    library = {"families": {FAMILY: {"status": "PUBLISHED_PRIOR"}, "PULLBACK": {"status": "UNPROVEN"}}}
    assert fl.step_of("UNPROVEN", _cert(), None) == fl.RESEARCH
    assert fl.step_of("PUBLISHED_PRIOR", None, None) == fl.PAPER
    assert fl.step_of("PUBLISHED_PRIOR", _cert(approval_ref=None), None) == fl.PAPER     # certified, not approved
    assert fl.step_of("PUBLISHED_PRIOR", _cert(), None) == fl.ELIGIBLE
    out = fl.evaluate(_rows(0.3), [_cert()], library, {}, CFG)
    assert [r["step"] for r in out["families"]] == [fl.ELIGIBLE] and out["demote"] == []


def test_decaying_eligible_family_is_demoted_once_from_rows_after_the_approval():
    library = {"families": {FAMILY: {"status": "PUBLISHED_PRIOR"}}}
    before = _rows(-1.0, sessions=20, start=date(2026, 6, 1))         # losses BEFORE the approval never count
    assert fl.evaluate(before, [_cert()], library, {}, CFG)["demote"] == []
    out = fl.evaluate(_rows(-0.3), [_cert()], library, {}, CFG, now=datetime(2026, 8, 20, tzinfo=timezone.utc))
    assert [r["step"] for r in out["families"]] == [fl.DEMOTED]
    (row,) = out["demote"]
    assert row["reason"] == fl.REASON and row["approval_ref"] == "SIMULATED-OWNER-OK" and row["session"] > "2026-06-30"
    # already demoted after this approval: no second row
    again = fl.evaluate(_rows(-0.3), [_cert()], library, {(FAMILY, "PE"): row}, CFG)
    assert again["demote"] == [] and again["families"][0]["step"] == fl.DEMOTED


def test_demotion_is_append_only_and_never_touches_the_owner_approval(tmp_path):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    store.record_certification({"family": FAMILY, "side": "PE", "market_regime": "ALL", "layer": "REAL_OPTION|5minute",
                                "config_version": "v1", "verdict": "CERTIFIED", "evaluated_at": "2026-06-29T12:00:00",
                                "dev": {}, "holdout": {}})
    store.record_approval(FAMILY, "PE", "ALL", "REAL_OPTION|5minute", "v1", "SIMULATED-OWNER-OK",
                          now=datetime(2026, 6, 30, 12, tzinfo=timezone.utc))
    before = store.certifications("v1")

    class Ledger:
        def exists(self):
            return False

    library = {"families": {FAMILY: {"status": "PUBLISHED_PRIOR"}}}
    assert fl.run(Ledger(), store, library, "v1", CFG)["demote"] == []
    store.record_demotion({"family": FAMILY, "side": "PE", "demoted_at": "2026-08-20T12:00:00+00:00",
                           "session": "2026-08-19", "reason": fl.REASON, "approval_ref": "SIMULATED-OWNER-OK"})
    assert store.certifications("v1") == before                       # approval row untouched
    assert store.latest_demotion(FAMILY, "PE")["session"] == "2026-08-19"
    with store.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM family_demotions")
    with store.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE family_demotions SET reason = 'x'")


def test_gate_holds_a_demoted_family_and_a_newer_approval_releases_it():
    cert = {"verdict": "CERTIFIED", "approval_ref": "SIMULATED-OWNER-OK", "approved_at": APPROVED_AT}
    demotion = {"demoted_at": "2026-08-20T12:00:00+00:00", "session": "2026-08-19", "reason": fl.REASON}
    held = verdict(bun=bundle(certification=cert, demotion=demotion))
    assert held["verdict"] == "HOLD" and "DEMOTED" in codes(held) and held["demotion"]["session"] == "2026-08-19"
    newer = verdict(bun=bundle(certification={**cert, "approved_at": "2026-09-01T12:00:00+00:00"}, demotion=demotion))
    assert newer["verdict"] == "ELIGIBLE"
    unknown = verdict(bun=bundle(certification={**cert, "approved_at": None}, demotion=demotion))
    assert "DEMOTED" in codes(unknown)                                 # approval time unknown: fail closed


def test_ladder_settings_do_not_change_the_backtest_config_version(tmp_path):
    import shutil
    folder = tmp_path / "config"
    shutil.copytree(gate_store.CONFIG_DIR, folder)
    before = gate_store.gate_config_version(folder)
    risk = folder / "risk.yaml"
    risk.write_text(risk.read_text(encoding="utf-8").replace("  cusum_h: 7.0", "  cusum_h: 9.0"), encoding="utf-8")
    assert "cusum_h: 9.0" in risk.read_text(encoding="utf-8")
    assert gate_store.gate_config_version(folder) == before


def test_nothing_in_the_ladder_promotes_or_approves():
    import inspect
    text = inspect.getsource(fl)
    assert "record_approval(" not in text and "record_certification(" not in text and LIBRARY
