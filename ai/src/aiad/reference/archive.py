"""Optional long-term storage for screenshots and training exports on a large drive.

Nothing depends on the archive being present: the database holds the facts, and the archive only
holds bulky evidence. A missing or full drive is reported, never fatal.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
MAX_IMAGE_BYTES = 25_000_000
MIN_FREE_BYTES = 2_000_000_000  # leave room for the drive's own use


@dataclass(frozen=True)
class ArchiveStatus:
    configured: bool
    available: bool
    path: str | None
    free_bytes: int | None
    detail: str


def archive_dir() -> Path | None:
    raw = os.environ.get("AIAD_ARCHIVE_DIR", "").strip()
    return Path(raw) if raw else None


def status(root: Path | None = None) -> ArchiveStatus:
    root = root if root is not None else archive_dir()
    if root is None:
        return ArchiveStatus(False, False, None, None,
                             "No archive configured (set AIAD_ARCHIVE_DIR to use an external drive).")
    try:
        anchor = Path(root.anchor) if root.anchor else root
        if not anchor.exists():
            return ArchiveStatus(True, False, str(root), None, f"Drive {anchor} is not connected.")
        root.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(root).free
    except OSError as exc:
        return ArchiveStatus(True, False, str(root), None, f"Archive not usable: {exc.strerror or exc}")
    if free < MIN_FREE_BYTES:
        return ArchiveStatus(True, False, str(root), free, "Archive drive is nearly full.")
    return ArchiveStatus(True, True, str(root), free, "ok")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def archive_image(src: Path, session_label: str, root: Path | None = None) -> tuple[str, str | None, str]:
    """Return (sha256, archived_path or None, note). Verifies the copy before reporting success."""
    if src.suffix.lower() not in IMAGE_SUFFIXES:
        raise ValueError("not an image file")
    if src.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError("image is too large")
    digest = sha256_file(src)
    st = status(root)
    if not st.available:
        return digest, None, st.detail
    dest_dir = Path(st.path or "") / "reference" / session_label
    dest = dest_dir / f"{digest}{src.suffix.lower()}"
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            tmp = dest.with_suffix(dest.suffix + ".part")
            shutil.copyfile(src, tmp)
            if sha256_file(tmp) != digest:
                tmp.unlink(missing_ok=True)
                return digest, None, "copy verification failed"
            tmp.replace(dest)
    except OSError as exc:
        return digest, None, f"could not write to archive: {exc.strerror or exc}"
    return digest, str(dest), "archived"
