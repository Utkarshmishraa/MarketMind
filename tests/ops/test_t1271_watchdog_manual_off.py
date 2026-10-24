"""T-1271: `mm ai off` in market hours is respected. scripts/mm.ps1 (deploy/docker/AiMode.ps1 Set-AiManualOff) writes
aiad-state/ai-manual-off with the IST day; while it names today the watchdog's warm step does not reload the model.
Fails on the old watchdog: it reloaded the model on the next run (~2 minutes) after the owner turned it off."""
import importlib.util
import json
import subprocess
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog_t1271", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

AI = [{"name": "marketmind-prod-ai", "service": "ai", "status": "running", "health": "healthy"}]


def at(day: str, hm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hm}:00+05:30")


SCHEDULE = wd._load_schedule()   # the real reader: Thu 22 Oct 2026 is a session day


def Cal():
    return SCHEDULE


THU = wd.POLICY.day_window(date(2026, 10, 22), wd.AI_WARM_START, wd.AI_WARM_END, SCHEDULE)


def _marker(root: Path, body) -> None:
    (root / "aiad-state").mkdir(parents=True, exist_ok=True)
    (root / "aiad-state" / "ai-manual-off").write_text(body if isinstance(body, str) else json.dumps(body), encoding="ascii")


def _step(root: Path, when: datetime):
    calls = []

    def docker(*args, timeout=60):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")
    out = wd.warm_step(AI, {}, {}, {}, when.timestamp(), dry_run=False, models_fn=lambda: [],
                       schedule_fn=Cal, docker=docker, data_root=root)
    return out, calls


def test_a_manual_off_today_stops_the_reload_for_the_rest_of_the_window(tmp_path):
    _marker(tmp_path, {"day": "2026-10-22", "set_at": "2026-10-22T05:00:00Z", "by": "mm ai off"})
    out, calls = _step(tmp_path, at("2026-10-22", "10:32"))
    assert out["action"] == "none" and "mm ai off" in out["reason"] and calls == []
    out, calls = _step(tmp_path, at("2026-10-22", "15:44"))
    assert out["action"] == "none" and calls == []


def test_yesterdays_marker_has_lapsed_and_the_model_loads(tmp_path):
    _marker(tmp_path, {"day": "2026-10-21"})
    out, calls = _step(tmp_path, at("2026-10-22", "08:56"))
    assert out["action"] == "warm" and calls == [("exec", "marketmind-prod-ai", "ai-router", "warm", "--until", "15:45")]


def test_no_marker_or_an_unreadable_one_is_no_manual_off(tmp_path):
    assert wd.manual_off_day(tmp_path) is None
    _marker(tmp_path, "not json")
    assert wd.manual_off_day(tmp_path) is None
    out, calls = _step(tmp_path, at("2026-10-22", "09:00"))
    assert out["action"] == "warm" and len(calls) == 1


def test_powershell_bom_marker_is_read():
    # Set-Content -Encoding utf8 on Windows PowerShell 5.1 writes a BOM; the reader must not miss the marker then
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "aiad-state").mkdir()
        (root / "aiad-state" / "ai-manual-off").write_bytes(b"\xef\xbb\xbf" + b'{"day": "2026-10-22"}')
        assert wd.manual_off_day(root) == "2026-10-22"


def test_pure_decision_names_the_manual_off_only_inside_the_window():
    assert wd.ai_warm_decision(at("2026-10-22", "20:00"), AI, [], window=THU,
                               manual_off="2026-10-22")["reason"] == "outside the market window"
    assert "mm ai off" in wd.ai_warm_decision(at("2026-10-22", "11:00"), AI, [], window=THU,
                                              manual_off="2026-10-22")["reason"]
