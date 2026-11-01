"""Read-only catalogue and chart watch; never creates a strategy decision."""
import asyncio
import csv
import io
import math
import logging
import os
from datetime import date

from shared.contracts.kite_names import INDEX_EXCHANGE, INDEX_SPOT_NAMES
from ideas import clock as clk


def _tick(value):
    try:
        tick = float(value)
    except (TypeError, ValueError):
        return None
    return tick if math.isfinite(tick) and tick > 0 else None


OPTION_EXCHANGES = ('NFO', 'BFO')   # Kite F&O exchanges: NSE F&O (NFO) and BSE F&O (BFO)
# T-2439: the instrument lists the watch catalogue reads. BFO (SENSEX / BANKEX options) is optional: when its list cannot
# be read the NSE and NFO rows still answer (logged), so an NFO search never fails on BSE's list.
CATALOGUE_EXCHANGES = ('NSE', 'NFO', 'BFO')
OPTIONAL_EXCHANGES = frozenset({'BFO'})
BSE_INDEX_NAMES = frozenset(name for name, ex in INDEX_EXCHANGE.items() if ex == 'BSE')
_log = logging.getLogger(__name__)


def parse_instruments(text, today=None):
    today = today or clk.today()   # T-443: the IST session date (T-1388: of the process clock)
    rows = []
    for raw in csv.DictReader(io.StringIO(text)):
        try:
            token = int(raw['instrument_token'])
            if token <= 0:
                continue
            exchange = raw.get('exchange', '')
            segment = raw.get('segment', '')
            side = raw.get('instrument_type', '')
            expiry = raw.get('expiry', '')
            strike = float(raw.get('strike') or 0)
            option = exchange in OPTION_EXCHANGES
            if option:   # T-1256: BSE F&O (SENSEX/BANKEX) options keep their master exchange BFO, segment BFO-OPT
                if segment != f'{exchange}-OPT' or side not in {'CE', 'PE'}:
                    continue
                if date.fromisoformat(expiry) < today or not math.isfinite(strike) or strike <= 0:
                    continue
            elif exchange != 'NSE' or segment not in {'INDICES', 'NSE'}:
                continue
            rows.append({'instrument_token': token, 'provider_symbol': f"{exchange}:{raw['tradingsymbol']}",
                'display_name': raw.get('name') or raw['tradingsymbol'],
                'underlying': raw.get('name') or raw['tradingsymbol'],
                'symbol': raw['tradingsymbol'], 'exchange': exchange, 'segment': segment,
                'option_type': side if option else None, 'expiry': expiry or None,
                'strike': strike if option else None,
                'lot_size': int(raw.get('lot_size') or 1),
                # T-876: the instrument's own price tick (Kite instrument master); None when absent or not positive
                'tick_size': _tick(raw.get('tick_size'))})
        except (ValueError, KeyError, TypeError):
            continue
    return rows


def _catalogue_csv(instruments):
    """The Insight catalogue rows as the instrument-master CSV parse_instruments reads (T-876: tick_size kept)."""
    csv_rows = io.StringIO()
    fields = ('instrument_token', 'tradingsymbol', 'name', 'expiry', 'strike', 'lot_size',
              'instrument_type', 'segment', 'exchange', 'tick_size')
    writer = csv.DictWriter(csv_rows, fieldnames=fields, extrasaction='ignore')
    writer.writeheader(); writer.writerows(instruments)
    return csv_rows.getvalue()


class UnknownInstrument(ValueError):
    """No catalogue entry for the token (a caller error), as opposed to an unavailable/ambiguous catalogue."""


