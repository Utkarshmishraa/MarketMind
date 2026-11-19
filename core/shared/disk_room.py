"""The free-space floor of every restore of a backup (owner 16 Nov 2026: a restore into WSL filled D: to 0.2 GB and
Ubuntu would not start; D: must keep deploy/ops.conf DISK_FREE_FLOOR_GB free). One rule, used by the snapshot restore
drill (data_backup.snapshot) and the sandbox replay's copy of a backed-up database (backtest.sandbox.run_day)."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

GIB = 2**30
FREE_FLOOR_GB = 60.0             # deploy/ops.conf DISK_FREE_FLOOR_GB (tests/ops/test_disk_space_16_nov.py keeps them equal)
FLOOR_ENV = "MM_DISK_FREE_FLOOR_GB"   # Run-Docker.ps1 hands the ops.conf value to the tool in the container
FLOOR_FROM_BYTES = GIB           # a restore under 1 GB cannot fill a drive: only larger ones are held to the floor
VM_DISK_DRIVE = Path("/mnt/d")   # in WSL: the Windows drive that holds the Linux disk file, which only grows
EXTERNAL_RESTORE_FOLDER = "MarketMind-restore"   # on the external backup drive: where a large restore goes by default
VOLUMES_LIST = Path(__file__).resolve().parents[2] / "deploy" / "docker" / "data-volumes.json"   # a checkout only


def free_floor_gb() -> float:
    """The GB that must stay free on a drive after a restore: MM_DISK_FREE_FLOOR_GB when it is a number, else 60."""
    try:
        return max(0.0, float(os.environ.get(FLOOR_ENV, "")))
    except ValueError:
        return FREE_FLOOR_GB


def _there(path: Path) -> bool:
    """Whether ``path`` exists. A drive that is not attached (WSL: /mnt/e with the external disk unplugged) answers
    ENODEV 'No such device' to a stat, which Path.exists() does not swallow (only 'not found'): that is 'not there'
    too (19 Nov 2026: the restore-room tests failed on this machine with E: detached)."""
    try:
        return path.exists()
    except OSError:
        return False


def _existing(path: Path) -> Path:
    path = path.absolute()
    while not _there(path) and path.parent != path:
        path = path.parent
    return path


def restore_drives(scratch: Path, vm_disk_drive: Path | None = None) -> list[tuple[str, Path]]:
    """The drives a restore into ``scratch`` fills, as (name, a folder on it): the one that holds ``scratch``, and in
    WSL also the Windows drive that holds the Linux disk when ``scratch`` is inside that disk (16 Nov 2026: /var/tmp
    showed 930 GB free while D:, where the disk file lives and only grows, had 0.2 GB)."""
    vm_disk_drive = VM_DISK_DRIVE if vm_disk_drive is None else vm_disk_drive
    here = _existing(scratch)
    drives = [(str(here), here)]
    inside_vm = os.name != "nt" and scratch.absolute().parts[:2] != (os.sep, "mnt")
    if inside_vm and vm_disk_drive.is_dir():
        drives.append((f"{vm_disk_drive.name.upper()}: ({vm_disk_drive}, the drive that holds this Linux disk)", vm_disk_drive))
    return drives


def external_restore_root(volumes_list: Path | None = None, exists=os.path.isdir) -> Path | None:
    """Where a large restore goes by default: ``MarketMind-restore`` on the external backup drive (the drive of
    deploy/docker/data-volumes.json after_close.external_copy; /mnt/<letter> in WSL) when that drive is attached, else
    None (no drive, or no list: inside a container)."""
    try:
        target = str(json.loads((volumes_list or VOLUMES_LIST).read_text(encoding="utf-8"))["after_close"]["external_copy"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if len(target) < 2 or target[1] != ":" or not target[0].isalpha():
        return None
    drive = Path(target[0].upper() + ":/") if os.name == "nt" else Path("/mnt") / target[0].lower()
    return drive / EXTERNAL_RESTORE_FOLDER if exists(str(drive)) else None


def restore_room(scratch: Path, need_bytes: int, floor_gb: float | None = None, *, usage=shutil.disk_usage,
                 drives: list[tuple[str, Path]] | None = None, external: Path | None = None) -> str | None:
    """Owner 16 Nov 2026 (a restore into WSL filled D: to 0.2 GB; D: must keep its floor free): None when a restore of
    ``need_bytes`` into ``scratch`` leaves every drive it fills with ``floor_gb`` (default ``free_floor_gb()``) free,
    else the refusal in plain words, decided before a byte is written. A restore under 1 GB and a floor of 0 always pass."""
    floor = free_floor_gb() if floor_gb is None else floor_gb
    if floor <= 0 or need_bytes < FLOOR_FROM_BYTES:
        return None
    for name, folder in (restore_drives(scratch) if drives is None else drives):
        try:
            free = usage(folder).free
        except OSError:
            continue
        if free - need_bytes < floor * GIB:
            where = f", or restore to the external drive instead ({external / scratch.name})" if external else ""
            return (f"not restored: this backup needs {need_bytes / GIB:.1f} GB on {name}, which has {free / GIB:.1f} GB free. "
                    f"That would leave {max(0, free - need_bytes) / GIB:.1f} GB and {floor:g} GB must stay free "
                    f"(deploy/ops.conf DISK_FREE_FLOOR_GB). Free space there first{where}.")
    return None
