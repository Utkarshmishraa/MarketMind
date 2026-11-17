"""T-3807: the one way to save a file whole (write a temporary file, then rename it over the target).

Live 17 Nov 2026 (market-data, in session): "Quiet quote bodies not kept: [Errno 2] No such file or directory:
'.../rest_quotes_quiet.tmp' -> '.../rest_quotes_quiet.json'", 15 times. Two saves of the same file ran at once (two
quote fetches each handed their save to a worker thread) and both used the one fixed temporary name: the first rename
took the shared temporary file, the second found none. Each save here writes its OWN temporary file (a unique name in
the target's folder, so the rename stays on one filesystem), so any number of writers can save the same file at once:
the last rename wins and the file is always one writer's whole content, never a torn or missing one. A failed save
removes its temporary file.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def write_bytes_atomic(path: Path | str, data: bytes) -> None:
    """Save ``data`` as ``path`` whole: a unique temporary file in the same folder, flushed, then renamed over it.
    Creates the folder when missing. Raises OSError when the save fails (the old file is then unchanged)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass   # already renamed or never created: nothing left behind
        raise


def write_text_atomic(path: Path | str, text: str, encoding: str = "utf-8") -> None:
    """``write_bytes_atomic`` for text."""
    write_bytes_atomic(path, text.encode(encoding))
