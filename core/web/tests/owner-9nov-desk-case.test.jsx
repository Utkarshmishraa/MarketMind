// Owner 9 Nov 2026 ("refactor, not change"; restore every lost feature): the selected Desk idea's case cards (Decision,
// Money needed per lot, Trade levels, Exit liquidity, Against the plan, Past results, Option strike context, This idea's
// alerts, AI note, Your process note), the quick-view chart, and the old Desk's keys, help sheet and tour are back.
// Old behaviour (8 Nov rebuild): the case showed the row's numbers and why only; no ? sheet, no keys, no tour.
// Fixed SIMULATED bodies, a fixed clock; no pixels, no screenshots.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskScreen, tourPhase} from '../components/desk/DeskView';
import {ideaCards, quickContract} from '../components/desk/case/IdeaCase';
import {BODIES} from '../components/desk/case/CaseCards';
import {AiNoteView, briefText, noteState} from '../components/desk/case/AiNote';
import {CARD_NAMES, caseCardIds, caseStrings, deskKeyOf, eventIdOf, keyHelpLines, neighbour} from '../components/desk/case/case-model';
import SIZE from '../lib/desk-logic/size-view.js';
import TOUR from '../lib/desk-logic/desk-tour.js';

const NOW = Date.parse('2026-11-09T10:40:00+05:30');
const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const wrap = node => render(<QueryClientProvider client={new QueryClient({defaultOptions: {queries: {retry: false}}})}>{node}</QueryClientProvider>);

// the shape core/ideas/idea_detail.py serves (test_owner_9nov_idea_case.py pins the server side)
const IDEA = {event_id: 'O1', idea_id: 'I-O1', lane: 'items',
  head: {label: 'Buy NIFTY NOV 25300 CE (SIMULATED)', side: 'BUY', symbol: 'NIFTY26N1025300CE', exchange: 'NFO',
    expiry: 'Expiry Tue 10 Nov: 1 day left', chart: {symbol: 'NIFTY', contract: 'NIFTY26N1025300CE', exchange: 'NFO', strike: 25300,
      optionType: 'CE', expiry: '2026-11-10', timeframe: '5minute', at: '2026-11-09T10:05:00+05:30', entry: 120.5, stop: 101.25, t1: 140}},
  cards: [
    {id: 'decision', title: 'Decision', provenance: 'LIVE', verdict: {tone: 'ok', text: 'Ready - verified: Proven family · all checks pass'},
      lapse: 'Lapses 9 Nov 15:15', answers: [{id: 'made_money', question: 'Has this kind of setup made money before?', text: 'Yes', tone: 'ok'}],
      notes: [{tone: 'info', text: 'Risk 1 lot: ₹1,444 (entry to stop, before costs)'}]},
    {id: 'levels', title: 'Trade levels', provenance: 'LIVE', note: 'option premium in ₹, per lot where known', text: 'Not triggered yet (paper)',
      rows: [{key: 'entry', label: 'Entry', value: '120.50', sub: '', tone: ''}, {key: 'stop', label: 'Stop', value: '101.25', sub: '-₹1,444 per lot', tone: 'act'},
        {key: 't1', label: 'T1', value: '140.00', sub: '+₹1,462 per lot', tone: ''}, {key: 'now', label: 'Now', value: '118.00', sub: '', tone: ''}]},
    {id: 'plan', title: 'Against the plan', state: 'agrees', text: 'Plan: calls above 25,100.00 · now 25,150.00 · agrees'},
    {id: 'past', title: 'Past results', provenance: 'MODELLED_BACKTEST', tone: 'ok', text: 'Backtest (managed exit): makes +₹410 / lot after costs (88 past trades) — advisory',
      rows: [{key: 'figure', label: 'Verdict', value: 'Backtest +₹410/lot after costs', sub: '', tone: 'ok'}]},
    {id: 'events', title: "This idea's alerts", items: [{at: '2026-11-09T10:05:00+05:30', tier: 'action', text: 'New idea at 120.50'}]},
  ],
  size: {sizing: {cash_per_lot: 9100}, option: true, side: 'BUY', exchange: 'NFO', tradingsymbol: 'NIFTY26N1025300CE', lotSize: 75, entry: 120.5, stop: 101.25},
  strike: {underlying: 'NIFTY', strike: 25300, optionType: 'CE', stop: null}};

