"""T-4336 stage 3: write a setting's ``calibration`` block (and its ``evidence`` items) into ``core/config/settings_registry.yaml`` by text
surgery, so the file's comments, order and quoting stay as they are (a YAML round trip would rewrite 14,000 lines). RESEARCH / DOCUMENTATION
tooling: it changes the record of a setting, never its value.

    python -m backtest.tools.calibration_record --updates <updates.json> [--registry <file>]

``updates.json``: ``{"<setting id>": {"calibration": {class, state, data, why, next, study: {...}}, "evidence": [{url, title, retrieved}]}}``.
The calibration block is replaced as a whole; evidence items are appended to the entry's ``evidence`` list unless their url is already there.
The result is validated by ``ideas.settings_overview.registry_problems`` before the file is written (a problem stops the write, nothing changes).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

REGISTRY = CORE / "config" / "settings_registry.yaml"
KEY_ORDER = ("class", "state", "data", "why", "next", "earliest", "study")
STUDY_ORDER = ("id", "verdict", "record", "span", "n", "metric", "range", "date", "note")


def _scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    return json.dumps(str(value), ensure_ascii=False)


def render_calibration(cal: dict) -> list[str]:
    lines = ["  calibration:"]
    for key in KEY_ORDER:
        if cal.get(key) in (None, ""):
            continue
        if key == "study":
            lines.append("    study:")
            study = cal["study"]
            for k in STUDY_ORDER + tuple(k for k in study if k not in STUDY_ORDER):
                if study.get(k) not in (None, ""):
                    lines.append(f"      {k}: {_scalar(study[k])}")
        else:
            lines.append(f"    {key}: {_scalar(cal[key]) if key not in ('class', 'state', 'data') else cal[key]}")
    return lines


def _entry_span(lines: list[str], rid: str) -> tuple[int, int]:
    start = next((i for i, ln in enumerate(lines) if ln.rstrip() == f"- id: {rid}"), None)
    if start is None:
        raise KeyError(f"{rid}: not in the registry")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("- id: ")), len(lines))
    return start, end


def _block_end(lines: list[str], i: int, end: int, indent: int) -> int:
    """First line after the block that starts at ``i`` (its header) with children indented more than ``indent``."""
    j = i + 1
    while j < end and (not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip()) > indent
                       or lines[j].lstrip().startswith("- ") and len(lines[j]) - len(lines[j].lstrip()) >= indent):
        j += 1
    return j


def set_entry(text: str, rid: str, cal: dict | None, evidence: list[dict] | None = None) -> str:
    lines = text.split("\n")
    start, end = _entry_span(lines, rid)
    if cal is not None:
        at = next((i for i in range(start, end) if lines[i] == "  calibration:"), None)
        if at is not None:
            stop = _block_end(lines, at, end, 2)
            lines[at:stop] = render_calibration(cal)
        else:
            at = next(i for i in range(start, end) if lines[i].startswith("  enforcement:"))
            lines[at:at] = render_calibration(cal)
        start, end = _entry_span(lines, rid)
    if evidence:
        have = "\n".join(lines[start:end])
        new = [e for e in evidence if e["url"] not in have]
        if new:
            items = []
            for e in new:
                items += [f"  - url: {e['url']}", f"    title: {_scalar(e['title'])}", f"    retrieved: '{e['retrieved']}'"]
            ev = next((i for i in range(start, end) if lines[i] == "  evidence:"), None)
            if ev is not None:
                stop = _block_end(lines, ev, end, 2)
                lines[stop:stop] = items
            else:
                at = next(i for i in range(start, end) if lines[i].startswith("  enforcement:"))
                lines[at:at] = ["  evidence:"] + items
    return "\n".join(lines)


def apply(text: str, updates: dict) -> str:
    for rid, upd in updates.items():
        text = set_entry(text, rid, upd.get("calibration"), upd.get("evidence"))
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--updates", type=Path, required=True)
    ap.add_argument("--registry", type=Path, default=REGISTRY)
    a = ap.parse_args(argv)
    import yaml
    from ideas import settings_overview as so
    updates = json.loads(a.updates.read_text(encoding="utf-8"))
    text = apply(a.registry.read_text(encoding="utf-8"), updates)
    problems = so.registry_problems(yaml.safe_load(text))
    if problems:
        print("\n".join(problems[:40]))
        return 1
    a.registry.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {len(updates)} entries to {a.registry}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
