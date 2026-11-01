// T-2458 Ask MarketMind v2, streamed: the panel reads POST /api/ideas/ask/stream and shows each sentence the moment
// AIAD has checked it, in order, with what it rests on; the provider label and any withheld line come with the done
// event; a one-piece answer (the AI could not stream) is handed to the old sentence-by-sentence display; a stream that
// stops early keeps its sentences and says so in plain words. Old code: the panel waited for the whole answer (one
// JSON POST) and had no stream reader. SIMULATED events; no network.
import {describe, expect, it} from 'vitest';
import {ASK_STREAM_PATH, STREAM_CUT_PLAIN, askReducer, citeMark, initialAsk, readAskStream, sseParser, streamAction}
  from '@/lib/ask-marketmind';

const LABEL = 'Local AI (qwen3:8b) · explanation only · not advice';
const EVENTS = [
  {type: 'facts', facts: {symbol: 'SIMSTOCK', items: {}}},
  {type: 'start', conversation_id: 'c'.repeat(32), sources: [{title: 'SIMULATED Ltd wins order'}]},
  {type: 'sentence', index: 0, text: 'SIMSTOCK last traded at 812.5.', citation: {sources: [], facts: ['price']}},
  {type: 'sentence', index: 1, text: 'It won an order today.', citation: {sources: [1], facts: []}},
  {type: 'done', available: true, withheld: null, provider: {name: 'local', model: 'qwen3:8b', label: LABEL}},
];
const wire = (events) => events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join('');

/** A Response whose body arrives in the given text pieces; `seen` records the panel state after each piece. */
function streamed(pieces) {
  const enc = new TextEncoder();
  return new Response(new ReadableStream({start(c) { pieces.forEach((p) => c.enqueue(enc.encode(p))); c.close(); }}));
}

async function play(pieces) {
  let state = askReducer(initialAsk, {type: 'ask', question: 'How is SIMSTOCK doing?', symbol: 'SIMSTOCK'});
  const shown = [];
  const wholes = [];
  const end = await readAskStream(streamed(pieces), (action) => {
    state = askReducer(state, action);
    shown.push(state.turns[0].sentences.length);
  }, async (answer) => { wholes.push(answer); });
  return {state, turn: state.turns[0], shown, wholes, end};
}

describe('T-2458 the streamed answer', () => {
  it('posts to the stream route', () => { expect(ASK_STREAM_PATH).toBe('/api/ideas/ask/stream'); });

  it('reads events cut anywhere, one sentence at a time, each with its citation, then the label', async () => {
    const text = wire(EVENTS);
    const pieces = [];
    for (let i = 0; i < text.length; i += 9) pieces.push(text.slice(i, i + 9));   // cut through words and events
    const {state, turn, shown, end} = await play(pieces);
    expect(end).toBe('done');
    expect(turn.sentences).toEqual(['SIMSTOCK last traded at 812.5.', 'It won an order today.']);
    expect(shown).toEqual([0, 0, 1, 2, 2]);                                // facts, start, one, two, done: in order
    expect(turn.citations.map(citeMark)).toEqual(['Price', '[1]']);
    expect(turn.provider.label).toBe(LABEL);
    expect(turn.answerState).toBe('ready');
    expect(turn.facts.symbol).toBe('SIMSTOCK');                           // the stream's card fills an empty card
    expect(turn.sources).toHaveLength(1);
    expect(state.conversationId).toBe('c'.repeat(32));
  });

  it('shows the withheld line after the sentences that passed', async () => {
    const done = {...EVENTS[4], withheld: 'The rest of the answer was withheld: it used figures that are not in the evidence.'};
    const {turn} = await play([wire([...EVENTS.slice(0, 3), done])]);
    expect(turn.sentences).toEqual(['SIMSTOCK last traded at 812.5.']);
    expect(turn.withheld).toMatch(/withheld/);
    expect(turn.answerState).toBe('ready');
  });

  it('an AI that could not stream answers in one piece through the old display', async () => {
    const answer = {available: true, sentences: ['SIMSTOCK last traded at 812.5.']};
    const {wholes, end, turn} = await play([wire([EVENTS[0], {type: 'answer', answer}])]);
    expect(end).toBe('whole');
    expect(wholes).toEqual([answer]);
    expect(turn.sentences).toEqual([]);                                   // the one-piece display adds them
  });

  it('a stream that stops early keeps its sentences and says so in plain words', async () => {
    const {turn, end} = await play([wire(EVENTS.slice(0, 3))]);
    expect(end).toBe('cut');
    expect(turn.sentences).toHaveLength(1);
    expect(turn.cut).toBe(STREAM_CUT_PLAIN);
    expect(turn.answerState).toBe('ready');
    const relayCut = await play([wire([...EVENTS.slice(0, 3), {type: 'error', code: 'CUT', message: 'stopped'}])]);
    expect(relayCut.turn.cut).toBe(STREAM_CUT_PLAIN);
  });

  it('with no sentence at all an unavailable AI reads the plain reason, never a code', async () => {
    const {turn} = await play([wire([EVENTS[0], EVENTS[1], {type: 'done', available: false, reason: 'no installed local model'}])]);
    expect(turn.answerState).toBe('unavailable');
    expect(turn.reason).toMatch(/AI model is off/);
  });

  it('a malformed event is never skipped silently', () => {
    expect(sseParser().feed('data: {not json}\n\n')).toEqual([{type: 'error', code: 'MALFORMED', message: 'an answer event could not be read'}]);
    expect(streamAction({type: 'unknown'})).toBeNull();
  });

  it('a late failed facts read never blanks a card the stream already filled', () => {
    let s = askReducer(initialAsk, {type: 'ask', question: 'How is SIMSTOCK doing?', symbol: 'SIMSTOCK'});
    s = askReducer(s, {type: 'streamFacts', facts: {symbol: 'SIMSTOCK'}});
    s = askReducer(s, {type: 'factsFailed', reason: 'HTTP 502'});
    expect(s.turns[0].factsState).toBe('ready');
  });
});
