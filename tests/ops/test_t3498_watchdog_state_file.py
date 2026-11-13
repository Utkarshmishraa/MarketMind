"""T-3498 (review 13 Nov 2026): the watchdog wrote state.json in place (its task has a 5-minute kill) and a parse error
silently became {}: the restart budgets, failure counters and rest / start / nightly records reset with no trace, so a
torn file let an unhealthy service be restarted past its hourly budget.

Now state.json is written whole or not at all (tmp + os.replace), the state the run started from is kept as
state.json.bak, and an unreadable state.json falls back to the .bak with one incident row. Fake docker inspect, temp
data root: no Docker is called."""
import importlib.util
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("watchdog_t3498", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)


def row(service, health="healthy"):
    return {"Name": f"/marketmind-local-{service}-1", "Config": {"Labels": {"com.docker.compose.service": service}},
            "State": {"Status": "running", "Health": {"Status": health}}}


def _fake_host(monkeypatch, calls):
    monkeypatch.setattr(wd, "inspect_project", lambda: [row("trades", health="unhealthy")])
    monkeypatch.setattr(wd, "_docker", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(wd.shutil, "disk_usage", lambda p: type("U", (), {"free": 200 * wd.GIB})())
    monkeypatch.setattr(wd, "read_ready", lambda name: {"ready": True, "degraded": []})


def test_a_torn_state_file_falls_back_to_the_bak_and_keeps_the_restart_budget(tmp_path, monkeypatch):
    calls = []
    _fake_host(monkeypatch, calls)
    now = time.time()
    good = {"fails": {"trades": 2}, "restarts": {"trades": [now - 600, now - 400, now - 200]}}   # budget used
    state_dir = tmp_path / "watchdog"
    state_dir.mkdir()
    (state_dir / "state.json.bak").write_text(json.dumps(good), encoding="utf-8")
    (state_dir / "state.json").write_text(json.dumps(good)[:25], encoding="utf-8")   # killed mid-write
    report = wd.run(data_root=tmp_path)
    acts = {a["service"]: a for a in report["actions"]}
    # old: state {} -> "wait 1/3", no trace; now the budget from the .bak hands over and the torn file is an incident
    assert acts["trades"]["action"] == "handover" and calls == []
    assert acts[wd.STATE_SERVICE]["action"] == "report" and "state.json.bak is used" in acts[wd.STATE_SERVICE]["reason"]
    incidents = (state_dir / "incidents.jsonl").read_text(encoding="utf-8")
    assert wd.STATE_SERVICE in incidents
    saved = json.loads((state_dir / "state.json").read_text(encoding="utf-8"))   # whole again
    assert len(saved["restarts"]["trades"]) == 3
    assert not (state_dir / "state.json.tmp").exists()


def test_a_torn_file_with_no_bak_is_still_an_incident_never_silent(tmp_path):
    state_file = tmp_path / "state.json"
    state_file.write_text('{"fails": {"tra', encoding="utf-8")
    state, problem = wd.load_state(state_file)
    assert state == {} and problem["action"] == "report" and "no readable state.json.bak" in problem["reason"]
    state_file.write_text("[]", encoding="utf-8")   # valid JSON, wrong shape
    assert wd.load_state(state_file)[1] is not None
    assert wd.load_state(tmp_path / "missing.json") == ({}, None)   # the first run: nothing to report


def test_save_is_whole_file_and_keeps_the_last_good_state_as_bak(tmp_path):
    state_file = tmp_path / "state.json"
    wd.save_state(state_file, {"n": 1}, previous={})
    assert json.loads(state_file.read_text(encoding="utf-8")) == {"n": 1} and not wd.state_backup(state_file).exists()
    wd.save_state(state_file, {"n": 2}, previous={"n": 1})
    assert json.loads(state_file.read_text(encoding="utf-8")) == {"n": 2}
    assert json.loads(wd.state_backup(state_file).read_text(encoding="utf-8")) == {"n": 1}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.json", "state.json.bak"]
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert "state_file.write_text(" not in text   # never in place again
