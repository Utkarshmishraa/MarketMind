"""T-4336: the calibration inventory, one row per setting that is not yet calibrated, sourced or justified (owner 21 Nov 2026).

Builds the table the owner asked for from the registry itself (``core/config/settings_registry.yaml``: the class, the state, the
reason and the next step of each setting are written there, one place) and the live files (the effective value). Nothing
here changes a setting, a rule or an alert; it reads and writes one results file pair:

    python -m ideas.calibration_inventory --out <folder>      # writes calibration_inventory.json and .csv there

The ``named_in`` column lists the non-test code files whose text names the key (searched by the key's own name, NOT hand
checked: a generic key name can list a file that does not read this setting); ``reads`` is the registry's own
enforcement evidence where it has one. Both are said so in the file.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from ideas import settings_overview as so  # noqa: E402

REPO = CORE.parent
COLUMNS = ("id", "group", "class", "state", "status", "risk_class", "decides", "value", "where", "reads", "named_in", "meaning",
           "why", "next", "data", "earliest", "study_verdict", "study_record")


def _leaf(where: str) -> str:
    if " : " in where:
        return where.split(" : ", 1)[1].split(".")[-1]
    return where.split()[-1] if where.startswith("environment variable") else ""


def _code_files() -> dict[Path, str]:
    out: dict[Path, str] = {}
    for base in (REPO / "core", REPO / "ai" / "src"):
        for path in base.rglob("*.py"):
            parts = set(path.parts)
            if parts & {"tests", "node_modules", "__pycache__", ".venv", "web", "data"} or path.name.startswith("test_"):
                continue
            try:
                out[path] = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
    return out


def named_in(leaf: str, texts: dict[Path, str], top: int = 3) -> list[str]:
    """The code files naming ``leaf`` as a quoted key, most mentions first (a key name search, not a proof of reading)."""
    if not leaf:
        return []
    pat = re.compile(r"""["']""" + re.escape(leaf) + r"""["']""")
    hits = Counter({str(p.relative_to(REPO)).replace("\\", "/"): len(pat.findall(t)) for p, t in texts.items() if pat.search(t)})
    return [f for f, _ in hits.most_common(top)]


def inventory(registry: dict | None = None, files: so.Files | None = None, with_code_names: bool = True) -> list[dict]:
    """One dict per row that has a calibration block or is still UNCALIBRATED / UNVALIDATED (the 174 of 21 Nov plus any later)."""
    registry = registry or so.load_registry()
    rows = so.build_rows(registry, files or so.Files(), {})
    texts = _code_files() if with_code_names else {}
    out = []
    for r in rows:
        cal = r.get("calibration") or {}
        if not cal and r.get("status") not in so.CALIBRATION_STATUSES:
            continue
        study = cal.get("study") or {}
        meaning = str(r.get("meaning") or "")
        out.append({
            "id": r["id"], "group": r["group"], "class": cal.get("class"), "state": cal.get("state") or "NOT_CLASSIFIED",
            "status": r["status"], "risk_class": r["risk_class"],
            "decides": r.get("enforcement") == "ENFORCED" and r.get("risk_class") in so.DECIDING_CLASSES,
            "value": r.get("display"), "where": r.get("where"), "reads": r.get("enforcement_evidence") or None,
            "named_in": named_in(_leaf(str(r.get("where") or "")), texts) if texts else [],
            "meaning": meaning[:300], "why": cal.get("why") or r.get("choice") or None, "next": cal.get("next"),
            "data": cal.get("data"), "earliest": cal.get("earliest"), "study_verdict": study.get("verdict"), "study_record": study.get("record")})
    return out


def summary(table: list[dict]) -> dict:
    opened = [t for t in table if t["state"] in so.CALIBRATION_OPEN or t["state"] == "NOT_CLASSIFIED"]
    return {"rows": len(table), "decides": sum(1 for t in table if t["decides"]),
            "by_class": dict(sorted(Counter(t["class"] for t in table).items(), key=lambda kv: str(kv[0]))),
            "by_state": dict(sorted(Counter(t["state"] for t in table).items())),
            "still_open": len(opened), "still_open_decides": sum(1 for t in opened if t["decides"]),
            "closed": len(table) - len(opened)}


def write(table: list[dict], out: Path, today: str | None = None) -> tuple[Path, Path]:
    out.mkdir(parents=True, exist_ok=True)
    doc = {"generated": today or datetime.now(so.IST).date().isoformat(), "label": "RESEARCH / DOCUMENTATION: nothing here changes a setting",
           "source": "core/config/settings_registry.yaml (calibration blocks) + the effective values of the config files",
           "named_in_note": "files whose text names the key as a quoted string, searched by key name; not hand checked",
           "summary": summary(table), "rows": table}
    jpath, cpath = out / "calibration_inventory.json", out / "calibration_inventory.csv"
    jpath.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    with open(cpath, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(COLUMNS)
        for t in table:
            writer.writerow([";".join(t[c]) if isinstance(t[c], list) else ("" if t[c] is None else t[c]) for c in COLUMNS])
    return jpath, cpath


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=CORE / "backtest" / "studies" / "results")
    args = ap.parse_args(argv)
    table = inventory()
    jpath, cpath = write(table, args.out)
    print(json.dumps(summary(table)))
    print(jpath)
    print(cpath)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
