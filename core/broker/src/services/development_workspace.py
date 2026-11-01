"""Read-only views of the shared task sheet and existing job evidence.

No second task database, scheduler, broker calls or automatic job reruns.
"""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json
import os
import re

ROOT = Path(__file__).resolve().parents[3]
# One board for MIA + AIAD at the MarketMind root (4 Oct 2026). T-2358: in Docker the live board is the checkout's
# docs folder mounted read-only (MIA_BOARD_FILE), never a copy built into the image, so a tasks.py write shows at once.
TRACKER = Path(os.getenv('MIA_BOARD_FILE') or ROOT.parent / 'docs' / 'BOARD.md')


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
            # DONE stays a review task only when the status says the review is still outstanding
            # ("review pending", "awaiting review", "— confirm"); "reviewed by …", "approved", "superseded" are done.
            if state == 'DONE' and re.search(r'REVIEW PENDING|PENDING REVIEW|AWAITING REVIEW|NEEDS REVIEW|'
                                             r'REVIEW NEEDED|UNREVIEWED|\bCONFIRM\b', text):
                return 'IN REVIEW'
            return state
    return 'UNKNOWN'


def split_row(line: str) -> list[str]:
    """Split one Markdown table row into cells. A `|` separates cells unless it is escaped (backslash-pipe) or
    inside a backtick code span (FT-11: rows such as `marketmind data export|import` lost five tickets)."""
    text = line.strip()
    if text.startswith('|'):
        text = text[1:]
    if text.endswith('|') and not text.endswith('\\|'):
        text = text[:-1]
    cells, current, in_code, i = [], [], False, 0
    while i < len(text):
        ch = text[i]
        if ch == '\\' and i + 1 < len(text) and text[i + 1] == '|':
            current.append('|')
            i += 2
            continue
        if ch == '`':
            in_code = not in_code
        if ch == '|' and not in_code:
            cells.append(''.join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    cells.append(''.join(current).strip())
    return cells


# T-1625: scripts/tasks.py ends BOARD.md with one generated table of the day each ticket was created, started
# (IN PROGRESS), built (IN REVIEW) and done (DONE / SUPERSEDED). A blank cell is a date not known. This is its one parser
# (tasks.py reads it back through this module too).
DATES_START, DATES_END = '<!-- dates:start -->', '<!-- dates:end -->'
DATE_KEYS = ('created', 'started', 'built', 'done')


def status_dates(text: str) -> dict:
    """{ticket id: {created/started/built/done: 'YYYY-MM-DD'}} from the dates table; {} when the board has none."""
    start = text.rfind('\n' + DATES_START + '\n')
    if start < 0:
        return {}
    end = text.find('\n' + DATES_END, start)
    out = {}
    for line in text[start:end if end >= 0 else len(text)].splitlines():
        cells = split_row(line) if line.startswith('|') else []
        if len(cells) == 1 + len(DATE_KEYS) and re.fullmatch(r'(?:T|R|RV|C|F|D)-\d+', cells[0]):
            out[cells[0]] = {k: v for k, v in zip(DATE_KEYS, cells[1:]) if re.fullmatch(r'20\d\d-\d\d-\d\d', v)}
    return out


# T-2360 (owner 30 Oct 2026: "tickets should be priorities and assigned severity"): severity is the impact, kept apart
# from the priority (the order of work). It is a marker right after the title's priority prefix, "P2 · S2 · title",
# written by `scripts/tasks.py add|update --severity`; a ticket without one has no severity yet. This is its one parser
# (tasks.py rebuilds titles through split_severity too).
SEVERITY_WORDS = {'S1': 'trading data, money or safety', 'S2': 'page or feature broken',
                  'S3': 'slow, cosmetic or tooling'}
_SEVERITY_RX = re.compile(r'^(\s*(?:\*\*)?\s*P[0-3]\b\s*[·:\-–—]?\s*)?(?:(S[1-3])\b\s*[·:\-–—]\s*)?(.*)$', re.S | re.I)


def split_severity(title: str) -> tuple[str, str | None, str]:
    """(priority prefix as written, 'S1'|'S2'|'S3' or None, the rest of the title)."""
    m = _SEVERITY_RX.match(title or '')
    return m.group(1) or '', m.group(2).upper() if m.group(2) else None, m.group(3)


def parse_tracker(text: str) -> list[dict]:
    """Parse only declared Markdown table rows, never execute document content. Each row carries `dates` (T-1625):
    the known status dates, {} when none are known."""
    dates = status_dates(text)
    rows, headers, section = {}, [], ''
    for line in text.splitlines():
        if line.startswith('#'):
            section = line.lstrip('# ').strip()
            headers = []
        if not line.startswith('|'):
            continue
        cells = split_row(line)
        if cells and cells[0] == 'ID':
            headers = cells
            continue
        if not headers:
            continue
        match = re.match(r'^(T-\d+|R-\d+|RV-\d+|C-\d+|F-\d+|D-\d+)(?:\b|\s)', cells[0])
        if not match:
            continue
        # FT-11: a ticket row is never dropped for having the wrong number of cells. Too many (a stray `|` that
        # code-span aware splitting could not absorb): fold the surplus into the last column. Too few: pad.
        if len(cells) > len(headers):
            cells = cells[:len(headers) - 1] + [' | '.join(cells[len(headers) - 1:])]
        elif len(cells) < len(headers):
            cells = cells + [''] * (len(headers) - len(cells))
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
            'source': TRACKER.name, 'dates': dates.get(identity, {})}
        severity = split_severity(row['title'])[1]   # T-2360: None = not set
        row.update(severity=severity, severity_word=SEVERITY_WORDS.get(severity))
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


