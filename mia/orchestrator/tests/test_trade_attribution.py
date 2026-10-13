"""Synthetic fills/ideas: contract association never proves causal influence."""
import pytest

from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_monitor_links import approve, at, env, make_idea, position, build, client


def entered(store):
    link = approve(store, make_idea('a', 'X26OCT100CE', 1), '10:05')
    return store.transition_link(link['link_id'], 'ENTERED', only_from=('WAITING_ENTRY',),
                                 reason='Synthetic exact-contract match', at=at('10:06').isoformat(),
                                 position_id='p1', basis='AUTO_SYMBOL')


def test_automatic_match_is_unconfirmed(env):
    store, tracker = env
    link = entered(store)
    assert link['attribution']['state'] == 'UNCONFIRMED'
    tracker.items = [position('p1', 'X26OCT100CE', '10:06')]
    assert build(store, '10:07')['active'][0]['link']['attribution']['state'] == 'UNCONFIRMED'


def test_user_confirmation_is_durable_and_idempotent(env):
    store, _ = env
    link = entered(store)
    before = store.ideas(limit=20)[0]['events']
    kwargs = dict(expected_position_id='p1', at=at('10:07').isoformat(), note='Synthetic user choice')
    first = store.set_link_attribution(link['link_id'], 'CONFIRMED_IDEA', **kwargs)
    second = store.set_link_attribution(link['link_id'], 'CONFIRMED_IDEA', **kwargs)
    assert first['history'] == second['history']
    restarted = IdeaStore(store.database_path, 'LIVE')
    assert restarted.link(link['link_id'])['attribution']['state'] == 'CONFIRMED_IDEA'
    assert store.ideas(limit=20)[0]['events'] == before


def test_independent_classification_is_not_signal_influence(env):
    store, _ = env
    link = entered(store)
    result = store.set_link_attribution(link['link_id'], 'INDEPENDENT', expected_position_id='p1',
                                        at=at('10:07').isoformat(), note='Synthetic independent decision')
    assert result['attribution']['state'] == 'INDEPENDENT'
    assert result['attribution']['source'] == 'USER'


def test_confirmation_cannot_transfer_to_a_different_position(env):
    store, _ = env
    link = entered(store)
    with pytest.raises(ValueError):
        store.set_link_attribution(link['link_id'], 'CONFIRMED_IDEA', expected_position_id='other',
                                   at=at('10:07').isoformat(), note='stale request')
    store.set_link_attribution(link['link_id'], 'CONFIRMED_IDEA', expected_position_id='p1',
                               at=at('10:07').isoformat(), note='first')
    store.transition_link(link['link_id'], 'WAITING_ENTRY', only_from=('ENTERED',), clear_position=True,
                          reason='Synthetic unlink', at=at('10:08').isoformat())
    relinked = store.transition_link(link['link_id'], 'ENTERED', only_from=('WAITING_ENTRY',),
                                    position_id='p2', basis='MANUAL', reason='Synthetic relink',
                                    at=at('10:09').isoformat())
    assert relinked['attribution']['state'] == 'UNCONFIRMED'


def test_api_requires_explicit_state_and_position(client):
    c, store, _ = client
    link = entered(store)
    url = f"/api/orchestrator/links/{link['link_id']}/attribution"
    assert c.post(url, json={'state': 'CONFIRMED_IDEA'}).status_code == 422
    assert c.post(url, json={'state': 'INVALID', 'position_id': 'p1'}).status_code == 422
    assert c.post(url, json={'state': 'CONFIRMED_IDEA', 'position_id': 'wrong'}).status_code == 409
    result = c.post(url, json={'state': 'CONFIRMED_IDEA', 'position_id': 'p1', 'note': 'Synthetic choice'})
    assert result.status_code == 200
    assert result.json()['attribution']['state'] == 'CONFIRMED_IDEA'
