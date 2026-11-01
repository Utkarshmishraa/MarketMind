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
# T-2589 (owner 1 Nov 2026: "I have to keep asking for board update"): the host's deploy log, one row per deploy,
# rollback, hotfix or collector deploy. In Docker the host folder local-data/deploy-smoke is mounted read-only
# (MIA_DEPLOY_LOG_FILE, the same pattern as the board); in a checkout it is read in place. Never git in a container.
DEPLOY_LOG = Path(os.getenv('MIA_DEPLOY_LOG_FILE') or ROOT.parent / 'local-data' / 'deploy-smoke' / 'deploy-log.tsv')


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
    for row in tasks:   # T-2589: the server's one waiting rule travels with the row (the page never re-decides it)
        row['waits_on_owner'] = _waits_on_owner(row)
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
           'recent_days': 14,    # finished tickets sent (the page shows the last 7)
           'todo_rows': 12,      # still-to-do rows sent (the true count is in `counts`)
           'releases': 10}       # T-2589: the newest releases (deploy-log rows) the summary sends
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


# T-2589 (1 Nov: T-2269 "Owner decision 29 Oct ~19:30 IST: REFUSE in session, merge as built" counted as Needs you): a
# status that RECORDS an owner decision is not waiting; one that ASKS still is, even next to a recorded one.
_ASKS_OWNER = re.compile(r'\bneeds (the )?(owner|user)\b|\bawaiting (the )?(owner|user)\b|\b(owner|user)\s+(to decide|to approve|action)\b'
                         r'|\b(owner|user) decision\s*[:\-–—]\s*(blocked|open|pending|needed|wanted)\b', re.I)
_DECIDED = re.compile(r'\b(owner|user)\s+(decision|decided|chose|approved|said|answered)\s*(on\s+)?\d{1,2}\s+[a-z]{3}'
                      r'|\b(owner|user),?\s+\d{1,2}\s+[a-z]{3}[a-z]*(\s+20\d\d)?\b[^:\n]{0,30}:'
                      r'|\b(owner|user)\s+(chose|decided|approved)\b|\bdecided\b', re.I)


def _status_waits(status: str) -> bool:
    return bool(_ASKS_OWNER.search(status) or (_WAITS_ON_OWNER.search(status) and not _DECIDED.search(status)))


def _waits_on_owner(row: dict) -> bool:
    return row['state'] in _OPEN and (row['owner'].strip().lower().startswith('user') or _status_waits(row['reported_status']))


def _priority_rank(row: dict) -> int:
    m = re.match(r'^\s*(?:\*\*)?\s*P([0-3])\b', row['title'], re.I)
    return int(m.group(1)) if m else 4


def waiting_on_owner(items: list[dict]) -> list[dict]:
    """The one rule for what waits on the owner (T-2589: the Dev board and the CURRENT_STATE status block both use it):
    the open decisions, then the open tasks the owner holds or whose status says they wait on the owner."""
    tasks = [r for r in items if r['category'] in {'TASK', 'REVIEW'}]
    decisions = [r for r in items if r['category'] == 'DECISION' and not _CLOSED_DECISION.match(r['reported_status'].strip())]
    return decisions + [r for r in tasks if _waits_on_owner(r)]


# --- T-2589 / T-2554: releases from the host's deploy log -------------------------------------------------------------
_HEX = re.compile(r'[0-9a-f]{7,40}')
_NAMED_SHA = re.compile(r'(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])')
_SHIPPED_STATES = {'IN REVIEW', 'READY TO DEPLOY', 'DONE'}
_STAGE_ORDER = ('done', 'built', 'started', 'created')   # the newest move of a ticket first
SHA_KEY = 7   # commits are compared on their first 7 characters (the log writes 8 or 9, the board 8 or 9)


