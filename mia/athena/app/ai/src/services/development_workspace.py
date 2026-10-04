"""Read-only views of the shared task sheet and existing job evidence.

No second task database, scheduler, broker calls or automatic job reruns.
"""
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[5]
# One board for MIA + AIAD at the MarketMind root (4 Oct 2026); MIA's own tracker is archived history.
_SUITE_BOARD = ROOT.parent / 'docs' / 'BOARD.md'
TRACKER = _SUITE_BOARD if _SUITE_BOARD.exists() else ROOT / 'docs' / 'PROJECT_TRACKER.md'


def task_state(value: str) -> str:
    text = re.sub(r'\s+', ' ', value.strip().upper())
    # Read the declared stage, not incidental words in its explanatory notes.
    for prefix, state in (
        ('SUPERSEDED', 'SUPERSEDED'), ('DROPPED', 'SUPERSEDED'),
        ('BLOCKED', 'BLOCKED'), ('MISSING', 'BLOCKED'),
        ('ON DISK', 'READY TO DEPLOY'), ('READY TO DEPLOY', 'READY TO DEPLOY'),
        ('PENDING DEPLOYMENT', 'READY TO DEPLOY'), ('PENDING DEPLOY', 'READY TO DEPLOY'),
        ('IN PROGRESS', 'IN PROGRESS'), ('RUNNING', 'IN PROGRESS'),
        ('IN REVIEW', 'IN REVIEW'), ('REVIEWED', 'IN REVIEW'),
        ('FLAG', 'IN REVIEW'), ('CONFIRM', 'IN REVIEW'),
        ('TODO', 'TODO'), ('BACKLOG', 'TODO'), ('OPEN', 'TODO'), ('RULE', 'RULE'),
        ('UNKNOWN', 'UNKNOWN'), ('DONE', 'DONE'),
    ):
        if re.match(rf'^{re.escape(prefix)}(?:\b|$)', text):
            # Author completion awaiting confirmation remains a review task.
            if state == 'DONE' and re.search(r'\b(?:CONFIRM\w*|REVIEW\w*)\b', text):
                return 'IN REVIEW'
            return state
    return 'UNKNOWN'


def parse_tracker(text: str) -> list[dict]:
    """Parse only declared Markdown table rows, never execute document content."""
    rows, headers, section = {}, [], ''
    for line in text.splitlines():
        if line.startswith('#'):
            section = line.lstrip('# ').strip()
            headers = []
        if not line.startswith('|'):
            continue
        cells = [part.strip() for part in re.split(r'(?<!\\)\|', line.strip().strip('|'))]
        if cells and cells[0] == 'ID':
            headers = cells
            continue
        if not headers or len(cells) != len(headers):
            continue
        match = re.match(r'^(T-\d+|R-\d+|RV-\d+|C-\d+|F-\d+|D-\d+)(?:\b|\s)', cells[0])
        if not match:
            continue
        data = dict(zip(headers, cells)); identity = match.group(1)
        reported = data.get('Status', 'TODO')
        category = 'TASK' if identity.startswith(('T-', 'C-')) else 'REVIEW' if identity.startswith('RV-') else 'REQUIREMENT' if identity.startswith('R-') else 'FINDING' if identity.startswith('F-') else 'DECISION'
        row = {'id': identity, 'requirement_id': re.findall(r'R-\d+', cells[0]),
            'title': data.get('Requirement / task') or data.get('Task') or data.get('Item') or data.get('Requirement') or data.get('Finding') or data.get('Decision') or identity,
            'owner': data.get('Owner') or data.get('Via') or data.get('Raised by') or data.get('By') or 'Unassigned',
            'reviewer': data.get('Reviewer') or 'See handoff', 'state': task_state(reported),
            'reported_status': reported, 'category': category, 'section': section,
            'priority': 'P0' if 'P0' in section or 'P0' in data.get('Task', '') else 'P1' if 'P1' in section or 'Current UI' in section else 'BACKLOG',
            'scope': '\n'.join(dict.fromkeys(value for value in (
                data.get('Scope / acceptance'), data.get('Links / notes'),
                data.get('Tasks'), data.get('Notes'),
            ) if value and value != '—')),
            'source': TRACKER.name}
        rows.setdefault(identity, row)
    return list(rows.values())