describe('the selected idea case (owner 9 Nov: restored)', () => {
  it('lists every case card in the old Desk order, the page-read ones included', () => {
    // T-3828: what speaks against the idea (the plan check, the type's record) right after the decision
    expect(caseCardIds(IDEA)).toEqual(['decision', 'plan', 'past', 'size', 'levels', 'strike', 'events', 'ai', 'process']);
    const cards = ideaCards(IDEA, {now: NOW});
    expect(cards.map(c => c.title)).toEqual(['Decision', 'Against the plan', 'Past results', CARD_NAMES.size, 'Trade levels',
      'Option strike context', "This idea's alerts", 'AI note', 'Your process note']);
    expect(cards.map(c => c.urgency)).toEqual(['act', 'act', 'act', 'act', 'watch', 'info', 'info', 'info', 'info']);   // T-3828
    expect(cards.find(c => c.id === 'past').provenance).not.toBe(cards.find(c => c.id === 'levels').provenance);
  });

  it('draws the served facts: verdict, four questions, levels with rupees per lot, plan, past results, alerts', () => {
    const html = IDEA.cards.map(c => { const Body = BODIES[c.id]; return render(<Body card={c} />); }).join(' ');
    const t = text(html);
    for (const s of ['Ready - verified: Proven family', 'Lapses 9 Nov 15:15', 'Has this kind of setup made money before?',
      '-₹1,444 per lot', '+₹1,462 per lot', 'Not triggered yet (paper)', 'Plan: calls above 25,100.00', 'Advice only: never a block.',
      'New idea at 120.50']) expect(t).toContain(s);
    expect(html).toContain('data-testid="decision-verdict"');
    expect(caseStrings(IDEA).filter(s => CODE.test(s))).toEqual([]);
  });

  it('a row of an idea opens its case; the quick view gets the idea contract', () => {
    expect(eventIdOf({key: 'idea:O1', kind: 'idea'})).toBe('O1');
    expect(eventIdOf({key: 'position:P1', kind: 'position'})).toBe(null);
    expect(quickContract(IDEA)).toMatchObject({symbol: 'NIFTY26N1025300CE', exchange: 'NFO', ideaId: 'I-O1', kind: 'OPTION'});
  });

  it('the Size card is the old size view (cash per lot; margin read only for selling)', () => {
    expect(SIZE.marginRequest(IDEA.size)).toBe(null);   // option buying: cash, no margin read
    expect(SIZE.marginRequest({...IDEA.size, side: 'SELL'})).toMatchObject({tradingsymbol: 'NIFTY26N1025300CE'});
    expect(SIZE.sizeView(IDEA.size.sizing, {}).rows.length).toBeGreaterThan(0);
  });

  it('the AI note is labelled AI with its provider; pending, off and withheld say so', () => {
    const ready = {available: true, ai: true, provider: 'local Qwen', text: 'Why it fired: a breakout above the high. What to check: the stop.'};
    expect(noteState(ready)).toBe('ready');
    expect(text(render(<AiNoteView body={ready} brief />))).toContain('a breakout above the high.');
    expect(render(<AiNoteView body={ready} brief />)).toMatch(/AI/);
    expect(briefText(ready.text)).toBe('a breakout above the high.');
    expect(noteState({available: false, pending: true})).toBe('pending');
    expect(noteState({available: false, ai_off: true, reason: 'AI is off: start it on System'})).toBe('off');
    expect(text(render(<AiNoteView body={{available: false, withheld: true, reason: 'AI text withheld: it mentioned sizing wording.'}} />))).toContain('withheld');
  });

  it('T-3920: the opened AI card says the AI label once, and a missing note says why once', () => {
    // the card grid draws the card's face and, opened ("more"), the whole note under it. Old code: both carried the
    // 'AI · qwen3:8b (local model) · not advice' line, and a pending or off note said its one line twice
    const ready = {available: true, ai: true, provider: 'local Qwen', text: 'Why it fired: a breakout above the high. What to check: the stop.'};
    const opened = body => render(<><AiNoteView body={body} brief /><AiNoteView body={body} under /></>);
    expect(opened(ready).match(/data-ai-label="on"/g)).toHaveLength(1);
    expect(text(opened(ready))).toContain('What to check: the stop.');
    const ai = ideaCards(IDEA, {now: NOW}).find(c => c.id === 'ai');
    expect(ai.body.props).toMatchObject({brief: true});
    expect(ai.full.props).toMatchObject({under: true});
    const pending = opened({available: false, pending: true});
    expect(pending.match(/The AI is writing this explanation/g)).toHaveLength(1);
    expect(opened({available: false, ai_off: true, reason: 'AI is off: start it on System'}).match(/AI is off: start it on System/g)).toHaveLength(1);
    expect(render(<><AiNoteView body={null} ownerScreen brief /><AiNoteView body={null} ownerScreen under /></>).match(/owner’s screen only/g)).toHaveLength(1);
  });
});

describe('the Desk keys, help sheet and tour (owner 9 Nov: restored)', () => {
  it('keeps the old key map and names the open case cards in the help', () => {
    expect(deskKeyOf('j', false)).toEqual({id: 'move', dir: 1});
    expect(deskKeyOf('2', true)).toEqual({id: 'lane', n: 2});
    expect(deskKeyOf('?', false)).toEqual({id: 'help'});
    expect(keyHelpLines(['Decision', 'Trade levels']).map(l => l[0])).toContain('2');
    expect(neighbour([{key: 'a'}, {key: 'b'}], 'a', 1)).toBe('b');
    expect(neighbour([{key: 'a'}, {key: 'b'}], null, 1)).toBe('a');
  });

  it('the tour waits in session, is offered once outside it, and the page has its ? button', () => {
    expect(tourPhase({mode: 'OPEN', trading_day: true})).toBe('live');
    expect(tourPhase({mode: 'HOLIDAY'})).toBe('closed');
    expect(tourPhase(null)).toBe(null);
    expect(TOUR.decide({seenVersion: null, phaseId: 'live'})).toBe('chip');
    expect(TOUR.decide({seenVersion: null, phaseId: 'closed'})).toBe('start');
    expect(TOUR.STEPS.map(s => s.text).join(' ')).not.toMatch(CODE);
    const html = wrap(<DeskScreen now={NOW} body={{view: 'desk', version: 'v1', rows: [], parts: {}, kpis: [], index: []}} />);
    expect(html).toContain('data-testid="desk-help-open"');
  });
});
