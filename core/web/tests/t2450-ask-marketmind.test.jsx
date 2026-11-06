// T-2450 Ask MarketMind: the panel model (facts card first, then the checked answer sentences appended, 'not available'
// for every missing fact) and the floating button the shell mounts on every page. SIMULATED data; no fetch.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import AskMarketMind from '@/components/ask/AskMarketMind';
import {AI_FAILED_PLAIN, AI_OFF_PLAIN, NOT_AVAILABLE, askBody, evidencePath, plainReason, askReducer, factRows, initialAsk, providerLabel, sourceLines, symbolFromQuestion}
  from '@/lib/ask-marketmind';
import {ASK_EVENT, openAsk, symbolFromSearch} from '@/lib/ask-open';

const FACTS = {symbol: 'SIMSTOCK', items: {
  price: {available: true, last: 812.5, change_pct: 1.4, source: 'KITE', as_of: '2026-10-30T09:02:00+00:00', stale: false},
  levels: {available: true, support: 800, resistance: 840, max_pain: 820},
  trend: {available: false, reason: 'not available: no market trend read for this symbol'},
  idea: {available: true, view: 'bullish view (stock)', entered: false, status: 'IDEA', rule_checks: [{name: 'liquidity', passed: true}]},
  backtest: {available: true, family: 'SIMULATED family', verdict: 'NOT_MEASURED', n: 12, note: 'information only, never a gate'},
  ban_list: {available: true, in_ban: false, date: '2026-10-30'},
  news: {available: true, stories: [{title: 'SIMULATED Ltd results', published_at: '2026-10-30T06:00:00+00:00', source: 'SIM wire'}]},
}};
const ANSWER = {available: true, conversation_id: 'a'.repeat(32), sentences: ['It last traded at 812.5.', 'Support is 800.'],
  withheld: null, sources: [{title: 'SIMULATED Ltd results', published_at: '2026-10-30T06:00:00+00:00', source_name: 'SIM wire'}],
  provider: {label: 'Local AI (qwen3:8b) · explanation only · not advice', model: 'qwen3:8b'}};

