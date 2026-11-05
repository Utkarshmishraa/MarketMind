// @vitest-environment node
// Owner 5 Nov 2026 00:30 ("This is becoming so complex - simplify. Once a trade/idea is verified it should show on the
// Desk"): the Desk's main list is the verified ideas only ("Ready - verified", the server's TAKE: the idea type proven on
// paper and every live check passed), each with its one-line why. Everything else is one folded, read-only line
// "Being tested on paper: N ideas ›" with each idea's one-line reason. No Monitor / Reject button anywhere; a stock idea
// with no contract is named by its symbol (30 Oct MBAPL showed a blank name). Fails on the old code: the lanes were
// "Ready" / "Not takeable now" (open), the case offered Monitor this idea and Reject, the why line read "Why take".
// SIMULATED data, fixed clock; behaviour only, no pixels.
import {createRequire} from 'node:module';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/orchestrator', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-05T05:00:00Z');   // 10:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(2),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: id,
    contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const WHY = 'Type proven: 42 paper ideas, +0.31 R, +Rs 310 avg; backtest +Rs 40 per trade over 1,200 modelled trades · Risk checks pass · Liquid (spread 0.33 %) · Entry reached (122.40 ≥ 121.68) · Inside the entry window';
const VERIFIED = card('V1', {desk_action: 'TAKE', why_take: WHY, risk_1_lot: {rupees: 2380, text: 'Risk 1 lot: ₹2,380'}});
const UNPROVEN = card('U1', {desk_action: 'WATCH', not_actionable: 'Watch only - type not proven', watch_reason: 'Type not proven yet: 23 of 30 paper ideas'});
const STOCK = {event_id: 'E-S1', status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', symbol: 'MBAPL', title: 'NEW IDEA · MBAPL', event_at: at(3),
  payload: {symbol: 'MBAPL', kind: 'EQUITY', event_type: 'NEW_IDEA', side: 'BUY', price: 412.5, idea_id: 'S1', detail: {stop: 400, targets: [430]}},
  risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'WATCH', watch_reason: 'Entry not triggered: wait for 412.50'};
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [VERIFIED, UNPROVEN, STOCK], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}}};
const desk = M.buildDesk(src, {now: NOW});
const lane = id => desk.lanes.find(l => l.id === id);

describe('the Desk lists verified ideas only', () => {
  it('Ready - verified holds only the server-verified card, with its why line (type record first)', () => {
    expect(lane('decide').title).toBe('Ready - verified');
    expect(lane('decide').rows.map(r => r.ideaId)).toEqual(['V1']);
    const view = M.rowView(lane('decide').rows[0], null, false);
    expect(view.take.why).toBe(`Why verified: ${WHY}`);
  });
  it('everything else is one folded paper line, each idea with its one-line reason', () => {
    expect(lane('watch').title).toBe('Being tested on paper');
    expect(M.FOLDED_BY_DEFAULT).toContain('watch');
    expect(lane('watch').rows.map(r => r.ideaId).sort()).toEqual(['S1', 'U1']);
    expect(lane('watch').rows.find(r => r.ideaId === 'U1').desk.reason).toBe('Type not proven yet: 23 of 30 paper ideas');
  });
  it('the paper line reads "Being tested on paper: N ideas ›" and each row is name + reason, no buttons inside', async () => {
    const {PaperRow, paperHead} = await import('../components/desk/DeskList.jsx');
    expect(paperHead(2)).toBe('Being tested on paper: 2 ideas ›');
    expect(paperHead(1)).toBe('Being tested on paper: 1 idea ›');
    const row = lane('watch').rows.find(r => r.ideaId === 'U1');
    const html = renderToStaticMarkup(<PaperRow row={row} selected={false} onSelect={() => {}} />);
    expect(html).toContain('Type not proven yet: 23 of 30 paper ideas');
    expect(html.match(/<button/g)).toHaveLength(1);   // the row itself; nothing to click inside it
    expect(html).not.toMatch(/Monitor|Reject|Approve/);
  });
  it('a stock idea with no contract is named by its symbol (never blank)', async () => {
    const {PaperRow} = await import('../components/desk/DeskList.jsx');
    const row = lane('watch').rows.find(r => r.ideaId === 'S1');
    expect(row.name).toBe('MBAPL');
    expect(renderToStaticMarkup(<PaperRow row={row} selected={false} onSelect={() => {}} />)).toContain('>MBAPL<');
  });
});

describe('no Monitor / Reject anywhere', () => {
  it('no case step of any idea offers approve or reject; the verdict step says why', () => {
    for (const r of desk.rows.filter(x => x.kind === 'idea')) {
      const steps = M.caseSteps(r, src, {now: NOW});
      expect(steps.flatMap(s => s.actions || []).map(a => a.id)).not.toEqual(expect.arrayContaining(['approve']));
      expect(steps.flatMap(s => s.actions || []).map(a => a.id)).not.toEqual(expect.arrayContaining(['reject']));
      const verdict = steps.find(s => s.id === 'decision');
      expect(verdict.chip.text).toBe(r.ideaId === 'V1' ? 'READY - VERIFIED' : 'BEING TESTED ON PAPER');
    }
  });
  it('StepActions draws no button for a stray approve / reject action', async () => {
    const {default: StepActions} = await import('../components/desk/StepActions.jsx');
    const html = renderToStaticMarkup(<StepActions step={{id: 'decision', actions: [{id: 'approve'}, {id: 'reject'}]}} row={{alerts: []}}
      actions={{feedback: new Map()}} monitor={null} />);
    expect(html).not.toMatch(/<button/);
    expect(html).not.toMatch(/Monitor this idea|Reject/);
  });
  it('the Desk actions hook has no decide write', async () => {
    const mod = await import('../components/desk/useDeskActions.js');
    expect(mod.feedbackKey({id: 'approve', item: {event_id: 'x'}})).toBe('act:approve');
  });
});
