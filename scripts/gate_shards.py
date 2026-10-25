#!/usr/bin/env python3
"""T-929: split one pytest suite of the release gate into shards (one pytest process per group of whole files).

The gate collects the suite ONCE with exactly its normal command plus --collect-only; this helper turns that
collection into N file lists. Every collected file goes to exactly one shard (same as pytest-xdist --dist loadfile,
without a new dependency in the deployed venv), files keep their collection order inside a shard, and the shards are
balanced with the per-file durations of earlier runs (they only change which shard a file lands in, never which tests
run). After the shards ran, `summarize` adds their pytest summaries into one line and FAILS the suite when the tests
that ran do not add up to the number the collection selected, so speed can never come from a dropped test.

  gate_shards.py plan --collect-log LOG --shards N --out-prefix P [--weights FILE ...]   -> P.1 .. P.N, P.expected
  gate_shards.py plan --files LIST --shards N --out-prefix P [--weights FILE ...]        -> P.1 .. P.N (hotfix lane)
  gate_shards.py summarize --expected FILE --out LOG --codes C1,C2,.. SHARD_LOG ...       -> exit code of the suite
  gate_shards.py durations --cache FILE --files-prefix P --shards N XML ...               -> merges per-file seconds

Standard library only (runs on the gate's MIA python).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

DEFAULT_WEIGHT_S = 0.3
SUMMARY_KEYS = ("failed", "passed", "skipped", "deselected", "xfailed", "xpassed", "warnings", "errors")
_COLLECTED = re.compile(r"(\d+)(?:/(\d+))? tests? collected|no tests collected")
_COUNT = re.compile(r"(\d+) (failed|passed|skipped|deselected|xfailed|xpassed|warnings?|errors?)\b")
_FINAL = re.compile(r"\d+ (passed|failed|skipped|deselected|xfailed|xpassed|errors?)\b.* in [0-9.]+s")


def collected_files(collect_log: str) -> tuple[list[str], int]:
    """Ordered unique test files and the selected test count from `pytest -q --collect-only` output."""
    files: list[str] = []
    seen: set[str] = set()
    selected = None
    for line in collect_log.splitlines():
        line = line.rstrip("\n")
        if "::" in line and not line.startswith((" ", "\t")):
            path = line.split("::", 1)[0]
            if path.endswith(".py") and path not in seen:
                seen.add(path)
                files.append(path)
            continue
        m = _COLLECTED.search(line)
        if m:
            selected = 0 if m.group(0).startswith("no tests") else int(m.group(1))
    if selected is None:
        raise ValueError("no 'tests collected' line in the collection output")
    return files, selected


def load_weights(paths: list[str]) -> dict[str, float]:
    weights: dict[str, float] = {}
    for p in paths:   # later files win (the machine's cache over the committed seed)
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        for k, v in (data.get("files", data) if isinstance(data, dict) else {}).items():
            if isinstance(v, (int, float)) and v >= 0:
                weights[k] = float(v)
    return weights


def plan(files: list[str], shards: int, weights: dict[str, float]) -> list[list[str]]:
    """Longest-processing-time first: heaviest file to the lightest shard; collection order kept inside a shard."""
    shards = max(1, shards)
    load = [0.0] * shards
    owner: dict[str, int] = {}
    for f in sorted(files, key=lambda f: (-weights.get(f, DEFAULT_WEIGHT_S), f)):
        k = min(range(shards), key=lambda i: (load[i], i))
        owner[f] = k
        load[k] += weights.get(f, DEFAULT_WEIGHT_S)
    out: list[list[str]] = [[] for _ in range(shards)]
    for f in files:
        out[owner[f]].append(f)
    return out


def final_counts(log: str) -> dict[str, int] | None:
    """The counts of pytest's last summary line ('3 passed, 1 skipped, 2 warnings in 1.2s'), or None."""
    line = None
    for raw in log.splitlines():
        clean = re.sub(r"\x1b\[[0-9;]*m", "", raw)
        if _FINAL.search(clean):
            line = clean
    if line is None:
        return None
    counts = dict.fromkeys(SUMMARY_KEYS, 0)
    for n, key in _COUNT.findall(line):
        key = {"warning": "warnings", "error": "errors"}.get(key, key)
        counts[key] += int(n)
    return counts


