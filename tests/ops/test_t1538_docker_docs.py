"""T-1538: the live docs follow the Docker stack. Only the web app publishes a port (127.0.0.1:4000 live, localhost:3000
local); the services (server 8000, ideas 8001, trades 8002, market-data 8004, collector 8005, the retired AIAD
8766) are reached inside the stack by service name, from the PC through the web app or `docker exec`. Old docs told the
reader to `curl localhost:8001/...` (connection refused on the Docker PC), carried a path with two BEL bytes
(`local-data\\docker<BEL>iad-state<BEL>i-manual-off`), and listed 4 of the 20 batch jobs by hand."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
# Guides a person follows to run or check the app (history, reviews, designs, audits and the board are records).
# T-2529: the owner guide, Docker, session-day, personal-trades and Codex onboarding docs were folded into README.md,
# docs/OPERATIONS.md, docs/ARCHITECTURE.md and docs/CODEX_PROMPT.md, which this list checks instead.
LIVE_DOCS = ["README.md", "AGENTS.md", "CLAUDE.md", "docs/COMMANDS.md", "docs/ARCHITECTURE.md",
             "docs/OPERATIONS.md", "docs/CODEX_PROMPT.md", "docs/BATCHES_AND_CALENDAR.md",
             "docs/MIGRATION_CHECKLIST.md", "docs/architecture/routes-and-environments.md",
             "core/AGENTS.md", "ai/AGENTS.md", ".claude/skills/mm-deploy/SKILL.md", ".claude/skills/mm-live-check/SKILL.md"]
UNPUBLISHED = r"(?:800\d|8766)\b"
HOST_CURL = re.compile(r"curl(?:\.exe)?\s[^`\n]*?(?:localhost|127\.0\.0\.1|\[::1\])?:" + UNPUBLISHED)
HOST_URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|\[::1\]):" + UNPUBLISHED + r"/")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
RUNTIME_GONE = re.compile(r"\b(?:systemctl|journalctl)\b")


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def offenders(pattern: re.Pattern, paths, inside_ok: bool = False) -> list[str]:
    """Lines matching ``pattern``; with ``inside_ok`` a `docker exec` line (a read inside the container) is allowed."""
    return [f"{rel}:{n}: {line.strip()[:120]}" for rel in paths for n, line in enumerate(read(rel).splitlines(), 1)
            if pattern.search(line) and not (inside_ok and "docker exec" in line)]


def test_no_live_doc_points_the_reader_at_an_unpublished_service_port():
    assert offenders(HOST_CURL, LIVE_DOCS, inside_ok=True) == []
    assert offenders(HOST_URL, LIVE_DOCS, inside_ok=True) == []
    # the guard itself catches the old forms
    assert HOST_CURL.search("`curl -s localhost:8001/api/ideas/contract-facts`")
    assert HOST_CURL.search("curl -s localhost:8005/health | jq .scanner")
    assert HOST_URL.search("3. http://127.0.0.1:8004/api/snapshots/status")
    assert not HOST_CURL.search("curl.exe -s http://127.0.0.1:4000/api/ideas/api/ideas/inbox")


def test_no_doc_holds_a_control_character():
    docs = sorted({*LIVE_DOCS, *(p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").glob("*.md"))})
    assert offenders(CONTROL, docs) == []
    assert CONTROL.search("local-data\\docker\x07iad-state")


def test_no_live_doc_gives_a_systemd_command():
    assert offenders(RUNTIME_GONE, LIVE_DOCS) == []


def test_system_health_docs_name_the_watchdog_restart_results_file():
    assert r"`local-data\docker\watchdog\restarts.json`" in read("docs/OPERATIONS.md")


def test_the_batch_job_table_is_generated_from_batches_yaml():
    spec = importlib.util.spec_from_file_location("batches_table", ROOT / "scripts" / "batches_table.py")
    table = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(table)
    cfg = yaml.safe_load(read("core/config/batches.yaml"))
    doc = read("docs/BATCHES_AND_CALENDAR.md")
    assert table.current(doc) == table.block(cfg), "run python scripts/batches_table.py --write"
    for job in cfg["jobs"]:
        assert f"| `{job['name']}` |" in doc, job["name"]
    edited = doc.replace(f"| `{cfg['jobs'][0]['name']}` |", "| `renamed_by_hand` |", 1)
    assert table.current(edited) != table.block(cfg)
