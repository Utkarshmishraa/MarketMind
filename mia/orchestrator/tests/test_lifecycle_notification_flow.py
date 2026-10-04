from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from telegram_bot.api import create_app
from telegram_bot.storage import NotificationRepository
from trade_tracker.storage import TradeRepository
from trade_tracker.lifecycle import TrackedSetup, PriceObservation


def test_tracker_outbox_to_notifier_and_fake_telegram(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    tracker = TradeRepository(tmp_path / 'tracker.db')
    tracker.initialize()
    tracker.accept_setup(TrackedSetup(trade_id='paper1',forecast_id='watch1',decision_id='d1',
        underlying='NIFTY', provider_symbol='verified',instrument_token='123',option_type='CE',
        expiry=now+timedelta(days=1),triggered_at=now-timedelta(minutes=1),entry=100,
        stop=80,target_1=120,target_2=140,underlying_invalidation=24900,lot_size=1,mode='PAPER'))
    tracker.observe('paper1',PriceObservation(event_id='tick1',observed_at=now,
        instrument_token='123',provider_symbol='verified',underlying='NIFTY',premium=140,
        spot=25000,quality='VALID',mode='SIMULATED'),now)
    event = tracker.pending_notifications()[0]
    inbox = NotificationRepository(tmp_path / 'notifications.db')
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN','fake-token')
    monkeypatch.setenv('TELEGRAM_CHAT_ID','fake-chat')
    monkeypatch.setenv('TELEGRAM_DELIVERY_ENABLED','true')
    with patch('telegram_bot.api.send_telegram_message',AsyncMock(return_value=True)) as send:
        with TestClient(create_app(inbox)) as client:
            assert client.post('/api/telegram/alert',json=event).json()['status']=='accepted'
            assert client.post('/api/telegram/alert',json=event).json()['status']=='accepted'
            import time
            deadline=time.monotonic()+3
            while inbox.get(event['event_id'])['state']!='DELIVERED' and time.monotonic()<deadline:
                time.sleep(0.05)
            assert inbox.get(event['event_id'])['state']=='DELIVERED'
        send.assert_awaited_once()
        assert 'TARGET_2_HIT' in send.call_args.args[0]
    tracker.mark_notification_accepted(event['event_id'])
    assert tracker.pending_notifications()==[]
