"""Generate the job table of docs/BATCHES_AND_CALENDAR.md from mia/config/batches.yaml (T-1538).

    python scripts/batches_table.py            print the table
    python scripts/batches_table.py --check    exit 1 when the doc differs from batches.yaml
    python scripts/batches_table.py --write    rewrite the table in the doc

batches.yaml is the source (the jobs container runs it: batch_scheduler.loop); the table is never edited by hand
(tests/ops/test_t1538_docker_docs.py).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generated_block  # noqa: E402 - the one generated-block helper (scripts/generated_block.py)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "mia" / "config" / "batches.yaml"
DOC = ROOT / "docs" / "BATCHES_AND_CALENDAR.md"
BEGIN = "<!-- batches-table: generated from mia/config/batches.yaml by scripts/batches_table.py; do not edit -->"
END = "<!-- /batches-table -->"
HEADER = ("| Job | Module | When (IST) | Days | Catch-up | Timeout | Waits for |", "|---|---|---|---|---|---|---|")


def when(schedule: dict) -> str:
    if "after_close_minutes" in schedule:
        return f"close + {schedule['after_close_minutes']} min"
    if "at_ist" in schedule:
        target = str(schedule.get("for") or "session").replace("_", " ")
        return f"{schedule['at_ist']} (for the {target})"
    raise ValueError(f"unknown schedule {schedule!r}")


def render(cfg: dict) -> str:
    rows = list(HEADER)
    for job in cfg["jobs"]:
        cells = [f"`{job['name']}`", f"`{job['module']}`", when(job.get("schedule") or {}),
                 "trading days" if job.get("trading_days_only", True) else "every day",
                 str(job.get("catch_up") or "-"), f"{int(job['timeout_seconds']) // 60} min",
                 ", ".join(job.get("depends_on") or []) or "-"]
        assert not any("|" in c or "\n" in c for c in cells), f"{job['name']}: a cell holds '|' or a newline"
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows)


def block(cfg: dict) -> str:
    return f"{BEGIN}\n{render(cfg)}\n{END}"


def current(doc: str) -> str:
    return generated_block.current(doc, BEGIN, END, DOC.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    cfg = yaml.safe_load(SOURCE.read_text(encoding="utf-8"))
    if not (args.check or args.write):
        print(render(cfg))
        return 0
    return generated_block.run(DOC, block(cfg), BEGIN, END, check=args.check, hint="python scripts/batches_table.py --write")


if __name__ == "__main__":
    sys.exit(main())
