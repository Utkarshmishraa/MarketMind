"""The configuration version (hash of the config files behind a decision) and the removed UI sample-data status."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from orchestrator.session import MarketSessionEngine, MarketSession

ROOT = Path(__file__).resolve().parents[1]


def sample_availability(now=None, session_engine=None):
    now = now or datetime.now(timezone.utc)
    session = (session_engine or MarketSessionEngine()).current_session(now)
    return {'enabled': False, 'market_session': session.value, 'as_of': now.isoformat(),
        'reason': 'UI_SAMPLE_DATA_REMOVED', 'mode': 'DISABLED', 'writes_live_history': False, 'sends_telegram': False}


def configuration_version(config_dir=None):
    directory = Path(config_dir or ROOT/'config')
    digest = sha256()
    for name in ('instruments.yaml', 'indicators.yaml', 'risk.yaml', 'market_calendar.json'):
        path = directory/name
        digest.update(name.encode())
        digest.update(path.read_bytes() if path.is_file() else b'MISSING')
    return digest.hexdigest()


