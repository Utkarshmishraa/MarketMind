import httpx
import pytest
from orchestrator.evidence_image import render
from telegram_bot.api import deliver_event
from telegram_bot.storage import NotificationRepository


def evidence():
    return {'decision_id': 'decision', 'created_at': '2026-10-01T05:00:00+00:00',
            'analysis': {'underlying_candles': {'5m': [
                {'close_time': '2026-10-01T04:55:00+00:00', 'open': 23000,
                 'high': 23020, 'low': 22990, 'close': 23010}]}}}


def test_image_is_deterministic_and_rejects_future():
    frozen = evidence()
    assert render(frozen) == render(frozen)
    assert render(frozen).startswith(b'\x89PNG')
    frozen['analysis']['underlying_candles']['5m'][0]['close_time'] = '2026-10-01T05:05:00+00:00'
    with pytest.raises(ValueError, match='Future'):
        render(frozen)


@pytest.mark.asyncio
async def test_photo_delivery_idempotency_and_safe_retry(tmp_path):
    repo = NotificationRepository(tmp_path / 'notifications.db'); repo.initialize()
    repo.accept('entry', {'mode': 'PAPER', 'evidence_bundle_id': 'decision', 'event_type': 'ENTRY_TRIGGERED'})
    calls = []
    async def transport(request):
        calls.append(request.url.path)
        if request.method == 'GET':
            return httpx.Response(200, content=render(evidence()))
        assert b'evidence.png' in request.content
        return httpx.Response(200, json={'ok': True})
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        await deliver_event(repo.claim(), repo, 'fake', 'fake', client)
    assert repo.get('entry')['state'] == 'DELIVERED'
    assert repo.claim() is None
    assert len(calls) == 2
    repo.accept('next', {'evidence_bundle_id': 'missing'})
    async def unavailable(request): return httpx.Response(503)
    async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable)) as client:
        await deliver_event(repo.claim(), repo, 'fake', 'fake', client)
    assert repo.get('next')['state'] == 'FAILED_RETRYABLE'
