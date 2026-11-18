// T-2450 Ask MarketMind (owner decisions 30 Oct D1-D5): the panel model behind the floating Ask button on every page.
// Pure (no DOM, no fetch): the panel shows, for each question, the FACTS CARD first (MarketMind's own facts, no AI:
// GET /api/ideas/ask/evidence), then the AI answer's sentences appended one by one, each already checked by AIAD
// (wording guard + figure check) before it reached the browser, with the sources and the provider label. A missing fact
// reads "not available" with its reason; nothing is invented. The conversation id is kept in memory only (the history
// itself is in AIAD's database on the PC, never in browser storage). The AI never approves, sizes or places a trade.
// T-2524: the event, the page subject and openAsk are in lib/ask-open.ts (the shell's launcher reads only that file).
// T-2458: the answer is STREAMED (POST /api/ideas/ask/stream, server-sent events): each sentence is shown as soon as
// AIAD has checked it, with what it rests on; readAskStream turns the stream into the panel's actions.
import {numberText} from './ui-core/fact-format';   // T-2507: the one number format (was a local fmt)
import {sentenceMoney} from './ui-core/money.js';   // the one money format (fact-homes rule 4)
import {SYMBOL} from './ask-open';
import {istClockLabel, istDate} from './ist-format.js';   // R11-30: the one IST format

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
export type AskTurn = Served;
export type AskState = {open: boolean; symbol: string | null; conversationId: string | null; turns: AskTurn[]};
export type AskAction = Served & {type: string};
export type FactRow = {key: string; label: string; available: boolean; value: string | null; detail: string | null; stories?: Served[]};
type Row = (key: string, label: string, part: Served | null | undefined, value?: string | null, detail?: string | null) => FactRow;

export const EVIDENCE_PATH = '/api/ideas/ask/evidence';
export const ASK_PATH = '/api/ideas/ask';
export const ASK_STREAM_PATH = '/api/ideas/ask/stream';
export const NOT_AVAILABLE = 'not available';
const NOT_A_SYMBOL = new Set(['I', 'A', 'AI', 'IS', 'IT', 'OI', 'PCR', 'NSE', 'BSE', 'F&O', 'FNO', 'ATM', 'CE', 'PE',
  'IST', 'TODAY', 'WHAT', 'WHY', 'HOW', 'THE', 'AND', 'NEWS', 'MY', 'SEBI', 'RBI', 'US', 'GDP', 'P&L', 'LTP', 'VIX',
  'SL', 'SLS', 'TGT', 'PNL']);   // T-3808: 'SL' is stop-loss, never a symbol

/** An all-capitals word in the question that looks like a share or index name ("How is TATAMOTORS?"), else null. */
export function symbolFromQuestion(question: unknown): string | null {
  for (const word of String(question || '').split(/[^A-Za-z0-9&_.-]+/)) {
    const w = word.replace(/[.]+$/, '');
    if (w.length >= 3 && w === w.toUpperCase() && /[A-Z]/.test(w) && SYMBOL.test(w) && !NOT_A_SYMBOL.has(w)) return w;
  }
  return null;
}

export const AI_OFF_PLAIN = 'The AI model is off right now (it rests overnight and starts with the morning start). The facts above are complete.';
export const AI_FAILED_PLAIN = 'The AI could not answer right now. The facts above are complete.';
export const STREAM_CUT_PLAIN = 'The AI stopped answering part way. The sentences above passed their checks.';
const AI_OFF_REASONS = /no installed local model|local_only|ai is off|not set up on this machine|client token|unreachable|connect/i;
/** The ONE place that turns an AI failure reason (AIAD's or MIA's, technical) into plain words for the screen. The
 *  technical reason stays in the AIAD log. Unknown reasons read the generic line. */
export function plainReason(reason: unknown): string {
  return AI_OFF_REASONS.test(String(reason || '')) ? AI_OFF_PLAIN : AI_FAILED_PLAIN;
}

export const initialAsk: AskState = {open: false, symbol: null, conversationId: null, turns: []};

/** One turn: question, facts ('loading' | 'ready' | 'failed'), answer ('waiting' | 'ready' | 'unavailable'). */
function newTurn(question: unknown, symbol: string | null): AskTurn {
  return {question, symbol, facts: null, factsState: 'loading', factsError: null,
    sentences: [], citations: [], sources: [], provider: null, withheld: null, answerState: 'waiting', reason: null, cut: null};
}

