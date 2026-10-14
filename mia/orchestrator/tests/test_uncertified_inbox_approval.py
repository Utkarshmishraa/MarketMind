"""Synthetic externally seeded inbox entries must not bypass certification."""
import json

from orchestrator.tests.test_t362_fail_closed import app, seed, approve, OVERRIDE


def test_written_risk_override_cannot_release_missing_strategy_evidence(app):
    c, store, _ = app
    seed(store, 'uncertified', eligibility=False)
    reply = approve(c, 'uncertified', OVERRIDE)
    assert reply.status_code == 409
    assert 'eligib' in reply.json()['detail'].lower()
    assert store.inbox.get('uncertified')['status'] == 'PENDING_APPROVAL'


def test_eligible_record_for_obsolete_configuration_cannot_be_approved(app):
    c, store, _ = app
    seed(store, 'obsolete')
    item = store.inbox.get('obsolete')
    payload = item['payload']
    payload['backtest_gate'] = {'verdict': 'ELIGIBLE', 'config_version': 'obsolete',
                                'source': 'SIMULATED_TEST_FIXTURE'}
    with store.connect() as conn:
        conn.execute('UPDATE notification_inbox SET payload_json=? WHERE event_id=?',
                     (json.dumps(payload), 'obsolete'))
    reply = approve(c, 'obsolete', OVERRIDE)
    assert reply.status_code == 409
    assert 'configuration' in reply.json()['detail'].lower()


def test_unreadable_live_gate_version_fails_closed(app, monkeypatch):
    c, store, _ = app
    seed(store, 'unreadable-version')
    from replay_lab.backtest import gate_store
    def unavailable():
        raise OSError('SYNTHETIC config read failure')
    monkeypatch.setattr(gate_store, 'gate_config_version', unavailable)
    reply = approve(c, 'unreadable-version', OVERRIDE)
    assert reply.status_code == 409
    assert 'configuration' in reply.json()['detail'].lower()
    assert store.inbox.get('unreadable-version')['status'] == 'PENDING_APPROVAL'
