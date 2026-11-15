"""T-1389 (Test a day 4/8): the replay implementations of the ideas engine's bars and quotes ports.

    from ideas import clock as clk
    from ideas.ideas import ports
    from backtest.sandbox.ports import RecordedBars, ReplayBars, ReplayQuotes

    bars = ReplayBars(RecordedBars(data_dir, session), names={token: "INFY", ...})
    quotes = ReplayQuotes(TapeReplay(tape_files), bars)
    with clk.use(sim_clock), ports.use(bars, quotes):
        ...  # the live IdeasService / monitor passes, on the recorded day

Data (read-only, the recorded day only; layouts of backtest.sandbox.day_snapshot):
* 1-minute bars per symbol name: ``<data>/minute_history/minute/<name>.json`` (stocks and indices) or
  ``<data>/universe/options_minute/<name>.json`` (option contracts), Kite candle JSON; else the signal engine's live
  bars ``<data>/market_minds/bars_1m/symbol=<name>/date=<d>/*.parquet``. Option bars served from options_minute were
  fetched from Kite history after the session (T-3252: session_options, signal_contracts): ``after_session`` names
  them and the run manifest says so. 5m / 15m are resampled from those 1m bars by
  the one resampler (ideas.bar_source.resample), so they are complete only when every minute in them closed.
* day bars: ``<data>/universe/day/<name>.json``;
* option quotes: the session's quote tape (quote_tape.TapeReplay over option_quotes.ndjson + desk_quotes.ndjson).

No look-ahead, by construction: every read takes ``t = ideas.clock.now()`` and returns only bars whose close is
at or before t (a forming bar is never returned: a recorded bar is final) and only the latest quote RECEIVED at or
before t whose own exchange timestamp is not after t. Nothing recorded -> DATA_GAP (ports.DataGap for bars; a
``(None, "DATA_GAP: ...")`` answer for a quote): never a fabricated, interpolated or carried-forward price. Every gap
is kept in ``gaps`` for the run report.

Honest data: a replayed quote keeps its recorded source (so the live liquidity gate judges it exactly as live judged
it, the backtest.tools.replay_gate precedent) and carries ``replay = {session, recorded_at}``; the ports are labelled
REPLAY, and the sandbox labels every output TEST / HISTORICAL REPLAY. No Kite, no network, no order."""
from __future__ import annotations

import bisect
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from ideas import bar_source
from ideas import clock as clk
from ideas.candles import Candle, parse_zerodha_candles
from ideas.ideas.ports import DATA_GAP, DataGap

LABEL = "REPLAY"
UTC = timezone.utc
MINUTES = {"1m": 1, "5m": 5, "15m": 15}
JSON_KINDS = {"minute": ("minute_history/minute", "universe/options_minute"), "day": ("universe/day",)}
PARQUET_1M = "market_minds/bars_1m"
AFTER_SESSION_FOLDER = "universe/options_minute"   # T-3252: option bars read from Kite history after the session
AFTER_SESSION_NOTE = ("option 1-minute bars of these contracts were fetched from Kite history after the session "
                      "(universe/options_minute, the after-close jobs), not recorded live")


def file_name(name: str) -> str:
    """The recorded file name of a symbol (backtest.core.file_name; the engine store's safe_symbol agrees)."""
    return name.replace(" ", "_").replace("/", "_")