function updateLast(state: AskState, patch: Served | ((last: AskTurn) => Served)): AskState {
  if (!state.turns.length) return state;
  const turns = state.turns.slice();
  const last = turns[turns.length - 1];
  turns[turns.length - 1] = {...last, ...(typeof patch === 'function' ? patch(last) : patch)};
  return {...state, turns};
}

export function askReducer(state: AskState, action: AskAction): AskState {
  switch (action.type) {
    case 'open': return {...state, open: true, symbol: action.symbol ?? state.symbol};
    case 'close': return {...state, open: false};
    case 'symbol': return {...state, symbol: action.symbol || null};
    case 'ask': return {...state, turns: [...state.turns, newTurn(action.question, action.symbol || null)]};
    case 'facts': return updateLast(state, {facts: action.facts, factsState: 'ready'});
    // a card already read (from the answer stream) stays when the separate facts read fails late
    case 'factsFailed': return updateLast(state, (t) => (t.factsState === 'ready' ? {}
      : {factsState: 'failed', factsError: action.reason || 'the facts could not be read'}));
    // T-2458: the stream's own facts fill the card only while it has none (the card read first stays as read)
    case 'streamFacts': return updateLast(state, (t) => (t.factsState === 'ready' || !action.facts ? {} : {facts: action.facts, factsState: 'ready'}));
    case 'streamStart': return {...updateLast(state, {sources: Array.isArray(action.sources) ? action.sources : [], answerState: 'writing'}),
      conversationId: action.conversationId || state.conversationId};
    // the answer's facts replace the card only when the card had failed (the card shown first stays as read)
    case 'answer': {
      const a = action.answer || {};
      const next = updateLast(state, (t) => ({
        ...(t.factsState !== 'ready' && action.facts ? {facts: action.facts, factsState: 'ready'} : {}),
        sources: Array.isArray(a.sources) ? a.sources : [], provider: a.provider || null, withheld: a.withheld || null,
        citations: Array.isArray(a.citations) ? a.citations : [],   // T-2458: what each sentence rests on
        reason: a.available === false ? plainReason(a.reason) : null,
        answerState: Array.isArray(a.sentences) && a.sentences.length ? 'writing' : (a.available === false ? 'unavailable' : 'ready'),
      }));
      return {...next, conversationId: a.conversation_id || state.conversationId};
    }
    // a streamed sentence brings its own citation; the one-piece answer set them all at once ('answer')
    case 'sentence': return updateLast(state, (t) => ({sentences: [...t.sentences, action.sentence],
      ...(action.citation !== undefined ? {citations: [...t.citations, action.citation || {sources: [], facts: []}]} : {})}));
    case 'streamDone': return updateLast(state, (t) => ({provider: action.provider || null, withheld: action.withheld || null,
      reason: action.available === false && !t.sentences.length ? plainReason(action.reason) : null,
      answerState: t.sentences.length || action.clarify ? 'ready' : 'unavailable'}));   // T-3808: a clarifying question has no AI turn
    case 'streamCut': return updateLast(state, (t) => (t.sentences.length
      ? {answerState: 'ready', cut: STREAM_CUT_PLAIN} : {answerState: 'unavailable', reason: plainReason(action.reason)}));
    case 'done': return updateLast(state, (t) => ({answerState: t.reason && !t.sentences.length ? 'unavailable' : 'ready'}));
    case 'answerFailed': return updateLast(state, {answerState: 'unavailable', reason: plainReason(action.reason)});
    case 'reset': return {...initialAsk, open: state.open, symbol: state.symbol};
    default: return state;
  }
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
export function istTime(iso: unknown): string | null {
  const at = Date.parse(iso as string);
  return Number.isFinite(at) ? istClockLabel(at) : null;
}
const istDay = (iso: unknown): string | null => { const at = Date.parse(iso as string); return Number.isFinite(at) ? istDate(at) : null; };
const missing = (part: Served | null | undefined): string => String(part?.reason || NOT_AVAILABLE).replace(/^not available:\s*/i, '');
const PLAIN: Record<string, string> = {NOT_MEASURED: 'not measured yet', ABOVE: 'above chance', BELOW: 'below chance', AT: 'no edge shown',
  BULLISH: 'rising', BEARISH: 'falling', NEUTRAL: 'sideways'};
const words = (v: unknown): string | null => PLAIN[v as string] || (v ? String(v).replace(/_/g, ' ').toLowerCase() : null);

/** The facts card's rows, in a fixed order: {key, label, value, detail, available}. Every row is present; a missing
 *  part reads "not available" and why. Plain words, no internal codes. */
// T-3045: the rows of a question about a contract, above the underlying's own; absent for a share or index.
function contractRows(items: Served, row: Row): FactRow[] {
  const own = items.position, c = items.contract, ev = items.events, sum = items.arithmetic, paths = items.paths;
  if (!c) return [];
  const amountText = (v: unknown): string | null => (num(v) !== null ? sentenceMoney(v) : null);
  const join = (...parts: unknown[]): string => parts.filter(Boolean).join(' · ');
  const out: FactRow[] = [];
  if (own && !own.private) {
    out.push(own.held === false ? {key: 'position', label: 'Your position', available: true, value: 'not held', detail: null}
      : row('position', 'Your position', own,
        own.available ? join(`${numberText(own.quantity)} at ${numberText(own.entry)}`, num(own.last) !== null ? `now ${numberText(own.last)}` : null,
          amountText(own.pnl_rupees), num(own.pnl_pct) !== null ? `${numberText(own.pnl_pct)}%` : null) : null,
        own.available ? join(num(own.stop_in_force) !== null ? `stop ${numberText(own.stop_in_force)} ${own.stop_state}${own.stop_touched_at ? ` at ${istTime(own.stop_touched_at)}` : ''}` : null,
          Array.isArray(own.targets) ? `targets ${own.targets.map(numberText).join(', ')}` : null,
          num(own.sessions_held) !== null ? `${own.sessions_held} sessions held` : null) : null));
  }
  out.push(row('contract', 'Contract', c,
    c.available ? join(c.name || c.tradingsymbol, num(c.last) !== null ? `last ${numberText(c.last)}${istTime(c.last_at) ? ` at ${istTime(c.last_at)}` : ''}` : null) : null,
    c.available ? join(c.expiry ? `expiry ${c.expiry}` : null, num(c.sessions_left) !== null ? `${c.sessions_left} sessions left` : null,
      num(c.bid) !== null ? `bid ${numberText(c.bid)} / ask ${numberText(c.ask)} (${numberText(c.spread_pct)}%)` : null,
      num(c.iv_pct) !== null ? `IV ${numberText(c.iv_pct)}% (modelled)` : null, num(c.open_interest) !== null ? `OI ${numberText(c.open_interest)}` : null) : null));
  const day = paths?.one_more_session, close = paths?.closing_now;
  if (paths?.available) {
    if (day) out.push({key: 'one_more', label: 'One more session', available: true,
      value: `decay ${amountText(Math.abs(day.decay_rupees))}`, detail: join(`to ${day.next_session}`, day.basis)});
    if (close) out.push({key: 'closing', label: 'Closing today', available: true,
      value: join(`at ${numberText(close.price)}`, `${amountText(close.cost_against_last_rupees)} against the last price`),
      detail: join(num(close.net_result_rupees) !== null ? `result after charges ${amountText(close.net_result_rupees)}` : null, close.basis)});
  }
  if (sum) out.push(row('arithmetic', 'What must happen', sum,
    sum.available && num(sum.break_even_at_expiry) !== null ? `break-even at expiry ${numberText(sum.break_even_at_expiry)}` : null,
    sum.available ? join(num(sum.entry_underlying_level) !== null ? `entry price today needs ${numberText(sum.entry_underlying_level)}` : null,
      num(sum.stop_underlying_level) !== null ? `stop price today needs ${numberText(sum.stop_underlying_level)}` : null, sum.label) : null));
  if (ev) out.push(row('events', 'Events before expiry', ev,
    ev.available ? (ev.events?.length ? ev.events.map((e: Served) => `${e.label || words(e.kind)} ${e.date}`).join(', ') : 'none found') : null,
    ev.available && ev.results_before_expiry ? 'results fall before expiry' : null));
  return out;
}

export function factRows(facts: Served | null | undefined): FactRow[] {
  const items: Served = (facts && facts.items) || {};
  const row: Row = (key, label, part, value, detail) => (part && part.available
    ? {key, label, available: true, value: value || NOT_AVAILABLE, detail: detail || null}
    : {key, label, available: false, value: NOT_AVAILABLE, detail: missing(part)});
  const p = items.price, l = items.levels, t = items.trend, i = items.idea, b = items.backtest, ban = items.ban_list, n = items.news;
  const change = num(p?.change_pct) !== null ? ` (${p.change_pct > 0 ? '+' : ''}${numberText(p.change_pct)}%)` : '';
  const priceWhen = [istTime(p?.as_of), p?.source ? `source ${String(p.source).replace(/_/g, ' ').toLowerCase()}` : null,
    p?.stale ? 'not fresh' : null].filter(Boolean).join(' · ');
  const lv = [num(l?.support) !== null ? `support ${numberText(l.support)}` : null, num(l?.resistance) !== null ? `resistance ${numberText(l.resistance)}` : null,
    num(l?.max_pain) !== null ? `max pain ${numberText(l.max_pain)}` : null].filter(Boolean).join(' · ');
  const ideaValue = i?.available ? [i.view, i.entered ? 'entered' : 'not entered yet', i.status ? words(i.status) : null].filter(Boolean).join(' · ') : null;
  const checks = Array.isArray(i?.rule_checks) && i.rule_checks.length
    ? `rule checks: ${i.rule_checks.map((c: Served) => `${c.name} ${c.passed === true ? 'passed' : c.passed === false ? 'failed' : 'not read'}`).join(', ')}` : null;
  const banValue = ban?.available ? (ban.in_ban === true ? 'in the F&O ban today' : ban.in_ban === false ? 'not in the F&O ban' : `${ban.count} names in the F&O ban`) : null;
  const stories: Served[] = n?.available ? (n.stories || []) : [];
  return [
    ...contractRows(items, row),
    row('price', items.contract ? `Price of ${facts?.symbol}` : 'Price', p, num(p?.last) !== null ? `${numberText(p.last)}${change}` : null, priceWhen),
    row('levels', 'Levels', l, lv || null, l?.expiry ? `option expiry ${l.expiry}` : null),
    row('trend', 'Market trend', t, words(t?.bias), num(t?.score) !== null ? `score ${numberText(t.score)}` : null),
    ...(items.market_trend ? [row('market_trend', 'Whole market (NIFTY)', items.market_trend, words(items.market_trend.bias), null)] : []),
    row('idea', 'Live idea', i, ideaValue, checks),
    row('backtest', 'Backtest', b, b?.available ? `${b.family}: ${words(b.verdict)}` : null,
      b?.available ? [num(b.n) !== null ? `${b.n} trades` : null, b.note].filter(Boolean).join(' · ') : null),
    row('ban', 'Ban list', ban, banValue, ban?.date ? `list of ${ban.date}` : null),
    {...row('news', 'Newest stories', n, stories.length ? `${stories.length} stories` : null, null),
      stories: stories.map((s) => ({title: s.title, when: [istDay(s.published_at), istTime(s.published_at)].filter(Boolean).join(' '),
        source: s.source || null}))},
  ];
}

// T-2458: the fact names AIAD cites per sentence, in the facts card's own words
const FACT_LABEL: Readonly<Record<string, string>> = Object.freeze({price: 'Price', levels: 'Levels', trend: 'Market trend', idea: 'Live idea',
  backtest: 'Backtest', ban_list: 'Ban list', news: 'Newest stories', position: 'Your position', contract: 'Contract',
  events: 'Events before expiry', arithmetic: 'What must happen', paths: 'Costs of each path', market_trend: 'Whole market'});

/** What one sentence rests on, for its trailing mark: "[1] [2] · Price, Levels", or '' when it cites nothing. The
 *  numbers are the Library sources list's numbers (AIAD numbers them in the same order). */
export function citeMark(cite: Served | null | undefined): string {
  const nums = (Array.isArray(cite?.sources) ? cite.sources : []).filter((n: unknown) => Number.isInteger(n) && (n as number) > 0).map((n: number) => `[${n}]`);
  const facts = (Array.isArray(cite?.facts) ? cite.facts : []).map((f: unknown) => FACT_LABEL[f as string] || String(f).replace(/_/g, ' '));
  return [nums.join(' '), facts.join(', ')].filter(Boolean).join(' · ');
}

/** "[1] Tata Motors sales up · 30 Oct · Economic Times" lines for the answer's library sources. */
export function sourceLines(sources: unknown): string[] {
  return (Array.isArray(sources) ? (sources as Served[]) : []).filter((s) => s && s.title).slice(0, 6).map((s, k) =>
    `[${k + 1}] ${String(s.title).trim()}${istDay(s.published_at) ? ` · ${istDay(s.published_at)}` : ''}${s.source_name ? ` · ${s.source_name}` : ''}`);
}

/** The label every answer carries; never invents a provider. */
export function providerLabel(provider: Served | null | undefined): string {
  if (provider && typeof provider.label === 'string' && provider.label.trim()) return provider.label;
  return provider?.model ? `AI (${provider.model}) · not advice` : 'AI · not advice';
}

/** T-3045: the facts card's address: the subject, and the question (the server finds a contract named in it). */
export function evidencePath(body: {symbol?: string | null; question?: string | null} | null | undefined): string {
  const query = new URLSearchParams();
  if (body?.symbol) query.set('symbol', body.symbol);
  if (body?.question) query.set('question', body.question);
  const text = query.toString();
  return `${EVIDENCE_PATH}${text ? `?${text}` : ''}`;
}

/** The request body of one question (symbol: the panel's subject, else one named in the question). */
export function askBody(question: unknown, symbol?: string | null, conversationId?: string | null): {question: string; symbol?: string; conversation_id?: string} {
  const subject = symbol || symbolFromQuestion(question);
  return {question: String(question || '').trim().slice(0, 500), ...(subject ? {symbol: subject} : {}),
    ...(conversationId ? {conversation_id: conversationId} : {})};
}

/** T-2458: server-sent events out of text chunks cut anywhere. feed(chunk) returns the events completed by it. An
 *  event that is not JSON becomes an error event (the turn then ends as cut), never a silent skip. */
export function sseParser() {
  let buffer = '';
  return {
    feed(chunk: unknown): Served[] {
      buffer += String(chunk || '').replace(/\r\n/g, '\n');
      const out: Served[] = [];
      for (let cut = buffer.indexOf('\n\n'); cut >= 0; cut = buffer.indexOf('\n\n')) {
        const data = buffer.slice(0, cut).split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).replace(/^ /, '')).join('\n');
        buffer = buffer.slice(cut + 2);
        if (!data) continue;
        try { out.push(JSON.parse(data)); } catch { out.push({type: 'error', code: 'MALFORMED', message: 'an answer event could not be read'}); }
      }
      return out;
    },
  };
}

