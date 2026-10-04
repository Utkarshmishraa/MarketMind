"""Durable Athena-owned intake of public decision/report evidence over HTTP."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import threading
from urllib.parse import urlparse
from urllib.parse import quote

import httpx
from src.services import knowledge_client as rag

_stop = threading.Event()
_worker = None


def schema():
    rag.ensure_rag_schema()
    with rag._connect_db() as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS rag_intake (
            job_id TEXT PRIMARY KEY, source_type TEXT NOT NULL, source_key TEXT NOT NULL,
            payload_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING',
            received_at TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
            indexed_at TEXT, error_class TEXT)""")
        connection.execute('CREATE INDEX IF NOT EXISTS rag_intake_pending ON rag_intake(status,received_at)')
        connection.execute('CREATE TABLE IF NOT EXISTS rag_intake_runs (created_at TEXT PRIMARY KEY, result_json TEXT NOT NULL)')
        connection.execute('CREATE TABLE IF NOT EXISTS rag_review_checkpoints (external_id TEXT PRIMARY KEY, event_hash TEXT NOT NULL)')


def enqueue(source_type, source_key, payload):
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    identity = sha256((source_type+source_key+raw).encode()).hexdigest()
    with rag._connect_db() as connection:
        connection.execute('INSERT OR IGNORE INTO rag_intake(job_id,source_type,source_key,payload_json,received_at) VALUES(?,?,?,?,?)',
            (identity,source_type,source_key,raw,datetime.now(timezone.utc).isoformat()))
    return identity


def drain(limit=20):
    schema()
    with rag._connect_db() as connection:
        rows = connection.execute("SELECT job_id,source_type,source_key,payload_json,received_at FROM rag_intake WHERE status='PENDING' ORDER BY received_at LIMIT ?",(limit,)).fetchall()
    completed = 0
    for identity,kind,key,raw,received in rows:
        item = json.loads(raw)
        try:
            # Outcome updates use immutable version identities, never overwrite earlier facts.
            result = rag.ingest_document(source_type=kind, source_key=identity,
                title=f'{kind.replace("_"," ")} · {key}', body=raw,
                symbol=item.get('instrument') or item.get('symbol') or '',
                published_at=item.get('created_at') or item.get('generated_at') or item.get('as_of') or received,
                source_name='Market Orchestrator HTTP evidence',
                metadata={'external_id':key,'payload_sha256':sha256(raw.encode()).hexdigest(),
                    'received_at':received,'mode':item.get('mode','UNKNOWN')})
            if result.get('locked'):
                raise RuntimeError('Knowledge database unavailable')
            with rag._connect_db() as connection:
                connection.execute("UPDATE rag_intake SET status='INDEXED',indexed_at=?,attempts=attempts+1,error_class=NULL WHERE job_id=?",
                    (datetime.now(timezone.utc).isoformat(),identity))
            completed += 1
        except Exception as error:
            with rag._connect_db() as connection:
                connection.execute('UPDATE rag_intake SET attempts=attempts+1,error_class=? WHERE job_id=?',(type(error).__name__,identity))
    return completed


