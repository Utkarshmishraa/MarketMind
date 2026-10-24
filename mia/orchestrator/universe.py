"""Versioned official index membership; fetched time is not historical effective time."""
import asyncio
import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone

import httpx

SOURCE = 'https://niftyindices.com/IndexConstituent/ind_nifty50list.csv'


def parse_membership(text):
    rows = list(csv.DictReader(io.StringIO(text.lstrip('\ufeff'))))
    members = []
    for row in rows:
        symbol = row.get('Symbol', '').strip()
        isin = row.get('ISIN Code', '').strip()
        if not re.fullmatch(r'[A-Z0-9&.-]+', symbol) or not re.fullmatch(r'IN[A-Z0-9]{10}', isin):
            raise ValueError('Invalid official constituent identity')
        members.append({'symbol': symbol, 'isin': isin, 'sector': row.get('Industry', '').strip()})
    if len(members) != 50 or len({r['symbol'] for r in members}) != 50:
        raise ValueError('Official NIFTY 50 membership must contain 50 unique constituents')
    return sorted(members, key=lambda row: row['symbol'])


class IndexUniverse:
    def __init__(self, client, repo):
        self.client, self.repo = client, repo
        self.lock = asyncio.Lock()
        with repo.connect() as conn:
            conn.execute('CREATE TABLE IF NOT EXISTS index_membership_snapshots '
                '(version TEXT NOT NULL, fetched_at TEXT PRIMARY KEY, payload TEXT NOT NULL)')

    def _cached(self):
        # in a worker thread (snapshot): BUSY is not treated as "no cache", which would turn STALE into UNAVAILABLE
        with self.repo.connect() as conn:
            row = conn.execute('SELECT payload FROM index_membership_snapshots ORDER BY fetched_at DESC LIMIT 1').fetchone()
        return json.loads(row['payload']) if row else None

    def _save(self, result):
        with self.repo.connect() as conn:
            conn.execute('INSERT INTO index_membership_snapshots VALUES (?,?,?)',
                (result['version'], result['fetched_at'], json.dumps(result)))

    async def snapshot(self):
        """T-1679: a membership older than a day is answered at once, labelled STALE (not live-alert eligible), while
        ONE background fetch of the official list replaces it; before, the catalogue read waited for niftyindices.com
        (up to 8 s) once a day. With nothing stored the read waits for the fetch as before."""
        # T-564: SQLite off the event loop (9 Oct: a synchronous read here could freeze the loop for 30 s)
        cached = await asyncio.to_thread(self._cached)
        if cached and self._fresh(cached):
            return {**cached, 'quality': 'FRESH'}
        if cached:
            task = getattr(self, 'refresh_task', None)
            if task is None or task.done():
                self.refresh_task = asyncio.ensure_future(self._refresh())
                self.refresh_task.add_done_callback(lambda t: t.cancelled() or t.exception())
            return {**cached, 'quality': 'STALE', 'live_alert_eligible': False}
        return await self._refresh()

    @staticmethod
    def _fresh(cached):
        return (datetime.now(timezone.utc) - datetime.fromisoformat(cached['fetched_at'])).total_seconds() < 86400

    async def _refresh(self):
        async with self.lock:
            cached = await asyncio.to_thread(self._cached)
            if cached and self._fresh(cached):
                return {**cached, 'quality': 'FRESH'}
            now = datetime.now(timezone.utc)
            try:
                response = await self.client.get(SOURCE, timeout=8, follow_redirects=True,
                    headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'text/csv,*/*', 'Referer': 'https://niftyindices.com/'})
                response.raise_for_status()
                members = parse_membership(response.text)
            except (httpx.HTTPError, ValueError):
                if cached:
                    return {**cached, 'quality': 'STALE', 'live_alert_eligible': False}
                return {'members': [], 'quality': 'UNAVAILABLE', 'source': SOURCE, 'live_alert_eligible': False}
            version = hashlib.sha256(json.dumps(members, sort_keys=True).encode()).hexdigest()
            result = {'members': members, 'version': version, 'fetched_at': now.isoformat(),
                'source': SOURCE, 'quality': 'FRESH', 'live_alert_eligible': True,
                'historical_effective_date': None}
            await asyncio.to_thread(self._save, result)
            return result
