"""T-1389 (Test a day 4/8): the replay implementations of the ideas engine's bars and quotes ports.

    from orchestrator import clock as clk
    from orchestrator.ideas import ports
    from replay_lab.sandbox.ports import RecordedBars, ReplayBars, ReplayQuotes

    bars = ReplayBars(RecordedBars(data_dir, session), names={token: "INFY", ...})
    quotes = ReplayQuotes(TapeReplay(tape_files), bars)
    with clk.use(sim_clock), ports.use(bars, quotes):
        ...  # the live IdeasService / monitor passes, on the recorded day

Data (read-only, the recorded day only; layouts of replay_lab.sandbox.day_snapshot):
* 1-minute bars per symbol name: ``<data>/minute_history/minute/<name>.json`` (stocks and indices) or
  ``<data>/universe/options_minute/<name>.json`` (option contracts), Kite candle JSON; else the signal engine's live
  bars ``<data>/market_minds/bars_1m/symbol=<name>/date=<d>/*.parquet``. 5m / 15m are resampled from those 1m bars by
  the one resampler (orchestrator.bar_source.resample), so they are complete only when every minute in them closed.
* day bars: ``<data>/universe/day/<name>.json``;
* option quotes: the session's quote tape (quote_tape.TapeReplay over option_quotes.ndjson + desk_quotes.ndjson).

No look-ahead, by construction: every read takes ``t = orchestrator.clock.now()`` and returns only bars whose close is
at or before t (a forming bar is never returned: a recorded bar is final) and only the latest quote RECEIVED at or
before t whose own exchange timestamp is not after t. Nothing recorded -> DATA_GAP (ports.DataGap for bars; a
``(None, "DATA_GAP: ...")`` answer for a quote): never a fabricated, interpolated or carried-forward price. Every gap
is kept in ``gaps`` for the run report.

Honest data: a replayed quote keeps its recorded source (so the live liquidity gate judges it exactly as live judged
it, the replay_lab.tools.replay_gate precedent) and carries ``replay = {session, recorded_at}``; the ports are labelled
REPLAY, and the sandbox labels every output TEST / HISTORICAL REPLAY. No Kite, no network, no order."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

from orchestrator import bar_source
from orchestrator import clock as clk
from orchestrator.candles import Candle, parse_zerodha_candles
from orchestrator.ideas.ports import DATA_GAP, DataGap

LABEL = "REPLAY"
UTC = timezone.utc
MINUTES = {"1m": 1, "5m": 5, "15m": 15}
JSON_KINDS = {"minute": ("minute_history/minute", "universe/options_minute"), "day": ("universe/day",)}
PARQUET_1M = "market_minds/bars_1m"


def file_name(name: str) -> str:
    """The recorded file name of a symbol (replay_lab.backtest.file_name; the engine store's safe_symbol agrees)."""
    return name.replace(" ", "_").replace("/", "_")


class RecordedBars:
    """Reads one recorded session's bars per symbol name (each file once). ``minute(name)`` -> closed 1m candles of the
    session; ``day(name)`` -> the recorded day candles (every session in the file); [] when nothing is recorded."""

    def __init__(self, data_dir: Path | str, session: date) -> None:
        self.root, self.session = Path(data_dir), session
        self._minute: dict[str, list[Candle]] = {}
        self._day: dict[str, list[list]] = {}

    def _candles(self, kind: str, name: str) -> list[list]:
        for folder in JSON_KINDS[kind]:
            path = self.root / folder / f"{file_name(name)}.json"
            if path.is_file():
                try:
                    rows = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
                except (OSError, ValueError, AttributeError):
                    continue
                if rows:
                    return rows
        return []

    def _parquet(self, name: str) -> list[list]:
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
                        if c.open_time.astimezone(clk.IST).date() == self.session]
            self._minute[name] = of_session(self._candles("minute", name)) or of_session(self._parquet(name))
        return self._minute[name]

    def day(self, name: str) -> list[list]:
        if name not in self._day:
            self._day[name] = self._candles("day", name)
        return self._day[name]


class ReplayBars:
    """BarsPort on recorded bars. ``names`` maps the engine's instrument tokens to recorded symbol names (the day's
    instrument catalogue)."""
    label = LABEL

    def __init__(self, recorded: RecordedBars, names: dict[int, str]) -> None:
        self.recorded, self.names = recorded, {int(k): v for k, v in names.items()}
        self.tokens = {v: k for k, v in self.names.items()}
        self.gaps: dict[str, str] = {}

    def _gap(self, key: str, detail: str) -> DataGap:
        self.gaps.setdefault(key, detail)
        return DataGap(detail)

    def minute_closed(self, name: str, now: datetime) -> list[Candle]:
        """The recorded session's 1m candles that closed at or before ``now``."""
        return [c for c in self.recorded.minute(name) if c.close_time <= now]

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
            out = bar_source.resample(minute, interval, through=now)   # closed buckets only, none after the clock
        else:
            raise self._gap(f"{interval}:{name}", f"interval {interval!r} is not replayed")
        return [c for c in out if start <= c.open_time <= end and c.close_time <= now]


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
        for kite_name in names:
            name = kite_name.split(":", 1)[-1]
            closed = self.bars.minute_closed(name, now)
            if closed:
                rows.append({"symbol": name, "last_price": closed[-1].close, "source": LABEL,
                             "as_of": closed[-1].close_time.isoformat()})
            else:
                self.gaps.setdefault(kite_name, f"no recorded 1-minute bar of {name} closed by {now.isoformat()}")
        return rows
