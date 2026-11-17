"""Owner 17 Nov 2026 night ("Yes, apply" the night configuration): the release gate was refused at 4.4 GB free Windows
memory while the local AI model held ~7 GB beside a heavy night job. While a heavy job runs, the watchdog unloads the
model (the same unload as `mm ai off`); it never loads or unloads anything otherwise. Fails on the old code: no such step."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "deploy" / "docker"))
import watchdog as wd  # noqa: E402

AI = [{"service": next(iter(wd.ON_DEMAND)), "status": "running", "name": "marketmind-prod-ai"}]
MODEL = [{"name": "qwen2.5:7b"}]


def test_a_running_heavy_job_unloads_a_loaded_model():
    d = wd.ai_unload_decision(AI, MODEL, "running: research_rules")
    assert d["action"] == "unload" and d["name"] == "marketmind-prod-ai" and "qwen2.5:7b" in d["reason"]


def test_nothing_happens_without_a_running_heavy_job_or_a_loaded_model():
    assert wd.ai_unload_decision(AI, MODEL, "")["action"] == "none"
    assert wd.ai_unload_decision(AI, MODEL, "due in the after-close chain: backtest_run")["action"] == "none"
    assert wd.ai_unload_decision(AI, [], "running: backtest_run")["action"] == "none"
    assert wd.ai_unload_decision(AI, None, "running: backtest_run")["action"] == "none"
    assert wd.ai_unload_decision([], MODEL, "running: backtest_run")["action"] == "none"


def test_the_step_runs_the_same_unload_as_mm_ai_off_and_never_off_the_live_machine():
    calls = []

    def docker(*args, timeout=None):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")
    got = wd.ai_unload_step(AI, {}, heavy_fn=lambda: "running: research_rules", models_fn=lambda: MODEL, docker=docker,
                            dry_run=False)
    assert got["result"] == "unloaded" and calls == [("exec", "marketmind-prod-ai", "ai-router", "warm", "--unload")]
    assert wd.ai_unload_step(AI, {}, heavy_fn=None, dry_run=False)["action"] == "none"
    calls.clear()
    assert wd.ai_unload_step(AI, {}, heavy_fn=lambda: "running: x", models_fn=lambda: MODEL, docker=docker,
                             dry_run=True)["skipped"] and not calls
