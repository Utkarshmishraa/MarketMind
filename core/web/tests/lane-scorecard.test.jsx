// Owner 12 Nov 2026 ("verify how many alerts were fired today, how many were successful, how many lost and how many are
// still active"): Backtest > Paper's lane scorecard card. Before it no card showed the lane's alerts with T1 / stopped /
// time / open and the base and stress results. Fixture bodies of GET /api/ideas/paper-scorecard (SIMULATED / PAPER
// figures), no clock, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/hooks/usePaperLedger', () => ({usePaperScorecard: () => globalThis.__card}));
vi.mock('@/components/ui', async (orig) => ({DataTable: (await orig()).DataTable, Chip: ({children, tone}) => <b data-chip={tone}>{children}</b>}));

import {scorecardView, scoreRow, SCORECARD_TITLE} from '../components/paper-ledger/scorecard';
import {usePaperScorecardCard} from '../components/paper-ledger/Scorecard';

const block = (over = {}) => ({alerts: 9, t1: 3, stopped: 4, time_positive: 1, time_negative: 0, open: 1, unknown: 0,
  paper_net: 1250.5, base: {net: 820.0, judged: 8, win: 0.5}, stress: {net: -310.0, judged: 8, win: 0.38}, ...over});
const body = {status: 'OK', session: '2026-11-11', label: 'SIMULATED / PAPER', totals: block(),
  splits: {regime: {uptrend: block({alerts: 6}), sideways: block({alerts: 3})},
    family: {INTRADAY_BREAKDOWN: block({alerts: 2})}, scenario: {'Range (the live sideways rule)': block({alerts: 3})},
    kind: {'Index options': block({alerts: 5}), 'Stock options': block({alerts: 4})}},
  sessions: ['2026-11-11']};
const CODES = /INTRADAY_BREAKDOWN|time_positive|paper_net|uptrend|T-\d/;

const render = card => renderToStaticMarkup(<div>{card.title}{card.state === 'na' ? card.reason : card.body}{card.detail}</div>);

describe('scorecardView', () => {
  it('counts each outcome and shows paper, base and stress after costs side by side', () => {
    const v = scorecardView(body);
    expect(v.headline).toBe('9 alerts · 3 reached target 1 · 4 stopped · 1 time exit · 1 still open');
    expect(v.total).toMatchObject({alerts: 9, t1: 3, stopped: 4, timeUp: 1, open: 1, baseTone: 'gain', stressTone: 'loss'});
    expect(v.total.stress.startsWith('−') || v.total.stress.startsWith('-')).toBe(true);
    expect(v.splits.map(s => s.label)).toEqual(['By NIFTY trend', 'By idea type', 'By scenario', 'By kind of option']);   // T-3746
    expect(v.splits[3].rows.map(r => [r.name, r.alerts, r.win])).toEqual([['Index options', 5, '50%'], ['Stock options', 4, '50%']]);
    expect(v.splits[0].rows.map(r => r.name)).toEqual(['Uptrend', 'Sideways']);
  });
  it('no file yet and no read are said, never zeros', () => {
    expect(scorecardView({status: 'EMPTY', reason: 'no session scorecard yet'})).toEqual({state: 'empty', text: 'no session scorecard yet'});
    expect(scorecardView(null).state).toBe('na');
    expect(scoreRow('x', {}).base).toBe('—');
  });
});

describe('usePaperScorecardCard', () => {
  it('the card: plain words, the table of all alerts and the trend split, every split in the drawer', () => {
    globalThis.__card = {data: body, error: null};
    const card = usePaperScorecardCard();
    const html = render(card);
    expect(card.id).toBe('lane-scorecard');
    expect(html).toContain('Simulated and paper: no order placed');
    expect((html.match(/data-testid="scorecard-row"/g) || []).length).toBe(3 + 1 + 2 + 1 + 1 + 2);   // face 3, drawer 1 + 2 + 1 + 1 + 2 (T-3746: by kind of option)
    expect(html).not.toMatch(CODES);
  });
  it('loading and a failed read say so', () => {
    globalThis.__card = {data: undefined, error: null};
    expect(render(usePaperScorecardCard())).toContain('Loading the scorecard');
    globalThis.__card = {data: undefined, error: {message: 'HTTP 503'}};
    expect(render(usePaperScorecardCard())).toContain(`${SCORECARD_TITLE}Scorecard unavailable: HTTP 503`);
  });
});