class RecordedBars:
    """Reads one recorded session's bars per symbol name (each file once). ``minute(name)`` -> closed 1m candles of the
    session; ``day(name)`` -> the recorded day candles (every session in the file); [] when nothing is recorded."""

    LOOKBACK_DAYS = 30   # T-1390: the live passes read 21 days of 15m and 7 days of 5m bars; sessions before this one
    #                       closed before the clock, so serving them is no look-ahead (a LATER session never is)

    def __init__(self, data_dir: Path | str, session: date, lookback_days: int | None = None) -> None:
        self.root, self.session = Path(data_dir), session
        self.first = session - timedelta(days=self.LOOKBACK_DAYS if lookback_days is None else lookback_days)
        self._minute: dict[str, list[Candle]] = {}
        self._day: dict[str, list[list]] = {}
        self.after_session: set[str] = set()   # T-3252: contracts whose session bars were fetched after the close
        self._from: dict[tuple[str, str], str] = {}

    def _candles(self, kind: str, name: str) -> list[list]:
        for folder in JSON_KINDS[kind]:
            path = self.root / folder / f"{file_name(name)}.json"
            if path.is_file():
                try:
                    rows = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
                except (OSError, ValueError, AttributeError):
                    continue
                if rows:
                    self._from[(kind, name)] = folder
                    return rows
        return []

    def recorded_rows(self, name: str) -> list[list]:
        folder = self.root / PARQUET_1M / f"symbol={file_name(name)}" / f"date={self.session.isoformat()}"
        files = sorted(folder.glob("*.parquet")) if folder.is_dir() else []
        if not files:
            return []
        import pyarrow.parquet as pq   # the signal engine store's documented schema: ts_open (UTC), o, h, l, c, v
        rows = []
        for path in files:
            table = pq.read_table(path, columns=["ts_open", "o", "h", "l", "c", "v"]).to_pydict()
            rows += [[table["ts_open"][i].isoformat(), table["o"][i], table["h"][i], table["l"][i], table["c"][i],
                      table["v"][i]] for i in range(len(table["o"]))]
        return rows

    def minute(self, name: str) -> list[Candle]:
        if name not in self._minute:
            far = datetime.max.replace(tzinfo=UTC)   # parse every row as final; each read cuts at the clock

            def of_session(rows: list[list]) -> list[Candle]:
                return [c for c in parse_zerodha_candles(rows, "1m", 1, now=far)
                        if self.first <= c.open_time.astimezone(clk.IST).date() <= self.session]

            def has_session(candles: list[Candle]) -> bool:
                return any(c.open_time.astimezone(clk.IST).date() == self.session for c in candles)
            recorded = of_session(self._candles("minute", name))
            if not has_session(recorded):   # the JSON file lacks the session: the engine's live Parquet bars
                live = of_session(self.recorded_rows(name))
                if live:
                    recorded = [c for c in recorded if c.open_time.astimezone(clk.IST).date() < self.session] + live
            elif self._from.get(("minute", name)) == AFTER_SESSION_FOLDER:
                self.after_session.add(name)   # T-3252: Kite history read after the close, never a live recording
            recorded.sort(key=lambda c: c.open_time)
            self._minute[name] = recorded
        return self._minute[name]

    def day(self, name: str) -> list[list]:
        if name not in self._day:
            self._day[name] = self._candles("day", name)
        return self._day[name]


TICKS = "market_minds/ticks"
# T-2265: a contract is taped only while it is bar-leased (collector.collector._accept: _bar_symbol), and a lease
# end is not written to the tape. A silence of the contract's tape longer than this is read as the lease having ended
# and a new lease starting (live: service._on_bar_lease_end drops the runtime with its open minute, the next lease gets
# a fresh ContractRuntime whose first minute is dropped as partial and whose earlier minutes come from the back-fill).
# UNCALIBRATED: 29 Oct 2026 tape, 11 sampled contracts: longest in-lease silence 72 s, lease gaps 204-503 s. A shorter
# re-lease stays one segment (its two edge minutes may then differ from live).
LEASE_GAP_S = 180.0


def _lease_segments(ticks: list, gap_s: float = LEASE_GAP_S) -> list[list]:
    """The tape's ticks (seq order) split where the receive time jumps by more than ``gap_s``: one list per lease."""
    segments: list[list] = []
    for tick in ticks:
        if segments and (tick.ts_recv - segments[-1][-1].ts_recv).total_seconds() <= gap_s:
            segments[-1].append(tick)
        else:
            segments.append([tick])
    return segments


def _count(value):
    """A tick's integer count as the engine store holds it (int64 or null); the archive's pandas copy holds float/NaN."""
    return None if value is None or value != value else int(value)


