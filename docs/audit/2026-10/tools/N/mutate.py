"""Agent N mutation harness (throwaway; never imported by production).

Runs in WSL: /opt/marketmind/mia/.venv/bin/python mutate.py <workers>
Works only on private copies of the c2a4309 archive (/tmp/N/w<i>/mia); the repo is never touched.
For each mutant: apply a one-line source change to the copy, run the test files that reference the module,
record KILLED (pytest failed/errored) or SURVIVED (all green), restore the file.
"""
import json, os, re, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = Path("/tmp/N/base")
PY = "/opt/marketmind/mia/.venv/bin/python"
OUT = Path(os.environ.get("OUTFILE", "/tmp/N/results_stage1.jsonl"))
sys.path.insert(0, str(Path(__file__).parent))
from mutants import MUTANTS, MODULE_TESTS, OWNER  # noqa: E402


def tests_for(module: str, wdir: Path) -> list[str]:
    if os.environ.get("STAGE", "1") == "1":
        return OWNER[module]
    pat = re.compile(MODULE_TESTS[module])
    out = []
    for root in ("orchestrator/tests", "signal_engine/tests", "insight_data/tests", "trade_tracker/tests"):
        for f in sorted((wdir / "mia" / root).glob("test_*.py")):
            if pat.search(f.read_text(encoding="utf-8", errors="ignore")):
                out.append(f"{root}/{f.name}")
    return out


def run_one(worker: int, m: dict) -> dict:
    wdir = Path(f"/tmp/N/{os.environ.get('WPREFIX', 'w')}{worker}")
    path = wdir / "mia" / m["file"]
    orig = path.read_text(encoding="utf-8")
    old, new, idx = m["old"], m["new"], m.get("idx")
    count = orig.count(old)
    if count == 0 or (idx is None and count != 1) or (idx is not None and idx >= count):
        return {**m, "result": "BAD_PATTERN", "count": count}
    if idx is None:
        mutated = orig.replace(old, new, 1)
    else:
        parts = orig.split(old)
        mutated = old.join(parts[: idx + 1]) + new + old.join(parts[idx + 1:])
    files = tests_for(m["module"], wdir)
    path.write_text(mutated, encoding="utf-8")
    t0 = time.time()
    try:
        p = subprocess.run([PY, "-m", "pytest", *files, "-x", "-q", "-p", "no:cacheprovider", "-W", "ignore", "--no-header"],
                           cwd=wdir / "mia", capture_output=True, text=True, timeout=420,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        tail = p.stdout.strip().splitlines()[-3:]
        res = "SURVIVED" if p.returncode == 0 else "KILLED"
        failing = [l for l in p.stdout.splitlines() if l.startswith("FAILED") or l.startswith("ERROR")][:2]
    except subprocess.TimeoutExpired:
        res, tail, failing = "KILLED_TIMEOUT", [], []
    finally:
        path.write_text(orig, encoding="utf-8")
    return {**m, "result": res, "secs": round(time.time() - t0, 1), "n_test_files": len(files),
            "tail": tail, "failing": failing}


def main():
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    only = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None
    for i in range(workers):
        w = Path(f"/tmp/N/{os.environ.get('WPREFIX', 'w')}{i}")
        if not w.exists():
            shutil.copytree(BASE, w)
    todo = [m for m in MUTANTS if not only or m["id"] in only]
    done = set()
    if OUT.exists():
        done = {json.loads(l)["id"] for l in OUT.read_text().splitlines() if l.strip()}
    todo = [m for m in todo if m["id"] not in done]
    buckets = [todo[i::workers] for i in range(workers)]

    def work(i):
        for m in buckets[i]:
            r = run_one(i, m)
            with OUT.open("a") as fh:
                fh.write(json.dumps(r) + "\n")
            print(r["id"], r["result"], r.get("secs"), flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(work, range(workers)))


if __name__ == "__main__":
    main()
