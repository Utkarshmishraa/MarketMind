"""Run the release gate's own shell code instead of reading its text (T-1496).

The gate tests used to pin verbatim lines of scripts/release-gate.sh and the scripts around it, so a reworded comment, a
re-wrapped line or a renamed local broke them while a real change could slip past a regex. These helpers execute the
real code with recording stubs and hand back what it DID:

* ``job_table`` runs the gate's suite helpers and job table (the real ``job`` / ``pysuite`` / ``area_on``) on this
  checkout and returns every registered job with its weight, dependencies, label and exact command (the words the
  scheduler would run), the serial-phase command of a split suite, the start order after the gate's reorder,
  FAIL_ORDER and the Playwright worker count. Nothing is run: the jobs are only registered.
* ``run_gate_helpers`` runs a snippet after the gate's suite helpers (``shard_plan`` / ``shard_run`` / ``shard_agg``
  ...) with the variables they read.
* ``fake_repo`` builds a throw-away repository folder with real copies of some scripts and recording stubs for the
  others, so a caller script can be run up to the point that matters.
Linux bash only (the gate runs in WSL); the callers skip elsewhere.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE_PATH = ROOT / "scripts" / "release-gate.sh"
BASH = shutil.which("bash")
LINUX = BASH is not None and os.name != "nt"

HELPERS_START = "# ---------------------------------------------------------------- suite helpers"
TABLE_START = "# ---------------------------------------------------------------- job table"
FAIL_ORDER_AT = "# The order of the failed-suite list"
REORDER_END = 'ORDER=("${_order[@]}")\n'


def playwright_back_on(conf: Path = ROOT / "deploy" / "ops.conf") -> str:
    """MM_NOW (IST, noon) of the first day after deploy/ops.conf PLAYWRIGHT_OFF_UNTIL (owner, 11 Nov 2026), when every
    Playwright run is on again; any day when the switch is empty."""
    import re
    from datetime import date, timedelta
    m = re.search(r"^PLAYWRIGHT_OFF_UNTIL=(\d{4}-\d{2}-\d{2})\s*$", conf.read_text(encoding="utf-8"), re.M)
    day = date.fromisoformat(m.group(1)) + timedelta(days=1) if m else date(2026, 1, 1)
    return f"{day.isoformat()}T12:00:00+05:30"


PLAYWRIGHT_BACK_ON = playwright_back_on()


def gate_text() -> str:
    return GATE_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")


def _between(text: str, start: str, end: str, *, include_end: bool = False) -> str:
    i = text.index(start)
    j = text.index(end, i)
    return text[i:j + (len(end) if include_end else 0)]


def _q(value: str | Path) -> str:
    return "'" + str(value).replace("'", "'\\''") + "'"


def _array(name: str, values) -> str:
    return f"{name}=(" + " ".join(_q(v) for v in values) + ")"


@dataclass(frozen=True)
class Job:
    id: str
    weight: str
    deps: tuple[str, ...]
    label: str
    command: tuple[str, ...]


@dataclass
class Table:
    jobs: dict[str, Job]                                   # in registration order
    pysuites: list[tuple[str, str, str]]                   # (id, dir, target) of every pysuite call, dir as "$WORK/..."
    timing_runs: dict[str, tuple[str, ...]] = field(default_factory=dict)   # split suite -> its serial-phase command
    order: list[str] = field(default_factory=list)         # start order after the FIRST reorder
    fail_order: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)      # PW_WORKERS, E2E_W


def _nul_records(path: Path) -> list[str]:
    if not path.exists():
        return []
    data = path.read_bytes().decode("utf-8")
    return data.split("\0")[:-1] if data else []


def _placeholders(value: str, tmp: Path) -> str:
    for path, name in ((tmp / "web", "$WEB"), (tmp / "nm", "$CLIENT_NM"), (tmp / "root", "$ROOT"), (ROOT, "$WORK")):
        value = value.replace(str(path), name)
    return value


def job_table(tmp_path: Path, *, shards: int = 1, timing=(), guards=(), meminfo_kb: int | None = None,
              area: str = "all", market_hours: bool = False, gate_jobs: int = 6,
              env_extra: dict[str, str] | None = None) -> Table:
    """The gate's job table as registered on this checkout (WORK = the repository, MIA_PY / AIAD_PY as the words
    MIA_PY / AIAD_PY, a client node_modules with vitest and next, ``timing`` / ``guards`` as the gate's TIMING /
    GUARD_ENTRIES, ``meminfo_kb`` the free memory heavy-run.sh reads). Paths come back as "$WORK/...", "$WEB/...",
    "$CLIENT_NM" and "$ROOT"."""
    gate = gate_text()
    tmp = Path(tmp_path)
    nm = tmp / "nm" / ".bin"
    nm.mkdir(parents=True, exist_ok=True)
    for tool in ("vitest", "next"):
        (nm / tool).write_text("#!/bin/sh\n", encoding="utf-8")
        (nm / tool).chmod(0o755)
    (tmp / "web" / "core" / "web").mkdir(parents=True, exist_ok=True)
    dump = tmp / "dump"
    helpers = _between(gate, HELPERS_START, TABLE_START)
    table = _between(gate, TABLE_START, FAIL_ORDER_AT)
    end_of_pysuite = table.index("\n}\n", table.index("pysuite() {")) + 3
    record = ('eval "__gate_pysuite() $(declare -f pysuite | tail -n +2)"\n'
              'pysuite() { printf \'%s\\0%s\\0%s\\0\' "$1" "$3" "$4" >>"$DUMP.py"; __gate_pysuite "$@"; }\n')
    table = table[:end_of_pysuite] + record + table[end_of_pysuite:]
    reorder = _between(gate, FAIL_ORDER_AT, REORDER_END, include_end=True)
    script = "\n".join([
        "set -uo pipefail", "shopt -s nullglob",
        f"GATE_AREA={area}", f"REPO={_q(ROOT)}", f"WORK={_q(ROOT)}", f"ROOT={_q(tmp / 'root')}",
        f"WEB={_q(tmp / 'web')}", 'LOGS="$ROOT/logs"; RES="$ROOT/res"; TMPS="$ROOT/tmp"; mkdir -p "$LOGS" "$RES" "$TMPS"',
        "MIA_PY=MIA_PY AIAD_PY=AIAD_PY sha=fake0000 COMMIT=HEAD",
        f"GATE_JOBS={gate_jobs} GATE_MARKET_HOURS={1 if market_hours else 0} GATE_ORCH_SHARDS={shards}",
        f"CLIENT_NM={_q(tmp / 'nm')} GATE_NEXT_CACHE={_q(tmp / 'next-cache')}",
        f"DUMP={_q(dump)}", _array("TIMING", timing), _array("GUARD_ENTRIES", guards),
        helpers, table,
        'for id in "${ORDER[@]}"; do eval "__a=(${JC[$id]})"',
        '  printf \'%s\\0%s\\0%s\\0%s\\0%s\\0\' "$id" "${JW[$id]}" "${JD[$id]}" "${JL[$id]}" "${#__a[@]}" >>"$DUMP.jobs"',
        '  [ "${#__a[@]}" -gt 0 ] && printf \'%s\\0\' "${__a[@]}" >>"$DUMP.jobs"; done',
        'for id in "${!SPLITCMD[@]}"; do eval "__a=(${SPLITCMD[$id]})"',
        '  printf \'%s\\0%s\\0\' "$id" "${#__a[@]}" >>"$DUMP.split"; printf \'%s\\0\' "${__a[@]}" >>"$DUMP.split"; done',
        reorder,
        'printf \'%s\\0\' "${ORDER[@]}" >"$DUMP.order"; printf \'%s\\0\' "${FAIL_ORDER[@]}" >"$DUMP.fail"',
        'printf \'PW_WORKERS\\0%s\\0E2E_W\\0%s\\0\' "$PW_WORKERS" "$E2E_W" >"$DUMP.env"',
        "echo TABLE-DONE"])
    # owner, 11 Nov 2026 (deploy/ops.conf PLAYWRIGHT_OFF_UNTIL): the table is registered on a fixed day after the
    # Playwright pause unless a test passes its own MM_NOW (tests/ops/test_playwright_off_until.py checks the pause)
    env = {**os.environ, "LC_ALL": "C.UTF-8", "GATE_NO_CACHE": "1", "MM_TEST_CLOCK": "1",
           "MM_NOW": PLAYWRIGHT_BACK_ON, **(env_extra or {})}
    if meminfo_kb is not None:
        (tmp / "meminfo").write_text(f"MemTotal: 14000000 kB\nMemAvailable: {meminfo_kb} kB\n", encoding="utf-8")
        env["MM_MEMINFO"] = str(tmp / "meminfo")
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=120, env=env, cwd=tmp)
    assert out.returncode == 0 and "TABLE-DONE" in out.stdout, f"the gate's job table did not register:\n{out.stdout}\n{out.stderr}"
    words = _nul_records(Path(f"{dump}.jobs"))
    jobs: dict[str, Job] = {}
    i = 0
    while i < len(words):
        jid, weight, deps, label, n = words[i:i + 5]
        cmd = tuple(_placeholders(w, tmp) for w in words[i + 5:i + 5 + int(n)])
        jobs[jid] = Job(jid, weight, tuple(deps.split()), label, cmd)
        i += 5 + int(n)
    py = _nul_records(Path(f"{dump}.py"))
    pysuites = [(py[k], _placeholders(py[k + 1], tmp), py[k + 2]) for k in range(0, len(py), 3)]
    split = _nul_records(Path(f"{dump}.split"))
    timing_runs, i = {}, 0
    while i < len(split):
        n = int(split[i + 1])
        timing_runs[split[i]] = tuple(_placeholders(w, tmp) for w in split[i + 2:i + 2 + n])
        i += 2 + n
    e = _nul_records(Path(f"{dump}.env"))
    return Table(jobs, pysuites, timing_runs, _nul_records(Path(f"{dump}.order")), _nul_records(Path(f"{dump}.fail")),
                 dict(zip(e[::2], e[1::2])))


def run_gate_helpers(tmp_path: Path, body: str, *, mia_py: str, extra: str = "") -> subprocess.CompletedProcess:
    """``body`` after the gate's real suite helpers, with LOGS / RES / GATE_CACHE in ``tmp_path`` and MIA_PY =
    ``mia_py`` (gate_shards.py runs on it). FAILED_FILE collects the failed suite names."""
    tmp = Path(tmp_path)
    tmp.mkdir(parents=True, exist_ok=True)
    helpers = _between(gate_text(), HELPERS_START, TABLE_START)
    script = "\n".join([
        "set -uo pipefail", f"WORK={_q(ROOT)}", f"ROOT={_q(tmp / 'root')}",
        'LOGS="$ROOT/logs"; RES="$ROOT/res"; mkdir -p "$LOGS" "$RES"', f"MIA_PY={_q(mia_py)}",
        f"GATE_SHARDS_PY={_q(ROOT / 'scripts' / 'gate_shards.py')}",
        f"GATE_SHARD_SEED={_q(ROOT / 'scripts' / 'gate-shard-weights.json')}",
        f"GATE_CACHE={_q(tmp / 'cache')}", 'mkdir -p "$GATE_CACHE"', f"FAILED_FILE={_q(tmp / 'failed')}",
        "TIMING=() GUARD_ENTRIES=()", extra, helpers, body])
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=300, cwd=tmp)


def fake_repo(tmp_path: Path, *, real: tuple[str, ...] = (), stubs: dict[str, str] | None = None) -> Path:
    """A repository folder in ``tmp_path``: ``real`` = repo-relative files copied from this checkout (LF endings),
    ``stubs`` = repo-relative path -> file text. ``.sh`` files are made executable."""
    repo = Path(tmp_path) / "repo"
    for rel in real:
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes((ROOT / rel).read_bytes().replace(b"\r\n", b"\n"))
    for rel, text in (stubs or {}).items():
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8")
    for p in repo.rglob("*.sh"):
        p.chmod(0o755)
    return repo


def recording_bin(tmp_path: Path, names: tuple[str, ...], log: Path) -> Path:
    """A PATH folder whose ``names`` only append "name args" to ``log`` and exit 0."""
    folder = Path(tmp_path) / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        tool = folder / name
        tool.write_text(f'#!/bin/sh\necho "{name} $*" >>{_q(log)}\n', encoding="utf-8")
        tool.chmod(0o755)
    return folder


NM_SCRIPTS = ("scripts/nm-cache.sh", "scripts/nm-check.cjs")


def nm_cached_install(repo: Path, cache_root: Path, app: str = "core/web") -> Path:
    """T-2290: give ``repo/app`` a package-lock and put its install where nm_for (scripts/nm-cache.sh) caches the
    `npm ci` of that lock (``cache_root``/<app basename>-<sha256[:16]>), so a script calling ``nm_for`` gets it
    without npm. Copy NM_SCRIPTS into the repo with ``fake_repo(real=...)``. Returns the node_modules path."""
    import hashlib
    web = Path(repo) / app
    web.mkdir(parents=True, exist_ok=True)
    (web / "package.json").write_text("{}", encoding="utf-8")
    lock = b'{"lockfileVersion": 3, "packages": {"": {"name": "web"}}}'
    (web / "package-lock.json").write_bytes(lock)
    nm = Path(cache_root) / hashlib.sha256(lock).hexdigest()[:16] / "node_modules"   # T-3026: keyed by the hash only
    (nm / ".bin").mkdir(parents=True, exist_ok=True)
    (nm / ".bin" / "vitest").write_text("#!/bin/sh\n", encoding="utf-8")
    (nm / ".bin" / "vitest").chmod(0o755)
    return nm
