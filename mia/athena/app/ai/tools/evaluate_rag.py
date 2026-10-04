"""Run: python tools/evaluate_rag.py --output <report.json>.

Uses temporary databases only. Does not load application credentials or live history.
"""
import argparse
import gc
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset', type=Path, default=Path(__file__).resolve().parents[1]/'tests/fixtures/rag_evaluation.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    raw = args.dataset.read_bytes()
    dataset = json.loads(raw)
    with tempfile.TemporaryDirectory(prefix='mia-rag-evaluation-') as directory:
        os.environ['DB_PATH'] = str(Path(directory)/'evaluation.sqlite3')
        from src.services import rag_repository as rag
        from src.services.retrieval_evaluation import evaluate_rankings
        rag._BOOTSTRAPPED = True  # Never bootstrap real application documents.
        rag.ensure_rag_schema()
        fts_available = rag._FTS_ENABLED
        for document in dataset['documents']:
            with patch.object(rag, '_now_iso', return_value=document['available_at']):
                rag.ingest_document(source_type='evaluation', source_key=document['id'],
                    title=document['title'], body=document['body'], symbol=document.get('symbol', ''),
                    source_name='SIMULATED evaluation fixture', published_at=document['published_at'],
                    metadata={'mode':'SIMULATED'})
        reports = {}
        for backend_name, enabled in [('full_text_hash', fts_available), ('hash_fallback', False)]:
            if backend_name == 'full_text_hash' and not fts_available:
                reports[backend_name] = {'status':'UNAVAILABLE', 'reason':'SQLite FTS5 unavailable'}
                continue
            rag._FTS_ENABLED = enabled
            with rag._connect_db() as connection:
                connection.execute('DELETE FROM rag_query_cache')
                connection.commit()
            connection.close()
            original_ensure = rag._ensure_db
            def ensure_selected_backend(*args, **kwargs):
                result = original_ensure(*args, **kwargs)
                rag._FTS_ENABLED = enabled
                return result
            rankings, latencies = {}, {}
            for case in dataset['cases']:
                start = perf_counter()
                with patch.object(rag, '_ensure_db', side_effect=ensure_selected_backend):
                    result = rag.search_knowledge(case['query'], source_type='evaluation', symbol=case.get('symbol'),
                        as_of=case['as_of'], limit=5)
                latencies[case['id']] = round((perf_counter()-start)*1000, 3)
                rankings[case['id']] = [row['documentId'] for row in result['results']]
            reports[backend_name] = evaluate_rankings(dataset['cases'], rankings, latencies)
        output = {'schema_version':1, 'mode':'SIMULATED_EVALUATION',
            'dataset_version':dataset['version'], 'dataset_sha256':sha256(raw).hexdigest(),
            'generated_at':datetime.now(timezone.utc).isoformat(), 'python':platform.python_version(),
            'retrieval_version':'time-aware-v2', 'cache':'cold unique queries', 'results':reports,
            'limitations':['Small hand-authored development corpus, not production quality validation.',
                'Hash vectors are not learned semantic embeddings; no embedding model comparison performed.',
                'Latency includes local SQLite work and is not a production service SLO.',
                'Retrieval metrics do not measure trading accuracy or authorize live release.']}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(output, indent=2), encoding='utf-8')
        gc.collect()
        print(json.dumps({name:{key:value for key,value in report.items() if key != 'cases'} for name,report in reports.items()}, indent=2))


if __name__ == '__main__':
    main()
