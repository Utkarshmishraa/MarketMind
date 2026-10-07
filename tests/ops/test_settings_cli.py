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
import session_bundle  # noqa: E402

FAKE = "kite-TOP-SECRET-token-0123456789abcdef"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", str(tmp_path / "data" / "orchestrator.sqlite3"))
    monkeypatch.setenv("ZERODHA_ACCESS_TOKEN", FAKE)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE)
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", str(tmp_path / "no-override.yaml"))


def test_text_output_groups_explains_and_never_prints_a_secret(capsys):
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    assert "== Your limits ==" in out and "Daily loss budget" in out
    assert "how to change:" in out and "YOUR LIMITS AT A GLANCE" in out
    assert FAKE not in out


def test_json_group_filter_and_secret_flags(capsys):
    assert cli.main(["--group", "safety", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["read_only"] is True and {r["group"] for r in data["settings"]} == {"safety"}
    assert FAKE not in json.dumps(data)
    assert len(data["glance"]) == 11


def test_changed_without_a_baseline_falls_back_to_the_documented_default(capsys, monkeypatch):
    monkeypatch.setenv("NOTIFICATION_FORWARDING_ENABLED", "true")   # a deviation the user must see
    assert cli.main(["--changed", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "No snapshot baseline" in data["baseline"]["note"]
    assert "alerts.forwarding" in [r["id"] for r in data["settings"]]
    assert all(r["differs_from_default"] for r in data["settings"])


def test_glance_block_has_the_user_limits():
    text = cli.glance_text()
    for label in ("1R (risk per trade)", "Daily loss budget", "Capital base", "Trades per day", "No-trade opening window",
                  "Last entry time", "Signal engine mode", "Forward to Telegram", "Risk gate", "Backtest gate"):
        assert label in text


def test_the_morning_check_ends_with_the_limits_block(monkeypatch, capsys):
    import go_no_go
    monkeypatch.setattr(go_no_go, "run_checks", lambda env, conf, root=None: [go_no_go.Result("Disk", go_no_go.PASS, "ok")])

    class FakeEnv(go_no_go.Env):
        def git(self, *a):
            return "abcdef0123456789"

        def hostname(self):
            return "test-host"

    assert go_no_go.main(["--any-machine", "--no-log"], env=FakeEnv()) == 0
    out = capsys.readouterr().out
    assert out.rstrip().splitlines()[-2].strip().startswith("Last entry time") or "YOUR LIMITS AT A GLANCE" in out
    assert out.index("MARKETMIND MORNING CHECK") < out.index("YOUR LIMITS AT A GLANCE")
    assert FAKE not in out


def test_session_bundle_carries_the_days_settings(tmp_path):
    data = tmp_path / "orch"
    (data / "settings_daily").mkdir(parents=True)
    (data / "settings_daily" / "settings-2026-10-06.json").write_text("{}", encoding="utf-8")
    (data / "settings_snapshot.json").write_text("{}", encoding="utf-8")
    cfg = {"databases": {"orchestrator.sqlite3": data / "orchestrator.sqlite3"}}
    dst = tmp_path / "bundle" / "settings"
    assert session_bundle.copy_settings("2026-10-06", cfg, dst) == ["settings-2026-10-06.json", "settings_snapshot.json"]
    assert sorted(p.name for p in dst.iterdir()) == ["settings-2026-10-06.json", "settings_snapshot.json"]
    assert session_bundle.copy_settings("2026-10-07", {"databases": {"orchestrator.sqlite3": tmp_path / "none" / "x.sqlite3"}}, tmp_path / "e") == []


def test_glance_shows_live_one_r_or_unavailable_never_a_typed_rupee_limit(tmp_path):
    """T-400.13: without a stored Kite read the Morning Check says UNAVAILABLE; with today's first read it prints the
    computed 1R / daily budget / base. The old per-trade and daily test values never appear."""
    text = cli.glance_text()
    assert "UNAVAILABLE: Kite margins not read yet" in text
    assert "Most one trade may lose" not in text and "Rs 1,500" not in text
    budget = {"one_r": 3000.0, "daily_budget_rupees": 9000.0, "equity": 300000.0, "equity_source": "KITE_MARGINS",
              "equity_as_of": "2026-10-08T09:02:00+05:30", "unavailable": {},
              "your_setting": {"risk_pct": "your setting: 1 % (recommended 0.5-1 %, sources L2 L3 L5 L7)",
                               "daily_limit_r": "your setting: 3 R (recommended 2-3 R, sources L13 L7)",
                               "daily_budget_pct_of_base": "3 % of the base (L13 calls 1 % common)"}}
    live = cli.glance_text(budget=budget)
    assert ("Rs 3,000.00 = your setting: 1 % (recommended 0.5-1 %, sources L2 L3 L5 L7) of Kite start-of-day cash "
            "Rs 3,00,000.00 (09:02)") in live
    assert "Rs 9,000.00 = your setting: 3 R" in live and "Rs 3,00,000.00 (KITE_MARGINS, first read 09:02)" in live
