// T-2018 (owner 26 Oct 2026, core/orchestrator/ideas/paper_only.py): the decisions service stamps every option idea
// paper_only {label: "PAPER ONLY", reason} and refuses its approval. On the Desk such a row shows a "PAPER ONLY" chip,
// its case header and the Contract quick view one plain line with the reason, and no Approve button. Fails on the old
// code: the row read DECIDE with an Approve ("Monitor this idea") action and nothing said paper only. SIMULATED data,
// fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {quickContract} from '../components/chart/quick-contract.js';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const V = require('../lib/desk-logic/desk-view.js');
const {contractOf} = require('../lib/desk-logic/desk-quick-view.js');

const NOW = Date.parse('2026-10-26T06:00:00Z');   // 11:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const REASON = 'Paper only: option ideas are being rebuilt; no option idea can be approved until a family proves itself';
const card = (id, extra = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(2),
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: id, contract: {tradingsymbol: 'NIFTY26O2725200CE', exchange: 'NFO', option_type: 'CE', lot_size: 65},
    detail: {stop: 80, targets: [130]}}, risk_gate: {verdict: 'PASS', checks: []}, ...extra});
const PAPER = card('I-P', {paper_only: {label: 'PAPER ONLY', reason: REASON}, approval: {state: 'REFUSED', never: [REASON]}});
const src = {session: {mode: 'LIVE', calendar_verified: true},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [PAPER, card('I-S', {desk_action: 'TAKE'})]}}};   // T-2111: the server's TAKE

describe('T-2018 a paper-only option idea on the Desk', () => {
  const desk = M.buildDesk(src, {now: NOW});
  const paper = desk.rows.find(r => r.ideaId === 'I-P');
  const plain = desk.rows.find(r => r.ideaId === 'I-S');

  it('the row carries the server label and reason and shows a PAPER ONLY chip', () => {
    expect(paper.paperOnly).toEqual({label: 'PAPER ONLY', reason: REASON});
    expect(paper.chip.text).toBe('PAPER ONLY');
    expect(M.rowView(paper, null, false).chips.map(c => c.text)).toContain('PAPER ONLY');
    expect(plain.paperOnly).toBeNull();
    expect(M.rowView(plain, null, false).chips.map(c => c.text)).not.toContain('PAPER ONLY');
  });

  it('is listed in Watch only, never in Ready to take, whatever its phase', () => {
    expect(M.sectionOf(paper)).toBe('watch');
    const lanes = id => desk.lanes.find(l => l.id === id).rows.map(r => r.ideaId);
    expect(lanes('watch')).toContain('I-P');
    expect(lanes('decide')).not.toContain('I-P');
    expect(lanes('decide')).toContain('I-S');
    for (const lane of ['approve', 'held', 'hardexit', 'waiting']) {
      expect(M.sectionOf({...paper, lane, approval: {mode: 'override', reason: 'x'}})).toBe('watch');
    }
    expect(M.sectionOf({...paper, lane: 'active'})).toBe('active');
    expect(M.sectionOf({...paper, lane: 'ended'})).toBe('done');
  });

  it('is never approvable and its case offers no Approve button', () => {
    expect(paper.approvable).toBe(false);
    expect(paper.approval.mode).toBe('none');
    const decision = M.caseSteps(paper, src, {now: NOW}).find(x => x.id === 'decision');
    expect((decision?.actions || []).map(a => a.id)).not.toContain('approve');
    const other = M.caseSteps(plain, src, {now: NOW}).find(x => x.id === 'decision');
    expect(other.actions).toEqual([]);   // owner 5 Nov 2026: no card has a Monitor / Reject button any more
  });

  it('the case header and the quick view say why in one plain line', () => {
    const steps = M.caseSteps(paper, src, {now: NOW});
    const head = V.caseHead(paper, steps, V.ticketOf(paper, steps, src, NOW), src, {now: NOW});
    expect(head.paperNote).toBe(REASON);
    const plainSteps = M.caseSteps(plain, src, {now: NOW});
    expect(V.caseHead(plain, plainSteps, V.ticketOf(plain, plainSteps, src, NOW), src, {now: NOW}).paperNote).toBe('');
    expect(quickContract(contractOf(paper)).note).toBe(REASON);
    expect(quickContract(contractOf(plain)).note).toBeNull();
  });
});