def _iso_time(value: str) -> datetime | None:
    """The deploy log's time (PowerShell `Get-Date -Format o`: 7 fraction digits) as an aware datetime, else None."""
    text = re.sub(r'(\.\d{6})\d+', r'\1', value.strip())
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def parse_deploy_log(text: str) -> list[dict]:
    """deploy-log.tsv rows, oldest first: time, commit, services, outcome, folder, lane, evidence, the AIAD lock and
    (since T-2589) `commits <sha8,...>`: the commits since the previous release. A row without a time or commit is
    skipped."""
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.split('\t')]
        if len(cells) < 4 or not _HEX.fullmatch(cells[1].lower()):
            continue
        moment = _iso_time(cells[0])
        if moment is None:
            continue
        commits = []
        for cell in cells[7:]:
            if cell.startswith('commits '):
                commits = [c for c in re.split(r'[,\s]+', cell[len('commits '):].lower()) if _HEX.fullmatch(c)]
        rows.append({'time': moment.isoformat(), 'at': moment, 'sha': cells[1].lower(), 'sha8': cells[1].lower()[:8],
                     'services': cells[2] or 'all', 'outcome': cells[3], 'lane': cells[5] if len(cells) > 5 else '',
                     'evidence': cells[6] if len(cells) > 6 else '', 'commits': commits})
    return rows


def outcome_words(row: dict) -> tuple[str, str]:
    """(plain words, tone) of a deploy-log row: 'deployed, check passed', 'rolled back to X', 'hotfix: web, check
    passed', ...; tone is ok | failed | rollback | other."""
    text, lane, services = row['outcome'].upper(), row['lane'], row['services']
    if text.startswith('ROLLBACK'):
        after = re.search(r'AFTER\s+([0-9A-F]{7,40})', text)
        return (f"rolled back to {row['sha8']}" + (f" after {after.group(1).lower()[:8]}" if after else '')), 'rollback'
    if text.startswith('DEPLOYED'):
        check = 'check passed' if 'PASSED' in text else 'no check recorded'
        if lane in ('hotfix', 'emergency'):
            return f"{'emergency fix' if lane == 'emergency' else 'hotfix'}: {services}, {check}", 'ok'
        if lane.startswith('collector') or services == 'collector':
            return f'collector deployed, {check}', 'ok'
        if 'same images' in row['evidence']:
            return f'started from the same images, {check}', 'ok'
        return (f'deployed, {check}' if services == 'all' else f'deployed ({services}), {check}'), 'ok'
    if text.startswith('SMOKE FAILED'):
        return 'deployed, check failed', 'failed'
    if text.startswith('NOT DEPLOYED'):
        return 'not deployed: the deploy stopped', 'failed'
    if text.startswith('RECORD CORRECTED'):
        return 'deploy record corrected', 'other'
    return row['outcome'].split('(')[0].strip().lower() or 'no outcome written', 'other'


def _row_reason(row: dict) -> str:
    """The deploy row's own words when no ticket names its commits: the reason it carries, else what it changed."""
    reason = re.match(r'^\s*reason:\s*(.+)$', row['evidence'], re.I)
    if reason:
        return reason.group(1).strip()
    what = 'every service' if row['services'] == 'all' else row['services']
    return f"{what} at {row['sha8']}; no ticket names this commit"


def _ticket_shas(items: list[dict]) -> dict[str, set[str]]:
    """{ticket id: the commits (first 7 characters) its status or notes name}, for built and finished tickets."""
    out = {}
    for r in items:
        if r['category'] in {'TASK', 'REVIEW'} and r['state'] in _SHIPPED_STATES:
            text = f"{r['reported_status']}\n{r['scope']}"
            named = {m[:SHA_KEY] for m in _NAMED_SHA.findall(text) if re.search(r'\d', m)}
            if named:
                out[r['id']] = named
    return out


