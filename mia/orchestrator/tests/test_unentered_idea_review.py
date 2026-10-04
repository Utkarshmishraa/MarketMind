import pytest
from orchestrator.ideas.review import review_idea, review_prompt

@pytest.mark.parametrize('entry,events,targets', [(0, [], []), (0, [{'type':'WATCH_ONLY','detail':{}}], []), (100, [], [120]), (100, [{'type':'ENTRY','detail':{}}], [])])
def test_incomplete_idea_does_not_invent_trade_outcome(entry, events, targets):
    idea = {'idea_id':'test', 'symbol':'NIFTY', 'entry':entry,'events':events,'targets':targets}
    review = review_idea(idea, [], 5)
    assert review['outcome'] == 'NOT_ENTERED'
    assert review['result_pct'] is None
    assert review['initial_risk_pct'] is None
    assert review['bars_examined'] == 0
    assert 'NOT_ENTERED' in review_prompt(review, [])

@pytest.mark.parametrize('status,event', [('PENDING','IDEA'), ('EXPIRED','IDEA_EXPIRED')])
def test_planned_positive_price_is_not_a_recorded_entry(status,event):
    review = review_idea({'idea_id':'planned','symbol':'NIFTY','entry':100,'stop':80,'targets':[120],
                         'status':status,'events':[{'type':event,'detail':{}}]}, [], 5)
    assert review['outcome'] == 'NOT_ENTERED'
    assert review['entry'] is None


def test_missing_targets_preserves_known_activation():
    review = review_idea({'idea_id':'entered','symbol':'NIFTY','entry':100,'stop':80,'targets':[],
                         'events':[{'type':'ACTIVATED','detail':{}}]}, [], 5)
    assert review['outcome'] == 'INSUFFICIENT_EVIDENCE'
    assert review['entry'] == 100
    assert review['result_pct'] is None

@pytest.mark.parametrize('change', [{'entry_at':'invalid'}, {'targets':[None]}, {'targets':[float('nan')]}, {'stop':None}])
def test_malformed_entered_evidence_is_unavailable(change):
    idea={'idea_id':'bad','symbol':'NIFTY','entry':100,'stop':80,'targets':[120],
          'entry_at':'2026-10-02T09:30:00+05:30','events':[{'type':'ACTIVATED','detail':{}}]}
    idea.update(change)
    assert review_idea(idea, [], 5)['outcome'] == 'INSUFFICIENT_EVIDENCE'