@lru_cache(maxsize=2)
def _board(path: str, modified: int, size: int) -> dict:
    content = Path(path).read_text(encoding='utf-8')
    items = parse_tracker(content)
    tasks = [row for row in items if row['category'] in {'TASK', 'REVIEW'}]
    counts = dict(Counter(row['state'] for row in tasks))
    return {'items': items, 'counts': counts, 'task_count': len(tasks),
        'done_count': counts.get('DONE', 0), 'source': TRACKER.name,
        'revision': sha256(content.encode()).hexdigest(), 'read_only': True,
        'completion_basis': 'Reported task status; IN REVIEW is not independently accepted completion.',
        'updated_at': datetime.fromtimestamp(modified / 1e9, timezone.utc).isoformat()}


def board_snapshot() -> dict:
    stat = TRACKER.stat()
    return _board(str(TRACKER), stat.st_mtime_ns, stat.st_size)


def batch_snapshot() -> dict:
    from src.services import market_feed, knowledge_bridge, trade_journal, knowledge_client as rag_repository
    from src.controllers.knowledge_controller import _knowledge_sync_state
    now = datetime.now(timezone.utc).isoformat()
    news = market_feed.news_ingestion_scheduler_state()
    jobs = [{
        'id': 'news-ingestion', 'name': 'Market news collection', 'owner': 'Athena / News',
        'status': 'RUNNING' if news.get('running') else str(news.get('lastStatus', 'UNKNOWN')).upper(),
        'enabled': news.get('enabled'), 'last_run_at': news.get('lastRunAt'),
        'next_run_at': news.get('nextRunAt'), 'interval_seconds': news.get('intervalSeconds'),
        'duration_ms': news.get('lastDurationMs'), 'run_count': news.get('runs'),
        'has_error': bool(news.get('lastError')), 'error': 'See central Operations for sanitised failure details.' if news.get('lastError') else None,
        'result': {'published_events': news.get('publishedEvents')}, 'history': [],
        'coverage': 'Current process scheduler state; a durable per-run news history is not available.',
        'source': 'market_feed.py:news_ingestion_scheduler_state', 'href': '/news'},
        {'id': 'knowledge-sync', 'name': 'Research index sync', 'owner': 'Athena / RAG',
         'status': 'RUNNING' if _knowledge_sync_state.get('running') else str(_knowledge_sync_state.get('lastStatus', 'UNKNOWN')).upper(),
         'last_run_at': _knowledge_sync_state.get('startedAt'), 'finished_at': _knowledge_sync_state.get('finishedAt'),
         'interval_seconds': None, 'history': [], 'result': {}, 'coverage': 'Manual job; current process status only.',
         'source': 'knowledge_controller.py:_knowledge_sync_state', 'href': '/data'}]
    intake = {'id': 'knowledge-intake', 'name': 'Decision evidence intake', 'owner': 'Athena / RAG',
        'status': 'UNKNOWN', 'interval_seconds': 120, 'history': [], 'result': {},
        'coverage': 'Latest stored intake runs, bounded to 20. No complete historical backfill claim.',
        'source': 'knowledge_bridge.py / rag_intake_runs', 'href': '/data'}
    try:
        with rag_repository._connect_db() as connection:
            rows = connection.execute('SELECT created_at,result_json FROM rag_intake_runs ORDER BY created_at DESC LIMIT 20').fetchall()
            queue = dict(connection.execute('SELECT status,COUNT(*) FROM rag_intake GROUP BY status').fetchall())
        for stamp, raw in rows:
            value = json.loads(raw)
            intake['history'].append({'at': stamp, 'status': value.get('status', 'UNKNOWN'),
                'observed': value.get('observed'), 'indexed': value.get('indexed'),
                'error_count': len(value.get('errors') or [])})
        intake.update(status=intake['history'][0]['status'] if rows else 'NO_RUNS',
            last_run_at=rows[0][0] if rows else None, result={'queue': queue},
            worker_running=bool(knowledge_bridge._worker and knowledge_bridge._worker.is_alive()))
    except Exception as error:
        intake.update(status='UNAVAILABLE', error=type(error).__name__)
    jobs.append(intake)
    jobs.append({'id': 'broker-fill-capture', 'name': 'Broker fill capture', 'owner': 'Athena / Portfolio',
        'status': 'WORKER_RUNNING' if trade_journal._worker and trade_journal._worker.is_alive() else 'WORKER_STOPPED',
        'interval_seconds': 60, 'history': [], 'result': {},
        'coverage': 'Worker liveness only; successful account capture is verified in Portfolio. No account data is returned here.',
        'source': 'trade_journal.py', 'href': '/portfolio'})
    return {'observed_at': now, 'jobs': jobs, 'read_only': True,
        'limitations': ['Opening this page does not run jobs or call a broker.', 'Unknown schedule or missing history is not a successful run.',
            'Daily reference comparison is pending T-028; model training is not scheduled.']}
