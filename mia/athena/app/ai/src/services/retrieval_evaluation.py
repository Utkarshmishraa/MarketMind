"""Offline ranking metrics. These do not measure financial prediction accuracy.

Returned metrics (mean_recall_at_k, mean_reciprocal_rank) measure document retrieval
quality only. They do not establish signal accuracy, financial edge, or live-release
readiness. See evaluate_rag.py limitations field for production constraints.
"""
from math import ceil


def evaluate_rankings(cases, rankings, latencies_ms, k=5):
    if k < 1:
        raise ValueError('k must be positive')
    details = []
    for case in cases:
        expected = set(case['expected_document_ids'])
        returned = list(dict.fromkeys(rankings[case['id']]))[:k]
        hits = expected.intersection(returned)
        rank = next((i + 1 for i, value in enumerate(returned) if value in expected), None)
        details.append({'case_id': case['id'], 'category': case['category'],
            'expected': sorted(expected), 'returned': returned,
            'recall_at_k': len(hits)/len(expected) if expected else None,
            'reciprocal_rank': 1/rank if rank else (0 if expected else None),
            'unexpected_result_on_unanswerable': bool(returned) if not expected else None,
            'latency_ms': latencies_ms[case['id']]})
    answerable = [row for row in details if row['expected']]
    empty = [row for row in details if not row['expected']]
    times = sorted(latencies_ms.values())
    return {'k': k, 'case_count': len(details), 'answerable_count': len(answerable),
        'unanswerable_count': len(empty),
        'mean_recall_at_k': sum(row['recall_at_k'] for row in answerable)/len(answerable) if answerable else None,
        'mean_reciprocal_rank': sum(row['reciprocal_rank'] for row in answerable)/len(answerable) if answerable else None,
        'unanswerable_false_result_rate': sum(row['unexpected_result_on_unanswerable'] for row in empty)/len(empty) if empty else None,
        'p50_ms': times[max(0,ceil(.5*len(times))-1)] if times else None,
        'p95_ms': times[max(0,ceil(.95*len(times))-1)] if times else None,
        'cases': details}
