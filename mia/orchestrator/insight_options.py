"""Validate Insight option evidence (OI, volume, premium, bid/ask) without fabricating time, expiry, ATM rows or quotes.

T-126: the same rules apply to every underlying (NIFTY, BANKNIFTY, stock options). When Kite contract facts are
supplied (orchestrator.instruments.ContractFacts or its to_dict()), the chain must also match Kite: same symbol,
the Kite expiry (nearest unless `expected_expiry` is given), a strike on the Kite strike grid, agreeing lot
size / strike step if the payload states them, and every strike ATM±`atm_window` present with both sides.
"""
from datetime import date, datetime, timezone
import math
import re
from collections.abc import Mapping
from zoneinfo import ZoneInfo

_SYMBOL = re.compile(r'^[A-Z0-9][A-Z0-9&_-]{0,29}$')


def _facts_dict(contract_facts):
    if contract_facts is None:
        return None
    facts = contract_facts.to_dict() if hasattr(contract_facts, 'to_dict') else contract_facts
    if not isinstance(facts, Mapping):
        raise ValueError('Kite contract facts are invalid')
    return facts


def _real(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _same(a, b):
    return _real(a) and _real(b) and abs(float(a) - float(b)) < 1e-6


def option_metrics(payload, strike, side, *, symbol='NIFTY', now=None, freshness_seconds=60,
                   contract_facts=None, expected_expiry=None, atm_window=0):
    now = now or datetime.now(timezone.utc)
    if not isinstance(symbol, str) or not _SYMBOL.match(symbol):
        raise ValueError('Requested option symbol is invalid')
    if not isinstance(payload, Mapping) or payload.get('symbol') != symbol:
        raise ValueError(f'Insight option symbol does not match {symbol}')
    if isinstance(atm_window, bool) or not isinstance(atm_window, int) or atm_window < 0:
        raise ValueError('ATM window must be a non-negative integer')
    facts = _facts_dict(contract_facts)
    if facts is not None and str(facts.get('symbol', '')).upper() != symbol:
        raise ValueError(f'Kite contract facts are not for {symbol}')
    if facts is not None:
        kite_step = facts.get('strike_step')
        if not _real(kite_step) or kite_step <= 0:
            raise ValueError('Kite contract facts have no valid strike step')
        if not _real(strike) or not _same(round(strike / kite_step) * kite_step, strike):
            raise ValueError('Requested strike is not on the Kite strike grid')
    if payload.get('source') not in {'NSE_LIVE', 'FYERS_LIVE', 'KITE_LIVE'}:  # KITE_LIVE: T-143 data service
        raise ValueError('Insight option source is not a supported live feed')
    observed = payload.get('timestamp') or payload.get('observed_at')
    try:
        stamp = datetime.fromisoformat(observed.replace('Z', '+00:00'))
        if stamp.tzinfo is None or not -5 <= (now - stamp).total_seconds() <= freshness_seconds:
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        raise ValueError('Insight option observation timestamp is missing, stale or invalid') from None
    rows = payload.get('strikes') or payload.get('chain')
    if not isinstance(rows, list):
        raise ValueError('Insight option response has no strike rows')
    matches = [row for row in rows if isinstance(row, Mapping) and row.get('strikePrice') == strike
               and not isinstance(row.get('strikePrice'), bool)]
    if len(matches) != 1:
        raise ValueError('Insight option ATM must match exactly one requested strike')
    row = matches[0]
    try:
        expiry = date.fromisoformat(row.get('expiryDate') or payload.get('expiry'))
        if expiry < now.astimezone(ZoneInfo('Asia/Kolkata')).date():
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError('Insight option expiry must be a real unexpired date') from None
    values = row.get(side)
    if side not in {'CE', 'PE'} or not isinstance(values, Mapping):
        raise ValueError('Insight option side is missing')
    if 'strikePrice' in values and (isinstance(values['strikePrice'], bool) or values['strikePrice'] != strike):
        raise ValueError('Insight option side strike does not match requested ATM')
    for identifier in (payload.get('expiry'), values.get('expiryDate')):
        if identifier is not None:
            try:
                if date.fromisoformat(identifier) != expiry:
                    raise ValueError
            except (ValueError, TypeError):
                raise ValueError('Insight option expiry identifiers do not agree') from None
    if expected_expiry is not None:
        try:
            if date.fromisoformat(str(expected_expiry)) != expiry:
                raise ValueError
        except ValueError:
            raise ValueError('Insight option expiry is not the expected contract expiry') from None

    step = None
    if facts is not None:
        try:
            kite_expiries = {date.fromisoformat(e) for e in facts.get('expiries') or []}
            kite_nearest = date.fromisoformat(facts.get('nearest_expiry'))
        except (TypeError, ValueError):
            raise ValueError('Kite contract facts have no valid expiries') from None
        if expiry not in kite_expiries or (expected_expiry is None and expiry != kite_nearest):
            raise ValueError('Insight option expiry does not match the Kite contract expiry')
        step = facts['strike_step']
        for key in ('strike_step', 'lot_size'):
            stated, kite = payload.get(key), facts.get(key)
            if stated is not None and (isinstance(kite, list) or not _same(stated, kite)):
                raise ValueError(f'Insight option {key} disagrees with Kite contract facts')
    if atm_window:
        step = step if step is not None else payload.get('strike_step')
        if not _real(step) or step <= 0:
            raise ValueError('Strike step is unknown, cannot verify the ATM window')
        for offset in range(-atm_window, atm_window + 1):
            wanted = strike + offset * step
            found = [r for r in rows if isinstance(r, Mapping) and _same(r.get('strikePrice'), wanted)]
            if len(found) != 1 or not all(isinstance(found[0].get(s), Mapping) for s in ('CE', 'PE')):
                raise ValueError(f'Insight option chain is missing strike {wanted:g} in ATM±{atm_window}')
            if found[0].get('expiryDate') not in (None, expiry.isoformat()):
                raise ValueError('Insight option ATM window mixes expiries')

    def number(*keys):
        value = next((values[k] for k in keys if values.get(k) is not None), None)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError('Insight option OI and volume must be finite nonnegative numbers')
        return value

    def quote(*keys):
        # Premium and bid/ask are optional evidence: None (never 0 or a guess) when absent or invalid,
        # so the risk engine blocks with OPTION_PREMIUM_UNAVAILABLE / OPTION_SPREAD_UNAVAILABLE.
        value = next((values[k] for k in keys if values.get(k) is not None), None)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            return None
        return float(value)

    premium = quote('lastPrice', 'ltp')
    bid, ask = quote('bidprice', 'bidPrice', 'bid'), quote('askPrice', 'askprice', 'ask')
    spread_pct = None
    if bid is not None and ask is not None and ask >= bid:
        spread_pct = round((ask - bid) / ((ask + bid) / 2) * 100, 3)
    return {'open_interest': number('openInterest', 'oi'),
            'volume': number('totalTradedVolume', 'volume', 'vol'),
            'premium': premium, 'bid': bid, 'ask': ask, 'bid_ask_spread_pct': spread_pct,
            'symbol': symbol, 'source': payload['source'], 'observed_at': stamp.isoformat(),
            'strike': strike, 'side': side, 'expiry': expiry.isoformat()}