# T-2444 (owner 30 Oct 2026: a fast summary first on the Dev board): the few rows the first view draws, picked from the
# SAME parsed board (_board, no second parser), so the page does not read the whole 1.7 MB list to show them. The page
# runs its own view rules (lib/dev-board-view.js boardView) over these rows; here only WHICH rows and the true counts.
SUMMARY = {'week_days': 7,       # the page's "finished this week" window (lib/dev-board-view.js VIEW.recentDays); its true count is counts.finished_week
           'recent_days': 14,    # finished tickets sent (the page shows the last 7; the history strip covers these 14)
           'todo_rows': 12,      # still-to-do rows sent (the true count is in `counts`)
           'history_days': 14}   # days in the "closed per day" strip
# T-2476: the newest N rows of each section the summary read sends (needs you, being built, finished); the true counts
# stay in `counts`, the full list is the All tickets read. Registry: ops.dev_board_summary_rows.
SUMMARY_ROWS_ENV = 'MIA_DEV_BOARD_SUMMARY_ROWS'
SUMMARY_ROWS_DEFAULT = 40


def _summary_rows() -> int:
    try:
        return max(1, int(os.getenv(SUMMARY_ROWS_ENV, '')))
    except ValueError:
        return SUMMARY_ROWS_DEFAULT
_OPEN = {'TODO', 'UNKNOWN', 'IN PROGRESS', 'BLOCKED', 'IN REVIEW', 'READY TO DEPLOY'}
_BUILT = {'IN REVIEW', 'READY TO DEPLOY'}
_WAITS_ON_OWNER = re.compile(r'\b(owner|user)\s+(decides|decision|call|to decide|approval|approves|to approve|action)\b|\bneeds (the )?(owner|user)\b|\bawaiting (the )?(owner|user)\b', re.I)
_CLOSED_DECISION = re.compile(r'^(decided|superseded|dropped|done|withdrawn)\b', re.I)


