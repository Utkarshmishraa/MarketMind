"""T-4238: the owner's local channel token (the one secret of the channel watch; there is no Telegram credential anywhere).

The Chrome extension (tools/channel-extension) sends it as ``Authorization: Bearer <token>`` on its two calls to the app; the ideas service
reads the same file (``channel-token`` beside ``service-token`` in the secrets folder, mounted read-only into the stack) and refuses
a call without it. This command makes the file once (32 random bytes as hex, like the service token), never replaces it unless
asked and never prints it unless asked:

    python scripts/channel_token.py            create when absent; says where, shows nothing
    python scripts/channel_token.py --show     also print the token, to paste into the extension options (your terminal only)
    python scripts/channel_token.py --rotate   replace it (then paste the new one into the extension)

The secrets folder is <data root>/secrets: --data-root, else MARKETMIND_DATA_ROOT, else this checkout's local-data/docker (the live app).
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

NAME = "channel-token"


def secrets_dir(data_root: str | None) -> Path:
    """<data root>/secrets: the argument, else MARKETMIND_DATA_ROOT, else local-data/docker of this checkout."""
    root = data_root or os.environ.get("MARKETMIND_DATA_ROOT") or str(Path(__file__).resolve().parents[1] / "local-data" / "docker")
    return Path(root) / "secrets"


def ensure(folder: Path, *, rotate: bool = False) -> tuple[Path, bool]:
    """Make the token file when absent (or empty, or ``rotate``). Returns (path, created)."""
    path = folder / NAME
    if path.exists() and path.stat().st_size > 0 and not rotate:
        return path, False
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path, True


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-root", help="the stack's data root (default: MARKETMIND_DATA_ROOT, else local-data/docker)")
    ap.add_argument("--show", action="store_true", help="print the token (to paste into the extension options)")
    ap.add_argument("--rotate", action="store_true", help="replace the token")
    args = ap.parse_args(argv)
    path, created = ensure(secrets_dir(args.data_root), rotate=args.rotate)
    print(f"channel token {'created' if created else 'already exists'} at {path}" + ("" if args.show else " (not shown)"))
    if args.show:
        print(path.read_text(encoding="utf-8").strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
