"""The one "holdout is read once" rule of every pre-registered study (T-2968, 5 Nov 2026).

Each study used to hash its pre-registration's raw bytes and keep its spent marker only in its ``--out`` folder. A
Windows checkout (CRLF) and a Linux copy (LF) of the same file hash differently, and a new output folder holds no
marker, so the holdout of T-2954 / T-2882 (marked under their LF digests) read as unspent from the Windows checkout.

Now: ``digest`` hashes the text with line endings normalised, and a spent holdout is also appended to one committed
ledger (``core/backtest/holdout_spent.jsonl``). ``marker(prereg, out)`` answers spent when the out folder holds a marker
under the normalised or the raw digest, or the ledger names either; writing it records both. RESEARCH tooling only.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[1] / "holdout_spent.jsonl"


def digest(path: Path | str) -> str:
    """The pre-registration's digest: sha256 of its text with CRLF read as LF (16 hex)."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]


def raw_digest(path: Path | str) -> str:
    """The old byte digest (kept only to recognise markers written before T-2968)."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def ledger_rows(ledger: Path | None = None) -> list[dict]:
    ledger = ledger or LEDGER
    if not ledger.is_file():
        return []
    rows = []
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


class Marker:
    """The spent marker of one pre-registration: ``exists()`` / ``is_file()`` / ``read_text()`` / ``write_text()``, so a
    study's own marker code keeps its shape."""

    def __init__(self, prereg: Path | str, out: Path | str, ledger: Path | None = None):
        self.prereg, self.out, self.ledger = Path(prereg), Path(out), ledger or LEDGER   # read at call time (tests)
        self.key, self.old_key = digest(prereg), raw_digest(prereg)
        self.path = self.out / f"holdout_spent_{self.key}.json"

    def _found(self) -> dict | None:
        for key in (self.key, self.old_key):
            local = self.out / f"holdout_spent_{key}.json"
            if local.is_file():
                return json.loads(local.read_text(encoding="utf-8") or "{}")
        for row in ledger_rows(self.ledger):
            if row.get("digest") in (self.key, self.old_key) or row.get("raw_digest") in (self.key, self.old_key):
                return row
        return None

    def exists(self) -> bool:
        return self._found() is not None

    is_file = exists

    def read_text(self, encoding: str = "utf-8") -> str:
        return json.dumps(self._found() or {})

    def write_text(self, text: str, encoding: str = "utf-8") -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding=encoding)
        try:
            detail = json.loads(text)
        except ValueError:
            detail = {"note": text[:200]}
        row = {"digest": self.key, "raw_digest": self.old_key, "prereg_file": self.prereg.name,
               "out": str(self.out), "spent_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "detail": detail}
        with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def marker(prereg: Path | str, out: Path | str, ledger: Path | None = None) -> Marker:
    return Marker(prereg, out, ledger)
