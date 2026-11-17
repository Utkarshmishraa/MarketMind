"""T-2589 / T-2554 (owner 1 Nov 2026: "our board still doesn't feel dynamic"; "95 to do" but the tickets could not be
seen): the Development summary serves the releases from the host deploy log and today's activity, every section's count
comes from the same rule as its full list (paged by GET /development/summary?section=), and a status that RECORDS an
owner decision no longer counts as waiting on the owner.

Old code: the summary served tickets closed per day and said the deploy log was not readable; there was no section
read (the page listed only the capped rows); T-2269's "Owner decision 29 Oct ...: REFUSE in session" counted as Needs
you. Fixture board and fixture deploy log, fixed day."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services import development_workspace as dw

TODAY = '2026-11-01'
HEAD = '| ID | Task | Owner | Reviewer | Status | Scope / acceptance |\n|---|---|---|---|---|---|\n'


def board(rows, dates):
    table = '\n'.join(f'| {i} | {t} | {o} | Claude | {s} | {scope} |' for i, t, o, s, scope in rows)
    stamp = '\n'.join(f'| {i} | {c} | {st} | {b} | {d} |' for i, (c, st, b, d) in dates.items())
    return (f'# Board\n\n## P1 work\n{HEAD}{table}\n\n## When each ticket changed status\n\n<!-- dates:start -->\n'
            f'| Ticket | Created | Started | Built | Done |\n|---|---|---|---|---|\n{stamp}\n<!-- dates:end -->\n')


# PowerShell `Get-Date -Format o` times (7 fraction digits); column 9 = the commits since the previous passed release
LOG = '\n'.join('\t'.join(cells) for cells in [
    ['2026-10-31T19:05:00.1234567+05:30', 'aaaa1111b', 'all', 'DEPLOYED, smoke passed (Run-Docker exit 0)', 'd:/x',
     'deploy/gate', 'gate: x', 'aiad-lock none'],                                         # an old row: no commits column
    ['2026-10-31T20:26:02.7217994+05:30', 'bbbb2222c', 'all', 'ROLLBACK after cccc3333d (smoke exit 0, Run-Docker exit 0)',
     'd:/y', 'auto-rollback', 'good: last-good.txt', 'aiad-lock none', 'commits none'],
    ['2026-11-01T07:56:43.9462059+05:30', 'dddd4444e', 'web', 'DEPLOYED, smoke passed (Run-Docker exit 0)', 'd:/z',
     'hotfix', 'd:/hotfix/x', 'aiad-lock none', 'commits dddd4444,eeee5555'],
    ['2026-11-01T08:12:16.0393014+05:30', 'ffff6666a', 'all', 'DEPLOYED, smoke passed, ideas watch passed (Run-Docker exit 0)',
     'd:/w', 'deploy/gate', 'gate: y', 'aiad-lock none', 'commits ffff6666,eeee5555'],
    ['2026-11-01T08:30:00.0000000+05:30', 'ffff6666a', 'all', 'DEPLOYED, smoke passed (Run-Docker direct)', 'd:/v',
     'allow-in-session', 'reason: mm start: the morning start of the stopped stack (same images)', 'aiad-lock none', 'commits none'],
    ['not a time', 'ffff6666a', 'all', 'DEPLOYED', '', '', '', ''],                        # skipped
]) + '\n'

TICKETS = board([
    ('T-1', 'P2 · Old work', 'Claude', 'DONE', 'merged aaaa1111'),
    ('T-2', 'P1 · Web fix', 'Claude', 'IN REVIEW eeee5555', 'branch x'),
    ('T-3', 'P2 · Ideas thing', 'Claude', 'DONE', 'live in ffff6666 (deploy)'),
    ('T-4', 'P2 · Not built yet', 'Claude', 'TODO', 'names ffff6666 but is not built'),
], {'T-2': ('2026-10-30', '2026-10-31', '2026-11-01', ''), 'T-3': ('', '', '', '2026-11-01'), 'T-4': ('2026-11-01', '', '', '')})


def _setup(tmp_path, monkeypatch, text=TICKETS, log=LOG):
    path = tmp_path / 'BOARD.md'
    path.write_text(text, encoding='utf-8')
    monkeypatch.setattr(dw, 'TRACKER', path)
    log_path = tmp_path / 'deploy-log.tsv'
    if log is not None:
        log_path.write_text(log, encoding='utf-8')
    monkeypatch.setattr(dw, 'DEPLOY_LOG', log_path)
    return path


def test_the_log_parser_reads_every_row_and_its_outcome_in_words():
    rows = dw.parse_deploy_log(LOG)
    assert [r['sha8'] for r in rows] == ['aaaa1111', 'bbbb2222', 'dddd4444', 'ffff6666', 'ffff6666']
    assert rows[0]['time'] == '2026-10-31T19:05:00.123456+05:30' and rows[0]['commits'] == []
    assert rows[2]['commits'] == ['dddd4444', 'eeee5555']
    words = [dw.outcome_words(r) for r in rows]
    assert words == [('deployed, check passed', 'ok'), ('rolled back to bbbb2222 after cccc3333', 'rollback'),
                     ('hotfix: web, check passed', 'ok'), ('deployed, check passed', 'ok'),
                     ('started from the same images, check passed', 'ok')]
    assert dw.outcome_words({**rows[0], 'outcome': 'SMOKE FAILED (smoke exit 1)'}) == ('deployed, check failed', 'failed')
    assert dw.outcome_words({**rows[0], 'outcome': 'NOT DEPLOYED (Run-Docker exit 1)'})[1] == 'failed'


def test_t3802_in_session_and_benign_rows_read_plainly_and_never_red():
    row = dw.parse_deploy_log(LOG)[0]
    assert dw.outcome_words({**row, 'outcome': 'DEPLOYED, smoke passed (Run-Docker exit 0)', 'lane': 'deploy-in-session/gate',
                             'services': 'web,ideas'}) == ('deployed in session (web,ideas), check passed', 'ok')
    assert dw.outcome_words({**row, 'outcome': 'NOTHING RESTARTED (in session; waiting: market-data)'}) ==         ('nothing restarted in session', 'other')
    assert dw.outcome_words({**row, 'outcome': 'PARTIAL: deployed web, ideas; waiting for after the session: market-data'}) ==         ('partial: deployed web, ideas; waiting for after the session: market-data', 'other')
    words, tone = dw.outcome_words({**row, 'outcome': 'NOT STARTED: the nightly snapshot still holds the Docker lock'})
    assert words.startswith('never started: the nightly snapshot') and tone == 'other'


def test_releases_newest_first_with_what_shipped_from_the_board(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    out = dw.board_summary(TODAY)
    rel = out['releases']
    assert [r['sha8'] for r in rel] == ['ffff6666', 'ffff6666', 'dddd4444', 'bbbb2222', 'aaaa1111']
    by = {(r['sha8'], r['outcome']): r for r in rel}
    # the hotfix shipped T-2 (its note names eeee5555, a commit the log lists for that release)
    assert [t['id'] for t in by[('dddd4444', 'hotfix: web, check passed')]['tickets']] == ['T-2']
    # the full deploy names ffff6666: T-3; T-2 was already shipped by the hotfix; T-4 is not built
    assert [t['id'] for t in by[('ffff6666', 'deployed, check passed')]['tickets']] == ['T-3']
    restart = by[('ffff6666', 'started from the same images, check passed')]
    assert restart['tickets'] == [] and restart['note'].startswith('mm start: the morning start')
    rollback = by[('bbbb2222', 'rolled back to bbbb2222 after cccc3333')]
    assert rollback['tickets'] == [] and 'no ticket names this commit' in rollback['note']
    assert [t['id'] for t in by[('aaaa1111', 'deployed, check passed')]['tickets']] == ['T-1']
    assert 'host deploy log' in out['releases_basis'] and out['releases_revision']


def test_today_counts_releases_today_and_the_tickets_that_moved_today(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    today = dw.board_summary(TODAY)['today_activity']
    assert today['releases'] == 3                                            # 07:56, 08:12 and 08:30 IST on 1 Nov
    assert today['moves'] == {'done': 1, 'built': 1, 'created': 1} and today['changed_count'] == 3
    assert [(c['id'], c['change']) for c in today['changed']] == [('T-3', 'done'), ('T-2', 'built'), ('T-4', 'created')]


def test_no_deploy_log_is_said_in_words_and_never_fails(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, log=None)
    out = dw.board_summary(TODAY)
    assert out['releases'] == [] and 'No deploy log here' in out['releases_basis']
    assert out['today_activity']['releases'] == 0


def test_a_new_deploy_row_shows_without_a_board_change(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    first = dw.board_summary(TODAY)
    dw.DEPLOY_LOG.write_text(LOG + '2026-11-01T09:44:38.9649924+05:30\t1234abcd\tall\tDEPLOYED, smoke passed\t\tdeploy/gate\t\t\n',
                             encoding='utf-8')
    second = dw.board_summary(TODAY)
    assert second['releases'][0]['sha8'] == '1234abcd' and second['releases_revision'] != first['releases_revision']


# --- every count opens its full list: one rule for both ------------------------------------------------------------
def _big_board():
    rows, dates = [], {}
    for n in range(100, 220):                                                 # 120 to do
        rows.append((f'T-{n}', f'P{n % 4} · idea {n}', 'Claude', 'TODO', f'scope {n}'))
        dates[f'T-{n}'] = (f'2026-10-{10 + n % 20:02d}', '', '', '')
    for n in range(300, 345):                                                 # 45 waiting on the owner
        rows.append((f'T-{n}', f'P1 · owner call {n}', 'User', 'TODO', 'x'))
    for n in range(400, 460):                                                 # 60 being built
        rows.append((f'T-{n}', f'P2 · building {n}', 'Claude', 'IN PROGRESS', 'x'))
    for n in range(500, 575):                                                 # 75 built
        rows.append((f'T-{n}', f'P2 · built {n}', 'Claude', 'IN REVIEW', 'x'))
        dates[f'T-{n}'] = ('', '', f'2026-10-{20 + n % 10}', '')
    for n in range(600, 690):                                                 # 90 done: 8 days in the week window
        rows.append((f'T-{n}', f'P2 · done {n}', 'Claude', 'DONE', 'x'))
        dates[f'T-{n}'] = ('', '', '', f'2026-10-{15 + n % 17:02d}')
    return board(rows, dates)


def test_every_section_count_equals_its_full_list_beyond_the_cap(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, text=_big_board(), log=None)
    monkeypatch.setenv(dw.SUMMARY_ROWS_ENV, '10')
    out = dw.board_summary(TODAY)
    assert set(out['sections']) == set(dw.SECTIONS)
    for section in dw.SECTIONS:
        ids, offset = [], 0
        while True:
            page = dw.section_page(section, offset, 7, today=TODAY)
            assert page['total'] == out['counts'][section]
            ids += [r['id'] for r in page['items']]
            if offset + 7 >= page['matched']:
                break
            offset += 7
        assert len(ids) == len(set(ids)) == out['counts'][section], section
    assert out['counts']['todo'] == 120 > out['row_cap'] and out['counts']['needs_you'] == 45
    assert out['counts']['in_progress'] == 60 and out['counts']['built'] == 75
    assert 0 < out['counts']['finished_week'] < 90


def test_section_pages_are_ordered_paged_bounded_and_searchable(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, text=_big_board(), log=None)
    first = dw.section_page('todo', 0, 50, today=TODAY)
    second = dw.section_page('todo', 50, 50, today=TODAY)
    assert len(first['items']) == 50 and len(second['items']) == 50
    assert not {r['id'] for r in first['items']} & {r['id'] for r in second['items']}
    ranks = [dw._priority_rank(r) for r in first['items'] + second['items']]
    assert ranks == sorted(ranks)                                              # priority first, as on the page
    assert dw.section_page('todo', 0, 10_000, today=TODAY)['limit'] == dw.SECTION_PAGE_MAX
    found = dw.section_page('todo', 0, 50, q='idea 17', today=TODAY)
    assert found['total'] == 120 and found['matched'] == len(found['items']) and {r['id'] for r in found['items']} >= {'T-170', 'T-171'}
    try:
        dw.section_page('everything', today=TODAY)
        raise AssertionError('an unknown section must be refused')
    except KeyError:
        pass


def test_the_section_read_through_the_route(tmp_path, monkeypatch):
    from src.controllers.development_controller import router
    _setup(tmp_path, monkeypatch, text=_big_board(), log=None)
    monkeypatch.setenv('MIA_DEVELOPMENT_BOARD_ENABLED', 'true')
    monkeypatch.setattr(dw, 'ist_today', lambda: __import__('datetime').date(2026, 11, 1))
    app = FastAPI()
    app.include_router(router)

    @app.middleware('http')
    async def local_peer(request, call_next):
        request.scope['client'] = ('127.0.0.1', 1234)
        return await call_next(request)
    with TestClient(app) as client:
        page = client.get('/development/summary', params={'section': 'built', 'offset': 70, 'limit': 10}).json()
        assert page['total'] == 75 and [r['id'] for r in page['items']] and len(page['items']) == 5
        assert client.get('/development/summary', params={'section': 'nope'}).status_code == 404
        assert 'releases' in client.get('/development/summary').json()


# --- a status that records an owner decision is not waiting --------------------------------------------------------
def _row(status, owner='Claude', state='IN REVIEW'):
    return {'state': state, 'owner': owner, 'reported_status': status}


def test_a_recorded_owner_decision_is_not_waiting_but_an_open_ask_is():
    t2269 = 'IN REVIEW 1f7c2c80; Owner decision 29 Oct ~19:30 IST: REFUSE in session, merge as built'
    assert not dw._waits_on_owner(_row(t2269))                                 # old rule: True ("owner decision")
    assert not dw._waits_on_owner(_row('IN REVIEW; owner chose option B on 30 Oct'))
    assert not dw._waits_on_owner(_row('TODO. Owner 1 Nov: go ahead, owner decision taken', state='TODO'))
    assert dw._waits_on_owner(_row('BLOCKED: needs the owner to choose A or B', state='BLOCKED'))
    assert dw._waits_on_owner(_row('OWNER DECISION: BLOCKED until the owner picks a broker plan', state='BLOCKED'))
    assert dw._waits_on_owner(_row('IN REVIEW; awaiting the owner live check'))
    assert dw._waits_on_owner(_row('Owner decision 29 Oct: A; needs the owner to confirm B'))   # an ask beside a record
    assert dw._waits_on_owner(_row('TODO', owner='User', state='TODO'))


def test_the_summary_rows_carry_the_server_waiting_answer(tmp_path, monkeypatch):
    text = board([('T-2269', 'P2 · Hotfix lane in session', 'Claude',
                   'IN REVIEW; Owner decision 29 Oct ~19:30 IST: REFUSE in session, merge as built', 'x'),
                  ('T-9', 'P1 · Choose', 'Claude', 'BLOCKED: needs the owner to choose A or B', 'x')], {})
    _setup(tmp_path, monkeypatch, text=text, log=None)
    out = dw.board_summary(TODAY)
    assert out['counts']['needs_you'] == 1
    rows = {r['id']: r for r in dw.board_snapshot()['items']}
    assert rows['T-2269']['waits_on_owner'] is False and rows['T-9']['waits_on_owner'] is True
