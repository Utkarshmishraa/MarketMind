from src.services.news_context import india_channels

def test_oil_transmission_is_conditional_and_informational():
    result = india_channels('Brent oil rises on shipping disruption')
    assert result and result[0]['evidence_type'] == 'POSSIBLE_TRANSMISSION_NOT_PROVEN_CAUSATION'
    assert 'may affect' in result[0]['interpretation']
    assert all('signal' not in row for row in result)

def test_no_effect_is_invented_for_unrelated_story():
    assert india_channels('A new museum opens') == []


def test_news_publication_window_is_explicit_and_does_not_retimestamp(monkeypatch):
    from src.services import market_feed
    from datetime import datetime, timedelta, timezone
    now=datetime.now(timezone.utc)
    items=[{'id':str(days),'title':'Oil rises','description':'News','publishedAt':(now-timedelta(days=days)).isoformat(),'verification':{'sourceCount':1},'region':'GLOBAL'} for days in (1,5,35)]
    state={**market_feed._state,'items':items,'source_stats':[],'fetch_errors':[],'fetched_at':now.timestamp(),'last_raw_count':3,'dedupe_mode':'test'}
    monkeypatch.setattr(market_feed,'refresh_cache',lambda force:state)
    recent=market_feed.list_news('ALL',False,True,1,0,18,False)
    older=market_feed.list_news('ALL',False,True,1,0,18,False,window_hours=168)
    assert [row['id'] for row in recent['items']]==['1']
    assert [row['id'] for row in older['items']]==['1','5']
    assert older['items'][1]['publishedAt']==items[1]['publishedAt']
