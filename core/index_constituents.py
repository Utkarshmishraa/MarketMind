"""NIFTY 50 constituents and their official NSE industry: one dated, sourced file (T-377, audit RV-002 / RV-004).

The list lives in ``core/config/nifty50_constituents.json`` (manually verified copy, checked in) and is refreshed by
the nightly ``market_events`` job from the official index constituent download
(https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv, the same file NSE serves at
https://archives.nseindia.com/content/indices/ind_nifty50list.csv) into the runtime folder. ``load_nifty50``
returns the FRESHEST valid copy and marks it STALE when ``fetched_on`` is older than ``max_age_days`` (default 200:
NSE reviews the index semi-annually, so a copy older than that has missed at least one review). Callers that gate
on membership must treat STALE/MISSING as UNVERIFIED, never as "still correct".

Every other index list read by hand from its index owner (the BSE indices, which have no official file to download,
and the first copy of an NSE list before the broker's daily read of its official file) lives in
``core/config/index_members.json``: one dated copy per index with its source page, title and retrieval day.
``load_index_list`` serves it: VERIFIED only while it holds the index's stated number of companies and is at most
``max_age_days`` old; a short or repeated list is MISSING (never a shrunken index), an old one STALE.

Standalone on purpose (like shared/session.py): standard library only, importable by every service.
"""
from __future__ import annotations

import csv
import io
import json
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable

from shared.data_dirs import IDEAS_DATA_DIR   # T-2519: the one list of the data folders

CORE_ROOT = Path(__file__).resolve().parent
CONFIG_FILE = CORE_ROOT / "config" / "nifty50_constituents.json"
RUNTIME_FILE_NAME = "index_nifty50.json"   # not the source name: the event store writes <source>.json for its own record
FILE_ENV = "MIA_NIFTY50_FILE"
SOURCE_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv"
EXPECTED_COUNT = 50
DEFAULT_MAX_AGE_DAYS = 200

FRESH, STALE, MISSING = "FRESH", "STALE", "MISSING"


class ConstituentsError(ValueError):
    """The official CSV (or a stored copy) is not a usable NIFTY 50 list: never guess, keep the last good copy."""


@dataclass(frozen=True)
class Nifty50List:
    rows: tuple[dict, ...]                 # {symbol, company, industry, isin}
    fetched_on: date | None
    source_url: str
    path: str
    status: str                            # FRESH | STALE | MISSING
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def symbols(self) -> list[str]:
        return [r["symbol"] for r in self.rows]

    @property
    def quoted_symbols(self) -> list[str]:
        """``NSE:``-prefixed, the form the Zerodha batch-quote API takes."""
        return [f"NSE:{r['symbol']}" for r in self.rows]

    @property
    def industries(self) -> dict[str, str]:
        """Bare symbol -> official NSE industry name (the 'Industry' column of the download)."""
        return {r["symbol"]: r["industry"] for r in self.rows}

    @property
    def verified(self) -> bool:
        return self.status == FRESH

    def as_dict(self) -> dict:
        return {"status": self.status, "verified": self.verified, "count": len(self.rows),
                "fetched_on": self.fetched_on.isoformat() if self.fetched_on else None,
                "source_url": self.source_url, "path": self.path, "reasons": list(self.reasons)}


