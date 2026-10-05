#!/usr/bin/env python3
"""Windows-drive disk guard (T-285). Standard library only; read-only except the one small history file.

The WSL virtual disk (ext4.vhdx) lives on a Windows drive and WSL's own `df /` cannot see that drive filling up: when
it is full WSL stops and the databases corrupt. This reports (1) free space of the drive that holds the VHDX, read
from inside WSL through /mnt/<drive> (the VHDX path comes from the Lxss registry key via reg.exe when available,
else every mounted Windows drive is checked), (2) the size of the stores that grow (replay lab data, market_minds
parquet, logs, journald, SQLite databases) and (3) growth per day from a tiny history file, one sample a day.
Thresholds come from deploy/ops.conf (DISK_WARN_GB / DISK_FAIL_GB; stores in DISK_STORES). It never deletes anything.

  python3 scripts/disk_guard.py            # print the report (records today's sample when the file is writable)
  python3 scripts/disk_guard.py --json
  python3 scripts/disk_guard.py record     # record today's sample only (for a timer)
Exit 0 ok, 1 warn, 2 fail.
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mm_policy  # noqa: E402

OK, WARN, FAIL = "ok", "warn", "fail"
DEFAULT_STORES = ("replay_lab=/opt/marketmind/mia/replay_lab/data market_minds=/opt/marketmind/mia/replay_lab/data/market_minds "
                  "mia_state=/var/lib/mia marketmind_state=/var/lib/marketmind logs=/var/log/marketmind "
                  "journald=/var/log/journal aiad_data=/var/lib/aiad sqlite_dbs=/var/lib/mia/**/*.db*")
HISTORY_KEEP = 60
GB = 1e9


def history_file() -> Path:
    return Path(os.environ.get("MARKETMIND_DISK_GUARD_FILE", "/var/lib/marketmind/disk-guard.json"))


def parse_stores(text: str) -> dict[str, str]:
    out = {}
    for item in (text or "").split():
        if "=" in item:
            name, _, path = item.partition("=")
            out[name] = path
    return out


def win_to_mount(win_path: str) -> str | None:
    m = re.match(r"^([A-Za-z]):[\\/]", win_path or "")
    return f"/mnt/{m.group(1).lower()}" if m else None


def vhdx_location(run=None) -> dict:
    """{'base_path': 'C:\\...', 'mount': '/mnt/c', 'vhdx_bytes': int|None} or {} when unknown (not WSL, no reg.exe)."""
    base = os.environ.get("MARKETMIND_VHDX_PATH")
    if not base:
        run = run or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout)
        try:
            text = run(["reg.exe", "query", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Lxss", "/s"])
        except (OSError, subprocess.SubprocessError):
            return {}
        distro = os.environ.get("WSL_DISTRO_NAME", "")
        found = []
        for block in re.split(r"\n\s*\n", text.replace("\r", "")):
            bp = re.search(r"BasePath\s+REG_SZ\s+(.+)", block)
            dn = re.search(r"DistributionName\s+REG_SZ\s+(.+)", block)
            if bp:
                found.append((dn.group(1).strip() if dn else "", bp.group(1).strip()))
        base = next((b for d, b in found if d == distro), None) or (found[0][1] if len(found) == 1 else None)
    mount = win_to_mount(base or "")
    if not mount:
        return {}
    size = None
    try:
        rel = base[3:].replace("\\", "/")
        size = os.path.getsize(f"{mount}/{rel}/ext4.vhdx")
    except OSError:
        pass
    return {"base_path": base, "mount": mount, "vhdx_bytes": size}


def free_gb(path: str) -> float | None:
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize / GB
    except (OSError, AttributeError):
        return None


def _tree_size(path: str, budget: int = 2_000_000) -> tuple[int, bool]:
    """(bytes, complete). Counts file sizes, never follows links; `complete` False if anything was unreadable."""
    total, complete, seen = 0, True, 0
    stack = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    seen += 1
                    if seen > budget:
                        return total, False
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        complete = False
        except OSError:
            complete = False
    return total, complete


def store_size(path: str) -> dict:
    if any(c in path for c in "*?["):
        total, ok, hit = 0, True, False
        for p in glob.glob(path, recursive=True):
            if os.path.isfile(p):
                try:
                    total += os.stat(p).st_size
                    hit = True
                except OSError:
                    ok = False
        return {"bytes": total if hit else None, "complete": ok}
    if os.path.isfile(path):
        try:
            return {"bytes": os.stat(path).st_size, "complete": True}
        except OSError:
            return {"bytes": None, "complete": False}
    if not os.path.isdir(path):
        return {"bytes": None, "complete": True}   # not present on this machine
    total, complete = _tree_size(path)
    return {"bytes": total, "complete": complete}


def load_history(path: Path | None = None) -> list[dict]:
    try:
        data = json.loads((path or history_file()).read_text(encoding="utf-8"))
        return [s for s in data.get("samples", []) if isinstance(s, dict) and "day" in s]
    except (OSError, ValueError, AttributeError):
        return []


def growth_per_day(samples: list[dict], names: list[str]) -> dict[str, float | None]:
    """Bytes/day per store (and 'TOTAL') between the oldest and the newest sample; None with fewer than 2 days."""
    out: dict[str, float | None] = {n: None for n in names + ["TOTAL"]}
    if len(samples) < 2:
        return out
    a, b = samples[0], samples[-1]
    days = (date.fromisoformat(b["day"]) - date.fromisoformat(a["day"])).days
    if days <= 0:
        return out
    tot_a = tot_b = 0
    for n in names:
        x, y = (a.get("stores") or {}).get(n), (b.get("stores") or {}).get(n)
        if x is not None and y is not None:
            out[n] = (y - x) / days
            tot_a += x
            tot_b += y
    out["TOTAL"] = (tot_b - tot_a) / days
    return out


def record(report: dict, path: Path | None = None) -> str:
    """Append today's sample (one per day, replaced if re-run). Returns 'recorded' or why not."""
    path = path or history_file()
    samples = [s for s in load_history(path) if s["day"] != report["day"]]
    samples.append({"day": report["day"], "free_gb": report["free_gb"],
                    "stores": {k: v["bytes"] for k, v in report["stores"].items() if v["bytes"] is not None}})
    samples = sorted(samples, key=lambda s: s["day"])[-HISTORY_KEEP:]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"samples": samples}, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return "recorded"
    except OSError as exc:
        return f"not recorded ({type(exc).__name__}: history file not writable)"


