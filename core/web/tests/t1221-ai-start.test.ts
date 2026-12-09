import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {AiModelBody, modelChip} from '../components/ai/AiModelCard';
import {QUERY_KEYS} from '../hooks/query-core';
import type {AiModelState} from '../hooks/useAiModel';

// T-1221 (owner 22 Oct): the Start AI button and the model state (Loaded / Idle / Loading / Unavailable with the check
// time). SIMULATED states only. Fails on the old app: there was no AiModelCard and no ai-model query key.
const at = '2026-10-22T14:00:00+00:00';   // 19:30 IST, outside the market window
const view = (props: Parameters<typeof AiModelBody>[0]) => renderToStaticMarkup(createElement(AiModelBody, props));
const button = (html: string) => /<button[^>]*>([^<]*)<\/button>/.exec(html);

describe('T-1221 Start AI', () => {
  it('maps each state word to a chip, and an unknown word never reads as loaded', () => {
    expect(modelChip('loaded')).toEqual({state: 'LIVE', label: 'Loaded'});
    expect(modelChip('idle')).toEqual({state: 'OFF', label: 'Idle'});
    expect(modelChip('loading')).toEqual({state: 'DELAYED', label: 'Loading'});
    expect(modelChip('unavailable')).toEqual({state: 'UNAVAILABLE', label: 'No answer'});   // T-2868: no code word
    expect(modelChip('warm?')).toEqual({state: 'UNAVAILABLE', label: 'No answer'});
  });

  it('idle: Start AI is enabled and the check time is shown in IST', () => {
    const html = view({model: {state: 'idle', checked_at: at, models: []} as AiModelState});
    expect(button(html)?.[0]).not.toContain(' disabled=""');
    expect(button(html)?.[1]).toBe('Start AI');
    expect(html).toContain('Idle');
    expect(html).toContain('checked 19:30 IST');
  });

  it('loaded, loading and unavailable keep the button disabled and say why', () => {
    const loaded = view({model: {state: 'loaded', checked_at: at, models: [{name: 'qwen3.5:9b'}]} as AiModelState});
    expect(button(loaded)?.[0]).toContain(' disabled=""');
    // T-2532: the model is a glance row; why is the row's sentence (tooltip and drawer), under the button so it never moves
    expect(loaded).toMatch(/>Model<\/span><b[^>]*>qwen3\.5:9b<\/b>/);
    expect(loaded).toMatch(/title="The model is loaded\." aria-haspopup="dialog"/);
    // T-3814 (live 17 Nov: "Start AI" beside "Loaded"): the button says there is nothing to start, above the rows
    expect(button(loaded)?.[1]).toBe('Loaded and ready');   // T-3964: plain, no 'nothing to start'
    expect(loaded.indexOf('Loaded and ready')).toBeLessThan(loaded.indexOf('>Model<'));
    expect(loaded).toMatch(/>Now<\/span><b[^>]*>answers now<\/b>/);   // was "Why: Loaded"
    const starting = view({model: {state: 'idle', checked_at: at} as AiModelState, starting: true});
    expect(button(starting)?.[1]).toBe('Starting AI...');
    expect(button(starting)?.[0]).toContain(' disabled=""');
    const off = view({model: {state: 'unavailable', checked_at: at, detail: 'AI service unreachable (ConnectError): it may be off'} as AiModelState});
    expect(button(off)?.[0]).toContain(' disabled=""');
    expect(off).toContain('it may be off');
    expect(button(off)?.[1]).not.toMatch(/not known/i);   // plain words on the button
    expect(view({model: null})).toContain('not checked yet');
    // T-2868 (live 5 Nov: 'Model —'): with no model named the row says why
    expect(off).toMatch(/>Model<\/span><b[^>]*>no answer from the status check<\/b>/);
    expect(view({model: {state: 'idle', checked_at: at, models: []} as AiModelState})).toMatch(/>Model<\/span><b[^>]*>none loaded<\/b>/);
  });

  it('a failed start is said in words', () => {
    const html = view({model: {state: 'idle', checked_at: at, last_start: {status: 'error', detail: 'Ollama 500', at}} as AiModelState,
      startError: 'a model start is already running or ran under a minute ago'});
    expect(html).toContain('Last start failed: Ollama 500');
    expect(html).toContain('already running');
  });

  it('has one query key', () => {
    expect(QUERY_KEYS.aiModel).toEqual(['ai-model']);
  });
});
