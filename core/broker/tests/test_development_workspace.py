from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.controllers.development_controller import router
from src.services.development_workspace import parse_tracker


def test_development_page_reads_the_single_marketmind_board():
    from src.services.development_workspace import TRACKER
    rows = {row['id']: row for row in parse_tracker(TRACKER.read_text(encoding='utf-8'))}
    if TRACKER.name == 'BOARD.md':  # MarketMind layout: one board for MIA + AIAD
        # the board holds live work only (done rows are archived, 9 Oct cleanup): it parses, every row has a scope, and
        # owners are a known set, not free text
        assert rows and all(r['scope'] for r in rows.values() if r['category'] == 'TASK')
        assert {row['owner'] for row in rows.values() if row['category'] == 'TASK'} <= {'Claude', 'Claude B', 'Codex', 'User'}
    else:
        assert rows


def test_tracker_reads_scoped_rows_without_counting_review_as_done():
    rows = parse_tracker('''# Current UI
| ID | Requirement / task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-040 / R-037 | F&O first | Codex | Claude | IN REVIEW | No orders |
| T-041 | Fake <script> | User | Codex | BLOCKED (missing evidence) | Source |
| T-042 | Author done | Codex | Claude | DONE — confirm | Source |
''')
    assert [row['state'] for row in rows] == ['IN REVIEW','BLOCKED','IN REVIEW']
    assert rows[0]['requirement_id'] == ['R-037']
    assert rows[0]['owner'] == 'Codex'
    assert rows[1]['title'] == 'Fake <script>'  # plain data; React escapes it


def test_local_board_access_and_remote_denial(monkeypatch):
    from src.controllers import development_controller as controller
    monkeypatch.setenv('MIA_DEVELOPMENT_BOARD_ENABLED','true')
    monkeypatch.setattr(controller,'board_snapshot',lambda:{'items':[],'read_only':True})
    app=FastAPI();app.include_router(router)
    app.state.test_client=('127.0.0.1',1234)
    @app.middleware('http')
    async def test_peer(request,call_next):
        # ASGI peer simulation works with both installed Starlette versions.
        # Do not trust a forwarded header to establish local access.
        request.scope['client']=app.state.test_client
        return await call_next(request)
    with TestClient(app) as client:
        assert client.get('/development/board').json()['read_only']
        assert client.post('/development/board').status_code == 405
        monkeypatch.setenv('APP_ENV','production')
        assert client.get('/development/board').status_code == 404
    monkeypatch.delenv('APP_ENV')
    app.state.test_client=('192.0.2.1',1234)
    with TestClient(app) as client:
        assert client.get('/development/board',headers={'x-forwarded-for':'127.0.0.1'}).status_code == 404
    monkeypatch.setenv('MIA_DEVELOPMENT_BOARD_ENABLED','false')
    app.state.test_client=('127.0.0.1',1234)
    with TestClient(app) as client:
        assert client.get('/development/board').status_code == 404


def test_docker_backend_bridge_can_read_workspace_but_other_guards_still_apply(monkeypatch):
    from src.controllers import development_controller as controller
    monkeypatch.setenv('MIA_DEVELOPMENT_BOARD_ENABLED', 'true')
    monkeypatch.setenv('MARKETMIND_DOCKER_NETWORK', '1')
    monkeypatch.delenv('APP_ENV', raising=False)
    monkeypatch.setattr(controller, 'board_snapshot', lambda: {'items': [], 'read_only': True})
    app = FastAPI(); app.include_router(router)
    app.state.test_client = ('172.22.0.4', 1234)
    @app.middleware('http')
    async def test_peer(request, call_next):
        request.scope['client'] = app.state.test_client
        return await call_next(request)
    with TestClient(app) as client:
        assert client.get('/development/board').status_code == 200
        monkeypatch.setenv('APP_ENV', 'production')
        assert client.get('/development/board').status_code == 404
        monkeypatch.delenv('APP_ENV')
        monkeypatch.setenv('MIA_DEVELOPMENT_BOARD_ENABLED', 'false')
        assert client.get('/development/board').status_code == 404