def releases(log_rows: list[dict], items: list[dict], limit: int) -> list[dict]:
    """The newest `limit` releases, newest first. What shipped: the built or finished tickets whose status or notes name
    the release's commit or a commit the log lists between it and the previous release; each ticket goes to the first
    passed release that names it (a later restart of the same commit lists none). Without a match: the row's reason."""
    named, by_id = _ticket_shas(items), {r['id']: r for r in items}
    taken, out = set(), []
    for row in log_rows:
        words, tone = outcome_words(row)
        keys = {row['sha'][:SHA_KEY], *(c[:SHA_KEY] for c in row['commits'])}
        shipped = []
        if tone == 'ok':
            shipped = sorted(t for t, shas in named.items() if t not in taken and shas & keys)
            taken.update(shipped)
        out.append({'time': row['time'], 'sha8': row['sha8'], 'services': row['services'], 'outcome': words,
                    'tone': tone, 'lane': row['lane'], 'commits_known': bool(row['commits']),
                    'tickets': [{'id': t, 'title': by_id[t]['title'], 'state': by_id[t]['state']} for t in shipped],
                    'note': '' if shipped else _row_reason(row)})
    return out[::-1][:limit]


def ist_day_of(moment: datetime) -> str:
    return (moment.astimezone(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()


def today_activity(log_rows: list[dict], items: list[dict], today: str, cap: int) -> dict:
    """The Today line: the releases today (IST) and the tickets whose status changed today, from the board's generated
    dates table (T-1625), each ticket once by its newest move (done, built, started, created)."""
    changed = []
    for r in items:
        if r['category'] in {'TASK', 'REVIEW'}:
            move = next((k for k in _STAGE_ORDER if r['dates'].get(k) == today), None)
            if move:
                changed.append({'id': r['id'], 'title': r['title'], 'change': move})
    changed.sort(key=lambda c: (_STAGE_ORDER.index(c['change']), c['id']))
    return {'day': today, 'releases': sum(1 for row in log_rows if ist_day_of(row['at']) == today),
            'moves': dict(Counter(c['change'] for c in changed)), 'changed_count': len(changed),
            'changed': changed[:cap]}


def read_deploy_log(path: Path | None = None) -> tuple[list[dict], str | None]:
    """(rows oldest first, None), or ([], why in words) when the log cannot be read here."""
    try:
        return parse_deploy_log((path or DEPLOY_LOG).read_text(encoding='utf-8', errors='replace')), None
    except FileNotFoundError:
        return [], 'No deploy log here yet (every deploy writes it on the host).'
    except OSError:
        return [], 'The deploy log could not be read here.'


@lru_cache(maxsize=4)
def _log_rows(path: str, modified: int, size: int) -> tuple[list[dict], str | None]:
    return read_deploy_log(Path(path))


def _log_stat() -> tuple[str, int, int]:
    try:
        stat = DEPLOY_LOG.stat()
        return str(DEPLOY_LOG), stat.st_mtime_ns, stat.st_size
    except OSError:
        return str(DEPLOY_LOG), 0, -1


# T-2589 (owner 1 Nov 2026: "95 to do" but the tickets could not be seen): every count on the Development page opens
# its full list. ONE rule per section, used by both the counts and the lists, so they can never disagree.
SECTIONS = ('needs_you', 'in_progress', 'todo', 'built', 'finished_week')
SECTION_PAGE_MAX = 500   # the most rows one section page sends


def board_sections(items: list[dict], today: str) -> dict[str, list[dict]]:
    """{section id: its tickets, in the order the page lists them}: needs you (open decisions and tasks waiting on the
    owner, priority first), being built now (IN PROGRESS, not waiting on the owner), still to do (TODO / BLOCKED, not
    waiting on the owner, priority first), built and waiting for a live check (IN REVIEW / READY TO DEPLOY, newest
    first) and finished this week (DONE within SUMMARY['week_days'], newest first)."""
    tasks = [r for r in items if r['category'] in {'TASK', 'REVIEW'}]
    waiting = sorted(waiting_on_owner(items), key=lambda r: (_priority_rank(r), r['dates'].get('created', '')))
    waiting_ids = {r['id'] for r in waiting}
    building = sorted((r for r in tasks if r['state'] == 'IN PROGRESS' and r['id'] not in waiting_ids),
                      key=lambda r: (_priority_rank(r), r['dates'].get('started', '')))
    todo = sorted((r for r in tasks if r['state'] in {'TODO', 'BLOCKED'} and r['id'] not in waiting_ids),
                  key=lambda r: (_priority_rank(r), r['dates'].get('created', '')))
    built = sorted((r for r in tasks if r['state'] in _BUILT), key=lambda r: r['dates'].get('built', ''), reverse=True)
    week = (date.fromisoformat(today) - timedelta(days=SUMMARY['week_days'])).isoformat()
    finished = sorted((r for r in tasks if r['state'] == 'DONE' and week <= r['dates'].get('done', '') <= today),
                      key=lambda r: r['dates']['done'], reverse=True)
    return {'needs_you': waiting, 'in_progress': building, 'todo': todo, 'built': built, 'finished_week': finished}


@lru_cache(maxsize=4)
def _sections(path: str, modified: int, size: int, today: str) -> dict[str, list[dict]]:
    return board_sections(_board(path, modified, size)['items'], today)


def section_page(section: str, offset: int = 0, limit: int = 100, q: str = '', today: str | None = None) -> dict:
    """One page of one section's full list (the rows behind its count), optionally narrowed by words (id, title,
    status, details). `total` is the section's count (the same rule as the summary's counts); `matched` after the
    words. KeyError for an unknown section."""
    if section not in SECTIONS:
        raise KeyError(section)
    stat = TRACKER.stat()
    rows = _sections(str(TRACKER), stat.st_mtime_ns, stat.st_size, today or ist_today().isoformat())[section]
    words = (q or '').strip().lower()
    found = [r for r in rows if words in f"{r['id']} {r['title']} {r['reported_status']} {r['scope']}".lower()] if words else rows
    offset, limit = max(0, int(offset)), max(1, min(int(limit), SECTION_PAGE_MAX))
    board = _board(str(TRACKER), stat.st_mtime_ns, stat.st_size)
    return {'section': section, 'total': len(rows), 'matched': len(found), 'offset': offset, 'limit': limit,
            'items': found[offset:offset + limit], 'q': words, 'source': board['source'], 'revision': board['revision'],
            'read_only': True}


@lru_cache(maxsize=4)
def _summary(path: str, modified: int, size: int, today: str, cap: int, log: tuple[str, int, int]) -> dict:
    board = _board(path, modified, size)
    day = date.fromisoformat(today)
    tasks = [r for r in board['items'] if r['category'] in {'TASK', 'REVIEW'}]
    sections = _sections(path, modified, size, today)
    first = (day - timedelta(days=SUMMARY['recent_days'])).isoformat()
    recent = sorted((r for r in tasks if r['state'] == 'DONE' and first <= r['dates'].get('done', '') <= today),
                    key=lambda r: r['dates']['done'], reverse=True)
    counts = {**{name: len(rows) for name, rows in sections.items()}, 'finished_recent': len(recent),
              'by_state': board['counts']}
    items = (sections['needs_you'][:cap] + sections['in_progress'][:cap] + sections['todo'][:SUMMARY['todo_rows']]
             + recent[:cap])
    log_rows, log_problem = _log_rows(*log)
    return {'items': items, 'counts': counts, 'row_cap': cap, 'sections': list(SECTIONS),
            'releases': releases(log_rows, board['items'], SUMMARY['releases']),
            'releases_basis': log_problem or ('One row per deploy, rollback or hotfix, from the host deploy log. What '
                                              'shipped: the tickets whose notes name its commit.'),
            'releases_revision': sha256(f'{log[1]}:{log[2]}'.encode()).hexdigest()[:16],
            'today_activity': today_activity(log_rows, board['items'], today, cap),
            'today': today, 'source': board['source'], 'revision': board['revision'], 'updated_at': board['updated_at'],
            'read_only': True}

def board_summary(today: str | None = None) -> dict:
    """The first view of the Development page: the owner-waiting, in-progress, top still-to-do and recently finished
    rows (full rows; the web read trims them), the true counts, the newest releases and today's activity (T-2589);
    each section sends at most the newest N rows (T-2476). Kept per board-file stat, deploy-log stat and IST day."""
    stat = TRACKER.stat()
    return _summary(str(TRACKER), stat.st_mtime_ns, stat.st_size, today or ist_today().isoformat(), _summary_rows(),
                    _log_stat())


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
    # Jobs that run in AIAD (news, evidence intake, knowledge refresh), shown here so one page covers all.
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
