"""R-091: `marketmind settings` works with every service down, never prints a secret, and the Morning Check ends
with the "Your limits at a glance" block."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import settings_overview as cli  # noqa: E402

FAKE = "kite-TOP-SECRET-token-0123456789abcdef"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", str(tmp_path / "data" / "orchestrator.sqlite3"))
    monkeypatch.setenv("ZERODHA_ACCESS_TOKEN", FAKE)
    monkeypatch.setenv("ZERODHA_API_KEY", FAKE)
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", str(tmp_path / "no-override.yaml"))


def test_text_output_groups_explains_and_never_prints_a_secret(capsys):
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    assert "== Your limits ==" in out and "Daily loss budget" not in out   # T-882: no personal daily budget
    assert "how to change:" in out and "YOUR LIMITS AT A GLANCE" in out
    assert FAKE not in out


def test_json_group_filter_and_secret_flags(capsys):
    assert cli.main(["--group", "safety", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["read_only"] is True and {r["group"] for r in data["settings"]} == {"safety"}
    assert FAKE not in json.dumps(data)
    assert len(data["glance"]) == 6   # T-882 / T-874: 1R, daily budget, trades per day, opening window removed; T-1183: forwarding


def test_changed_without_a_baseline_falls_back_to_the_documented_default(capsys, monkeypatch):
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", "/srv/elsewhere/override.yaml")   # a deviation the user must see
    assert cli.main(["--changed", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "No snapshot baseline" in data["baseline"]["note"]
    assert "engine.mode_override_file" in [r["id"] for r in data["settings"]]
    assert all(r["differs_from_default"] for r in data["settings"])


def test_glance_block_has_the_user_limits():
    text = cli.glance_text()
    for label in ("Capital base", "Last entry time", "Signal engine mode", "Risk gate", "Backtest gate"):
        assert label in text
    for gone in ("1R (risk per trade)", "Daily loss budget", "Trades per day", "No-trade opening window"):   # T-882 / T-874
        assert gone not in text


def test_the_morning_check_ends_with_the_limits_block(monkeypatch, capsys):
    import go_no_go
    monkeypatch.setattr(go_no_go, "run_checks", lambda env, conf, root=None: [go_no_go.Result("Disk", go_no_go.PASS, "ok")])

    class FakeEnv(go_no_go.Env):
        def git(self, *a):
            return "abcdef0123456789"

        def hostname(self):
            return "test-host"

    assert go_no_go.main(["--any-machine", "--any-day", "--no-log"], env=FakeEnv()) == 0
    out = capsys.readouterr().out
    assert out.rstrip().splitlines()[-2].strip().startswith("Last entry time") or "YOUR LIMITS AT A GLANCE" in out
    assert out.index("MARKETMIND MORNING CHECK") < out.index("YOUR LIMITS AT A GLANCE")
    assert FAKE not in out


def test_glance_shows_live_one_r_or_unavailable_never_a_typed_rupee_limit(tmp_path):
    """T-882 (owner 16 Oct: no personal rules): no 1R or daily budget line exists any more; the capital base is still the
    Kite fact (UNAVAILABLE without a stored read). The old per-trade and daily test values never appear."""
    text = cli.glance_text()
    assert "Most one trade may lose" not in text and "Rs 1,500" not in text
    assert "1R (risk per trade)" not in text and "Daily loss budget" not in text
    budget = {"one_r": None, "daily_budget_rupees": None, "equity": 300000.0, "equity_source": "KITE_MARGINS",
              "equity_as_of": "2026-10-08T09:02:00+05:30", "unavailable": {}, "your_setting": {}}
    live = cli.glance_text(budget=budget)
    assert "your setting" not in live and "1R" not in live


# --- T-1151: deployed effective policy check (GET-only, fixtures here) ---------------------------------------------
def _live_from(source, **overrides):
    rows = []
    for r in source["settings"]:
        r = dict(r)
        if r["id"] in overrides:
            r.update(overrides[r["id"]])
        else:
            r.update(value=r["default"], origin="file", observable=True)
        rows.append(r)
    return {"overview": {"settings": rows, "versions": {}}, "status": {"mode": "SHADOW"},
            "version": {"commit": "8d7f3a1f"}}


def _result(report, row_id):
    return next(r["result"] for r in report["rows"] if r["id"] == row_id)


def test_t1151_policy_matching_defaults_is_ok_and_reads_no_secret():
    source = cli.overview(environ={})
    report = cli.verify_policy(_live_from(source), source, expect_sha="8d7f3a1fdeadbeef")
    assert report["ok"] is True and report["read_only"] is True
    assert _result(report, "rules.trading_mode") == "OK" and _result(report, "engine.mode") == "OK"
    assert FAKE not in json.dumps(report)


@pytest.mark.parametrize("change,row_id,expected", [
    ({"rules.trading_mode": {"value": "PAPER", "origin": "environment"}}, "rules.trading_mode", "DIFFERS"),
    ({"engine.mode": {"value": "submit", "origin": "machine override"}}, "engine.mode", "DIFFERS"),
    ({"limits.max_trades_per_day": {"value": 3, "origin": "file"}}, "limits.max_trades_per_day", "DIFFERS"),
    ({"rules.risk_gate_mode": {"value": None, "origin": "not visible here", "observable": False}},
     "rules.risk_gate_mode", "UNVERIFIED"),
])
def test_t1151_policy_precedence_matrix_fails_closed(change, row_id, expected):
    source = cli.overview(environ={})
    report = cli.verify_policy(_live_from(source, **change), source)
    assert _result(report, row_id) == expected and report["ok"] is False


def test_t1151_missing_reads_rows_or_wrong_commit_are_never_ok():
    source = cli.overview(environ={})
    live = _live_from(source)
    live["overview"]["settings"] = [r for r in live["overview"]["settings"] if r["id"] != "engine.mode"]
    live["status"] = {"error": "URLError"}
    report = cli.verify_policy(live, source, expect_sha="0000000")
    assert _result(report, "engine.mode") == "UNVERIFIED" and _result(report, "status.mode") == "UNVERIFIED"
    assert _result(report, "running_commit") == "DIFFERS" and report["ok"] is False
    assert cli.verify_policy({"overview": {"error": "URLError"}}, source)["ok"] is False