def collect(conf: dict[str, str] | None = None, today: date | None = None, vhdx=None, free=free_gb, sizer=store_size,
            history: list[dict] | None = None) -> dict:
    conf = conf or mm_policy.load_conf()
    warn_gb, fail_gb = float(conf.get("DISK_WARN_GB", 20)), float(conf.get("DISK_FAIL_GB", 10))
    loc = vhdx_location() if vhdx is None else vhdx
    drives = {m: free(m) for m in ("/mnt/c", "/mnt/d")}
    drives = {m: v for m, v in drives.items() if v is not None}
    if loc.get("mount") and free(loc["mount"]) is not None:
        measured = {loc["mount"]: free(loc["mount"])}   # the drive that really holds the WSL disk
        basis = f"VHDX drive {loc['mount'][-1].upper()}:"
    else:
        measured = drives
        basis = "lowest Windows drive (VHDX location unknown)" if drives else "no Windows drive visible"
    wsl_free = free("/")
    candidates = list(measured.values()) + ([wsl_free] if wsl_free is not None else [])
    lowest = min(candidates) if candidates else None
    level = FAIL if lowest is None or lowest < fail_gb else WARN if lowest < warn_gb else OK
    if not measured and level == OK:
        level = WARN   # cannot see the real drive: never a false OK
    stores_conf = parse_stores(conf.get("DISK_STORES") or DEFAULT_STORES)
    stores = {name: {**sizer(path), "path": path} for name, path in stores_conf.items()}
    names = list(stores_conf)
    report = {"day": (today or date.today()).isoformat(), "level": level, "basis": basis,
              "free_gb": None if lowest is None else round(lowest, 1),
              "drives_gb": {m: round(v, 1) for m, v in drives.items()},
              "wsl_free_gb": None if wsl_free is None else round(wsl_free, 1),
              "warn_gb": warn_gb, "fail_gb": fail_gb, "vhdx": loc, "stores": stores}
    hist = load_history() if history is None else history
    report["growth_bytes_per_day"] = growth_per_day(sorted(hist, key=lambda s: s["day"]), names)
    g = report["growth_bytes_per_day"]["TOTAL"]
    report["days_left"] = round(lowest / (g / GB)) if lowest and g and g > 0 else None
    return report


def fmt_bytes(n) -> str:
    if n is None:
        return "-"
    for unit, div in (("GB", GB), ("MB", 1e6), ("KB", 1e3)):
        if abs(n) >= div:
            return f"{n / div:.1f} {unit}"
    return f"{n:.0f} B"


def summary(report: dict) -> str:
    drives = ", ".join(f"{m[-1].upper()}: {v:.0f} GB" for m, v in report["drives_gb"].items())
    wsl = f"WSL {report['wsl_free_gb']:.0f} GB" if report["wsl_free_gb"] is not None else ""
    vh = report["vhdx"].get("vhdx_bytes")
    extra = f"; VHDX {fmt_bytes(vh)}" if vh else ""
    g = report["growth_bytes_per_day"]["TOTAL"]
    if g is None:
        grow = "; growth: needs 2 days of samples"
    else:
        grow = f"; stores grow {fmt_bytes(g)}/day" + (f" (~{report['days_left']} days of space)" if report["days_left"] else "")
    return (", ".join(x for x in (wsl, drives) if x)
            + f" [{report['basis']}; limits {report['warn_gb']:.0f}/{report['fail_gb']:.0f} GB]{extra}{grow}")


def lines(report: dict) -> list[str]:
    out = [f"  disk guard: {report['level'].upper()}  {summary(report)}"]
    g = report["growth_bytes_per_day"]
    for name, s in report["stores"].items():
        if s["bytes"] is None:
            continue
        gd = g.get(name)
        out.append(f"    {name:<16} {fmt_bytes(s['bytes']):>10}" + (f"   {fmt_bytes(gd)}/day" if gd is not None else "")
                   + ("" if s["complete"] else "   (partly unreadable: run as root for the full size)"))
    return out


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    report = collect()
    note = record(report)
    if "--json" in argv:
        print(json.dumps(report, indent=1))
    elif "record" not in argv:
        print("\n".join(lines(report)))
        print(f"  history: {note}")
    else:
        print(note)
    return {OK: 0, WARN: 1, FAIL: 2}[report["level"]]


if __name__ == "__main__":
    sys.exit(main())