describe('Ask MarketMind panel model', () => {
  it('shows the facts first, then appends the checked sentences one by one', () => {
    let s = askReducer({...initialAsk, open: true}, {type: 'ask', question: 'How is SIMSTOCK?', symbol: 'SIMSTOCK'});
    expect(s.turns[0]).toMatchObject({factsState: 'loading', answerState: 'waiting', sentences: []});
    s = askReducer(s, {type: 'facts', facts: FACTS});
    expect(s.turns[0].factsState).toBe('ready');
    expect(s.turns[0].sentences).toEqual([]);   // facts on screen before any AI text
    s = askReducer(s, {type: 'answer', answer: ANSWER});
    expect(s.turns[0].answerState).toBe('writing');
    expect(s.conversationId).toBe('a'.repeat(32));
    s = askReducer(s, {type: 'sentence', sentence: ANSWER.sentences[0]});
    expect(s.turns[0].sentences).toEqual(['It last traded at 812.5.']);
    s = askReducer(askReducer(s, {type: 'sentence', sentence: ANSWER.sentences[1]}), {type: 'done'});
    expect(s.turns[0]).toMatchObject({answerState: 'ready', sentences: ANSWER.sentences});
    // a follow-up keeps the conversation (history is in AIAD's database, only the id is here)
    expect(askBody('And its news?', null, s.conversationId)).toEqual({question: 'And its news?', conversation_id: 'a'.repeat(32)});
  });

  it('an unavailable AI keeps the facts and says why; a withheld rest is shown as the plain line', () => {
    let s = askReducer(initialAsk, {type: 'ask', question: 'How is NIFTY?'});
    s = askReducer(s, {type: 'facts', facts: FACTS});
    s = askReducer(s, {type: 'answer', answer: {available: false, reason: 'AI is off', sentences: []}});
    expect(s.turns[0]).toMatchObject({answerState: 'unavailable', reason: AI_OFF_PLAIN, factsState: 'ready'});
    let w = askReducer(askReducer(initialAsk, {type: 'ask', question: 'How?'}), {type: 'answer',
      answer: {...ANSWER, sentences: ['It last traded at 812.5.'], withheld: 'The rest of the answer was withheld: it used trade or advice words.'}});
    w = askReducer(w, {type: 'sentence', sentence: 'It last traded at 812.5.'});
    expect(w.turns[0].withheld).toMatch(/withheld/);
    expect(askReducer(askReducer(initialAsk, {type: 'ask', question: 'x?'}), {type: 'factsFailed', reason: 'HTTP 503'}).turns[0])
      .toMatchObject({factsState: 'failed', factsError: 'HTTP 503'});
  });

  it('every fact row is present; a missing one reads not available with its reason, in plain words', () => {
    const rows = factRows(FACTS);
    expect(rows.map((r) => r.key)).toEqual(['price', 'levels', 'trend', 'idea', 'backtest', 'ban', 'news']);
    const by = Object.fromEntries(rows.map((r) => [r.key, r]));
    expect(by.price.value).toBe('812.5 (+1.4%)');
    expect(by.price.detail).toContain('14:32 IST');
    expect(by.levels.value).toBe('support 800 · resistance 840 · max pain 820');
    expect(by.trend).toMatchObject({available: false, value: NOT_AVAILABLE, detail: 'no market trend read for this symbol'});
    expect(by.idea.value).toBe('bullish view (stock) · not entered yet · idea');
    expect(by.idea.detail).toBe('rule checks: liquidity passed');
    expect(by.backtest.value).toBe('SIMULATED family: not measured yet');
    expect(by.ban.value).toBe('not in the F&O ban');
    expect(by.news.stories[0]).toMatchObject({title: 'SIMULATED Ltd results', source: 'SIM wire'});
    const empty = factRows({items: {}});
    expect(empty.every((r) => r.available === false && r.value === NOT_AVAILABLE)).toBe(true);
    expect(JSON.stringify(rows)).not.toMatch(/NOT_MEASURED|_/);   // no internal codes on screen
  });

  it('sources are numbered and the provider label is never invented', () => {
    expect(sourceLines(ANSWER.sources)).toEqual(['[1] SIMULATED Ltd results · 30 Oct · SIM wire']);
    expect(providerLabel(ANSWER.provider)).toBe('Local AI (qwen3:8b) · explanation only · not advice');
    expect(providerLabel(null)).toBe('AI · not advice');
  });

  it('takes the subject from the page, else from the question', () => {
    expect(symbolFromSearch('?symbol=tatamotors&tab=x')).toBe('TATAMOTORS');
    expect(symbolFromSearch('?tab=x')).toBeNull();
    expect(symbolFromQuestion('How is TATAMOTORS doing today and is there NSE news?')).toBe('TATAMOTORS');
    expect(symbolFromQuestion('why is the market weak?')).toBeNull();
    expect(askBody('How is TATAMOTORS?', null, null)).toEqual({question: 'How is TATAMOTORS?', symbol: 'TATAMOTORS'});
    expect(askBody('How is it?', 'NIFTY', null).symbol).toBe('NIFTY');
  });
});

