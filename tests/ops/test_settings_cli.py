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
    assert len(data["glance"]) == 5   # T-882 / T-874: 1R, daily budget, trades per day, opening window removed; T-1183: forwarding; T-2122: trading mode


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
    return {"overview": {"settings": rows, "versions": {}}, "version": {"commit": "8d7f3a1f"}}


def _result(report, row_id):
    return next(r["result"] for r in report["rows"] if r["id"] == row_id)


def test_t1151_policy_matching_defaults_is_ok_and_reads_no_secret():
    source = cli.overview(environ={})
    report = cli.verify_policy(_live_from(source), source, expect_sha="8d7f3a1fdeadbeef")
    assert report["ok"] is True and report["read_only"] is True
    assert _result(report, "engine.mode") == "OK"
    assert not {"rules.trading_mode", "status.mode"} & {r["id"] for r in report["rows"]}   # T-2122: no trading mode
    assert FAKE not in json.dumps(report)


@pytest.mark.parametrize("change,row_id,expected", [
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
    report = cli.verify_policy(live, source, expect_sha="0000000")
    assert _result(report, "engine.mode") == "UNVERIFIED"
    assert _result(report, "running_commit") == "DIFFERS" and report["ok"] is False
    assert cli.verify_policy({"overview": {"error": "URLError"}}, source)["ok"] is False


class _Git:
    """A fake `git diff --name-only` (no repository needed): the changed paths, or a failed run."""
    def __init__(self, paths, code=0):
        self.paths, self.code, self.calls = paths, code, []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return type("R", (), {"returncode": self.code, "stdout": "\n".join(self.paths) + "\n"})()


@pytest.mark.parametrize("paths,code,result", [
    (["core/web/components/desk/Desk.jsx", "docs/BOARD.md"], 0, "OK"),       # web-only deploy: same ideas code
    (["core/web/app/page.jsx", "core/ideas/service.py"], 0, "DIFFERS"),      # ideas itself changed
    (["core/shared/session.py"], 0, "DIFFERS"),                              # shared core code enters every image
    (["deploy/docker/compose.yaml"], 0, "DIFFERS"),                          # the build recipe of every image
    (["core/requirements/base.txt"], 0, "DIFFERS"),                          # every image's dependency layer
    (["docs/designs/ux-register.json"], 0, "DIFFERS"),                       # a runtime doc the context copies in
    (["scripts/mm.ps1", "core/ideas/tests/test_x.py", "docs/BOARD.md"], 0, "OK"),   # never in the ideas image
    ([], 128, "DIFFERS"),                                                    # git cannot tell: never assumed
])
def test_t2587_an_earlier_ideas_build_is_ok_only_when_its_code_did_not_change(paths, code, result):
    """`mm start` printed running_commit DIFFERS after a web-only deploy: the T-1707 restart plan kept the ideas
    container (same image content), whose /version names the build it was created from. The row now says "same code,
    earlier build" when nothing entering the ideas image changed in between, and still DIFFERS on any real change."""
    source = cli.overview(environ={})
    live = _live_from(source)
    live["version"] = {"commit": "aaaa1111deadbeef"}
    git = _Git(paths, code)
    same = lambda built, expected: cli.ideas_code_unchanged(built, expected, run=git)   # noqa: E731
    report = cli.verify_policy(live, source, expect_sha="bbbb2222", same_code=same)
    row = next(r for r in report["rows"] if r["id"] == "running_commit")
    assert row["result"] == result and report["ok"] is (result == "OK")
    assert git.calls[0][-2:] == ["aaaa1111deadbeef", "bbbb2222"]
    assert ("same code, earlier build" in row.get("why", "")) is (result == "OK")
    assert cli.ideas_code_unchanged("not-a-sha", "bbbb2222", run=git) is None


# --- T-1915: the Tracker's own settings and the host ops.conf values are verified, not UNVERIFIED ----------------
TRACKER_IDS = ("alerts.tracker_quote_age", "alerts.personal_quote_age")   # T-2122: personal_plan_exit deleted
HOST_IDS = ("ops.owner_restart_budget", "ops.freeze_start", "ops.freeze_end")


def _as_deployed(source, tracker=None):
    """The live Orchestrator cannot see the Tracker's environment or deploy/ops.conf (what made these rows UNVERIFIED)."""
    hidden = {i: {"value": None, "origin": "not visible here", "observable": False} for i in TRACKER_IDS}
    hidden.update({i: {"value": None, "origin": "missing from file"} for i in HOST_IDS})
    live = _live_from(source, **hidden)
    if tracker is not None:
        live["tracker"] = {"service": "tracker", "settings": tracker}
    return live


def _tracker_defaults(source):
    rows = {r["id"]: r for r in source["settings"]}
    return {i: {"value": str(rows[i]["default"]), "origin": "environment"} for i in TRACKER_IDS}


def test_t1915_tracker_answer_and_host_file_make_the_rows_verifiable():
    source = cli.overview(environ={})
    before = cli.verify_policy(_as_deployed(source), source)
    assert {_result(before, i) for i in TRACKER_IDS} == {"UNVERIFIED"} and before["ok"] is False   # no Tracker read
    assert {_result(before, i) for i in HOST_IDS} == {"OK"}          # the host file is read here, not in a container
    report = cli.verify_policy(_as_deployed(source, _tracker_defaults(source)), source)
    assert all(_result(report, i) == "OK" for i in TRACKER_IDS + HOST_IDS), report["rows"]
    assert report["ok"] is True
    origins = {r["id"]: r.get("live_origin") for r in report["rows"]}
    assert origins["alerts.tracker_quote_age"].startswith("tracker:")
    assert origins["ops.freeze_start"].startswith("host deploy/ops.conf")


def test_t1915_a_tracker_value_off_its_default_differs():
    source = cli.overview(environ={})
    tracker = _tracker_defaults(source)
    tracker["alerts.personal_quote_age"] = {"value": "999", "origin": "environment"}
    report = cli.verify_policy(_as_deployed(source, tracker), source)
    assert _result(report, "alerts.personal_quote_age") == "DIFFERS" and report["ok"] is False


def test_t1915_the_live_check_reads_the_tracker_through_the_web_proxy(monkeypatch):
    import contextlib
    import io
    import urllib.request
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda url, timeout=0: seen.append(url) or contextlib.nullcontext(io.BytesIO(b"{}")))
    out = cli.fetch_live("http://127.0.0.1:4000")
    assert "http://127.0.0.1:4000/api/trades/settings-effective" in seen
    assert "http://127.0.0.1:4000/api/ideas/version" in seen and set(out) == set(cli.LIVE_READS)
