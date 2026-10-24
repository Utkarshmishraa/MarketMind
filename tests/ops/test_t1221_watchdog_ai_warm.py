"""T-1221 (owner 22 Oct 2026): "default should be on in market hours". The watchdog loads the local model on verified
session days inside the warm window (08:55-15:45 IST on a regular day; G9: the one hold rule over AI_WARM_START /
AI_WARM_END anchors) when the ai container runs and Ollama does not already hold it to the window end. Fixed clocks,
fake docker / Ollama, the real schedule. Fails on the old watchdog: it had no warm step, so nothing loaded the model at
08:55."""
import importlib.util
import subprocess
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog_t1221", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

SCHEDULE = wd._load_schedule()
AI = [{"name": "marketmind-prod-ai", "service": "ai", "status": "running", "health": "healthy"}]
AI_DOWN = [{"name": "marketmind-prod-ai", "service": "ai", "status": "exited", "health": None}]


def at(day: str, hm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hm}:00+05:30")


def win(day: str) -> dict:
    return wd.POLICY.day_window(date.fromisoformat(day), wd.AI_WARM_START, wd.AI_WARM_END, SCHEDULE)


THU = win("2026-10-22")


def test_inside_hours_on_a_trading_day_with_nothing_loaded_warms():
    d = wd.ai_warm_decision(at("2026-10-22", "08:55"), AI, [], window=THU)
    assert d == {"action": "warm", "name": "marketmind-prod-ai", "until": "15:45", "reason": "market window, no model loaded"}
    assert wd.ai_warm_decision(at("2026-10-22", "15:44"), AI, [], window=THU)["action"] == "warm"


def test_outside_hours_never_warms():
    for hm in ("08:54", "15:45", "20:00", "03:00"):
        d = wd.ai_warm_decision(at("2026-10-22", hm), AI, [], window=THU)
        assert d == {"action": "none", "reason": "outside the market window"}, hm


def test_holiday_and_weekend_never_warm():
    assert wd.ai_warm_decision(at("2026-11-10", "10:00"), AI, [], window=win("2026-11-10"))["reason"] == "not a trading day"
    assert wd.ai_warm_decision(at("2026-10-24", "10:00"), AI, [], window=win("2026-10-24"))["reason"] == "not a trading day"


def test_container_down_or_ollama_down_does_nothing():
    assert wd.ai_warm_decision(at("2026-10-22", "10:00"), AI_DOWN, [], window=THU)["reason"] == "ai container not running"
    assert wd.ai_warm_decision(at("2026-10-22", "10:00"), [], [], window=THU)["reason"] == "ai container not running"
    assert wd.ai_warm_decision(at("2026-10-22", "10:00"), AI, None, window=THU)["reason"] == "Ollama not answering on this host"


def test_idempotent_once_the_model_is_warm_to_the_window_end():
    warm = [{"name": "qwen3.5:9b", "expires_at": "2026-10-22T15:45:00.123456789+05:30"}]
    assert wd.ai_warm_decision(at("2026-10-22", "10:00"), AI, warm, window=THU)["action"] == "none"
    forever = [{"name": "qwen3.5:9b", "expires_at": "0001-01-01T00:00:00Z"}]
    assert wd.ai_warm_decision(at("2026-10-22", "10:00"), AI, forever, window=THU)["action"] == "none"
    short = [{"name": "qwen3.5:9b", "expires_at": "2026-10-22T10:30:00+05:30"}]   # loaded with the 30m idle keep-alive
    d = wd.ai_warm_decision(at("2026-10-22", "10:00"), AI, short, window=THU)
    assert d["action"] == "warm" and "unload before the window end" in d["reason"]


def test_a_failed_warm_is_retried_after_ten_minutes_not_every_run():
    now = at("2026-10-22", "10:00").timestamp()
    assert wd.ai_warm_decision(at("2026-10-22", "10:00"), AI, [], window=THU, last_try=now - 120,
                               now_epoch=now)["action"] == "none"
    assert wd.ai_warm_decision(at("2026-10-22", "10:00"), AI, [], window=THU, last_try=now - 601,
                               now_epoch=now)["action"] == "warm"


NO_MARKER = ROOT / "tests" / "ops" / "no-such-data-root"   # never the live local-data (T-1271 marker)


def _step(when, rows, models, dry_run=False, state=None, data_root=NO_MARKER, schedule_fn=lambda: SCHEDULE):
    calls, asked = [], []

    def docker(*args, timeout=60):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    def models_fn():
        asked.append(1)
        return models
    new_state: dict = {}
    out = wd.warm_step(rows, state or {}, new_state, {}, when.timestamp(), dry_run=dry_run, models_fn=models_fn,
                       schedule_fn=schedule_fn, docker=docker, data_root=data_root)
    return out, calls, asked, new_state


def test_warm_step_runs_ai_router_warm_once_with_the_window_end_and_records_the_try():
    out, calls, _, new_state = _step(at("2026-10-22", "08:56"), AI, [])
    assert calls == [("exec", "marketmind-prod-ai", "ai-router", "warm", "--until", "15:45")] and out["result"] == "loaded"
    assert new_state["ai_warm_try"] == at("2026-10-22", "08:56").timestamp()


def test_warm_step_is_cheap_outside_hours_and_when_the_container_is_down():
    for when, rows in ((at("2026-10-22", "16:30"), AI), (at("2026-10-22", "10:00"), AI_DOWN)):
        out, calls, asked, _ = _step(when, rows, [])
        assert out["action"] == "none" and calls == [] and asked == []   # Ollama is not even asked


def test_warm_step_holiday_dry_run_and_unloadable_calendar():
    out, calls, _, _ = _step(at("2026-11-10", "10:00"), AI, [])
    assert out["reason"] == "not a trading day" and calls == []
    out, calls, _, _ = _step(at("2026-10-22", "10:00"), AI, [], dry_run=True)
    assert out["skipped"] == "dry run or maintenance" and calls == []
    out, calls, _, _ = _step(at("2026-10-22", "10:00"), AI, [], schedule_fn=lambda: None)
    assert out["reason"].startswith("market calendar could not load") and calls == []


def test_the_real_calendar_loads_by_file_and_knows_a_2026_holiday():
    schedule = wd._load_schedule()
    assert schedule is not None
    assert schedule.is_trading_day(datetime(2026, 10, 22).date()) is True
    assert schedule.is_trading_day(datetime(2026, 11, 10).date()) is False   # NSE holiday (market_calendar.json)
