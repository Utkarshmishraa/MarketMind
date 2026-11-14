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
      [--max-shards M --target-seconds S]   T-2310: more shards (up to M) when the estimate needs them (S per shard)
      [--split-over S --collect-cwd D -- CMD...]   T-2310: a file estimated over S seconds (and over one shard's share)
          is split by test: CMD --collect-only -q <file> in D lists its node ids, which go to the shards in contiguous,
          weight-balanced pieces (every collected id exactly once; a failed collection keeps the file whole)
      [--loads FILE]   each shard's estimated seconds, one per line (the change-impact gate starts the heaviest first)
  gate_shards.py summarize --expected FILE --out LOG --codes C1,C2,.. SHARD_LOG ...       -> exit code of the suite
  gate_shards.py durations --cache FILE --files-prefix P --shards N XML ...               -> merges per-file seconds
  gate_shards.py failure-detail LOG    T-2579: a failed job's FAILED / ERROR and assertion (E) lines, then its tail

Standard library only (runs on the gate's MIA python).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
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


def load_weights(paths: list[str], section: str = "files") -> dict[str, float]:
    """Per-file seconds (section 'files'), or per-test seconds keyed by node id (section 'tests', T-2310)."""
    weights: dict[str, float] = {}
    for p in paths:   # later files win (the machine's cache over the committed seed)
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        table = data.get(section, data if section == "files" else {}) if isinstance(data, dict) else {}
        for k, v in (table if isinstance(table, dict) else {}).items():
            if isinstance(v, (int, float)) and v >= 0:
                weights[k] = float(v)
    return weights


def item_file(item: str) -> str:
    """The test file of a plan item: a file path, or a node id 'file.py::test'."""
    return item.split("::", 1)[0]


def shard_count(files: list[str], shards: int, weights: dict[str, float], max_shards: int = 0,
                target_seconds: float = 0.0) -> int:
    """T-2310: the asked shard count, raised (up to max_shards) until each shard's estimate is about target_seconds."""
    shards = max(1, shards)
    if max_shards > shards and target_seconds > 0:
        total = sum(weights.get(f, DEFAULT_WEIGHT_S) for f in files)
        shards = min(max_shards, max(shards, math.ceil(total / target_seconds)))
    return shards


def node_ids(collect_log: str, file: str) -> list[str]:
    """The node ids of one file from `pytest -q --collect-only <file>` output, in collection order."""
    out: list[str] = []
    for line in collect_log.splitlines():
        line = line.rstrip()
        if line.startswith(file + "::") and line not in out:
            out.append(line)
    return out


def split_items(files: list[str], shards: int, weights: dict[str, float], test_weights: dict[str, float],
                split_over: float, collect) -> list[str]:
    """T-2310: the plan's items. Every file, except that a file estimated over max(split_over, one shard's share) is
    replaced by contiguous pieces of its collected tests (one item = node ids joined by a space, its estimate added to
    `weights`) that the LPT plan can put on different shards. collect(file) -> its node ids; fewer than 2 keeps the
    file whole, so a split can only ever run the same tests."""
    if shards < 2 or split_over <= 0:
        return list(files)
    total = sum(weights.get(f, DEFAULT_WEIGHT_S) for f in files)
    limit = max(split_over, total / shards)
    items: list[str] = []
    for f in files:
        w = weights.get(f, DEFAULT_WEIGHT_S)
        ids = collect(f) if w > limit else []
        if len(ids) < 2:
            items.append(f)
            continue
        per = [test_weights.get(i, w / len(ids)) for i in ids]
        pieces = min(shards, len(ids), math.ceil(w / limit))
        goal = sum(per) / pieces
        group: list[str] = []
        acc = 0.0
        made = 0
        for i, (nid, sec) in enumerate(zip(ids, per)):
            group.append(nid)
            acc += sec
            if acc >= goal and i < len(ids) - 1 and made < pieces - 1:
                items.append(" ".join(group))
                weights[items[-1]] = acc
                group, acc, made = [], 0.0, made + 1
        items.append(" ".join(group))
        weights[items[-1]] = acc
    return items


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


# 14 Nov 2026: a Windows script test (deploy/docker/tests/Test-*.ps1) says why with "FAIL: ..." lines and the runner
# (scripts/win-script-tests.sh) names it "  Test-X.ps1 failed"; without them the gate log showed only another test's tail
_DETAIL = re.compile(r"^(FAILED|ERROR) |^E  |^\[FAIL\]|^FAIL: |^  Test-\S+\.ps1 (failed|timed out|missing)"
                     r"|^Fatal Python error|BrokenProcessPool|✖|^not ok"
                     # Vitest (14 Nov, gate a584a9fd: only its summary showed): " FAIL  file > test" and the error line
                     r"|^ FAIL  |^(AssertionError|Error|TypeError|ReferenceError|SyntaxError)\b")


def failure_detail(log: str, max_lines: int = 80, tail: int = 15) -> str:
    """T-2579 (31 Oct: a guard shard failure left only the summary line in the gate log): the lines of a failed job's
    log that say WHY: the FAILED / ERROR lines and every assertion line (`E   ...`, in log order), then the log's tail."""
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", raw) for raw in log.splitlines()]
    why = [x for x in lines if _DETAIL.search(x)]
    out = why[:max_lines] + ([f"... {len(why) - max_lines} more failure lines"] if len(why) > max_lines else [])
    end = [x for x in lines[-tail:] if x not in out]
    return "\n".join(out + (["--- end of the log:"] + end if end else [])) + "\n"


def file_seconds(xml_paths: list[str], files: set[str]) -> dict[str, float]:
    """Per-file seconds from junit xml: a testcase's classname is the dotted module path (+ class)."""
    return file_and_test_seconds(xml_paths, files)[0]


def file_and_test_seconds(xml_paths: list[str], files: set[str]) -> tuple[dict[str, float], dict[str, float]]:
    """(per-file seconds, per-test seconds by node id 'file.py::Class::name') from junit xml (T-2310: the tests too,
    so a heavy file can be split by test)."""
    # pytest names a case by its module path from ITS rootdir, which (no ini file) is the common folder of the shard's
    # arguments: match the file whose dotted path ends with it; a name two files share is left out
    by_module: dict[str, str] = {}
    shared: set[str] = set()
    for f in files:
        parts = f[:-3].split("/")
        for i in range(len(parts)):
            key = ".".join(parts[i:])
            if by_module.get(key, f) != f:
                shared.add(key)
            by_module.setdefault(key, f)
    for key in shared:
        by_module.pop(key, None)
    out: dict[str, float] = {}
    tests: dict[str, float] = {}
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
                    sec = float(case.get("time") or 0)
                    out[f] = out.get(f, 0.0) + sec
                    nid = "::".join([f, *parts[i:], case.get("name") or ""])
                    tests[nid] = tests.get(nid, 0.0) + sec
                    break
    return out, tests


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
    p.add_argument("--max-shards", type=int, default=0)
    p.add_argument("--target-seconds", type=float, default=0.0)
    p.add_argument("--split-over", type=float, default=0.0)
    p.add_argument("--collect-cwd", default=".")
    p.add_argument("--loads")
    p.add_argument("collect_cmd", nargs="*", help="after --: the suite's pytest command (for --split-over)")
    s = sub.add_parser("summarize")
    s.add_argument("--expected", required=True)
    s.add_argument("--codes", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("logs", nargs="*")
    f = sub.add_parser("failure-detail")
    f.add_argument("log")
    d = sub.add_parser("durations")
    d.add_argument("--cache", required=True)
    d.add_argument("--files-prefix", required=True)
    d.add_argument("--shards", type=int, required=True)
    d.add_argument("xml", nargs="*")
    a = ap.parse_args(argv)

    if a.cmd == "failure-detail":
        try:
            with open(a.log, encoding="utf-8", errors="replace") as fh:
                sys.stdout.write(failure_detail(fh.read()))
        except OSError as e:
            print(f"(no log: {e})")
        return 0
    if a.cmd == "plan":
        if a.files:
            with open(a.files, encoding="utf-8") as fh:
                files, selected = list(dict.fromkeys(x.strip() for x in fh if x.strip())), None
        else:
            with open(a.collect_log, encoding="utf-8", errors="replace") as fh:
                files, selected = collected_files(fh.read())
        weights = load_weights(a.weights)
        n = shard_count(files, a.shards, weights, a.max_shards, a.target_seconds)

        def collect(f: str) -> list[str]:
            if not a.collect_cmd:
                return []
            try:
                quiet = [] if "-q" in a.collect_cmd else ["-q"]   # exactly one -q: one node id per line
                r = subprocess.run([*a.collect_cmd, "--collect-only", *quiet, "--rootdir", a.collect_cwd, f], cwd=a.collect_cwd, text=True,
                                   capture_output=True, timeout=300)
            except (OSError, subprocess.SubprocessError):
                return []
            return node_ids(r.stdout, f) if r.returncode == 0 else []

        items = split_items(files, n, weights, load_weights(a.weights, "tests"), a.split_over, collect)
        groups = plan(items, n, weights)
        for i, g in enumerate(groups, 1):
            _write_atomic(f"{a.out_prefix}.{i}", "".join(x.replace(" ", "\n") + "\n" for x in g))
        if a.loads:
            _write_atomic(a.loads, "".join(f"{sum(weights.get(x, DEFAULT_WEIGHT_S) for x in g):.1f}\n" for g in groups))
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
                files.update(item_file(x.strip()) for x in fh if x.strip())
        except OSError:
            pass
    fresh, fresh_tests = file_and_test_seconds(a.xml, files)
    if not fresh:
        return 0
    cache, cache_tests = load_weights([a.cache]), load_weights([a.cache], "tests")
    cache.update({k: round(v, 2) for k, v in fresh.items()})   # a split file's pieces add up across the xml files
    ran = set(fresh)
    cache_tests = {k: v for k, v in cache_tests.items() if item_file(k) not in ran}
    cache_tests.update({k: round(v, 3) for k, v in fresh_tests.items()})
    _write_atomic(a.cache, json.dumps({"files": dict(sorted(cache.items())), "tests": dict(sorted(cache_tests.items()))},
                                      indent=0, sort_keys=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