def ist_today() -> date:
    return (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()


def _waits_on_owner(row: dict) -> bool:
    return row['state'] in _OPEN and (row['owner'].strip().lower().startswith('user') or bool(_WAITS_ON_OWNER.search(row['reported_status'])))


def _priority_rank(row: dict) -> int:
    m = re.match(r'^\s*(?:\*\*)?\s*P([0-3])\b', row['title'], re.I)
    return int(m.group(1)) if m else 4


@lru_cache(maxsize=4)
def _summary(path: str, modified: int, size: int, today: str, cap: int) -> dict:
    board = _board(path, modified, size)
    day = date.fromisoformat(today)
    tasks = [r for r in board['items'] if r['category'] in {'TASK', 'REVIEW'}]
    decisions = [r for r in board['items'] if r['category'] == 'DECISION' and not _CLOSED_DECISION.match(r['reported_status'].strip())]
    waiting = decisions + [r for r in tasks if _waits_on_owner(r)]
    waiting_ids = {r['id'] for r in waiting}
    building = [r for r in tasks if r['state'] == 'IN PROGRESS' and r['id'] not in waiting_ids]
    todo = sorted((r for r in tasks if r['state'] in {'TODO', 'BLOCKED'} and r['id'] not in waiting_ids),
                  key=lambda r: (_priority_rank(r), r['dates'].get('created', '')))
    done = [(r, r['dates'].get('done')) for r in tasks if r['state'] == 'DONE']
    first = (day - timedelta(days=SUMMARY['recent_days'])).isoformat()
    recent = sorted((r for r, d in done if d and first <= d <= today), key=lambda r: r['dates']['done'], reverse=True)
    window = (day - timedelta(days=SUMMARY['history_days'])).isoformat()
    per_day = Counter(d for _, d in done if d and window < d <= today)
    counts = {'needs_you': len(waiting), 'in_progress': len(building), 'todo': len(todo),
              'built': sum(1 for r in tasks if r['state'] in _BUILT), 'finished_recent': len(recent),
              'finished_week': sum(1 for r in recent if r['dates']['done'] >= (day - timedelta(days=SUMMARY['week_days'])).isoformat()), 'by_state': board['counts']}
    waiting_rows = sorted(waiting, key=lambda r: (_priority_rank(r), r['dates'].get('created', '')))[:cap]
    items = waiting_rows + building[:cap] + todo[:SUMMARY['todo_rows']] + recent[:cap]
    return {'items': items, 'counts': counts, 'row_cap': cap,
            'closed_per_day': [{'day': d, 'closed': per_day[d]} for d in sorted(per_day, reverse=True)],
            'today': today, 'source': board['source'], 'revision': board['revision'], 'updated_at': board['updated_at'],
            'read_only': True,
            'history_basis': 'Tickets closed per day, from the days the task database recorded. The deploy log is not readable from here.'}


def board_summary(today: str | None = None) -> dict:
    """The first view of the Development page: the owner-waiting, in-progress, top still-to-do and recently finished
    rows (full rows; the web read trims them), the true counts and the tickets closed per day; each section sends at most the newest N rows (T-2476). Kept per board-file stat
    and IST day, like board_snapshot."""
    stat = TRACKER.stat()
    return _summary(str(TRACKER), stat.st_mtime_ns, stat.st_size, today or ist_today().isoformat(), _summary_rows())


def batch_snapshot() -> dict:
    from src.services import market_feed, trade_journal
    from src.services.knowledge_client import aiad_jobs
    from src.services.news_writer import server_writes
    now = datetime.now(timezone.utc).isoformat()
    news = market_feed.news_ingestion_scheduler_state()
    # T-2142 (owner 29 Oct): since T-1159 AIAD writes the news; the server's scheduler never starts, so its row said
    # IDLE with no run for days. The news job is listed by its writer: here only when the server writes the news,
    # otherwise AIAD's own row (aiad-news, from its run records) below.
    jobs = ([{
        'id': 'news-ingestion', 'name': 'Market news collection', 'owner': 'MarketMind server / News',
        'status': 'RUNNING' if news.get('running') else str(news.get('lastStatus', 'UNKNOWN')).upper(),
        'enabled': news.get('enabled'), 'last_run_at': news.get('lastRunAt'),
        'next_run_at': news.get('nextRunAt'), 'interval_seconds': news.get('intervalSeconds'),
        'duration_ms': news.get('lastDurationMs'), 'run_count': news.get('runs'),
        'has_error': bool(news.get('lastError')), 'error': 'See central Operations for sanitised failure details.' if news.get('lastError') else None,
        'result': {'published_events': news.get('publishedEvents')}, 'history': [],
        'coverage': 'Current process scheduler state; a durable per-run news history is not available.',
        'source': 'market_feed.py:news_ingestion_scheduler_state', 'href': '/news'}] if server_writes() else [])
    # Jobs that run in AIAD (evidence intake, daily reference comparison), shown here so one page covers all.
    # T-1277: they link the in-app AI page; the separate AIAD web app (:3100) is retired (T-1225).
    for job in aiad_jobs():
        jobs.append({**job, 'href': '/news' if job.get('id') == 'aiad-news' else '/ai', 'source': 'AI service /v1/operations/jobs'})
    jobs.append({'id': 'broker-fill-capture', 'name': 'Broker fill capture', 'owner': 'MarketMind server / Portfolio',
        'status': 'WORKER_RUNNING' if trade_journal._worker and trade_journal._worker.is_alive() else 'WORKER_STOPPED',
        'interval_seconds': 60, 'history': [], 'result': {},
        'coverage': 'Worker liveness only; successful account capture is verified in Portfolio. No account data is returned here.',
        'source': 'trade_journal.py', 'href': '/portfolio'})
    return {'observed_at': now, 'jobs': jobs, 'read_only': True,
        'limitations': ['Opening this page does not run jobs or call a broker.', 'Unknown schedule or missing history is not a successful run.',
            'AI jobs are read from the AI service; if the AI service is down they show as UNAVAILABLE.', 'Model training is not scheduled.']}