def sync_once(client=None):
    schema()
    base = os.getenv('ORCHESTRATOR_API_BASE_URL','http://127.0.0.1:8001').rstrip('/')
    parsed = urlparse(base)
    if parsed.scheme not in {'http','https'} or parsed.hostname not in {'localhost','127.0.0.1','::1'}:
        raise ValueError('Knowledge bridge only connects to a configured local Orchestrator')
    owned = client is None
    client = client or httpx.Client(timeout=4)
    queued = 0
    failures = []
    sources = [('/api/orchestrator/history?limit=200','decision'),
               ('/api/orchestrator/batch/daily?limit=30','daily_report')]
    try:
        for path,kind in sources:
            try:
                response = client.get(base+path)
                response.raise_for_status()
                payload = response.json()
                items = payload.get('items',payload.get('summaries',[]))
                for item in items:
                    if item.get('mode') in {'SIMULATED','DEMO','MOCK'}:
                        continue
                    # Explicit projection prevents credentials/account bodies entering RAG.
                    fields = ('decision_id','created_at','instrument','decision','mode','reasons','risk','regime','direction','configuration_version') if kind == 'decision' else ('date','created_at','generated_at','as_of','instrument','mode','total_decisions','actionable_decisions','decision_counts','data_quality','notes')
                    evidence = {key:item[key] for key in fields if key in item}
                    key = str(item.get('decision_id') or item.get('date') or '')
                    if key:
                        enqueue('orchestrator_'+kind,key,evidence)
                        queued += 1
            except (httpx.HTTPError,ValueError) as error:
                failures.append({'source':kind,'error_class':type(error).__name__})
        try:
            response = client.get(base+'/api/orchestrator/ideas?mode=live&limit=100')
            response.raise_for_status()
            reviewed = 0
            for idea in response.json().get('items',[]):
                closings = [event for event in idea.get('events',[]) if event.get('type') in
                    {'TARGET_HIT','STOP_HIT','TRAILING_STOP_HIT','TIME_EXIT','EXPIRY_EXIT'} or
                    (event.get('type','').startswith('TARGET_') and event.get('detail',{}).get('final'))]
                if not closings or reviewed >= 5:
                    continue
                key = str(idea['idea_id'])
                digest = sha256(json.dumps(idea.get('events',[]),sort_keys=True).encode()).hexdigest()
                with rag._connect_db() as connection:
                    known = connection.execute('SELECT event_hash FROM rag_review_checkpoints WHERE external_id=?',(key,)).fetchone()
                if known and known[0] == digest:
                    continue
                review = client.get(base+'/api/orchestrator/ideas/'+quote(key,safe='')+'/review?mode=live&narrative=false')
                review.raise_for_status()
                body = review.json()
                fields = ('idea_id','instrument','outcome','result_pct','entry','initial_stop','targets',
                    'initial_risk_pct','max_favourable_excursion_pct','max_adverse_excursion_pct',
                    'minutes_in_trade','converted','realised_legs','bars_examined','flags','method','mode')
                evidence = {field:body[field] for field in fields if field in body}
                evidence.update({'created_at':closings[-1]['at'],'costs_verified':False,
                    'result_kind':'STRATEGY_IDEA_REVIEW_NOT_BROKER_EXECUTION'})
                enqueue('orchestrator_review',key,evidence)
                with rag._connect_db() as connection:
                    connection.execute('INSERT INTO rag_review_checkpoints VALUES(?,?) ON CONFLICT(external_id) DO UPDATE SET event_hash=excluded.event_hash',(key,digest))
                reviewed += 1
                queued += 1
        except (httpx.HTTPError, ValueError, KeyError) as error:
            failures.append({'source':'reviews','error_class':type(error).__name__})
        indexed = drain()
    finally:
        if owned:
            client.close()
    result = {'status':'DEGRADED' if failures else 'OK','observed':queued,'indexed':indexed,
        'errors':failures,'coverage':'Latest 200 decisions / 30 reports per poll; older backfill is not claimed.'}
    with rag._connect_db() as connection:
        connection.execute('INSERT INTO rag_intake_runs VALUES(?,?)',(datetime.now(timezone.utc).isoformat(),json.dumps(result)))
        connection.execute('DELETE FROM rag_intake_runs WHERE rowid NOT IN (SELECT rowid FROM rag_intake_runs ORDER BY created_at DESC LIMIT 100)')
    return result


def status():
    schema()
    with rag._connect_db() as connection:
        counts = dict(connection.execute('SELECT status,COUNT(*) FROM rag_intake GROUP BY status').fetchall())
        latest = connection.execute('SELECT MAX(indexed_at) FROM rag_intake').fetchone()[0]
        last_run = connection.execute('SELECT result_json FROM rag_intake_runs ORDER BY created_at DESC LIMIT 1').fetchone()
    return {'enabled':os.getenv('ATHENA_KNOWLEDGE_BRIDGE_ENABLED','true').lower() == 'true',
        'queue':counts,'last_indexed_at':latest,'last_run':json.loads(last_run[0]) if last_run else None,
        'coverage':'Bounded recent HTTP evidence intake'}


def start():
    global _worker
    if os.getenv('ATHENA_KNOWLEDGE_BRIDGE_ENABLED','true').lower() != 'true':
        return
    if _worker and _worker.is_alive():
        return
    _stop.clear()
    def loop():
        while not _stop.is_set():
            try:
                sync_once()
            except Exception as error:
                # Durable pending jobs survive. Next poll retries; no raw payload logging.
                import logging
                logging.getLogger(__name__).warning('knowledge_intake_failed',extra={'error_class':type(error).__name__})
            _stop.wait(120)
    _worker = threading.Thread(target=loop,daemon=True,name='athena-knowledge-intake')
    _worker.start()


def stop():
    _stop.set()
