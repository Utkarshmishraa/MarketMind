"""T-3449 (extends T-3238): real NSE F&O daily prices, 2016 onward, from NSE's daily F&O bhavcopy files into one
backtest store, so option research can stand on REAL_PRICES instead of MODELLED Black-Scholes premiums.

Primary source: NSE "All Reports - Derivatives" (https://www.nseindia.com/all-reports-derivatives), the daily F&O
bhavcopy in two layouts (``SOURCES`` below, with URL and retrieved date):

- LEGACY ``fo<DD><MON><YYYY>bhav.csv.zip`` (to 5 Jul 2024): INSTRUMENT, SYMBOL, EXPIRY_DT, STRIKE_PR, OPTION_TYP, OPEN,
  HIGH, LOW, CLOSE, SETTLE_PR, CONTRACTS, VAL_INLAKH, OPEN_INT, CHG_IN_OI, TIMESTAMP. No underlying price column.
- UDIFF ``BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip`` (from 8 Jul 2024): TradDt, FinInstrmTp (IDO / STO / IDF /
  STF), TckrSymb, XpryDt, StrkPric, OptnTp, OpnPric, HghPric, LwPric, ClsPric, UndrlygPric, SttlmPric, OpnIntrst,
  ChngInOpnIntrst, TtlTradgVol, NewBrdLotQty. Checked 13 Nov 2026 on a real NSE file in the owner's inbox
  (BhavCopy_NSE_FO_0_0_0_20251001_F_0000.csv): TtlTradgVol is the number of CONTRACTS (TtlTrfVal = (strike + premium)
  x lot x TtlTradgVol), OpnIntrst is in units (shares), like the legacy OPEN_INT.

``UNVERIFIED``: the legacy column names and the 8 Jul 2024 switch date are as NSE published them and as recalled; no
legacy file has been read yet. Check the first fetched legacy file before trusting a build (``load`` refuses a file
whose header is neither layout, so a wrong guess fails loudly, never silently).

The store (``<data root>/fo_eod/fo_eod.sqlite3``, ``SCHEMA``): one row per (trade date, symbol, instrument, expiry,
strike, option type); futures carry strike 0 and option type XX (NSE's own legacy code). A DEAD row (no contract
traded and no open interest: about half of a 2026 file, a listed strike nobody holds) is counted, not stored; the file
in the inbox keeps it. A file already loaded with the same bytes is skipped; a changed file replaces its day. The files are data: every symbol is checked against the
NSE symbol shape and nothing in them is run. Read-only on the inbox. Research only: no Kite, no order, no alert.

    python -m backtest.tools.fo_bhavcopy load  [--dir <inbox>] [--db <store>]
    python -m backtest.tools.fo_bhavcopy fetch --from 2016-01-01 --to 2026-11-12 [--dir <inbox>] [--pause 3]
    python -m backtest.tools.fo_bhavcopy nightly --session 2026-11-13 [--dir <inbox>]

``fetch`` (the lead runs it after market hours; no Kite, NSE public files): one request per session day, at least
``--pause`` seconds apart (default ``PAUSE_SECONDS``), a browser User-Agent, files already in the inbox skipped, a 404
recorded as "no file" (a holiday the calendar did not know), and it stops at the first refusal (HTTP 403 / 429) or after
``MAX_FAILURES`` errors in a row, so NSE is never hammered. In market hours (``market_hours``: the day's trading window by
shared.session, T-3604) it waits ``SESSION_PAUSE_SECONDS`` between files (owner 13 Nov 2026 allowed downloads in market hours;
nothing here touches Kite or the live stack). ``load`` with no bhavcopy file in the inbox exits 2 and creates no store (T-3604:
the night job ``fo_eod_load`` in config/batches.yaml runs it before ``research_rules``). T-3606: ``nightly`` (the after-close job
``fo_bhavcopy_fetch``, the chain's last step before chain_summary, never waiting for NSE) fetches the session's file into the
inbox at MM_FO_BHAVCOPY_INBOX, the only writer (jobs mounts it read-write); a file already there is never requested again nor
replaced. ``load`` only reads it (the night after).
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import re
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Callable, Iterable, NamedTuple

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
RETRIEVED = "2026-11-13"
SOURCES = {
    "page": {"title": "NSE All Reports - Derivatives (daily F&O bhavcopy)",
             "url": "https://www.nseindia.com/all-reports-derivatives", "retrieved": RETRIEVED},
    "UDIFF": {"title": "NSE UDiFF F&O bhavcopy, BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip (layout checked on a real "
                       "file of 1 Oct 2025)",
              "url": "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip",
              "retrieved": RETRIEVED},
    "LEGACY": {"title": "NSE legacy F&O bhavcopy, fo<DD><MON><YYYY>bhav.csv.zip (layout read on the real fo01FEB2018bhav.csv.zip, "
                        "14 Nov 2026, T-3524)",
               "url": "https://nsearchives.nseindia.com/content/historical/DERIVATIVES/{yyyy}/{mon}/fo{dd}{mon}{yyyy}bhav.csv.zip",
               "retrieved": RETRIEVED},
}
UNVERIFIED = ("legacy F&O bhavcopy column names read on fo01FEB2018bhav.csv.zip (14 Nov 2026); the UDiFF switch date "
              "(8 Jul 2024) matches the fetched archive (last legacy file 5 Jul 2024, first UDiFF file 8 Jul 2024) but no "
              "NSE circular for it was read")
UDIFF_FROM = date(2024, 7, 8)
FUTURE_TYPE = "XX"      # option type of a futures row (NSE's legacy code)
INSTRUMENTS = ("OPTIDX", "OPTSTK", "FUTIDX", "FUTSTK")
UDIFF_TYPES = {"IDO": "OPTIDX", "STO": "OPTSTK", "IDF": "FUTIDX", "STF": "FUTSTK"}
SYMBOL = re.compile(r"[A-Z0-9&-]{1,30}")
FORMATS = {
    "UDIFF": {"date": "TradDt", "instrument": "FinInstrmTp", "symbol": "TckrSymb", "expiry": "XpryDt",
              "strike": "StrkPric", "type": "OptnTp", "open": "OpnPric", "high": "HghPric", "low": "LwPric",
              "close": "ClsPric", "settle": "SttlmPric", "contracts": "TtlTradgVol", "oi": "OpnIntrst",
              "chg_oi": "ChngInOpnIntrst", "underlying": "UndrlygPric", "lot": "NewBrdLotQty"},
    "LEGACY": {"date": "TIMESTAMP", "instrument": "INSTRUMENT", "symbol": "SYMBOL", "expiry": "EXPIRY_DT",
               "strike": "STRIKE_PR", "type": "OPTION_TYP", "open": "OPEN", "high": "HIGH", "low": "LOW",
               "close": "CLOSE", "settle": "SETTLE_PR", "contracts": "CONTRACTS", "oi": "OPEN_INT",
               "chg_oi": "CHG_IN_OI", "underlying": None, "lot": None},
}
REQUIRED = ("date", "instrument", "symbol", "expiry", "strike", "type", "close", "contracts")
COLUMNS = ("trade_date", "symbol", "instrument", "expiry", "strike", "option_type", "open", "high", "low", "close",
           "settle", "contracts", "open_interest", "change_in_oi", "underlying", "lot_size", "source_format")
SCHEMA = """
CREATE TABLE IF NOT EXISTS fo_eod (
    trade_date TEXT NOT NULL, symbol TEXT NOT NULL, instrument TEXT NOT NULL, expiry TEXT NOT NULL,
    strike REAL NOT NULL, option_type TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, settle REAL, contracts INTEGER, open_interest INTEGER,
    change_in_oi INTEGER, underlying REAL, lot_size INTEGER, source_format TEXT NOT NULL,
    PRIMARY KEY (trade_date, symbol, instrument, expiry, strike, option_type)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS fo_eod_symbol ON fo_eod (symbol, trade_date);
CREATE TABLE IF NOT EXISTS fo_files (
    trade_date TEXT PRIMARY KEY, file TEXT NOT NULL, sha256 TEXT NOT NULL, source_format TEXT NOT NULL,
    rows INTEGER NOT NULL, skipped INTEGER NOT NULL, dead INTEGER NOT NULL, loaded_at TEXT NOT NULL);
"""
SESSION_PAUSE_SECONDS = 6.0     # UNCALIBRATED house value: half the request rate while the market is open
PAUSE_SECONDS = 3.0     # polite gap between two NSE requests
MAX_FAILURES = 5        # errors in a row before fetch stops
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


class ChainRow(NamedTuple):
    """One row of ``Store.chain``: a futures row (option_type XX, strike 0) or an option, with its expiry's future close."""
    expiry: str
    strike: float
    option_type: str
    close: float
    settle: float | None
    contracts: int
    open_interest: int | None
    future: float


class FutureBar(NamedTuple):
    """One futures contract's NSE day bar (``Store.future_bars``)."""
    open: float
    high: float
    low: float
    close: float


def dead(row: dict) -> bool:
    """No contract traded and no open interest: a listed contract with no information."""
    return not row.get("contracts") and not row.get("open_interest")


def read_rows(path: Path) -> list[dict]:
    """Rows of one bhavcopy file (.csv or a .zip holding one .csv), header-keyed. The one reader of NSE bhavcopy files
    (CM and F&O tools share it)."""
    path = Path(path)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
            text = zf.read(name).decode("utf-8-sig")
    else:
        text = path.read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def bhavcopy_files(folder: Path) -> list[Path]:
    """The bhavcopy files of a folder (.csv, .csv.zip, .zip), sorted by name."""
    folder = Path(folder)
    return sorted(p for p in folder.glob("*") if p.is_file() and p.name.lower().endswith((".csv", ".csv.zip", ".zip")))


def trade_day(text: str) -> date:
    """A bhavcopy date: UDiFF 2024-07-08 (or with a time), legacy 01-JAN-2016 / 28-Jan-2016."""
    text = str(text).strip()
    for fmt, part in (("%Y-%m-%d", text[:10]), ("%d-%b-%Y", text)):
        try:
            return datetime.strptime(part, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unreadable bhavcopy date {text!r}")


def number(value) -> float | None:
    """A bhavcopy number (thousands commas allowed); None for blank, text or NaN."""
    try:
        out = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def layout(rows: list[dict]) -> str:
    """UDIFF or LEGACY, told by the header; ValueError for anything else."""
    keys = {str(k).strip() for k in (rows[0] if rows else {}) if k}
    for name, cols in FORMATS.items():
        if {cols[k] for k in REQUIRED} <= keys:
            return name
    raise ValueError(f"not an NSE F&O bhavcopy (header {sorted(keys)[:8]}...)")


def _int(value) -> int | None:
    out = number(value)
    return None if out is None else int(round(out))


def normalise(rows: list[dict]) -> tuple[str, list[dict], int]:
    """(layout, store rows, rows skipped) of one day's file. Skipped: an instrument outside ``INSTRUMENTS``, a symbol
    that is not a plain NSE symbol, an option without CE / PE, or no close."""
    if not rows:
        return "UNKNOWN", [], 0
    fmt_name = layout(rows)
    fmt = FORMATS[fmt_name]
    out, skipped = [], 0
    for raw in rows:
        row = {str(k).strip(): (str(v).strip() if v is not None else "") for k, v in raw.items() if k}
        kind = row.get(fmt["instrument"], "").upper()
        kind = UDIFF_TYPES.get(kind, kind) if fmt_name == "UDIFF" else kind
        symbol = row.get(fmt["symbol"], "").upper()
        close = number(row.get(fmt["close"]))
        option = kind.startswith("OPT")
        side = row.get(fmt["type"], "").upper() if option else FUTURE_TYPE
        if kind not in INSTRUMENTS or not SYMBOL.fullmatch(symbol) or close is None or (option and side not in ("CE", "PE")):
            skipped += 1
            continue
        out.append({"trade_date": trade_day(row[fmt["date"]]).isoformat(), "symbol": symbol, "instrument": kind,
                    "expiry": trade_day(row[fmt["expiry"]]).isoformat(),
                    "strike": (number(row.get(fmt["strike"])) or 0.0) if option else 0.0, "option_type": side,
                    "open": number(row.get(fmt["open"])), "high": number(row.get(fmt["high"])),
                    "low": number(row.get(fmt["low"])), "close": close, "settle": number(row.get(fmt["settle"])),
                    "contracts": _int(row.get(fmt["contracts"])) or 0, "open_interest": _int(row.get(fmt["oi"])),
                    "change_in_oi": _int(row.get(fmt["chg_oi"])),
                    "underlying": number(row.get(fmt["underlying"])) if fmt["underlying"] else None,
                    "lot_size": _int(row.get(fmt["lot"])) if fmt["lot"] else None, "source_format": fmt_name})
    days = {r["trade_date"] for r in out}
    if len(days) > 1:
        raise ValueError(f"expected one trade date in a bhavcopy file, found {sorted(days)[:3]}")
    return fmt_name, out, skipped


class Store:
    """The F&O end-of-day store. Every connection through ``shared.observability.sqlite_pool`` (WAL + busy_timeout)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    def connect(self):
        from shared.observability.sqlite_pool import pooled_connection
        return pooled_connection(self.path)

    def load(self, path: Path) -> dict:
        """One file into the store: {file, trade_date, format, rows, skipped, dead, status LOADED / UNCHANGED / EMPTY}."""
        path = Path(path)
        digest = sha256(path.read_bytes()).hexdigest()
        with self.connect() as conn:   # T-3604: the nightly load re-reads the inbox; a file already in with the same bytes is not parsed again
            seen = conn.execute("SELECT trade_date, source_format, rows, skipped, dead FROM fo_files WHERE file = ? AND sha256 = ?",
                                (path.name, digest)).fetchone()
        if seen is not None:
            return {"file": path.name, "trade_date": seen[0], "format": seen[1], "rows": seen[2], "skipped": seen[3], "dead": seen[4],
                    "status": "UNCHANGED"}
        fmt, rows, skipped = normalise(read_rows(path))
        kept = [r for r in rows if not dead(r)]
        if not rows:
            return {"file": path.name, "trade_date": None, "format": fmt, "rows": 0, "skipped": skipped, "status": "EMPTY"}
        day = rows[0]["trade_date"]
        with self.connect() as conn:
            seen = conn.execute("SELECT sha256 FROM fo_files WHERE trade_date = ?", (day,)).fetchone()
            if seen is not None and seen[0] == digest:
                return {"file": path.name, "trade_date": day, "format": fmt, "rows": len(kept), "skipped": skipped,
                        "dead": len(rows) - len(kept), "status": "UNCHANGED"}
            conn.execute("DELETE FROM fo_eod WHERE trade_date = ?", (day,))
            conn.executemany(f"INSERT OR REPLACE INTO fo_eod ({', '.join(COLUMNS)}) VALUES "
                             f"({', '.join('?' for _ in COLUMNS)})", [tuple(r[c] for c in COLUMNS) for r in kept])
            conn.execute("INSERT OR REPLACE INTO fo_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (day, path.name, digest, fmt, len(kept), skipped, len(rows) - len(kept),
                          datetime.now(timezone.utc).isoformat(timespec="seconds")))
        return {"file": path.name, "trade_date": day, "format": fmt, "rows": len(kept), "skipped": skipped,
                "dead": len(rows) - len(kept), "status": "LOADED"}

    def day(self, trade_date: str, symbol: str | None = None) -> list[dict]:
        """Every row of a trade date (one symbol when named), as dicts."""
        sql, args = "SELECT * FROM fo_eod WHERE trade_date = ?", [trade_date]
        if symbol:
            sql, args = sql + " AND symbol = ?", args + [symbol]
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql + " ORDER BY symbol, expiry, option_type, strike", args)]

    def chain(self, symbol: str, before: str | None, band: float) -> dict[date, list[ChainRow]]:
        """T-3603: {trade date: [ChainRow]} of ``symbol`` on trade dates before ``before`` (the cut is in the query, so a later
        row is never read): every futures row (option type XX) and every option of an expiry that has a same-expiry future
        (monthly contracts), with a strike within ``band`` of that future's close. Weekly-only expiries are not in it."""
        sql = ("SELECT o.trade_date, o.expiry, o.strike, o.option_type, o.close, o.settle, o.contracts, o.open_interest, f.close "
               "FROM fo_eod o JOIN fo_eod f ON f.trade_date = o.trade_date AND f.symbol = o.symbol AND f.expiry = o.expiry "
               "AND f.option_type = ? WHERE o.symbol = ? AND o.trade_date < ? "
               "AND (o.option_type = ? OR (f.close > 0 AND abs(o.strike / f.close - 1) <= ?)) "
               "ORDER BY o.trade_date, o.expiry, o.option_type, o.strike")
        out: dict[date, list[ChainRow]] = {}
        with self.connect() as conn:
            for r in conn.execute(sql, (FUTURE_TYPE, symbol, before or "9999-99-99", FUTURE_TYPE, float(band))):
                out.setdefault(date.fromisoformat(r[0]), []).append(ChainRow(*r[1:]))
        return out

    def futures(self, symbol: str, before: str | None) -> dict[date, dict[str, float]]:
        """T-3454: {trade date: {expiry: future close}} of ``symbol``'s futures rows on trade dates before ``before`` (cut in the query)."""
        out: dict[date, dict[str, float]] = {}
        with self.connect() as conn:
            for d, expiry, close in conn.execute("SELECT trade_date, expiry, close FROM fo_eod WHERE symbol = ? AND option_type = ? "
                                                 "AND trade_date < ? ORDER BY trade_date, expiry", (symbol, FUTURE_TYPE, before or "9999-99-99")):
                out.setdefault(date.fromisoformat(d), {})[expiry] = float(close)
        return out

    def future_bars(self, symbol: str, before: str | None) -> dict[date, dict[date, "FutureBar"]]:
        """T-3454: {expiry: {trade date: FutureBar}} of ``symbol``'s futures contracts on trade dates before ``before`` (cut in the query):
        each contract's own NSE day bar. A row where no contract traded or a price is missing is no bar (never a stale close as a fill)."""
        out: dict[date, dict[date, FutureBar]] = {}
        with self.connect() as conn:
            for d, expiry, o, h, lo, c, n in conn.execute(
                    "SELECT trade_date, expiry, open, high, low, close, contracts FROM fo_eod WHERE symbol = ? AND option_type = ? "
                    "AND trade_date < ? ORDER BY expiry, trade_date", (symbol, FUTURE_TYPE, before or "9999-99-99")):
                if not n or not all(v and v > 0 for v in (o, h, lo, c)):
                    continue
                out.setdefault(date.fromisoformat(expiry), {})[date.fromisoformat(d)] = FutureBar(float(o), float(h), float(lo), float(c))
        return out

    def files(self, before: str | None) -> list[tuple[str, str, str]]:
        """(trade date, file sha256, layout) of every loaded file before ``before``: what a reader's input digest is built on."""
        with self.connect() as conn:
            return [tuple(r) for r in conn.execute("SELECT trade_date, sha256, source_format FROM fo_files WHERE trade_date < ? "
                                                   "ORDER BY trade_date", (before or "9999-99-99",))]

    def dates(self, first: str | None = None, last: str | None = None) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT trade_date FROM fo_files WHERE trade_date BETWEEN ? AND ? ORDER BY trade_date",
                                (first or "0000-00-00", last or "9999-99-99")).fetchall()
        return [r[0] for r in rows]


def load_folder(folder: Path, store: Store, *, progress=None) -> list[dict]:
    """Every bhavcopy file of the inbox into the store (CM files are refused by ``layout`` and reported, not loaded).
    Writes a start line and a rate-limited progress line (``shared.observability.progress``) to the jobs log."""
    from shared.observability.progress import Progress, count_words, size_words
    files = bhavcopy_files(folder)
    progress = progress or Progress("fo_eod load", len(files), unit="file", every_n=100)
    progress.start(f"store {store.path.name}")
    out, rows = [], 0

    def extras():
        size = store.path.stat().st_size if store.path.exists() else 0
        return [f"rows {count_words(rows)}", f"store {size_words(size)}"]

    for n, path in enumerate(files, 1):
        try:
            out.append(store.load(path))
        except (ValueError, KeyError, zipfile.BadZipFile, StopIteration) as exc:
            out.append({"file": path.name, "status": "REFUSED", "reason": str(exc) or type(exc).__name__})
        rows += out[-1].get("rows") or 0
        progress.step(n, out[-1].get("trade_date") or path.name, extras)
    refused = sum(1 for r in out if r["status"] == "REFUSED")
    progress.finish(f"{len(out):,} files, rows {count_words(rows)}" + (f", {refused} refused" if refused else ""))
    return out


# ── fetch (the lead, after market hours) ────────────────────────────────────────────────────────────────────────

def file_url(day: date) -> tuple[str, str]:
    """(file name, NSE URL) of a session day's F&O bhavcopy: LEGACY before ``UDIFF_FROM``, UDIFF from it."""
    if day >= UDIFF_FROM:
        ymd = day.strftime("%Y%m%d")
        return f"BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip", SOURCES["UDIFF"]["url"].format(ymd=ymd)
    mon = day.strftime("%b").upper()
    name = f"fo{day:%d}{mon}{day:%Y}bhav.csv.zip"
    return name, SOURCES["LEGACY"]["url"].format(yyyy=f"{day:%Y}", mon=mon, dd=f"{day:%d}")


def _http_get(url: str, timeout: float = 30.0) -> tuple[int, bytes]:
    """One GET (status, body). The only network call of this module."""
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*", "Referer": SOURCES["page"]["url"]})
    try:
        with urlopen(request, timeout=timeout) as response:   # noqa: S310 - fixed https NSE archive URL
            return response.status, response.read()
    except HTTPError as exc:
        return exc.code, b""


def market_hours(now: datetime, schedule=None) -> bool:
    """T-3604: ``now`` is inside the day's trading window (shared.session ``trading_window``: the earliest continuous open to the latest
    close or closing auction of the day's era). It was the change freeze (``change_freeze``), whose window ends come from the deploy's
    FREEZE_START / FREEZE_END: a checkout without deploy/ops.conf and without the env (a core-only copy, a container started by hand) has
    no anchors, so the freeze holds the WHOLE trading day and 19:30 IST read as in session. A day that may be a session but is not
    verified (UNKNOWN) uses its era's window; a special session with timings pending is held all day (slower, never faster)."""
    import shared.session
    sched = schedule or shared.session.load()
    ist = now.astimezone(shared.session.IST)
    day = ist.date()
    window = sched.trading_window(day)
    if window is None:
        state = sched.day_state(day)
        if state == shared.session.SPECIAL_PENDING:
            return True
        if state != shared.session.UNKNOWN or not sched.may_be_session(day):
            return False
        window = sched.trading_window(day, any_day=True)
        if window is None:
            return True
    return window[0] <= ist.time() < window[1]


def fetch(first: date, last: date, inbox: Path, *, get: Callable[[str], tuple[int, bytes]] = _http_get,
          pause: float = PAUSE_SECONDS, sleep: Callable[[float], None] = time.sleep,
          may_be_session: Callable[[date], bool] | None = None, now: datetime | None = None,
          name_url: Callable[[date], tuple[str, str]] | None = None, manifest: Path | None = None,
          max_missing_in_row: int | None = None) -> dict:
    """Download the missing files of [first, last] into ``inbox``, politely (see the module text). Refuses inside the
    change freeze it runs slower (SESSION_PAUSE_SECONDS). Returns counts and the days with no file. ``name_url`` (T-3806):
    the day's (file name, URL), default the F&O ``file_url`` (backtest.tools.cm_bhavcopy passes the CM one); ``manifest``:
    a JSON-lines file that receives one row per answer (a file: name, URL, retrieved instant, bytes, sha256, written
    before the file itself appears, so no file is ever without its row; a 404: NO_FILE; D-004). ``max_missing_in_row``:
    stop after that many 404s in a row on possible session days (a wrong URL pattern must not sweep the archive)."""
    import shared.session
    if market_hours(now or datetime.now(timezone.utc)):   # owner 13 Nov 2026: downloads allowed in market hours, just slower
        pause = max(pause, SESSION_PAUSE_SECONDS)
    may_be_session = may_be_session or shared.session.may_be_session
    name_url = name_url or file_url
    inbox.mkdir(parents=True, exist_ok=True)
    got, have, missing, failures, asked, misses = 0, 0, [], 0, False, 0
    day = first
    while day <= last:
        if may_be_session(day):
            name, url = name_url(day)
            if (inbox / name).is_file():
                have += 1
            else:
                if asked:
                    sleep(pause)
                asked = True
                try:
                    status, body = get(url)
                except OSError as exc:
                    status, body = -1, str(exc).encode()
                if status == 200 and body[:2] == b"PK":
                    written = (_write_new(inbox / name, body) if manifest is None
                               else _write_new_noted(inbox / name, body, manifest, url))
                    if written:
                        got += 1
                    else:
                        have += 1   # T-3606: a file that appeared meanwhile is kept, never overwritten
                    failures = misses = 0
                elif status == 404:
                    missing.append(day.isoformat())
                    failures, misses = 0, misses + 1
                    if manifest is not None:
                        _note(manifest, {"file": name, "url": url, "status": "NO_FILE",
                                         "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds")})
                    if max_missing_in_row and misses >= max_missing_in_row:
                        return {"status": "STOPPED", "reason": f"{misses} days in a row without a file (last {day}): check "
                                f"the URL pattern before running again", "fetched": got, "already": have,
                                "no_file": missing}
                elif status in (403, 429):
                    return {"status": "STOPPED", "reason": f"NSE refused ({status}) at {day}: wait, then run again",
                            "fetched": got, "already": have, "no_file": missing}
                else:
                    failures += 1
                    if failures >= MAX_FAILURES:
                        return {"status": "STOPPED", "reason": f"{failures} errors in a row (last {status}) at {day}",
                                "fetched": got, "already": have, "no_file": missing}
        day += timedelta(days=1)
    return {"status": "DONE", "fetched": got, "already": have, "no_file": missing}