describe('the floating Ask button', () => {
  it('renders a labelled, keyboard-reachable button that names the page subject; the panel is closed on load', () => {
    const html = renderToStaticMarkup(<AskMarketMind search="?symbol=SIMSTOCK" />);
    expect(html).toContain('data-testid="ask-button"');
    expect(html).toContain('aria-haspopup="dialog"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain('Ask MarketMind about SIMSTOCK');
    expect(html).not.toContain('id="ask-panel"');
  });
});

describe('T-2475 live findings', () => {
  it('turns AI failure reasons into plain words in one place; unknown reasons read the generic line', () => {
    const technical = 'generation unavailable: no installed local model with the required capabilities (text); LOCAL_ONLY forbids cloud escalation';
    expect(plainReason(technical)).toBe(AI_OFF_PLAIN);
    expect(plainReason('AI is off: start it on System')).toBe(AI_OFF_PLAIN);
    expect(plainReason('the AI is not set up on this machine (no AIAD client token)')).toBe(AI_OFF_PLAIN);
    expect(plainReason('something odd')).toBe(AI_FAILED_PLAIN);
    expect(plainReason(undefined)).toBe(AI_FAILED_PLAIN);
    expect(AI_OFF_PLAIN).not.toMatch(/LOCAL_ONLY|capabilities/);
    const s = askReducer(askReducer(initialAsk, {type: 'ask', question: 'How?'}), {type: 'answer', answer: {available: false, reason: technical, sentences: []}});
    expect(s.turns[0].reason).toBe(AI_OFF_PLAIN);
    expect(askReducer(s, {type: 'answerFailed', reason: 'HTTP 502'}).turns[0].reason).toBe(AI_FAILED_PLAIN);
  });

  it('the floating button has the accessible name Ask MarketMind and a decorative icon', () => {
    const html = renderToStaticMarkup(<AskMarketMind search="" />);
    expect(html).toContain('aria-label="Ask MarketMind"');
    expect(html).toContain('<span aria-hidden="true">?</span>');
    expect(html).toContain('aria-hidden="true">Ask</span>');
  });

  it('a page opens the panel with its symbol through the mm:ask event', () => {
    const seen = [];
    const original = globalThis.window;
    globalThis.window = {dispatchEvent: (e) => seen.push(e)};
    try { openAsk('NIFTY'); } finally { globalThis.window = original; }
    expect(seen).toHaveLength(1);
    expect(seen[0].type).toBe(ASK_EVENT);
    expect(seen[0].detail).toEqual({symbol: 'NIFTY'});
  });
});

describe('T-3045 a question about a contract', () => {
  const CARD = {symbol: 'SIMSTOCK', contract: 'SIMSTOCK26NOV77CE', contract_name: 'SIMSTOCK NOV 77 CE', items: {
    ...FACTS.items,
    position: {available: true, held: true, quantity: 9000, entry: 2.48, last: 1.57, pnl_rupees: -8190, pnl_pct: -36.69, stop_in_force: 1.95,
      stop_state: 'traded through', stop_touched_at: '2026-11-06T03:46:16+00:00', targets: [3.12], sessions_held: 1},
    contract: {available: true, name: 'SIMSTOCK NOV 77 CE', last: 1.57, last_at: '2026-11-06T04:39:00+00:00', expiry: '2026-11-23', sessions_left: 11,
      bid: 1.55, ask: 1.6, spread_pct: 3.17, iv_pct: 41.2},
    paths: {available: true, one_more_session: {next_session: '2026-11-08', decay_rupees: -1113, basis: 'MODELLED'},
      closing_now: {price: 1.55, cost_against_last_rupees: 180, net_result_rupees: -8700.5, basis: 'book'}},
    arithmetic: {available: true, break_even_at_expiry: 79.48, entry_underlying_level: 79.1, label: 'arithmetic, not a forecast'},
    events: {available: true, events: [{kind: 'RESULTS', date: '2026-11-14', label: 'Financial results'}], results_before_expiry: true},
    market_trend: {available: true, bias: 'BEARISH'},
  }};

  it('shows the position, the contract, both paths and what must happen above the underlying', () => {
    const rows = factRows(CARD);
    expect(rows.slice(0, 6).map((r) => r.key)).toEqual(['position', 'contract', 'one_more', 'closing', 'arithmetic', 'events']);
    const by = Object.fromEntries(rows.map((r) => [r.key, r]));
    expect(by.position.value).toContain('at 2.48');
    expect(by.position.detail).toContain('traded through');
    expect(by.closing.detail).toContain('after charges');
    expect(by.arithmetic.value).toContain('79.48');
    expect(by.events.detail).toContain('results fall before expiry');
    expect(by.price.label).toBe('Price of SIMSTOCK');
    expect(by.market_trend.value).toBe('falling');
  });

  it('shows a viewer no position row, not even that one is hidden', () => {
    const viewer = {...CARD, items: {...CARD.items, position: {available: false, private: true, reason: 'private'}}};
    expect(factRows(viewer).map((r) => r.key)).not.toContain('position');
  });

  it('a share keeps its old rows', () => {
    expect(factRows(FACTS).map((r) => r.key)).toEqual(['price', 'levels', 'trend', 'idea', 'backtest', 'ban', 'news']);
  });

  it('sends the question with the facts read, so a contract named in it is found', () => {
    expect(evidencePath({question: 'idfcfirstb 77 ce?', symbol: 'M&M'})).toBe('/api/ideas/ask/evidence?symbol=M%26M&question=idfcfirstb+77+ce%3F');
    expect(evidencePath({})).toBe('/api/ideas/ask/evidence');
  });
});
