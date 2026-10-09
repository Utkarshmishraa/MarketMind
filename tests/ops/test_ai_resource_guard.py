"""AI resource guard (specialist decision 8 Oct 2026, docs/reviews/2026-10/ai-resource-panel-2026-10-08.md).

- systemd drop-ins: ollama / aiad-api / aiad-web get CPUWeight=20 + Nice=10 (no hard CPUQuota); Ollama keeps one model,
  one slot and an 8192 default context.
- AIAD_NUM_THREAD is a fixed 6, rewritten on every install unless the machine pins its own value.
- No model pull or Ollama upgrade inside the 08:15-15:45 trading-day freeze, also for a manual or forced run.
- Morning Check prints an advisory power reminder that never affects the verdict.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import go_no_go  # noqa: E402

SUITE = (ROOT / "scripts" / "install-suite.sh").read_text(encoding="utf-8")
needs_bash = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


def test_ollama_dropin_has_one_model_one_slot_8k_and_the_cpu_guard():
    block = SUITE[SUITE.index("RDROPIN=/etc/systemd/system/ollama.service.d/zz-resources.conf"):][:1400]
    for line in ('Environment="OLLAMA_MAX_LOADED_MODELS=1"', 'Environment="OLLAMA_NUM_PARALLEL=1"',
                 'Environment="OLLAMA_CONTEXT_LENGTH=8192"', "'CPUWeight=20'", "'Nice=10'"):
        assert line in block
    assert "CPUQuota=" not in SUITE                      # decision: weight + nice, no hard quota
    assert '!= "$rwant" ]; then' in block                # idempotent: restart only when the drop-in changes
    assert 'if [ "$AI_FROZEN" -eq 0 ]; then systemctl is-active --quiet ollama && systemctl restart ollama' in block


def test_aiad_units_get_the_same_cpu_guard():
    block = SUITE[SUITE.index('AI_CPU_GUARD="'):][:600]
    assert "'CPUWeight=20' 'Nice=10'" in block and (
        "for unit in aiad-api aiad-web aiad-knowledge-intake aiad-reference-daily; do" in block
    )
    assert '"/etc/systemd/system/$unit.service.d/zz-resources.conf"' in block
    # written before the "start AIAD" step, which restarts both units anyway
    assert SUITE.index('AI_CPU_GUARD="') < SUITE.index('STEP="start AIAD"')


def test_knowledge_intake_has_market_and_off_hours_timers():
    market = (ROOT / "deploy/systemd/aiad-knowledge-intake.timer").read_text(encoding="utf-8")
    off_hours = (ROOT / "deploy/systemd/aiad-knowledge-intake-offhours.timer").read_text(encoding="utf-8")
    assert "OnCalendar=Mon..Fri *-*-* 08:45,47,49,51,53,55,57,59" in market
    assert "OnCalendar=Mon..Fri *-*-* 09..14:01/2" in market
    assert "OnCalendar=Mon..Fri *-*-* 15:01..45/2" in market
    assert "OnCalendar=Mon..Fri *-*-* 00..07:00,30" in off_hours
    assert "OnCalendar=Mon..Fri *-*-* 08:00,30" in off_hours
    assert "OnCalendar=Mon..Fri *-*-* 16..23:00,30" in off_hours
    assert "OnCalendar=Sat,Sun *-*-* *:00,30" in off_hours
    assert "aiad-knowledge-intake-offhours.timer" in SUITE
    assert "aiad-knowledge-intake-offhours.timer" in SUITE[SUITE.index('systemctl start marketmind-watchdog.timer'):]


def test_recorder_and_aiad_timers_document_their_schedule_intent():
    timers = [
        ROOT / "mia/deploy/systemd/mia-recorder.timer",
        ROOT / "deploy/systemd/aiad-reference-daily.timer",
        ROOT / "deploy/systemd/aiad-warm.timer",
    ]
    for timer in timers:
        assert "T-447:" in timer.read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="needs systemd-analyze")
def test_knowledge_intake_calendar_expressions_parse():
    timers = ["aiad-knowledge-intake.timer", "aiad-knowledge-intake-offhours.timer"]
    for timer_name in timers:
        timer = ROOT / "deploy/systemd" / timer_name
        for line in timer.read_text(encoding="utf-8").splitlines():
            if line.startswith("OnCalendar="):
                expression = line.split("=", 1)[1]
                result = subprocess.run(["systemd-analyze", "calendar", expression],
                                        capture_output=True, text=True, timeout=10)
                assert result.returncode == 0, result.stderr


def test_model_pulls_are_skipped_inside_the_freeze():
    assert 'case "$(python3 "$SUITE_DIR/scripts/mm_policy.py" state 2>/dev/null)" in FROZEN:*) AI_FROZEN=1' in SUITE
    assert 'if [ "$SKIP_MODELS" -eq 0 ] && [ "$AI_FROZEN" -eq 1 ]; then' in SUITE
    assert SUITE.index("AI_FROZEN=0") < SUITE.index("scripts/ollama-upgrade.sh") < SUITE.index("/api/pull")


@needs_bash
@pytest.mark.parametrize(("before", "after"), [
    ("", "6"), ("AIAD_NUM_THREAD=12\n", "6"), ("AIAD_NUM_THREAD=3\n", "6"),
    ("AIAD_NUM_THREAD=4\nAIAD_NUM_THREAD_PINNED=1\n", "4")])
def test_num_thread_is_a_fixed_six_unless_pinned(tmp_path, before, after):
    setenv = SUITE[SUITE.index("setenv_a() {"):].splitlines()[0]
    line = next(l for l in SUITE.splitlines() if "AIAD_NUM_THREAD_PINNED=1$" in l)
    env = tmp_path / "aiad.env"
    env.write_text(before, encoding="ascii")
    subprocess.run(["bash", "-c", f'ENVA="{env.as_posix()}"\n{setenv}\n{line}\n'], check=True, timeout=30)
    values = [l.split("=", 1)[1] for l in env.read_text(encoding="ascii").splitlines() if l.startswith("AIAD_NUM_THREAD=")]
    assert values == [after]


@needs_bash
@pytest.mark.skipif(not shutil.which("python3"), reason="needs python3")
@pytest.mark.parametrize(("now", "refused"), [("2026-10-07T10:00:00+05:30", True),    # Wednesday, in the freeze
                                              ("2026-10-07T16:30:00+05:30", False),   # after the close
                                              ("2026-10-10T10:00:00+05:30", False)])  # Saturday
def test_ollama_upgrade_refuses_inside_the_freeze_even_by_hand(tmp_path, now, refused):
    marker = tmp_path / "ran"
    fake = tmp_path / "ollama"
    fake.write_text(f'#!/usr/bin/env bash\ntouch {marker.as_posix()}\necho "ollama version is 0.40.1"\n', encoding="ascii")
    fake.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "OLLAMA_BIN": fake.as_posix(), "OLLAMA_GUARD_NOW": now,
           "OLLAMA_RELEASES_API": f"file://{(tmp_path / 'missing.json').as_posix()}"}
    out = subprocess.run(["bash", (ROOT / "scripts" / "ollama-upgrade.sh").as_posix()], env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 3 and out.stdout.startswith("WARN:")
    assert ("change freeze" in out.stdout) is refused
    assert marker.exists() is not refused       # inside the freeze Ollama is not even asked for its version


def test_morning_check_shows_the_power_reminder_without_changing_the_verdict():
    now = datetime(2026, 10, 9, 3, 0, tzinfo=timezone.utc)
    results = [go_no_go.Result("Disk space", go_no_go.PASS, "ok")]
    text = go_no_go.render(results, "GO", "live", {}, "abcdef12", False, now)
    assert "Reminder: Windows on AC power and 'Best performance' power mode during market hours" in text
    assert "0 blocking, 0 warning(s)." in text