def tape_minutes(data_dir: Path | str, session: date, name: str) -> dict | None:
    """T-1552 / T-1553 stage 3: the 1m bars the LIVE engine builds for a leased option contract, rebuilt from its
    recorded tick tape (``<data>/market_minds/ticks/symbol=<name>/date=<d>/*.parquet``) by the engine's own code
    (collector.leases.ContractRuntime: the FO-session BarBuilder; the minute the first tick was received is
    dropped as possibly partial). T-2265: each lease of the day (``_lease_segments``) gets its own runtime, as live;
    the minute a lease ended in is never a bar (live drops the open bar with the runtime). None when the session has
    no tape for ``name``. Returns ``{"bars": [Candle], "stream_from": datetime, "ticks": int, "partial_dropped": int,
    "token": int, "last_tick": datetime, "leases": [{"stream_from", "last_tick"}], "tape": [Tick]}`` (UTC;
    ``stream_from`` / ``last_tick`` of the first / last lease; ``tape`` the day's ticks in seq order, each with its
    ``last_trade_time`` (T-2275; None on a tape written before that column); every bar is final (the tape is the whole
    day). The bars never read ``last_trade_time``: they are built exactly as before."""
    folder = Path(data_dir) / TICKS / f"symbol={file_name(name)}" / f"date={session.isoformat()}"
    files = sorted(folder.glob("*.parquet")) if folder.is_dir() else []
    import pyarrow.parquet as pq   # the engine store's tick schema (collector/store.py _ticks_schema)
    tables = [pq.read_table(path) for path in files]
    if not tables:
        # T-3028: a day older than the collector's 5-session hot window is only in the compressed archive on D:
        # (backtest.tools.kite_archive ticks.parquet: the same columns plus the partition's symbol)
        from shared.contracts.archive_copy import day_folder
        archived = day_folder(session) / "ticks.parquet"
        if archived.is_file():
            table = pq.read_table(archived, filters=[("symbol", "=", file_name(name))])
            tables = [table] if table.num_rows else []
    if not tables:
        return None
    from collector.leases import ContractRuntime
    from collector.types import Tick
    rows = []
    for table in tables:
        t = table.to_pydict()
        traded = t.get("last_trade_time") or [None] * len(t["seq"])     # T-2275: absent in older part files
        rows += [(t["seq"][i], Tick(token=int(t["token"][i]), symbol=name, ts_exchange=t["ts_exchange"][i],
                                    ts_recv=t["ts_recv"][i], ltp=float(t["ltp"][i]), volume_cum=_count(t["volume_cum"][i]),
                                    ltq=_count(t["ltq"][i]), prev_close=t["prev_close"][i], last_trade_time=traded[i]))
                 for i in range(len(t["seq"]))]
    if not rows:
        return None
    rows.sort(key=lambda r: r[0])
    tape = [tick for _, tick in rows]
    segments = _lease_segments(tape)
    bars, leases, partial = [], [], 0
    for n, segment in enumerate(segments):
        first = segment[0]
        runtime = ContractRuntime(first.token, name, "C", first.ts_recv.timestamp(), 2.0, 1, backfill=False)
        for tick in segment:
            runtime.on_tick(tick)
        if n == len(segments) - 1:   # the day's last lease: every minute closed (the caller cuts the last tick's)
            runtime.flush(datetime.max.replace(tzinfo=UTC) - timedelta(days=2))
        partial += runtime.partial_dropped
        bars += [Candle(b.ts_open.astimezone(UTC), b.ts_open.astimezone(UTC) + timedelta(minutes=1), b.o, b.h, b.l,
                        b.c, int(b.v), True, "1m") for b in runtime.stack.series("1m")]
        leases.append({"stream_from": runtime.stream_from.astimezone(UTC),
                       "last_tick": max(t.ts_recv for t in segment).astimezone(UTC)})
    return {"bars": bars, "stream_from": leases[0]["stream_from"], "ticks": len(rows), "partial_dropped": partial,
            "token": segments[0][0].token, "last_tick": leases[-1]["last_tick"], "leases": leases, "tape": tape}


