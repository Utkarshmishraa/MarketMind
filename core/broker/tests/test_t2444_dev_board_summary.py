"""T-2444: the Development page's first view is a small summary read from the same parsed board."""
from src.services import development_workspace as dw

TODAY = '2026-10-30'
HEAD = '| ID | Task | Owner | Reviewer | Status | Scope / acceptance |\n|---|---|---|---|---|---|\n'


def board(rows, dates):
    table = '\n'.join(f'| {i} | {t} | {o} | Claude | {s} | scope of {i} |' for i, t, o, s in rows)
    stamp = '\n'.join(f'| {i} | {c} | {st} | {b} | {d} |' for i, (c, st, b, d) in dates.items())
    return (f'# Board\n\n## P1 work\n{HEAD}{table}\n\n## When each ticket changed status\n\n<!-- dates:start -->\n'
            f'| Ticket | Created | Started | Built | Done |\n|---|---|---|---|---|\n{stamp}\n<!-- dates:end -->\n')


FIXTURE = board([
    ('T-1', 'P2 · Desk cards stop shuffling', 'Claude', 'DONE'),
    ('T-2', 'P1 · Backtest replay speed', 'Claude', 'DONE'),
    ('T-3', 'P2 · Old chart fix', 'Claude', 'DONE'),
    ('T-4', 'P0 · Morning check', 'Claude', 'IN PROGRESS'),
    ('T-5', 'P1 · Trades import', 'Codex', 'IN REVIEW'),
    ('T-6', 'P3 · Tidy footer', 'Claude', 'TODO'),
    ('T-7', 'P0 · Alerts stop on stale quote', 'Claude', 'TODO'),
    ('T-8', 'P1 · Raise the paper spread', 'User', 'TODO'),
], {'T-1': ('', '', '', '2026-10-29'), 'T-2': ('', '', '', '2026-10-30'), 'T-3': ('', '', '', '2026-09-01'),
    'T-6': ('2026-10-01', '', '', ''), 'T-7': ('2026-10-29', '', '', '')})


def test_summary_picks_the_first_view_rows_and_true_counts(tmp_path, monkeypatch):
    path = tmp_path / 'BOARD.md'
    path.write_text(FIXTURE, encoding='utf-8')
    monkeypatch.setattr(dw, 'TRACKER', path)
    out = dw.board_summary(TODAY)
    ids = [r['id'] for r in out['items']]
    assert ids[0] == 'T-8'                                   # waiting on the owner comes first
    assert set(ids) == {'T-8', 'T-4', 'T-7', 'T-6', 'T-2', 'T-1'}   # old finished and the in-review row are not sent
    assert out['counts'] == {'needs_you': 1, 'in_progress': 1, 'todo': 2, 'built': 1, 'finished_recent': 2, 'finished_week': 2,
                             'by_state': out['counts']['by_state']}
    assert 'closed_per_day' not in out                      # T-2554: releases replace the ticket-count history
    assert out['read_only'] and out['revision'] and 'releases' in out


def test_decided_decisions_owner_waits_and_priorities_are_read(tmp_path, monkeypatch):
    """T-2588: the 31 Oct rename turned the patterns' word boundaries into backspace characters, so a DONE decision
    counted as 'needs you' (36 of the owner's 38), an owner-wait status was never seen and every ticket ranked P4."""
    assert dw._CLOSED_DECISION.match('DONE') and dw._CLOSED_DECISION.match('Decided 25 Oct: yes')
    assert not dw._CLOSED_DECISION.match('OPEN: awaiting the owner')
    row = {'state': 'BLOCKED', 'owner': 'Claude', 'reported_status': 'BLOCKED: needs the owner to choose A or B'}
    assert dw._waits_on_owner(row)
    assert dw._priority_rank({'title': 'P0 · Morning check'}) == 0 and dw._priority_rank({'title': 'P2 · x'}) == 2
    assert dw._priority_rank({'title': 'Tidy footer'}) == 4


def test_summary_is_small_and_kept_per_board_file_stat(tmp_path, monkeypatch):
    path = tmp_path / 'BOARD.md'
    rows = [(f'T-{n}', 'P3 · idea', 'Claude', 'TODO') for n in range(100, 400)]
    path.write_text(board(rows, {}), encoding='utf-8')
    monkeypatch.setattr(dw, 'TRACKER', path)
    first = dw.board_summary(TODAY)
    assert len(first['items']) == dw.SUMMARY['todo_rows'] and first['counts']['todo'] == 300
    assert dw.board_summary(TODAY) is first                  # same stat, same day: the kept answer
    path.write_text(board(rows[:5], {}), encoding='utf-8')
    assert dw.board_summary(TODAY)['counts']['todo'] == 5    # the file changed: read again


def test_summary_rows_are_bounded_per_section_with_true_counts(tmp_path, monkeypatch):
    """T-2476: 1,000 tickets finished in the last 14 days and 200 waiting on the owner sent 992 rows (774 KB)."""
    path = tmp_path / 'BOARD.md'
    rows = [(f'T-{n}', 'P2 · done thing', 'Claude', 'DONE') for n in range(1000, 2000)]
    rows += [(f'T-{n}', 'P1 · owner call', 'User', 'TODO') for n in range(3000, 3200)]
    dates = {f'T-{n}': ('', '', '', f'2026-10-{20 + n % 10}') for n in range(1000, 2000)}
    path.write_text(board(rows, dates), encoding='utf-8')
    monkeypatch.setattr(dw, 'TRACKER', path)
    monkeypatch.setenv(dw.SUMMARY_ROWS_ENV, '25')
    out = dw.board_summary(TODAY)
    assert len(out['items']) == 25 + 25 and out['row_cap'] == 25
    assert out['counts']['finished_recent'] == 1000 and out['counts']['needs_you'] == 200
    newest = [r['dates']['done'] for r in out['items'] if r['state'] == 'DONE']
    assert newest == sorted(newest, reverse=True) and newest[0] == '2026-10-29'
    monkeypatch.delenv(dw.SUMMARY_ROWS_ENV)
    assert dw.board_summary(TODAY)['row_cap'] == dw.SUMMARY_ROWS_DEFAULT == 40
