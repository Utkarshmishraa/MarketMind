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

T-3366 (review 12 Nov, F7): a holdout is spent once ANY analysis reads it, with or without a pre-registration. ``record_read``
appends a READ event (window, its first session, reader, date, approval reference) to the same append-only ledger, and a
window with a READ event stays spent whatever later happens to a pre-registration file (``window_spent``; a ``Marker``
given its ``window`` answers spent too). Every spend row carries ``approval_ref`` (None = no recorded approval, said in its
words). ``spent_words`` / ``summary`` are the one "holdout spent on <date> by <what>" text every holdout printout shows.
Nothing in this module rewrites or deletes a ledger row.
"""
from __future__ import annotations

import argparse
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


BACKTEST_HOLDOUT = "BACKTEST_HOLDOUT"   # the nightly backtest's family holdout (stats.json HOLDOUT, backtest.splits)
READ = "READ"


def _approval(detail: dict) -> str | None:
    value = detail.get("approval_ref") or detail.get("owner")
    return str(value).strip() or None if value else None


def record_read(window: str, holdout_from: str, reader: str, read_on: str, approval_ref: str | None, what: str,
                ledger: Path | None = None) -> dict:
    """Append one READ event: ``reader`` (a ticket and its analysis) read ``window``'s holdout (first session ``holdout_from``)
    on ``read_on``. ``approval_ref`` must be passed (None is recorded as no approval). Raises LedgerNotWritable."""
    if not (window and holdout_from and reader and read_on and what):
        raise ValueError("a holdout read needs its window, first holdout session, reader, date and what was read")
    ledger = ledger or LEDGER
    row = {"event": READ, "window": window, "holdout_from": holdout_from, "reader": reader, "read_on": read_on,
           "approval_ref": approval_ref, "what": what,
           "spent_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        with ledger.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError as exc:
        raise LedgerNotWritable(f"the holdout ledger {ledger} cannot be written here ({type(exc).__name__})") from exc
    return row


CANDIDATE = "CANDIDATE"   # review C (17 Nov 2026): the live settings frozen for a holdout window, from a dated session


def record_candidate(window: str, config: str, from_session: str, what: str, ledger: Path | None = None) -> dict | None:
    """Append one CANDIDATE event: the live settings ``config`` (a hash of them) were in force for ``window`` from
    ``from_session`` on, so only the window's sessions from that day count as out-of-sample for them. A config already
    recorded for the window is not recorded again (None). Raises LedgerNotWritable."""
    if not (window and config and from_session and what):
        raise ValueError("a holdout candidate needs its window, settings hash, first session and what it is")
    ledger = ledger or LEDGER
    if any(r.get("config") == config for r in window_candidates(window, [ledger])):
        return None
    row = {"event": CANDIDATE, "window": window, "config": config, "from": from_session, "what": what,
           "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        with ledger.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError as exc:
        raise LedgerNotWritable(f"the holdout ledger {ledger} cannot be written here ({type(exc).__name__})") from exc
    return row


def window_candidates(window: str, ledgers: list[Path | None] | None = None) -> list[dict]:
    """The CANDIDATE events of ``window`` in ``ledgers`` (default: the committed one), oldest first session first."""
    rows = [r for path in (ledgers or [None]) for r in ledger_rows(path)
            if r.get("event") == CANDIDATE and r.get("window") == window]
    return sorted(rows, key=lambda r: (str(r.get("from")), str(r.get("recorded_at"))))


def window_reads(window: str, holdout_from: str | None = None, ledger: Path | None = None) -> list[dict]:
    """The READ events of ``window`` (of its first session ``holdout_from`` when given), oldest first."""
    return [r for r in ledger_rows(ledger) if r.get("event") == READ and r.get("window") == window
            and (holdout_from is None or r.get("holdout_from") == holdout_from)]


def window_spent(window: str, holdout_from: str | None = None, ledger: Path | None = None) -> bool:
    return bool(window_reads(window, holdout_from, ledger))


def _row_date(row: dict) -> str:
    return str(row.get("read_on") or row.get("spent_at") or "?")[:10]


def _row_reader(row: dict) -> str:
    if row.get("event") == READ:
        return str(row.get("reader"))
    detail = row.get("detail") or {}
    return str(detail.get("ticket") or row.get("study_id") or row.get("prereg_file") or "a study")


def spent_words(rows: list[dict]) -> str | None:
    """"holdout spent on <date> by <reader>[; ...]" for spend rows (one window or study), oldest first; None when unspent."""
    if not rows:
        return None
    rows = sorted(rows, key=_row_date)
    by = "; ".join(f"{_row_date(r)} by {_row_reader(r)}" + ("" if r.get("approval_ref") or _approval(r.get("detail") or {})
                                                            else " (no recorded approval)") for r in rows)
    return f"holdout spent on {by}" + (f" ({len(rows)} reads)" if len(rows) > 1 else "")


def summary(rows: list[dict] | None = None, ledger: Path | None = None) -> list[dict]:
    """One row per analysis-read window (window, first session, reads, words) plus one for the pre-registered studies, of
    ``rows`` (default: the ledger's)."""
    groups: dict[tuple, list[dict]] = {}
    for row in ledger_rows(ledger) if rows is None else rows:
        if row.get("event") == CANDIDATE:   # settings frozen for a window: not a read
            continue
        key = (row["window"], row.get("holdout_from")) if row.get("event") == READ else ("PREREGISTERED_STUDIES", None)
        groups.setdefault(key, []).append(row)
    return [{"window": w, "holdout_from": f, "reads": len(g), "words": spent_words(g)} for (w, f), g in groups.items()]


class Marker:
    """The spent marker of one pre-registration: ``exists()`` / ``is_file()`` / ``read_text()`` / ``write_text()``, so a
    study's own marker code keeps its shape."""

    def __init__(self, prereg: Path | str, out: Path | str, ledger: Path | None = None, window: tuple[str, str] | None = None):
        self.prereg, self.out, self.ledger = Path(prereg), Path(out), ledger or LEDGER   # read at call time (tests)
        self.window = window   # T-3366: (window, first holdout session): spent once any analysis read it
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
            if self.window and row.get("event") == READ and (row.get("window"), row.get("holdout_from")) == tuple(self.window):
                return row                                           # T-3366: an analysis already read this window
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
               "out": str(self.out), "approval_ref": _approval(detail if isinstance(detail, dict) else {}),   # T-3366 "spent_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "detail": detail}
        try:
            with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(row, sort_keys=True) + "\n")
        except OSError as exc:
            raise self._not_writable(exc) from exc
        self.out.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding=encoding)


def marker(prereg: Path | str, out: Path | str, ledger: Path | None = None, window: tuple[str, str] | None = None) -> Marker:
    return Marker(prereg, out, ledger, window)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; record_read / summary carry the logic
    """``read``: record an analysis read of a holdout window; ``show``: the spent words of every window."""
    parser = argparse.ArgumentParser(prog="python -m backtest.core.holdout_once")
    sub = parser.add_subparsers(dest="cmd", required=True)
    read = sub.add_parser("read")
    for name in ("--window", "--holdout-from", "--reader", "--read-on", "--what"):
        read.add_argument(name, required=True)
    read.add_argument("--approval-ref", default=None)
    sub.add_parser("show")
    args = parser.parse_args(argv)
    if args.cmd == "read":
        print(json.dumps(record_read(args.window, args.holdout_from, args.reader, args.read_on, args.approval_ref, args.what)))
    else:
        for row in summary():
            print(f"{row['window']} {row['holdout_from'] or ''}: {row['words']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