def summarize(expected: int, codes: list[int], logs: list[str]) -> tuple[int, str]:
    """(suite exit code, one summary line). Fails closed: a failed shard fails, a missing summary fails, and the tests
    that ran must equal the collection's selected count."""
    total = dict.fromkeys(SUMMARY_KEYS, 0)
    bad = [c for c in codes if c not in (0, 5)]
    missing = 0
    for code, log in zip(codes, logs):
        counts = final_counts(log)
        if counts is None:
            if code == 0:
                missing += 1
            continue
        for k in SUMMARY_KEYS:
            total[k] += counts[k]
    ran = total["passed"] + total["failed"] + total["skipped"] + total["xfailed"] + total["xpassed"]
    parts = [f"{total[k]} {k}" for k in ("failed", "passed", "skipped", "deselected", "xfailed", "xpassed", "errors",
                                          "warnings") if total[k]]
    line = (", ".join(parts) or "no tests ran") + f" ({len(codes)} shards, one pytest process per group of files)"
    if bad:
        return bad[0], line
    if missing:
        return 1, line + f"; SHARD CHECK FAILED: {missing} shard(s) exited 0 without a pytest summary"
    if expected == 0 and all(c == 5 for c in codes):
        return 5, line
    if ran != expected:
        return 1, line + f"; SHARD CHECK FAILED: {ran} tests ran but the collection selected {expected}"
    return 0, line


def file_seconds(xml_paths: list[str], files: set[str]) -> dict[str, float]:
    """Per-file seconds from junit xml: a testcase's classname is the dotted module path (+ class)."""
    by_module = {f[:-3].replace("/", "."): f for f in files}
    out: dict[str, float] = {}
    for p in xml_paths:
        try:
            root = ET.parse(p).getroot()
        except (OSError, ET.ParseError):
            continue
        for case in root.iter("testcase"):
            dotted = case.get("classname") or ""
            parts = dotted.split(".")
            for i in range(len(parts), 0, -1):
                f = by_module.get(".".join(parts[:i]))
                if f:
                    out[f] = out.get(f, 0.0) + float(case.get("time") or 0)
                    break
    return out


def _write_atomic(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".gate-shards.")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--collect-log")
    src.add_argument("--files", help="a file list, one per line (T-1253 hotfix lane: no collection, no .expected)")
    p.add_argument("--shards", type=int, required=True)
    p.add_argument("--out-prefix", required=True)
    p.add_argument("--weights", action="append", default=[])
    s = sub.add_parser("summarize")
    s.add_argument("--expected", required=True)
    s.add_argument("--codes", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("logs", nargs="*")
    d = sub.add_parser("durations")
    d.add_argument("--cache", required=True)
    d.add_argument("--files-prefix", required=True)
    d.add_argument("--shards", type=int, required=True)
    d.add_argument("xml", nargs="*")
    a = ap.parse_args(argv)

    if a.cmd == "plan":
        if a.files:
            with open(a.files, encoding="utf-8") as fh:
                files, selected = list(dict.fromkeys(x.strip() for x in fh if x.strip())), None
        else:
            with open(a.collect_log, encoding="utf-8", errors="replace") as fh:
                files, selected = collected_files(fh.read())
        groups = plan(files, a.shards, load_weights(a.weights))
        for i, g in enumerate(groups, 1):
            _write_atomic(f"{a.out_prefix}.{i}", "".join(f + "\n" for f in g))
        if selected is not None:
            _write_atomic(f"{a.out_prefix}.expected", f"{selected}\n")
        return 0
    if a.cmd == "summarize":
        with open(a.expected, encoding="utf-8") as fh:
            expected = int(fh.read().strip())
        codes = [int(c) for c in a.codes.split(",") if c != ""]
        logs = []
        for path in a.logs:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    logs.append(fh.read())
            except OSError:
                logs.append("")
        code, line = summarize(expected, codes, logs)
        with open(a.out, "w", encoding="utf-8") as fh:
            for i, log in enumerate(logs, 1):
                fh.write(f"===== shard {i}/{len(logs)} (exit {codes[i - 1] if i <= len(codes) else '?'}) =====\n")
                fh.write(log if log.endswith("\n") or not log else log + "\n")
            fh.write(line + "\n")
        return code
    # durations
    files: set[str] = set()
    for i in range(1, a.shards + 1):
        try:
            with open(f"{a.files_prefix}.{i}", encoding="utf-8") as fh:
                files.update(x.strip() for x in fh if x.strip())
        except OSError:
            pass
    fresh = file_seconds(a.xml, files)
    if not fresh:
        return 0
    cache = load_weights([a.cache])
    cache.update({k: round(v, 2) for k, v in fresh.items()})
    _write_atomic(a.cache, json.dumps({"files": dict(sorted(cache.items()))}, indent=0, sort_keys=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