class TapeOptionBars(RecordedBars):
    """``RecordedBars`` with option contracts' session bars as the stream path builds them (arm B of the stage-3
    comparison, backtest/tools/stage3_compare.py): Kite-history bars before the contract's tape starts (what the
    lease back-fill reads), the tape-built bars from ``stream_from`` on (no Kite bar after it: a minute the stream did
    not build is missing, as it would be live). A contract without a tape keeps its Kite-history bars (live: never
    leased, so read from history). ``contracts``: the option names (the day's NFO master); stocks / indices unchanged."""

    def __init__(self, data_dir: Path | str, session: date, contracts: set[str], lookback_days: int | None = None) -> None:
        super().__init__(data_dir, session, lookback_days)
        self.contracts = set(contracts)
        self.stream: dict[str, dict] = {}

    def minute(self, name: str) -> list[Candle]:
        if name in self._minute or name not in self.contracts:
            return super().minute(name)
        recorded = super().minute(name)
        tape = tape_minutes(self.root, self.session, name)
        if tape is not None:
            cut = tape["stream_from"]
            # Kite history outside the leases (before the first one; T-2265: between two, where live had no lease)
            inside = [(lease["stream_from"], lease["last_tick"]) for lease in tape["leases"]]
            kept = [c for c in recorded if not any(lo <= c.open_time <= hi for lo, hi in inside)]
            self.stream[name] = {"stream_from": cut.isoformat(), "ticks": tape["ticks"], "history_bars": len(kept),
                                 "stream_bars": len(tape["bars"]), "partial_dropped": tape["partial_dropped"]}
            self._minute[name] = sorted(kept + [c for c in tape["bars"] if c.open_time >= cut],
                                        key=lambda c: c.open_time)
        return self._minute[name]


class ReplayBars:
    """BarsPort on recorded bars. ``names`` maps the engine's instrument tokens to recorded symbol names (the day's
    instrument catalogue)."""
    label = LABEL

    def __init__(self, recorded: RecordedBars, names: dict[int, str]) -> None:
        self.recorded, self.names = recorded, {int(k): v for k, v in names.items()}
        self.tokens = {v: k for k, v in self.names.items()}
        self.gaps: dict[str, str] = {}
        self._open_times: dict[str, list[datetime]] = {}

    def _gap(self, key: str, detail: str) -> DataGap:
        self.gaps.setdefault(key, detail)
        return DataGap(detail)

    def _opens(self, name: str) -> list[datetime]:
        if name not in self._open_times:
            self._open_times[name] = [c.open_time for c in self.recorded.minute(name)]
        return self._open_times[name]

    def minute_window(self, name: str, start: datetime, now: datetime) -> list[Candle]:
        """The recorded 1m candles opening at or after ``start`` that closed at or before ``now`` (bisected: a pass
        asks only for the bars since its cached ones, so it never re-reads the whole lookback)."""
        minute, opens = self.recorded.minute(name), self._opens(name)
        lo = bisect.bisect_left(opens, start)
        hi = bisect.bisect_right(opens, now)
        return [c for c in minute[lo:hi] if c.close_time <= now]

    def minute_closed(self, name: str, now: datetime) -> list[Candle]:
        """The recorded 1m candles that closed at or before ``now``."""
        return self.minute_window(name, datetime.min.replace(tzinfo=UTC), now)

    async def candles(self, token: int, interval: str, start: datetime, end: datetime) -> list[Candle]:
        now = clk.now()
        name = self.names.get(int(token))
        if name is None:
            raise self._gap(f"token:{token}", f"instrument token {token} is not in the day's catalogue")
        if interval == "day":
            rows = self.recorded.day(name)
            if not rows:
                raise self._gap(f"day:{name}", f"no recorded day bars for {name}")
            out = [c for c in parse_zerodha_candles(rows, "day", 1440, now=now) if c.is_closed]
        elif interval in MINUTES:
            minute = self.recorded.minute(name)
            if not minute:
                raise self._gap(f"1m:{name}", f"no recorded 1-minute bars for {name} on {self.recorded.session}")
            # closed buckets only, none after the clock; from the bucket holding ``start`` (a whole bucket)
            first = bar_source.bucket_open(start, MINUTES[interval]) if interval != "1m" else start
            out = bar_source.resample(self.minute_window(name, first, now), interval, through=now)
        else:
            raise self._gap(f"{interval}:{name}", f"interval {interval!r} is not replayed")
        # T-3141: a recorded index day holds its future's volume; a Test-a-day run reads it as live ideas do
        return bar_source.without_index_volume(token, [c for c in out if start <= c.open_time <= end and c.close_time <= now])


