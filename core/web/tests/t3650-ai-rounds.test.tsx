import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement, Fragment} from 'react';
import {roundsView} from '../components/ai/ai-rounds';
import {aiRoundCards} from '../components/ai/AiRoundCards';
import {QUERY_KEYS} from '../hooks/query-core';

// T-3650 (owner 15 Nov 2026): the AI page's training-round cards from the server's mm.ai_rounds.v1 (SIMULATED rounds). Old
// app: no rounds query key, no ai-rounds mapper and no round cards, so none of this rendered. Checks the trader's needs (each
// round's data, settings, time, every reader per setup with its range, invented figures, the server's verdict words, the
// trend), never layout values.
const reader = (r: string, accuracy: number, extra: Record<string, unknown> = {}) =>
  ({reader: r, n: 150, accuracy, interval: [accuracy - 0.06, accuracy + 0.07], brier: 0.25, ...extra});
const BODY = {
  schema: 'mm.ai_rounds.v1', label: 'AI', configured: true,
  rounds: [{
    id: 'round-2', title: 'Round 2: the read on five setups', label: 'AI; SAMPLE (150), not the full scorecard', minutes: 34,
    data_words: '2,831 lessons over 5 setups', settings_words: 'QLoRA r16, learning rate 2e-4', test_set_words: 'fixed sample of 150',
    hallucinations: {'tuned model': 0, 'base model': 55}, verdict_words: 'NOT READY as a predictor',
    headline: {beats_numeric_and_fails: false, words: 'does not beat the numeric reader or FAILS every time'},
    setups: [{setup: 'overall', words: 'All setups', readers: [reader('tuned model', 0.5333), reader('base model', 0.5133),
      reader('numeric reader', 0.5867), reader('fails every time', 0.5867)]}],
  }],
  trend: [{id: 'round-2', title: 'Round 2', accuracy: 0.5333, numeric_accuracy: 0.5867, fails_accuracy: 0.5867,
    beats_numeric_and_fails: false, words: 'does not beat the numeric reader or FAILS every time'}],
};
const html = (body: unknown) => renderToStaticMarkup(createElement(Fragment, null,
  ...aiRoundCards(roundsView(body)).map((c) => createElement('div', {key: c.id, 'data-card': c.id, 'data-title': c.title}, c.body))));

describe('T-3650 AI training rounds', () => {
  it('has its own query key for the server read', () => {
    expect(QUERY_KEYS.aiRounds).toEqual(['ai-model-rounds']);
  });

  it('shows a round: data, settings, time, test set and invented figures in words', () => {
    const view = roundsView(BODY);
    expect(view.state).toBe('ok');
    const rows = Object.fromEntries(view.rounds[0].rows.map((r) => [r.label, r.value]));
    expect(rows).toMatchObject({Data: '2,831 lessons over 5 setups', Settings: 'QLoRA r16, learning rate 2e-4', Time: '34 min of training',
      'Tested on': 'fixed sample of 150', 'Invented figures': '0 by the tuned model, 55 by the base model'});
    expect(view.rounds[0].verdict).toBe('NOT READY as a predictor');
  });

  it('draws every reader per setup with its range, the tuned model marked', () => {
    const bars = roundsView(BODY).rounds[0].setups[0].bars;
    expect(bars.map((b) => b.words)).toEqual(['Tuned model', 'Base model', 'Numeric reader', "Says 'fails' every time"]);
    expect(bars[0]).toMatchObject({tuned: true, barPct: 53.3, value: '53% right (range 47% to 60%) of 150', brier: '0.250'});
    const out = html(BODY);
    expect(out.match(/data-testid="ai-round-bar"/g)).toHaveLength(4);
    expect(out).toContain('data-reader="numeric reader"');
    expect(out).toContain('All setups');
  });

  it('the trend card leads and carries the server words', () => {
    const cards = aiRoundCards(roundsView(BODY));
    expect(cards.map((c) => c.id)).toEqual(['rounds-trend', 'round-round-2']);
    expect(html(BODY)).toContain('does not beat the numeric reader or FAILS every time');
  });

  it('no rounds and AI off are said, never blank', () => {
    expect(html({...BODY, rounds: [], trend: []})).toContain('No training round has been scored yet: no training round has written its results yet.');
    expect(html({...BODY, rounds: [], configured: false})).toContain('not connected to the AI service');
    // T-4187: a card of its own with its reason, never an orphan "Nothing yet" line after the grid
    const empty = aiRoundCards(roundsView({...BODY, rounds: [], trend: []}))[0];
    expect(empty.title).toBe('Training rounds');
    expect(empty.empty).toBeFalsy();
    const off = aiRoundCards(roundsView({state: 'unavailable', detail: 'AI is off'}));
    expect(off[0]).toMatchObject({state: 'na', reason: 'AI is off'});
  });

  it('a missing number reads as not scored, never as zero', () => {
    const body = {...BODY, rounds: [{...BODY.rounds[0], setups: [{setup: 'overall', words: 'All setups', readers: [{reader: 'tuned model'}]}]}]};
    expect(roundsView(body).rounds[0].setups[0].bars[0]).toMatchObject({value: 'not scored', barPct: null});
  });
});