def parse_nifty50_csv(text: str) -> list[dict]:
    """Rows of the official download (columns: Company Name, Industry, Symbol, Series, ISIN Code).
    Exactly 50 unique EQ symbols or ConstituentsError (a short/blocked/HTML body must never shrink the index)."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    fields = {str(f or "").strip().lower(): f for f in (reader.fieldnames or [])}
    if "symbol" not in fields or "industry" not in fields:
        raise ConstituentsError("constituent CSV header not recognised")
    rows: list[dict] = []
    seen: set[str] = set()
    for raw in reader:
        symbol = str(raw.get(fields["symbol"]) or "").strip().upper()
        if not symbol:
            continue
        if symbol in seen:
            raise ConstituentsError(f"duplicate symbol {symbol}")
        series = str(raw.get(fields.get("series", ""), "") or "").strip().upper()
        if series and series != "EQ":
            raise ConstituentsError(f"{symbol}: unexpected series {series!r}")
        seen.add(symbol)
        rows.append({"symbol": symbol,
                     "company": str(raw.get(fields.get("company name", ""), "") or "").strip(),
                     "industry": str(raw.get(fields["industry"]) or "").strip(),
                     "isin": str(raw.get(fields.get("isin code", ""), "") or "").strip()})
    if len(rows) != EXPECTED_COUNT:
        raise ConstituentsError(f"expected {EXPECTED_COUNT} constituents, got {len(rows)}")
    if any(not r["industry"] for r in rows):
        raise ConstituentsError("a constituent has no industry")
    return rows


def write_nifty50(path: Path, rows: Iterable[dict], *, fetched_on: date, source_url: str,
                  verified_by: str = "market_events nightly download") -> dict:
    payload = {"schema_version": 1, "index": "NIFTY 50", "source_url": source_url,
               "fetched_on": fetched_on.isoformat(), "verified_by": verified_by,
               "max_age_days": DEFAULT_MAX_AGE_DAYS,
               "rows": [dict(r) for r in rows]}
    parse_nifty50_csv(_as_csv(payload["rows"]))      # the same validation the download gets
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return payload


def _as_csv(rows: Iterable[dict]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["Company Name", "Industry", "Symbol", "Series", "ISIN Code"])
    for r in rows:
        w.writerow([r.get("company", ""), r.get("industry", ""), r.get("symbol", ""), "EQ", r.get("isin", "")])
    return out.getvalue()


def _read(path: Path, today: date) -> Nifty50List:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = parse_nifty50_csv(_as_csv(payload.get("rows") or []))
        fetched_on = date.fromisoformat(str(payload.get("fetched_on")))
    except OSError:
        return Nifty50List((), None, "", str(path), MISSING, ("file unreadable",))
    except (ValueError, TypeError, AttributeError) as exc:
        return Nifty50List((), None, "", str(path), MISSING, (f"file invalid: {exc}",))
    max_age = int(payload.get("max_age_days") or DEFAULT_MAX_AGE_DAYS)
    age = (today - fetched_on).days
    if age > max_age:
        return Nifty50List(tuple(rows), fetched_on, str(payload.get("source_url") or ""), str(path), STALE,
                           (f"constituent list fetched {age} days ago (limit {max_age}): missed an index review",))
    return Nifty50List(tuple(rows), fetched_on, str(payload.get("source_url") or ""), str(path), FRESH)


def candidate_paths() -> list[Path]:
    """Runtime (nightly-refreshed) copies first, then the checked-in verified copy."""
    out: list[Path] = []
    env = os.environ.get(FILE_ENV)
    if env:
        out.append(Path(env))
    events_dir = os.environ.get("MARKET_EVENTS_DIR")
    if events_dir:
        out.append(Path(events_dir) / RUNTIME_FILE_NAME)
    out.append(IDEAS_DATA_DIR / "market_events" / RUNTIME_FILE_NAME)
    out.append(CONFIG_FILE)
    return out


def load_nifty50(path: Path | str | None = None, *, today: date | None = None) -> Nifty50List:
    """The freshest valid copy among the candidate files (or ``path`` alone). Never raises."""
    from shared.contracts.session_date import ist_today   # F4: the IST day (containers run on UTC), stdlib only
    today = today or ist_today()
    paths = [Path(path)] if path else candidate_paths()
    best: Nifty50List | None = None
    for p in paths:
        got = _read(p, today)
        if got.status == MISSING:
            continue
        if best is None or (got.fetched_on and best.fetched_on and got.fetched_on > best.fetched_on):
            best = got
    if best is None:
        return Nifty50List((), None, "", str(paths[-1]), MISSING, ("no readable NIFTY 50 constituent file",))
    return best


# ── every other index: the hand-read dated lists (config/index_members.json) ────────────────────────────────────────
INDEX_LISTS_FILE = CORE_ROOT / "config" / "index_members.json"


@dataclass(frozen=True)
class IndexList:
    key: str                               # the F&O root (shared.contracts.kite_names.INDEX_SPOT_NAMES)
    rows: tuple[dict, ...]                 # {symbol (on price_exchange), company, industry, isin | bse_code}
    index: str = ""                        # the spot index as Kite names it
    list_owner: str = ""                   # whose index it is: NSE | BSE
    price_exchange: str = ""               # the exchange the symbols are quoted on
    expected_count: int | None = None      # the index's stated number of companies
    retrieved_on: date | None = None
    source_url: str = ""
    source_title: str = ""
    max_age_days: int = DEFAULT_MAX_AGE_DAYS
    status: str = MISSING                  # FRESH | STALE | MISSING
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def symbols(self) -> list[str]:
        return [r["symbol"] for r in self.rows]

    @property
    def verified(self) -> bool:
        return self.status == FRESH


def _index_lists(path: Path | str | None) -> dict:
    lists = json.loads(Path(path or INDEX_LISTS_FILE).read_text(encoding="utf-8")).get("lists")
    if not isinstance(lists, dict):
        raise ValueError("no lists")
    return lists


def index_list_keys(path: Path | str | None = None) -> list[str]:
    """The F&O roots that have a hand-read list; [] when the file cannot be read."""
    try:
        return list(_index_lists(path))
    except (OSError, ValueError, AttributeError):
        return []


def load_index_list(key: str, path: Path | str | None = None, *, today: date | None = None) -> IndexList:
    """The hand-read list of one index. Never raises: MISSING (no rows) with the reason when the index has no list, the
    file is unreadable, a row has no symbol, a symbol repeats, the row count is not the index's stated number or the
    list names no source page."""
    from shared.contracts.session_date import ist_today   # the IST day (containers run on UTC), stdlib only
    key = str(key or "").strip().upper()
    try:
        entry = _index_lists(path).get(key)
    except OSError:
        return IndexList(key, (), reasons=("index list file unreadable",))
    except (ValueError, AttributeError) as exc:
        return IndexList(key, (), reasons=(f"index list file invalid: {exc}",))
    if not isinstance(entry, dict):
        return IndexList(key, (), reasons=("no list recorded for this index",))
    try:
        rows = tuple({**r, "symbol": str(r["symbol"]).strip().upper()} for r in entry["rows"])
        expected = int(entry["expected_count"])
        retrieved = date.fromisoformat(str(entry["retrieved_on"]))
        max_age = int(entry.get("max_age_days") or DEFAULT_MAX_AGE_DAYS)
        source_url, title = str(entry["source_url"]), str(entry["source_title"])
    except (KeyError, TypeError, ValueError) as exc:
        return IndexList(key, (), reasons=(f"list invalid: {type(exc).__name__}: {exc}",))
    if any(not r["symbol"] for r in rows) or len({r["symbol"] for r in rows}) != len(rows):
        return IndexList(key, (), reasons=("a company is repeated or has no symbol",))
    if len(rows) != expected:
        return IndexList(key, (), reasons=(f"expected {expected} companies, got {len(rows)}",))
    if not source_url.startswith("https://") or not title.strip():
        return IndexList(key, (), reasons=("the list names no source page",))
    age = ((today or ist_today()) - retrieved).days
    return IndexList(key, rows, index=str(entry.get("index") or ""), list_owner=str(entry.get("list_owner") or ""),
                     price_exchange=str(entry.get("price_exchange") or ""), expected_count=expected,
                     retrieved_on=retrieved, source_url=source_url, source_title=title, max_age_days=max_age,
                     status=STALE if age > max_age else FRESH,
                     reasons=(f"list read {age} days ago (limit {max_age}): it may have missed an index change",)
                     if age > max_age else ())