class ReplayQuotes:
    """QuotesPort on the recorded quote tape (option quotes) and the recorded 1m bars (the equity / index screen)."""
    label = LABEL

    def __init__(self, tape, bars: ReplayBars | None = None) -> None:
        self.tape, self.bars = tape, bars
        self.gaps: dict[str, str] = {}

    def _gap(self, symbol: str, detail: str) -> tuple[None, str]:
        self.gaps.setdefault(symbol, detail)
        return None, f"{DATA_GAP}: {detail}"

    async def option_quotes(self, symbols: list[str], contracts: dict[str, dict]) -> dict:
        now = clk.now()
        out: dict = {}
        known = set(self.tape.symbols) if self.tape is not None else set()
        for symbol in symbols:
            if symbol not in known:
                out[symbol] = self._gap(symbol, f"{symbol} was never quoted on the recorded tape")
                continue
            quote = self.tape.quote_at(symbol, now, relabel=False)
            if quote is None:
                out[symbol] = self._gap(symbol, f"no recorded quote for {symbol} at or before {now.isoformat()}")
                continue
            try:
                stamped = datetime.fromisoformat(str(quote.get("timestamp")).replace("Z", "+00:00"))
            except ValueError:
                stamped = None
            if stamped is not None and stamped.tzinfo is not None and stamped > now:
                out[symbol] = self._gap(symbol, f"the recorded quote of {symbol} is stamped after the replay clock")
                continue
            out[symbol] = (quote, None)
        return out

    async def batch_quotes(self, names: list[str]) -> list[dict]:
        """The equity / index screen: the close of the last recorded 1m bar closed at or before the clock (the newest
        price the recorded day holds at that instant); a name with none is left out."""
        if self.bars is None:
            return []
        now, rows = clk.now(), []
        session_open = datetime.combine(self.bars.recorded.session, datetime.min.time(), clk.IST)
        for kite_name in names:
            name = kite_name.split(":", 1)[-1]
            closed = self.bars.minute_window(name, session_open, now)   # the session's own bars, never yesterday's
            if closed:
                rows.append({"symbol": name, "last_price": closed[-1].close, "source": LABEL,
                             "as_of": closed[-1].close_time.isoformat()})
            else:
                self.gaps.setdefault(kite_name, f"no recorded 1-minute bar of {name} closed by {now.isoformat()}")
        return rows


HEADER_BYTES = 4096
_HEADER = re.compile(r'"(symbol|kind|instrument_token)"\s*:\s*("(?:[^"\\]|\\.)*"|\d+)')
NFO_SNAPSHOTS = "catalogue/snapshots"
NFO_LATEST = "catalogue/nfo_options.json"


