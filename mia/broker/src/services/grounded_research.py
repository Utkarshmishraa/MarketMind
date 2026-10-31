"""Read-only query routing. Numeric facts remain deterministic API outputs.

No model is called here: every `answer` is a fixed sentence written in this file. The envelope says so in
`answer_source` (T-2451, honest data), so a screen never puts the AI label on it; only model output carries the AI
label with its provider.
"""
from datetime import datetime, timezone
import os
import re
from urllib.parse import urlparse
import httpx
from src.services.knowledge_client import get_metrics, search_knowledge

RULE_TEXT = 'rule_text'   # the answer is MarketMind's fixed wording, not a model's


def intent(query):
    text = query.lower()
    if re.search(r'portfolio|holding|my pnl|my profit',text):
        return 'portfolio'
    if re.search(r'performance|win rate|accuracy|outcome|past trades|stop.out',text):
        return 'performance'
    if re.search(r'data quality|coverage|indexed|data stale|data health',text):
        return 'data_quality'
    if re.search(r'current setup|active trade|entry|stop.loss|\bce\b|\bpe\b|no.trade',text):
        return 'setup'
    return 'research'


def ask(query, symbol=None, source_type=None, as_of=None, client=None):
    category = intent(query)
    cutoff = datetime.fromisoformat(as_of.replace('Z','+00:00')) if as_of else None
    if cutoff and (cutoff.tzinfo is None or cutoff.utcoffset() is None):
        raise ValueError('as_of requires a timezone')
    envelope = {'intent':category,'answered_at':datetime.now(timezone.utc).isoformat(),
        'as_of':cutoff.isoformat() if cutoff else None,'facts':[],'results':[],
        'status':'AVAILABLE','limitations':[],'answer_source':RULE_TEXT}
    if category == 'portfolio':
        envelope.update(status='NEEDS_PORTFOLIO_SELECTION', answer='Select your broker portfolio on the Portfolio page. Research signals and news are not your positions or P&L.')
        return envelope
    if category == 'data_quality':
        if cutoff:
            envelope.update(status='UNAVAILABLE',answer='Historical corpus-health snapshots are not available. Current counts cannot answer a historical health question.')
            return envelope
        metrics = get_metrics()
        envelope['facts'] = [{'label':'Indexed documents','value':metrics.get('documents',{}).get('count'),
            'source':'MarketMind server knowledge metrics','timestamp':metrics.get('documents',{}).get('latestIndexedAt')}]
        envelope['answer'] = 'These are stored evidence counts, not market coverage or trading readiness. Last index activity does not establish source freshness.'
        envelope['status'] = 'DEGRADED' if metrics.get('offline') else 'AVAILABLE'
        return envelope
    if category in {'setup','performance'}:
        base = os.getenv('ORCHESTRATOR_API_BASE_URL','http://127.0.0.1:8001').rstrip('/')
        parsed = urlparse(base)
        if parsed.hostname not in {'127.0.0.1','localhost','::1'} or parsed.scheme not in {'http','https'}:
            raise ValueError('Structured tools only use a configured local Orchestrator')
        path = '/api/orchestrator/history?limit=200' if category == 'setup' else '/api/orchestrator/batch/daily?limit=30'
        owned = client is None
        client = client or httpx.Client(timeout=4)
        try:
            response = client.get(base+path)
            response.raise_for_status()
            items = response.json().get('items',[])
            available = []
            for item in items:
                timestamp = item.get('created_at') or item.get('generated_at')
                if not timestamp:
                    continue
                try:
                    observed = datetime.fromisoformat(timestamp.replace('Z','+00:00'))
                    if observed.tzinfo is None or observed > (cutoff or datetime.now(timezone.utc)):
                        continue
                    if category == 'setup' and symbol and item.get('instrument','').upper() != symbol.upper():
                        continue
                    available.append((observed,item))
                except ValueError:
                    continue
            latest = max(available,key=lambda pair:pair[0]) if available else None
            if not latest:
                envelope.update(status='UNAVAILABLE',answer='No timestamped evidence is available in this requested window.')
                return envelope
            observed,item = latest
            fields = ('decision','instrument','mode','data_confidence','risk','reasons') if category == 'setup' else ('date','total_decisions','decision_counts')
            envelope['facts'] = [{'label':key.replace('_',' '),'value':item[key], 'source':path,'timestamp':observed.isoformat()} for key in fields if key in item]
            stale = (datetime.now(timezone.utc)-observed).total_seconds()>60 if not cutoff else False
            envelope['status'] = 'STALE' if stale and category == 'setup' else 'AVAILABLE'
            envelope['answer'] = ('This is the recorded deterministic decision, not a new recommendation. Check Orchestrator for current readiness.' if category == 'setup' else 'This report counts recorded decisions. Win rate, net P&L and financial accuracy cannot be inferred from decision counts.')
            envelope['limitations'].append('Bounded evidence: latest 200 decisions or 30 daily reports. Earlier missing records are not inferred.')
            return envelope
        except (httpx.HTTPError,ValueError) as error:
            envelope.update(status='UNAVAILABLE',answer='The required source is unavailable; no substitute market facts were generated.',error_class=type(error).__name__)
            return envelope
        finally:
            if owned:
                client.close()
    result = search_knowledge(query,symbol=symbol,source_type=source_type,as_of=as_of,limit=5)
    envelope['results'] = result['results']
    envelope['status'] = 'AVAILABLE' if result['count'] else 'INSUFFICIENT_EVIDENCE'
    envelope['answer'] = ('Relevant source evidence is shown below. Reported explanations are not proven causes; review timestamps and original sources.' if result['count'] else 'No relevant indexed evidence was found for this question and time window. I cannot support an answer from the available corpus.')
    envelope['limitations'].append('Retrieval relevance is not factual confidence. No LLM-generated figures or trading overrides.')
    return envelope
