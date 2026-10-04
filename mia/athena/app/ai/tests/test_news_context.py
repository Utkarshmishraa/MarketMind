from src.services.news_context import india_channels

def test_oil_transmission_is_conditional_and_informational():
    result = india_channels('Brent oil rises on shipping disruption')
    assert result and result[0]['evidence_type'] == 'POSSIBLE_TRANSMISSION_NOT_PROVEN_CAUSATION'
    assert 'may affect' in result[0]['interpretation']
    assert all('signal' not in row for row in result)

def test_no_effect_is_invented_for_unrelated_story():
    assert india_channels('A new museum opens') == []


def test_news_item_contract_has_context_without_probability():
    from src.services.market_feed import _build_item
    from src.dto.news_dto import NewsItem
    item = _build_item([{'id': 'story', 'title': 'Brent oil rises',
        'description': 'Shipping costs change', 'source': 'Publisher',
        'sourceEvidence': ['Publisher'], 'publishedAt': '2026-10-02T01:00:00+00:00',
        'region': 'GLOBAL'}], 1)
    result = NewsItem(**item).model_dump()
    assert result['signal'] == 'INFORMATION'
    assert result['confidence'] is None
    assert result['indiaImpact']
    assert result['verification']['verified'] is False


def test_source_rotation_keeps_global_and_india_in_every_batch(monkeypatch):
    from src.services import market_feed
    monkeypatch.setenv('ACTIVE_FEED_SOURCES', '0')
    for _ in range(3):
        rows = market_feed._select_active_sources()
        assert len(rows) <= 24
        assert any(row['region'] == 'GLOBAL' for row in rows)
        assert any(row['region'] == 'IN' for row in rows)


def test_building_news_never_probes_ollama_per_story(monkeypatch):
    from src.services import market_feed
    monkeypatch.setattr(market_feed.ai_runtime_manager, 'resolve_model', lambda **kwargs: (_ for _ in ()).throw(AssertionError('No model lookup during ingestion')))
    item = market_feed._build_item([{'id':'source','title':'Oil rises','description':'Reported news','source':'Publisher','sourceEvidence':['Publisher'],'publishedAt':'2026-10-02T01:00:00+00:00'}],1)
    assert item['aiPreview']['model'] == 'NOT_RUN'
    assert item['aiPreview']['runId'] == ''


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


def test_missing_and_invalid_rss_dates_are_not_fabricated(monkeypatch):
    from src.services import market_feed
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):return b'<rss><channel><item><title>Undated oil report</title><link>https://publisher.test/a</link></item><item><title>Invalid timestamp report</title><pubDate>not-a-date</pubDate><link>https://publisher.test/b</link></item></channel></rss>'
    monkeypatch.setattr(market_feed.urllib.request,'urlopen',lambda *args,**kwargs:Response())
    rows,_,_=market_feed._fetch_source({'id':'test','name':'Publisher','url':'https://publisher.test/rss','region':'GLOBAL'})
    assert len(rows)==2 and all(row['publishedAt']=='' for row in rows)
