"""Validate Insight option evidence without fabricating time, expiry or ATM rows."""
from datetime import date, datetime, timezone
import math
from collections.abc import Mapping
from zoneinfo import ZoneInfo


def option_metrics(payload, strike, side, *, now=None, freshness_seconds=60):
    now = now or datetime.now(timezone.utc)
    if not isinstance(payload, Mapping) or payload.get('symbol') != 'NIFTY':
        raise ValueError('Insight option symbol does not match NIFTY')
    if payload.get('source') not in {'NSE_LIVE', 'FYERS_LIVE'}:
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

    def number(*keys):
        value = next((values[k] for k in keys if values.get(k) is not None), None)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError('Insight option OI and volume must be finite nonnegative numbers')
        return value

    return {'open_interest': number('openInterest', 'oi'),
            'volume': number('totalTradedVolume', 'volume', 'vol'),
            'source': payload['source'], 'observed_at': stamp.isoformat(),
            'strike': strike, 'side': side, 'expiry': expiry.isoformat()}
