// @vitest-environment node
// T-2778 (5 Nov 2026 news-impact study: moves after news ran 1.3-1.8x normal size; news did not tell the direction):
// a Desk card whose stock had news shows the server's "Stock in play" line (RESEARCH) in its Verdict step and a STOCK
// IN PLAY chip; the Desk verdict itself is unchanged and a card without the line shows none. Fails on the old code:
// no line and no chip. SIMULATED data, fixed clock; behaviour only, no pixels.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-05T05:00:00Z');   // 10:30 IST
const LINE = 'Stock in play: 2 news stories on KEI in the last 24 h (newest 09:42) · wider swings likely: moves after news ran 1.3-1.8x normal size (RESEARCH, 5 Nov 2026 study of our own data; the news did not tell the direction). Information only, never a reason to take or skip a trade.';
const card = (id, sym, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO',
  event_at: new Date(NOW - 120000).toISOString(),
  payload: {symbol: sym, event_type: 'ACTIVATED', side: 'BUY', price: 121.5, idea_id: id,
    contract: {tradingsymbol: `${sym}26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: sym}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'WATCH', watch_reason: 'Being tested on paper: x', ...over});
const NEWS = card('K1', 'KEI', {news_in_play: {stories: 2, label: 'RESEARCH', text: LINE}});
const QUIET = card('N1', 'NTPC');
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [NEWS, QUIET], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}}};
const desk = M.buildDesk(src, {now: NOW});
const row = id => desk.rows.find(r => r.ideaId === id);
const verdictOf = id => M.caseSteps(row(id), src, {now: NOW}).find(s => s.id === 'decision');

describe('T-2778: the advisory Stock in play line', () => {
  it('a card with news shows the line and the chip; its verdict stays the server one', () => {
    expect(row('K1').flags).toContain('STOCK IN PLAY');
    expect(verdictOf('K1').lines).toContainEqual(expect.objectContaining({k: 'News (RESEARCH)', v: LINE}));
    expect(row('K1').desk.reason).toBe(row('N1').desk.reason);
  });
  it('a card without news shows neither', () => {
    expect(row('N1').flags).not.toContain('STOCK IN PLAY');
    expect(verdictOf('N1').lines.map(l => l.k)).not.toContain('News (RESEARCH)');
  });
});
