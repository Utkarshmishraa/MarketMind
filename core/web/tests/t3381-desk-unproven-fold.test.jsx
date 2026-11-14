// T-3381 (board review 12 Nov 2026: 20 unproven stock rows among 37 on the Desk at decision time): the rows the server
// folds (core/ideas/desk_view.py `fold`: idea type not proven on paper, ranked last in its band) are drawn under ONE
// closed line with their count, in any band, Act now included; every row is still drawn, counted and one tap away (owner
// 6 Nov: every idea notifies; a sent alert is never hidden). Opens by itself when its row is the selected one. Fails on
// the old code: no fold group, the rows stood open in the list. SIMULATED rows, fixed clock, no browser.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {groupByReason} from '../components/desk/desk-view-model.js';
import DeskRows from '../components/desk/DeskRows.jsx';

const FOLD = 'Idea type not proven on paper';
const rows = [
  {key: 'idea:P1', band: 'act', group: 'stock', label: 'Buy RELIANCE', status: 'Ready', why: 'All checks pass'},
  {key: 'idea:U1', band: 'act', group: 'stock', label: 'Buy SBIN', status: 'Ready', why: 'All checks pass', fold: FOLD},
  {key: 'idea:U2', band: 'act', group: 'stock', label: 'Buy ACUTAAS', status: 'Ready', why: 'All checks pass', fold: FOLD},
];
const draw = selected => renderToStaticMarkup(<DeskRows sections={[{id: 'act', title: 'Act now', open: true, rows}]}
  now={Date.parse('2026-11-12T13:10:00+05:30')} selected={selected} onSelect={() => {}} />);

describe('Desk: unproven-type rows fold under one line', () => {
  it('groups the folded rows in any band and keeps the others alone', () => {
    expect(groupByReason(rows).map(g => [g.reason, g.folded, g.rows.map(r => r.key)])).toEqual([
      [null, false, ['idea:P1']], [FOLD, true, ['idea:U1', 'idea:U2']]]);
  });

  it('draws one closed line with the count; every row is still drawn', () => {
    const html = draw('idea:P1');
    expect(html.match(/data-testid="desk-fold-group"/g)).toHaveLength(1);
    expect(html).toContain(`2 · ${FOLD}`);
    expect(html).not.toMatch(/<details open/);
    expect(html.match(/data-testid="desk-row"/g)).toHaveLength(3);
  });

  it('opens when its row is the selected one', () => {
    expect(draw('idea:U2')).toMatch(/<details open/);
  });
});
