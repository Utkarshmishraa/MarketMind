from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from orchestrator.storage import Repository
from orchestrator.universe import IndexUniverse, parse_membership


CSV = 'Company Name,Industry,Symbol,Series,ISIN Code\n' + ''.join(
    f'Company {i},Sector,S{i},EQ,INE{i:09d}\n' for i in range(50))


def test_membership_rejects_duplicate_missing_and_html():
    assert len(parse_membership(CSV)) == 50
    for text in (CSV.replace('S49,', 'S0,'), CSV.splitlines()[0], '<html>unavailable</html>'):
        with pytest.raises(ValueError):
            parse_membership(text)


@pytest.mark.asyncio
async def test_versioned_cache_survives_restart_and_marks_failed_refresh_stale(tmp_path):
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(200, text=CSV)
    repo = Repository(tmp_path / 'universe.db')
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        first = await IndexUniverse(client, repo).snapshot()
        second = await IndexUniverse(client, repo).snapshot()
    assert first['version'] == second['version']
    assert first['historical_effective_date'] is None
    assert len(calls) == 1
    stale = {**first, 'fetched_at': (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()}
    with repo.connect() as conn:
        conn.execute('DELETE FROM index_membership_snapshots')
        conn.execute('INSERT INTO index_membership_snapshots VALUES (?,?,?)',
            (stale['version'], stale['fetched_at'], json.dumps(stale)))
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(503))) as client:
        result = await IndexUniverse(client, repo).snapshot()
    assert result['quality'] == 'STALE'
    assert not result['live_alert_eligible']
    assert len(result['members']) == 50