def _header(path: Path) -> dict:
    """symbol / kind / instrument_token of a recorded Kite candle file, from its first bytes (the header comes before
    the candles; the minute files hold weeks of bars, so they are never parsed whole for this)."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            head = handle.read(HEADER_BYTES)
    except OSError:
        return {}
    out = {}
    for key, raw in _HEADER.findall(head.split('"candles"', 1)[0]):
        out.setdefault(key, json.loads(raw))
    return out


class ReplayCatalogue:
    """CataloguePort (T-1390) on what the recorded day holds, never the Insight / Kite instrument endpoint.

    * NSE: one row per recorded stock / index file (minute_history/minute, universe/day), with the instrument token
      stamped in the file header (the token the bars were fetched with);
    * NFO: the day's option master as the nightly catalogue snapshot recorded it (catalogue/snapshots/
      nfo_options_<UTC stamp>.json, the newest fetched on the session's IST day, else the newest before it);
    * BFO (T-3553): the day's BSE option master the same way (bfo_options_<UTC stamp>.json; no undated fallback).
    ``names()`` is the token -> recorded name map of the replay bars. What the record lacks is kept in ``gaps``
    (no option master for the day; the snapshot carries no tick size, so the engine's own 0.05 fallback applies)."""
    label = LABEL

    def __init__(self, data_dir: Path | str, session: date) -> None:
        self.root, self.session = Path(data_dir), session
        self.gaps: dict[str, str] = {}
        self.source: dict = {}
        self._nse: list[dict] | None = None
        self._nfo: list[dict] | None = None
        self._bfo: list[dict] | None = None

    def nse(self) -> list[dict]:
        if self._nse is None:
            rows: dict[int, dict] = {}
            for folder in ("minute_history/minute", "universe/day"):
                base = self.root / folder
                for path in sorted(base.glob("*.json")) if base.is_dir() else []:
                    head = _header(path)
                    token, symbol = head.get("instrument_token"), head.get("symbol")
                    if not isinstance(token, int) or token <= 0 or not symbol or token in rows:
                        continue
                    index = head.get("kind") == "INDEX" or str(symbol).startswith("NIFTY ") or symbol == "INDIA VIX"
                    rows[token] = {"instrument_token": token, "tradingsymbol": symbol, "name": symbol,
                                   "expiry": "", "strike": 0, "lot_size": 1, "instrument_type": "EQ",
                                   "segment": "INDICES" if index else "NSE", "exchange": "NSE", "tick_size": ""}
            self._nse = sorted(rows.values(), key=lambda r: (r["tradingsymbol"], r["instrument_token"]))
            self.source["NSE"] = {"rows": len(self._nse), "from": "recorded bar file headers"}
            if not self._nse:
                self.gaps["catalogue:NSE"] = "no recorded stock or index bar file names an instrument token"
        return self._nse

    def _snapshot_file(self, name: str) -> Path | None:
        best = None
        for path in sorted((self.root / NFO_SNAPSHOTS).glob(f"{name}_*.json")):
            stamp = path.stem.rsplit("_", 1)[-1]
            try:
                fetched = datetime.strptime(stamp[:15], "%Y%m%dT%H%M%S").replace(tzinfo=UTC).astimezone(clk.IST)
            except ValueError:
                continue
            if fetched.date() <= self.session:
                best = path   # sorted by stamp: the newest on or before the session day wins
        if best is None and name == "nfo_options" and (self.root / NFO_LATEST).is_file():
            best = self.root / NFO_LATEST
        return best

    def _options(self, exchange: str) -> list[dict]:
        """One exchange's option master of the day (NFO: nfo_options_*, BFO: bfo_options_*, T-3553)."""
        path, rows = self._snapshot_file(f"{exchange.lower()}_options"), []
        payload = {}
        if path is not None:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload = {}
        fetched = str(payload.get("fetched_at") or "")
        for r in payload.get("rows") or []:
            rows.append({"instrument_token": r.get("instrument_token"), "tradingsymbol": r.get("tradingsymbol"),
                         "name": r.get("name"), "expiry": r.get("expiry"), "strike": r.get("strike"),
                         "lot_size": r.get("lot_size"), "instrument_type": r.get("option_type"),
                         "segment": f"{exchange}-OPT", "exchange": exchange, "tick_size": r.get("tick_size") or ""})
        self.source[exchange] = {"rows": len(rows), "file": path.relative_to(self.root).as_posix() if path else None,
                                 "fetched_at": fetched or None}
        if not rows:
            self.gaps[f"catalogue:{exchange}"] = f"no recorded {exchange} option master on or before {self.session}"
        elif fetched[:10] and fetched[:10] != self.session.isoformat():
            self.gaps[f"catalogue:{exchange}:date"] = f"{exchange} option master fetched {fetched}, not on {self.session}"
        if rows and not any(r["tick_size"] for r in rows):
            self.gaps[f"catalogue:{exchange}:tick_size"] = ("the recorded option master has no tick sizes: the engine's "
                                                            "0.05 fallback applies (live read Kite's)")
        return rows

    def nfo(self) -> list[dict]:
        if self._nfo is None:
            self._nfo = self._options("NFO")
        return self._nfo

    def bfo(self) -> list[dict]:
        """T-3553: the day's BSE option master (SENSEX, BANKEX, SENSEX50) as the after-close catalogue job recorded it
        from market-data's cached BFO list (catalogue/snapshots/bfo_options_<UTC stamp>.json)."""
        if self._bfo is None:
            self._bfo = self._options("BFO")
        return self._bfo

    async def instruments(self, exchange: str) -> list[dict]:
        return {"NSE": self.nse, "NFO": self.nfo, "BFO": self.bfo}.get(exchange, list)()

    def names(self) -> dict[int, str]:
        """{instrument token: recorded name} for the replay bars (stocks / indices, then option contracts)."""
        out = {r["instrument_token"]: r["tradingsymbol"] for r in self.nse()}
        for r in self.nfo():
            if isinstance(r["instrument_token"], int):
                out.setdefault(r["instrument_token"], r["tradingsymbol"])
        return out
