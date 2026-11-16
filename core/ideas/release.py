"""The configuration version (hash of the config files behind a decision)."""
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def configuration_version(config_dir=None):
    directory = Path(config_dir or ROOT/'config')
    digest = sha256()
    for name in ('instruments.yaml', 'indicators.yaml', 'risk.yaml', 'market_calendar.json'):
        path = directory/name
        digest.update(name.encode())
        digest.update(path.read_bytes() if path.is_file() else b'MISSING')
    return digest.hexdigest()


