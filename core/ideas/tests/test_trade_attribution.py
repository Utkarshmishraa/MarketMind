"""Synthetic fills/ideas: contract association never proves causal influence."""
from ideas.tests.test_monitor_links import approve, at, env, make_idea, position, build  # noqa: F401 (env: fixture)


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