def test_declared_stage_wins_over_incidental_status_notes():
    from src.services.development_workspace import task_state
    cases = {
        'TODO (missing source; review later)': 'TODO',
        'IN REVIEW (missing inputs)': 'IN REVIEW',
        'IN PROGRESS — review previous DONE evidence': 'IN PROGRESS',
        'BLOCKED — code DONE, deployment missing': 'BLOCKED',
        'DONE — deployed': 'DONE',
        'DONE — confirm': 'IN REVIEW',
        'DONE (author implementation; review pending)': 'IN REVIEW',
        'DONE (4 Oct; Codex review: approved with note)': 'DONE',
        'DONE — superseded by T-184 (5 Oct, design v2)': 'DONE',
        'DONE (4 Oct; no findings)': 'DONE',
        "DONE (4 Oct; verified by Claude at the user's request — not an independent code review)": 'DONE',
        'DONE — build complete and reviewed (5 Oct); validation moved to T-211': 'DONE',
        'DONE (5 Oct; subagent work reviewed by Claude)': 'DONE',
        'DONE (awaiting review)': 'IN REVIEW',
        'UNKNOWN — no DONE evidence': 'UNKNOWN',
        'Unrecognized status; DONE mentioned in notes': 'UNKNOWN',
        '': 'UNKNOWN',
        'SUPERSEDED by newer TODO': 'SUPERSEDED',
        'RULE': 'RULE',
        'OPEN — source check required': 'TODO',
    }
    for reported, expected in cases.items():
        assert task_state(reported) == expected, reported


def test_ready_to_deploy_is_separate_from_todo_and_done():
    from src.services.development_workspace import task_state
    for status in ('ON DISK — pending WSL deploy', 'ready to deploy (review pending)',
                   'PENDING DEPLOYMENT — manual steps', 'PENDING DEPLOY — code ready'):
        assert task_state(status) == 'READY TO DEPLOY'
    assert task_state('TODO — manual WSL steps') == 'TODO'
    assert task_state('ON DISKOVERY') == 'UNKNOWN'


def test_tracker_preserves_notes_scope_and_unknown_status():
    rows = parse_tracker('''# Current tasks
| ID | Task | Owner | Status | Notes |
|---|---|---|---|---|
| T-068 | Current board | Codex | ON DISK — pending deploy | Parser + UI; no restart |
| T-069 | Evidence | User | UNKNOWN | Not accepted as DONE |
# Scoped tasks
| ID | Task | Status | Scope / acceptance | Notes |
|---|---|---|---|---|
| T-070 | Combined | IN REVIEW | Component only | Verify deployed revision |
''')
    assert rows[0]['state'] == 'READY TO DEPLOY'
    assert rows[0]['scope'] == 'Parser + UI; no restart'
    assert rows[1]['state'] == 'UNKNOWN'
    assert rows[2]['scope'] == 'Component only\nVerify deployed revision'


def test_batch_page_lists_aiad_jobs_and_survives_aiad_outage(monkeypatch):
    from fake_aiad import install
    from src.services import development_workspace

    install(monkeypatch)
    ids = [job['id'] for job in development_workspace.batch_snapshot()['jobs']]
    assert 'aiad-knowledge-intake' in ids and 'knowledge-intake' not in ids
    aiad = [job for job in development_workspace.batch_snapshot()['jobs'] if job['source'].startswith('AI service')]
    assert aiad and all(job['href'] == '/ai' for job in aiad)   # T-1277: never the retired :3100 web app
    monkeypatch.delenv('AIAD_CLIENT_TOKEN')
    monkeypatch.setenv('MARKETMIND_NEWS_WRITER', 'server')
    jobs = {job['id']: job for job in development_workspace.batch_snapshot()['jobs']}
    assert jobs['aiad-jobs']['status'] == 'UNAVAILABLE' and 'news-ingestion' in jobs


def test_t2142_the_servers_idle_news_scheduler_is_not_listed_when_aiad_writes_the_news(monkeypatch):
    """Owner 29 Oct: Jobs showed 'Market news collection · IDLE · never run' from the server's scheduler, which never
    starts since AIAD writes the news (T-1159). The news job is listed by its writer (AIAD's aiad-news row)."""
    from src.services import development_workspace, knowledge_client

    monkeypatch.delenv('MARKETMIND_NEWS_WRITER', raising=False)   # unset = AIAD writes the news
    monkeypatch.setattr(knowledge_client, 'aiad_jobs', lambda: [
        {'id': 'aiad-news', 'name': 'Market news collection', 'status': 'OK', 'last_run_at': '2026-10-28T21:41:00+00:00'}])
    jobs = {job['id']: job for job in development_workspace.batch_snapshot()['jobs']}
    assert 'news-ingestion' not in jobs
    assert jobs['aiad-news']['status'] == 'OK' and jobs['aiad-news']['href'] == '/news'