class WatchMarket:
    def __init__(self, manager):
        self.manager = manager
        self.rows = []
        self.loaded_at = 0
        self.lock = asyncio.Lock()

    async def catalogue(self):
        """The watch catalogue (Kite NSE + NFO + BFO lists through Insight; T-2439: BFO so SENSEX / BANKEX options are
        searchable), reloaded hourly.
        T-1679 (perf probe 24 Oct: catalogue 989-1327 ms): each hourly reload made its reader wait for both instrument
        lists (~3.5 MB NFO) and their parse. Kite publishes one list per IST day, so rows loaded today are answered at
        once past the hour while ONE background reload replaces them; rows from another day (or none) wait as before."""
        if self.rows and clk.monotonic() - self.loaded_at < 3600:
            return self.rows
        if self.rows and getattr(self, 'loaded_day', None) == clk.today():
            task = getattr(self, 'reload_task', None)
            if task is None or task.done():
                self.reload_task = asyncio.ensure_future(self._load())
                self.reload_task.add_done_callback(lambda t: t.cancelled() or t.exception())   # kept rows still answer
            return self.rows
        return await self._load()

    async def _load(self):
        from zoneinfo import ZoneInfo
        async with self.lock:
            if self.rows and clk.monotonic() - self.loaded_at < 3600:
                return self.rows
            rows = []
            from ideas.ideas import ports
            port = ports.catalogue()   # T-1390: a sandbox run's recorded catalogue; None = the live Insight request
            for exchange in CATALOGUE_EXCHANGES:
                try:
                    got = await self._instruments(port, exchange, clk.now(ZoneInfo('Asia/Kolkata')).date())
                    # BFO: the BSE index options only (SENSEX, BANKEX); a BSE stock option never joins an NSE stock's
                    # contracts (the ideas build their contracts by underlying name)
                    rows.extend([r for r in got if r.get('underlying') in BSE_INDEX_NAMES] if exchange == 'BFO' else got)
                except Exception as exc:   # noqa: BLE001 - only an optional list is skipped; NSE / NFO failures raise
                    if exchange not in OPTIONAL_EXCHANGES:
                        raise
                    _log.warning('watch_catalogue_optional_list_unavailable exchange=%s error=%s', exchange, type(exc).__name__)
            if not rows:
                raise ValueError('Kite returned no supported instruments')
            self.rows, self.loaded_at = rows, clk.monotonic()
            self.loaded_day, self.loaded_wall = clk.now(ZoneInfo('Asia/Kolkata')).date(), clk.epoch()
            return rows

    async def _instruments(self, port, exchange, today):
        """One exchange's parsed rows: from the installed catalogue port (a sandbox run's recording), else Insight."""
        if port is not None:
            return await asyncio.to_thread(parse_instruments, _catalogue_csv(await port.instruments(exchange)), today)
        import httpx
        try:
            response = await self.manager.client.get(
                f"{os.getenv('INSIGHT_DATA_BASE_URL', 'http://127.0.0.1:8004').rstrip('/')}/api/market/instruments/{exchange}")
        except httpx.HTTPError as exc:
            raise ValueError(f'Insight catalogue network failure ({type(exc).__name__})') from exc
        if response.status_code != 200:
            raise ValueError(f'Insight instrument catalogue unavailable ({response.status_code})')
        payload = response.json()
        if payload.get('provider') != 'KITE' or payload.get('exchange') != exchange:
            raise ValueError('Insight returned an invalid instrument catalogue')
        return await asyncio.to_thread(parse_instruments, _catalogue_csv(payload.get('instruments') or []), today)

    def snapshot(self):
        """T-229: the catalogue already in memory, without any Kite call. Rows count only on the IST day they were
        loaded (Kite publishes one instrument list per day); otherwise (None, None) and callers say UNVERIFIED."""
        from zoneinfo import ZoneInfo
        from datetime import datetime
        day = getattr(self, 'loaded_day', None)
        if not self.rows or day != clk.now(ZoneInfo('Asia/Kolkata')).date():
            return None, None
        return self.rows, datetime.fromtimestamp(self.loaded_wall, ZoneInfo('Asia/Kolkata')).isoformat()

    async def resolve(self, token):
        matches = [r for r in await self.catalogue() if r['instrument_token'] == token]
        if not matches:
            raise UnknownInstrument('Instrument not found in the current catalogue')   # FT-34: 404, not 503
        if len(matches) != 1:
            raise ValueError('Instrument must match exactly one current catalogue entry')
        return matches[0]


def related_instruments(selected, rows):
    """Explicit broker roots. Stocks show their own underlying and NIFTY benchmark."""
    root = selected['underlying']
    wanted = INDEX_SPOT_NAMES.get(root, root)   # T-905: the one index-name home (shared.contracts.kite_names)
    matches = [r for r in rows if r['exchange'] == 'NSE' and r['symbol'] == wanted]
    if selected['exchange'] == 'NSE':
        matches = [selected]
    # Never guess a sector/index mapping from partial symbol matches.
    benchmark = [r for r in rows if r['segment'] == 'INDICES' and r['symbol'] == 'NIFTY 50']
    result = []
    for row in matches + benchmark:
        if row['instrument_token'] not in {r['instrument_token'] for r in result}:
            result.append(row)
    return result
