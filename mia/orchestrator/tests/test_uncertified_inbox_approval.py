"""Synthetic externally seeded inbox entries must not bypass certification (under the enforce policy)."""
import copy
import json

import pytest

from orchestrator.ideas import risk_gate
from orchestrator.tests.test_t362_fail_closed import app, seed, approve, OVERRIDE


@pytest.fixture(autouse=True)
def enforce_policy(monkeypatch):
    """T-748's approval refusals apply with backtest_gate enforce. The committed mode is shadow by owner decision
    (T-775, 15 Oct 2026), so these tests set enforce explicitly to keep that fail-closed path covered."""
    configured, version = risk_gate.load_config()
    policy = copy.deepcopy(configured)
    policy["backtest_gate"]["mode"] = "enforce"
    policy["backtest_gate"]["allow_override"] = False   # the enforce path as built (T-1357 set true for its holds)
    policy["idea_gate"]["non_blocking_checks"] = [
        c for c in policy["idea_gate"]["non_blocking_checks"] if c != "historical_expectancy"]
    monkeypatch.setattr(risk_gate, "load_config", lambda *a, **k: (policy, version))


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