def _note(manifest: Path, row: dict) -> None:
    """T-3806 (D-004): one JSON line appended to the inbox's provenance record, flushed to disk before it returns."""
    with open(manifest, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _write_new_noted(path: Path, body: bytes, manifest: Path, url: str) -> bool:
    """``_write_new`` with its provenance row (review S6): the body goes to a temporary file, the row is appended, and only
    then the file appears under its name (an exclusive link). A stop in between leaves a row without a file (the next run
    asks again and adds a row), never a file without its row. False when the file was there."""
    if path.exists():
        return False
    tmp = path.with_name(path.name + ".part")
    tmp.unlink(missing_ok=True)
    with open(tmp, "xb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        _note(manifest, {"file": path.name, "url": url, "status": "FETCHED",
                         "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "bytes": len(body), "sha256": sha256(body).hexdigest()})
        try:
            os.link(tmp, path)   # exclusive: never replaces a file that appeared meanwhile
        except FileExistsError:
            return False
        except OSError:   # review: a filesystem without hard links (an exFAT drive): an exclusive create instead
            return _write_new(path, body)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def _write_new(path: Path, body: bytes) -> bool:
    """T-3606: ``body`` into ``path`` only when no file of that name exists (exclusive create, so a file already in the inbox,
    loaded or not, is never replaced); a write that fails half-way leaves nothing behind. False when the file was there."""
    try:
        with open(path, "xb") as handle:
            try:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            except BaseException:
                handle.close()
                path.unlink(missing_ok=True)
                raise
    except FileExistsError:
        return False
    return True


# ── nightly (T-3606: the after-close job fo_bhavcopy_fetch, the chain's last step before chain_summary) ─────────────
# When NSE puts a session's UDiFF F&O file in its archive. NSE states no time; measured as the archive file's Last-Modified
# (HEAD of https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip, read 14 Nov 2026):
# 5 Nov 18:44, 6 Nov 18:54, 9 Nov 18:59, 11 Nov 18:56, 12 Nov 19:49, 13 Nov 19:50 IST (FO.close 15:40). UNCALIBRATED: six days.
PUBLISH_FROM = "FO.close+180m"    # no request for the day's file before this (18:40 on a regular day; earliest seen 18:44)
GAP_SESSIONS = 5                  # earlier verified sessions whose missing file the night fetches too (a missed night)


def nightly(session: date, inbox: Path, *, get: Callable[[str], tuple[int, bytes]] = _http_get,
            sleep: Callable[[float], None] = time.sleep, now: Callable[[], datetime] | None = None, schedule=None) -> dict:
    """The F&O bhavcopy of ``session`` and the missing files of up to ``GAP_SESSIONS`` earlier sessions into ``inbox``
    (``fetch``: polite pacing by ``market_hours``, one request per file, a file in the inbox never requested or replaced).
    It never waits for NSE: the night rest starts when the chain ends (deploy/docker/rest_cycle.py after chain_summary;
    deploy/ops.conf gives it no clock time), so the wait is capped at now: the day's file gets ONE request, none before
    ``PUBLISH_FROM``; not there = PENDING (exit 0) and the next night's earlier-sessions step fetches it (fo_eod_load loads
    it then; research reads development data, a day late is fine). Not a session = SKIPPED; a day shared.session cannot
    verify, or an NSE refusal, = FAILED with an ``incident`` line. Status FETCHED / ALREADY / PENDING / SKIPPED / FAILED."""
    import shared.session
    sched = schedule or shared.session.load()
    clock = now or shared.session.SYSTEM_CLOCK.now
    name, url = file_url(session)
    out = {"session": session.isoformat(), "file": name, "url": url, "label": "NSE public archive (no Kite)"}

    def failed(reason: str) -> dict:
        return {**out, "status": "FAILED", "incident": f"F&O bhavcopy {name} not fetched: {reason}"}

    state = sched.day_state(session)
    if state in (shared.session.WEEKEND, shared.session.HOLIDAY, shared.session.SPECIAL_PENDING):
        return {**out, "status": "SKIPPED", "reason": f"{session} is not a session ({state})"}
    if state != shared.session.OPEN:
        return failed(f"{session} is not a verified session ({state}): nothing fetched")
    start = shared.session.resolve_time(PUBLISH_FROM, session, sched)
    if start is None:
        return failed(f"no schedule era covers {session} ({PUBLISH_FROM})")
    start = datetime.combine(session, start, shared.session.IST)
    had = (inbox / name).is_file()
    first = session
    for _ in range(GAP_SESSIONS):
        first = shared.session.previous_session(first, schedule=sched)
    asked_today = clock() >= start          # before NSE publishes, the day's file is not asked for at all
    last = session if asked_today else session - timedelta(days=1)
    result = fetch(first, last, inbox, get=get, sleep=sleep, now=clock(),
                   may_be_session=lambda d: d == session or sched.is_trading_day(d) is True)
    got_today = not had and (inbox / name).is_file()
    out["earlier"] = {"fetched": result["fetched"] - got_today,
                      "no_file": [d for d in result["no_file"] if d != session.isoformat()]}
    if result["status"] != "DONE":
        return failed(result["reason"])
    if had or got_today:
        return {**out, "status": "ALREADY" if had else "FETCHED"}
    when = "NSE had not published it yet" if asked_today else f"not asked before {start:%H:%M} IST (NSE publishes after it)"
    return {**out, "status": "PENDING", "reason": f"{when}; the next night fetches it (earlier sessions)"}


def default_paths() -> tuple[Path, Path]:
    """(inbox, store): the repository's local-data/bhavcopy-inbox/fo and <data root>/fo_eod/fo_eod.sqlite3."""
    from backtest.core import MIA_ROOT, data_root, load_config
    inbox = Path(os.getenv("MM_FO_BHAVCOPY_INBOX", "").strip() or MIA_ROOT.parent / "local-data" / "bhavcopy-inbox" / "fo")
    root = data_root(load_config()) or MIA_ROOT.parent / "local-data"
    return inbox, Path(root) / "fo_eod" / "fo_eod.sqlite3"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    ld = sub.add_parser("load", help="load the inbox files into the store")
    ld.add_argument("--dir", default=None)
    ld.add_argument("--db", default=None)
    ft = sub.add_parser("fetch", help="download missing NSE F&O bhavcopy files (after market hours)")
    ft.add_argument("--from", dest="first", required=True)
    ft.add_argument("--to", dest="last", required=True)
    ft.add_argument("--dir", default=None)
    ft.add_argument("--pause", type=float, default=PAUSE_SECONDS)
    nt = sub.add_parser("nightly", help="T-3606: the session's file once NSE publishes it (the after-close job)")
    nt.add_argument("--session", required=True)
    nt.add_argument("--dir", default=None)
    args = parser.parse_args(argv)
    inbox, db = default_paths()
    inbox = Path(args.dir) if args.dir else inbox
    if args.cmd == "nightly":
        out = nightly(date.fromisoformat(args.session), inbox)
        print(json.dumps(out))
        if out["status"] == "FAILED":
            _log.warning("fo_bhavcopy_fetch_failed", extra={"log_event": "fo_bhavcopy_fetch_failed", "log_fields": out})
            print(f"INCIDENT: {out['incident']}", file=sys.stderr)
            return 1
        return 0
    if args.cmd == "fetch":
        out = fetch(date.fromisoformat(args.first), date.fromisoformat(args.last), inbox, pause=max(args.pause, 1.0))
        print(json.dumps(out))
        return 0 if out["status"] == "DONE" else 1
    if not bhavcopy_files(inbox):   # T-3604: no inbox (or an empty one) is a configuration error, never an empty store
        print(json.dumps({"files": 0, "status": "NO_INBOX", "reason": f"no bhavcopy file in {inbox} (MM_FO_BHAVCOPY_INBOX)"}))
        return 2
    results = load_folder(inbox, Store(Path(args.db) if args.db else db))
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(json.dumps({"files": len(results), "by_status": counts, "refused": [r for r in results if r["status"] == "REFUSED"],
                      "db": str(Path(args.db) if args.db else db)}))
    return 0 if results and not counts.get("REFUSED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
