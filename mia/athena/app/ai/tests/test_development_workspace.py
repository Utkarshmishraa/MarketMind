from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.controllers.development_controller import router
from src.services.development_workspace import parse_tracker


def test_development_page_reads_the_single_marketmind_board():
    from src.services.development_workspace import TRACKER
    rows = {row['id']: row for row in parse_tracker(TRACKER.read_text(encoding='utf-8'))}
    if TRACKER.name == 'BOARD.md':  # MarketMind layout: one board for MIA + AIAD
        # T-083 moved from Codex to Claude B on 5 Oct (Codex unavailable); owners are a known set, not free text.
        assert rows['T-083']['owner'] in {'Codex', 'Claude B', 'Claude'} and rows['T-083']['scope']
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
    monkeypatch.delenv('AIAD_CLIENT_TOKEN')
    jobs = {job['id']: job for job in development_workspace.batch_snapshot()['jobs']}
    assert jobs['aiad-jobs']['status'] == 'UNAVAILABLE' and 'news-ingestion' in jobs
