"""Compare existing hash/lexical retrieval and Ollama learned embeddings locally."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from time import perf_counter
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.services.retrieval_evaluation import evaluate_rankings
from src.services import rag_repository as rag


def cosine(left, right):
    return sum(a*b for a,b in zip(left,right))/(math.sqrt(sum(a*a for a in left))*math.sqrt(sum(b*b for b in right)) or 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--model', default='nomic-embed-text:v1.5')
    args = parser.parse_args()
    raw = args.dataset.read_bytes()
    dataset = json.loads(raw)
    documents, cases = dataset['documents'], dataset['cases']
    client = httpx.Client(base_url='http://127.0.0.1:11434', timeout=60)
    tags = client.get('/api/tags').json().get('models', [])
    identity = next((model for model in tags if model['name'] == args.model), None)
    if not identity:
        raise ValueError('Requested embedding model is not installed')
    def embed(texts):
        response = client.post('/api/embed', json={'model':args.model, 'input':texts, 'truncate':False, 'keep_alive':'5m'})
        response.raise_for_status()
        vectors = response.json()['embeddings']
        if len(vectors) != len(texts) or any(not vector or not all(math.isfinite(x) for x in vector) for vector in vectors):
            raise ValueError('Invalid embedding response')
        return vectors
    started = perf_counter()
    vectors = []
    for offset in range(0,len(documents),16):
        vectors.extend(embed(['search_document: '+document['title']+'\n'+document['body'] for document in documents[offset:offset+16]]))
    indexing_ms = (perf_counter()-started)*1000
    rankings = {method:{} for method in ['hash_lexical', 'learned_cosine']}
    latencies = {method:{} for method in rankings}
    for case in cases:
        cutoff = datetime.fromisoformat(case['as_of'].replace('Z','+00:00'))
        eligible = []
        for i,document in enumerate(documents):
            try:
                if all(datetime.fromisoformat(document[field].replace('Z','+00:00')) <= cutoff for field in ['published_at','available_at']):
                    eligible.append(i)
            except ValueError:
                continue
        started = perf_counter()
        query_tokens = set(rag._tokenize(case['query']))
        query_vector = rag._vectorize(case['query'])
        scores = []
        for i in eligible:
            text = documents[i]['title']+' '+documents[i]['body']
            overlap = len(query_tokens.intersection(rag._tokenize(text)))/max(1,len(query_tokens))
            if overlap:
                scores.append((cosine(query_vector,rag._vectorize(text))*.38+overlap*.28,i))
        rankings['hash_lexical'][case['id']] = [documents[i]['id'] for _,i in sorted(scores,reverse=True)[:5]]
        latencies['hash_lexical'][case['id']] = (perf_counter()-started)*1000
        started = perf_counter()
        query_embedding = embed(['search_query: '+case['query']])[0]
        scores = sorted([(cosine(query_embedding,vectors[i]),i) for i in eligible],reverse=True)
        rankings['learned_cosine'][case['id']] = [documents[i]['id'] for _,i in scores[:5]]
        latencies['learned_cosine'][case['id']] = (perf_counter()-started)*1000
    client.close()
    reports = {method:evaluate_rankings(cases,rankings[method],latencies[method]) for method in rankings}
    output = {'mode':dataset['mode'], 'dataset_sha256':sha256(raw).hexdigest(),
        'document_count':len(documents),'query_count':len(cases),'label_method':dataset['label_method'],
        'generated_at':datetime.now(timezone.utc).isoformat(),'embedding_model':identity['name'],
        'embedding_digest':identity['digest'],'dimension':len(vectors[0]),'document_indexing_ms':indexing_ms,
        'results':reports,'limitations':['Agent labels derived from titles, not an independent held-out benchmark.',
            'Hash comparator is a corpus-wide simplified lexical/hash baseline, not the full production FTS pipeline.',
            'Learned cosine always ranks candidates; no abstention calibration and no automatic promotion.',
            'News is reported source content, not independently verified financial facts.']}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(output,indent=2),encoding='utf-8')
    print(json.dumps({method:{key:value for key,value in report.items() if key != 'cases'} for method,report in reports.items()},indent=2))


if __name__ == '__main__':
    main()
