// T-2143 (owner 29 Oct: "RAG is not visible"): a Desk AI answer lists the knowledge-library documents the AI read
// (title, IST date, kind, outlet) under its text. Old code: the desk dropped the answer's `sources`. SIMULATED answers,
// fixed clock; no model, no network.
import {describe, expect, it} from 'vitest';
import AI from '../lib/desk-logic/desk-ai.js';

const SOURCES = [{title: 'SIMULATED Ltd wins order', published_at: '2026-10-28T20:00:00+00:00', source_type: 'news', source_name: 'SIMULATED wire'},
  {title: 'SIMULATED board meets', published_at: null, source_type: 'market_event'}];

function core(body) {
  return AI.createCore({fetchJson: async () => body, now: () => Date.parse('2026-10-29T04:00:00Z'), isCritical: () => false,
    setTimer: () => 0, onChange: () => {}});
}

describe('Desk AI answer sources', () => {
  it('lists each source with its IST date, kind and outlet under the answer', async () => {
    const out = await core({available: true, text: 'Why it fired: SIMULATED.', provider: 'qwen via AIAD', sources: SOURCES})
      .ask('Why did it fire?', {idea_id: 'i-1', mode: 'live', key: 'idea:live:i-1'});
    expect(out.status).toBe('ok');
    expect(out.sources).toEqual([{title: 'SIMULATED Ltd wins order', date: '29 Oct 2026', kind: 'news', outlet: 'SIMULATED wire'},
      {title: 'SIMULATED board meets', date: 'date not recorded', kind: 'market event', outlet: null}]);
    expect(out.text).toBe('Why it fired: SIMULATED.\n\n**Sources the AI read from the knowledge library:**\n'
      + '- SIMULATED Ltd wins order · 29 Oct 2026 · news (SIMULATED wire)\n- SIMULATED board meets · date not recorded · market event');
  });
  it('an answer without library sources is shown as it was', async () => {
    const out = await core({available: true, text: 'Why it fired: SIMULATED.', provider: 'qwen via AIAD', sources: []})
      .ask('Why did it fire?', {idea_id: 'i-1', mode: 'live', key: 'idea:live:i-1'});
    expect(out.text).toBe('Why it fired: SIMULATED.');
    expect(out.sources).toEqual([]);
  });
});
