// T-2458 Ask MarketMind v2: each sentence of an answer shows what it rests on, the library source numbers (the same
// numbers as the "Library sources" list) and MarketMind's fact names, as AIAD cited them per sentence. Old code: the
// answer's sources were only listed once under the whole answer (no per-sentence citations kept or shown).
import {describe, expect, it} from 'vitest';
import {askReducer, citeMark, initialAsk} from '@/lib/ask-marketmind';

describe('T-2458 per-sentence citations', () => {
  it('keeps the answer citations and marks each sentence with its sources and facts', () => {
    let s = askReducer(initialAsk, {type: 'ask', question: 'How is TATAMOTORS doing?', symbol: 'TATAMOTORS'});
    s = askReducer(s, {type: 'answer', answer: {available: true, sentences: ['a', 'b', 'c'],
      citations: [{sources: [], facts: ['price']}, {sources: [1, 2], facts: []}, {sources: [], facts: []}],
      sources: [{title: 'one'}, {title: 'two'}], provider: {label: 'Local AI (qwen3:8b) · explanation only · not advice'}}});
    const turn = s.turns[0];
    expect(turn.citations).toHaveLength(3);
    expect(citeMark(turn.citations[0])).toBe('Price');
    expect(citeMark(turn.citations[1])).toBe('[1] [2]');
    expect(citeMark(turn.citations[2])).toBe('');
    expect(citeMark({sources: [1], facts: ['levels', 'ban_list']})).toBe('[1] · Levels, Ban list');
    expect(citeMark(undefined)).toBe('');
  });
});