def test_t2149_the_servers_knowledge_publish_job_and_routes_are_retired(monkeypatch):
    """T-2149: 'Publish MIA data to AIAD knowledge' republished the read-only server news.db (AIAD writes the news and
    owns knowledge: its news job, intake and the T-2143 knowledge_refresh). Jobs no longer lists it and the server has
    no /knowledge/sync route."""
    from src.controllers import knowledge_controller
    from src.services import development_workspace, knowledge_client

    monkeypatch.setattr(knowledge_client, 'aiad_jobs', lambda: [])
    ids = [job['id'] for job in development_workspace.batch_snapshot()['jobs']]
    assert 'knowledge-sync' not in ids
    paths = {route.path for route in knowledge_controller.router.routes}
    assert '/knowledge/sync' not in paths and '/knowledge/sync/status' not in paths
    assert '/knowledge/search' in paths
    assert not hasattr(knowledge_client, 'sync_knowledge')


def test_rows_with_extra_pipes_or_missing_cells_are_not_dropped():
    """FT-11: pipes inside code spans, escaped pipes, a short row and a long row all stay on the board."""
    rows = parse_tracker(r'''# Open
| ID | Requirement / task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-1 | Use `marketmind data export|import` here | Claude | User | IN REVIEW | scope |
| T-2 | Escaped a \| b | Claude | User | DONE | scope |
| T-3 | Short row | Claude | Codex | DONE |
| T-4 | Stray | pipe | Claude | User | DONE | scope with | extra cells |
''')
    assert [r['id'] for r in rows] == ['T-1', 'T-2', 'T-3', 'T-4']
    assert rows[0]['title'] == 'Use `marketmind data export|import` here' and rows[0]['state'] == 'IN REVIEW'
    assert rows[1]['title'] == 'Escaped a | b'
    assert rows[2]['state'] == 'DONE'


def test_every_ticket_row_of_the_real_board_is_counted():
    from src.services.development_workspace import TRACKER
    if TRACKER.name != 'BOARD.md':
        return
    import re
    text = TRACKER.read_text(encoding='utf-8')
    expected = {m.group(1) for m in re.finditer(r'^\| (T-\d+)\b', text, re.M)}
    parsed = {r['id'] for r in parse_tracker(text) if r['category'] == 'TASK'}
    assert expected <= parsed, sorted(expected - parsed)


def test_board_is_read_live_from_mia_board_file(tmp_path, monkeypatch):
    # T-2358 (owner 30 Oct: the Development page lagged every build): the board path comes from MIA_BOARD_FILE (the
    # read-only docs bind in Docker) and a rewrite of that file shows on the next read, with no rebuild or restart
    import importlib
    from src.services import development_workspace as workspace
    board = tmp_path / 'BOARD.md'
    head = '| ID | Requirement / task | Owner | Reviewer | Status | Scope / acceptance |\n|---|---|---|---|---|---|\n'
    board.write_text(head + '| T-001 | First | Claude | Claude | TODO | Source |\n', encoding='utf-8')
    monkeypatch.setenv('MIA_BOARD_FILE', str(board))
    workspace = importlib.reload(workspace)
    try:
        assert workspace.TRACKER == board
        assert workspace.board_snapshot()['counts'] == {'TODO': 1}
        replacement = tmp_path / 'BOARD.md.tmp'   # tasks.py replaces the board by rename
        replacement.write_text(head + '| T-001 | First | Claude | Claude | DONE | Source |\n'
                               '| T-002 | Second | Claude | Claude | TODO | Source |\n', encoding='utf-8')
        replacement.replace(board)
        assert workspace.board_snapshot()['counts'] == {'DONE': 1, 'TODO': 1}
    finally:
        monkeypatch.delenv('MIA_BOARD_FILE')
        importlib.reload(workspace)
