from __future__ import annotations

import fnmatch
import os
from pathlib import Path
import time
import zipfile

BASE = Path(__file__).resolve().parent.parent   # athena-clean/../ → athena/
SRC = BASE / "athena-clean"
OUT = BASE / f"athena-clean-sanitized-2026-08-02-{int(time.time())}.zip"

EXCLUDE_DIRS = {"node_modules", ".venv", "venv"}


def is_env_file(name: str) -> bool:
    return (
        fnmatch.fnmatch(name, ".env")
        or fnmatch.fnmatch(name, ".env.*")
        or fnmatch.fnmatch(name, "*.env")
        or fnmatch.fnmatch(name, "*.env.*")
    )


def main() -> None:
    included = 0
    skipped = 0

    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for root, dirs, files in os.walk(SRC):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            root_path = Path(root)

            for file_name in files:
                if is_env_file(file_name):
                    skipped += 1
                    continue

                file_path = root_path / file_name
                if file_path.is_symlink():
                    skipped += 1
                    continue

                try:
                    arcname = file_path.relative_to(BASE).as_posix()
                    zf.write(file_path, arcname)
                    included += 1
                except OSError:
                    skipped += 1

    print(f"ZIP_CREATED path={OUT} files={included} skipped={skipped} bytes={OUT.stat().st_size}")


if __name__ == "__main__":
    main()
