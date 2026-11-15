"""T-3642 (follow-up of T-3533): the ai host firewall rule lives in the Docker Desktop VM and is lost when Docker
Desktop or the WSL VM restarts by itself; Docker then starts ai again (unless-stopped) with no rule, until the next
mm start or deploy. Now the host watchdog sees an ai container that started after the rule was last applied (the stamp
AiHostFirewall.ps1 writes) and applies the rule again in the same run, or stops ai when that fails (fail closed).

Fake docker inspect rows, a temp state folder and fake run/stop calls: no Docker, nothing launched. Fails on the old
code: no ai_firewall_step / ai_firewall_due, no stamp written by Set-MmAiHostFirewall."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wd = _load("watchdog_t3642", ROOT / "deploy" / "docker" / "watchdog.py")
APPLIED = 1_794_700_000.0   # epoch of the last apply (stamp)


def ai_row(status: str = "running", started: str = "2026-11-15T07:00:00Z") -> dict:
    return {"Name": f"/{wd.PROJECT}-ai",
            "Config": {"Labels": {"com.docker.compose.project": wd.PROJECT, "com.docker.compose.service": "ai"}},
            "State": {"Status": status, "StartedAt": started, "FinishedAt": ""}}


def _stamp(tmp_path: Path, epoch: float | None = APPLIED) -> Path:
    if epoch is not None:   # PowerShell 5.1 Set-Content -Encoding utf8 writes a BOM
        (tmp_path / wd.AI_FIREWALL_STAMP).write_text(json.dumps({"applied_at_epoch": epoch}), encoding="utf-8-sig")
    return tmp_path


def _step(tmp_path, rows, *, code=0, **kw):
    ran, stopped = [], []

    def run(argv):
        ran.append(argv)
        if isinstance(code, Exception):
            raise code
        return code
    args = dict(resting=False, maintenance=False, deploying="", dry_run=False)
    args.update(kw)
    out = wd.ai_firewall_step(rows, tmp_path, run=run, stop=stopped.append, **args)
    return out, ran, stopped


AFTER_VM_RESTART = "2026-11-15T07:00:00Z"   # epoch 1794726000 > APPLIED: Docker started ai again with no rule


def test_ai_started_after_the_last_apply_gets_the_rule_again(tmp_path):
    out, ran, stopped = _step(_stamp(tmp_path), [ai_row(started=AFTER_VM_RESTART)])
    assert out["action"] == "apply" and out["result"] == "rule applied again"
    assert len(ran) == 1 and stopped == []
    cmd = " ".join(ran[0])
    assert "AiHostFirewall.ps1" in cmd and "Set-MmAiHostFirewall" in cmd and f"'{wd.PROJECT}-ai'" in cmd


def test_rule_that_cannot_apply_stops_ai(tmp_path):
    for code in (1, TimeoutError("powershell did not finish")):
        out, ran, stopped = _step(_stamp(tmp_path), [ai_row(started=AFTER_VM_RESTART)], code=code)
        assert out["action"] == "apply" and "NOT applied" in out["result"]
        assert stopped == [f"{wd.PROJECT}-ai"]


def test_no_stamp_counts_as_never_applied(tmp_path):
    out, ran, _ = _step(_stamp(tmp_path, None), [ai_row()])
    assert out["action"] == "apply" and len(ran) == 1


def test_nothing_to_do_when_the_rule_is_newer_or_ai_is_down(tmp_path):
    applied_later = wd._docker_epoch(AFTER_VM_RESTART) + 5   # a deploy / ai on: up, then the apply
    for rows, stamp in (([ai_row(started=AFTER_VM_RESTART)], applied_later),
                        ([ai_row(status="exited")], None),
                        ([], None)):
        out, ran, stopped = _step(_stamp(tmp_path, stamp) if stamp else tmp_path, rows)
        assert out["action"] == "none" and ran == [] and stopped == []
        (tmp_path / wd.AI_FIREWALL_STAMP).unlink(missing_ok=True)


def test_never_inside_a_deploy_or_a_rest_and_dry_run_only_decides(tmp_path):
    rows = [ai_row(started=AFTER_VM_RESTART)]
    for kw in (dict(maintenance=True), dict(deploying="mm deploy"), dict(resting=True)):
        out, ran, _ = _step(_stamp(tmp_path), rows, **kw)
        assert out["action"] == "none" and ran == []
    out, ran, _ = _step(_stamp(tmp_path), rows, dry_run=True)
    assert out["action"] == "apply" and out["skipped"] == "dry run" and ran == []


def test_the_apply_records_its_stamp():
    text = (ROOT / "deploy" / "docker" / "AiHostFirewall.ps1").read_text(encoding="utf-8")
    body = text[text.index("function Set-MmAiHostFirewall"):]
    # both success returns (rule applied; no ai network) write the stamp the watchdog compares against
    assert body.count("Write-MmAiFirewallStamp -RepoRoot $RepoRoot") == 2
    assert "ai-firewall.json" in text and "applied_at_epoch" in text


def test_the_watchdog_run_calls_the_step():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    run_body = text[text.index("\ndef run("):text.index("\ndef main(")]
    assert "ai_firewall_step(" in run_body and '"ai_firewall": ai_firewall' in run_body