/** The panel action for one streamed event, or null (the one-piece 'answer' event is shown by the caller). */
export function streamAction(event: Served | null | undefined): AskAction | null {
  switch (event?.type) {
    case 'facts': return {type: 'streamFacts', facts: event.facts};
    case 'start': return {type: 'streamStart', sources: event.sources, conversationId: event.conversation_id};
    case 'sentence': return typeof event.text === 'string' ? {type: 'sentence', sentence: event.text, citation: event.citation} : null;
    case 'done': return {type: 'streamDone', provider: event.provider, withheld: event.withheld, available: event.available, reason: event.reason, clarify: event.clarify === true};
    case 'error': return {type: 'streamCut', reason: event.message || event.code};
    default: return null;
  }
}

/** Read one answer stream to its end: each event becomes a panel action as it arrives (a sentence is shown the moment
 *  it passed its checks). The one-piece answer (the AI could not stream) goes to onWhole. A stream that ends without
 *  its done event ends the turn as cut. Returns 'done' | 'whole' | 'cut'. */
export async function readAskStream(response: Response, dispatch: (action: AskAction) => void, onWhole: (answer: unknown) => unknown): Promise<'whole' | 'done' | 'cut'> {
  const reader = (response.body as ReadableStream<Uint8Array>).getReader();
  const decoder = new TextDecoder();
  const parser = sseParser();
  let end: 'whole' | 'done' | 'cut' | null = null;
  for (;;) {
    const {value, done} = await reader.read();
    for (const event of parser.feed(done ? decoder.decode() : decoder.decode(value, {stream: true}))) {
      if (event?.type === 'answer') { end = 'whole'; await onWhole(event.answer); continue; }
      const action = streamAction(event);
      if (action) dispatch(action);
      if (event?.type === 'done') end = 'done';
      if (event?.type === 'error') end = 'cut';
    }
    if (done) break;
  }
  if (!end) { dispatch({type: 'streamCut', reason: 'the answer stream ended early'}); end = 'cut'; }
  return end;
}
