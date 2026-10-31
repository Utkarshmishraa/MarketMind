import httpx
from src.services.grounded_research import ask, intent


def test_tools_never_infer_accuracy_from_counts():
    def handler(request):
        return httpx.Response(200,json={'items':[{'date':'2026-10-01','generated_at':'2026-10-01T11:00:00Z','total_decisions':12,'decision_counts':{'NO_TRADE':12}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result=ask('What is system accuracy?',client=client)
    assert result['intent']=='performance'
    assert 'cannot be inferred' in result['answer']
    assert result['facts'][1]['value']==12


def test_setup_time_filter_and_unavailable_source():
    def handler(request):
        return httpx.Response(200,json={'items':[{'created_at':'2026-10-02T10:00:00Z','instrument':'NIFTY','decision':'ALERT_CE'}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result=ask('current setup',as_of='2026-10-01T10:00:00Z',client=client)
    assert result['status']=='UNAVAILABLE'
    assert result['facts']==[]


def test_portfolio_requires_selection_not_research_signal():
    assert ask('What is my portfolio profit?')['status']=='NEEDS_PORTFOLIO_SELECTION'
    assert intent('show data coverage')=='data_quality'


def test_every_answer_is_marked_as_rule_text_not_ai(monkeypatch):
    """T-2451: no model writes these answers; each envelope says the answer is MarketMind's rule text."""
    import src.services.grounded_research as gr
    monkeypatch.setattr(gr, 'search_knowledge', lambda *a, **k: {'results': [{'title': 'BEL order'}], 'count': 1})
    monkeypatch.setattr(gr, 'get_metrics', lambda: {'documents': {'count': 3}})
    for query in ('Reported news and research for BEL', 'What is my portfolio profit?', 'show data coverage'):
        result = ask(query, symbol='BEL')
        assert result['answer'] and result['answer_source'] == 'rule_text', query
        assert 'provider' not in result and 'model' not in result
