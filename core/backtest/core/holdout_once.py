"""The one "holdout is read once" rule of every pre-registered study (T-2968, 5 Nov 2026).

Each study used to hash its pre-registration's raw bytes and keep its spent marker only in its ``--out`` folder. A
Windows checkout (CRLF) and a Linux copy (LF) of the same file hash differently, and a new output folder holds no
marker, so the holdout of T-2954 / T-2882 (marked under their LF digests) read as unspent from the Windows checkout.

Now: ``digest`` hashes the text with line endings normalised, and a spent holdout is also appended to one committed
ledger (``core/backtest/holdout_spent.jsonl``). ``marker(prereg, out)`` answers spent when the out folder holds a marker
under the normalised or the raw digest, or the ledger names either; writing it records both. RESEARCH tooling only.

T-3189 (live 7 Nov: the ledger is read-only in the jobs image and the marker was written first, so a holdout crashed after
computing and then refused every rerun): the ledger is written first, and one that cannot be written raises
``LedgerNotWritable`` with no marker left behind. ``ensure_writable`` lets a study refuse before it reads the holdout.

T-3503 (review 13 Nov 2026): a digest alone let a holdout be read again by editing one byte of the pre-registration. A
spent holdout now also matches by the pre-registration's file name and by its study id (the JSON ``id``, else ``ticket``),
which every new ledger row records; a changed study is a new file with a new id, registered before its holdout is read.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[1] / "holdout_spent.jsonl"


class LedgerNotWritable(RuntimeError):
    """The committed ledger cannot record a spent holdout here (a read-only image): the read is not spent."""


def digest(path: Path | str) -> str:
    """The pre-registration's digest: sha256 of its text with CRLF read as LF (16 hex)."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]


def raw_digest(path: Path | str) -> str:
    """The old byte digest (kept only to recognise markers written before T-2968)."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def study_id(path: Path | str) -> str | None:
    """The pre-registration's study id: its JSON ``id`` (else ``ticket``), stripped; None when unreadable or absent."""
    try:
        body = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(body, dict):
        return None
    value = body.get("id") or body.get("ticket")
    return str(value).strip() or None if value else None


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
        self.study = study_id(prereg)
        self.path = self.out / f"holdout_spent_{self.key}.json"

    def _found(self) -> dict | None:
        for key in (self.key, self.old_key):
            local = self.out / f"holdout_spent_{key}.json"
            if local.is_file():
                return json.loads(local.read_text(encoding="utf-8") or "{}")
        for row in ledger_rows(self.ledger):
            if row.get("digest") in (self.key, self.old_key) or row.get("raw_digest") in (self.key, self.old_key):
                return row
            if row.get("prereg_file") == self.prereg.name:          # T-3503: an edited copy of a spent file
                return row
            if self.study and row.get("study_id") == self.study:     # T-3503: the same study under another file
                return row
        return None

    def exists(self) -> bool:
        return self._found() is not None

    is_file = exists

    def read_text(self, encoding: str = "utf-8") -> str:
        return json.dumps(self._found() or {})

    def _not_writable(self, exc: OSError) -> LedgerNotWritable:
        return LedgerNotWritable(
            f"the holdout ledger {self.ledger} cannot be written here ({type(exc).__name__}: a read-only image?), so this "
            f"holdout was not spent. Run it from a checkout where that file is writable and commit the new row.")

    def ensure_writable(self) -> None:
        """Raises LedgerNotWritable when a spent row could not be recorded. Writes nothing to an existing ledger."""
        try:
            with self.ledger.open("a", encoding="utf-8"):
                pass
        except OSError as exc:
            raise self._not_writable(exc) from exc

    def write_text(self, text: str, encoding: str = "utf-8") -> None:
        """The ledger first: a ledger that cannot be written leaves no marker, so nothing reads as spent."""
        try:
            detail = json.loads(text)
        except ValueError:
            detail = {"note": text[:200]}
        row = {"digest": self.key, "raw_digest": self.old_key, "prereg_file": self.prereg.name, "study_id": self.study,
               "out": str(self.out), "spent_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "detail": detail}
        try:
            with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(row, sort_keys=True) + "\n")
        except OSError as exc:
            raise self._not_writable(exc) from exc
        self.out.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding=encoding)


def marker(prereg: Path | str, out: Path | str, ledger: Path | None = None) -> Marker:
    return Marker(prereg, out, ledger)
