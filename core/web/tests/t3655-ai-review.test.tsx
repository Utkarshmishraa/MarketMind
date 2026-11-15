import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement, Fragment} from 'react';
import {roundsView} from '../components/ai/ai-rounds';
import {aiRoundCards} from '../components/ai/AiRoundCards';

// T-3655 (outside review 16 Nov 2026): a round's review block (class mix, every reader's hits and misses, Brier skill, the
// sample sizes, the label's source, Track C's unique opportunities, the locked reads) shows on the round's own card, never
// a new card. SIMULATED server answer. Old code: the mapper dropped `review`, so none of these words rendered.
const cell = (extra: Record<string, unknown> = {}) => ({n: 422, accuracy: 0.5616, balanced_accuracy: 0.5325, hold_recall: 0.2251, fail_recall: 0.8398,
  brier: 0.2488, prevalence_brier: 0.2478, skill: -0.0042,
  confusion: {said_hold_held: 43, said_hold_failed: 37, said_fail_held: 148, said_fail_failed: 194}, ...extra});
const SET = {n: 422, holds: 191, fails: 231, hold_share: 0.4526, prevalence_brier: 0.2478, readers: {'tuned model': cell()}};
const BODY = {schema: 'mm.ai_rounds.v1', configured: true, trend: [],
  rounds: [{id: 'round-3-classifier', title: 'Round 3 research classifier', headline: {},
    setups: [{setup: 'overall', words: 'All setups', readers: [{reader: 'tuned model', n: 422, accuracy: 0.5616}]}],
    review: {label: 'outside review figures', setups: {overall: SET},
      samples: {words: 'Track B: 1,642 lessons to learn from, a dev panel of 147, a practice audit of 422.'},
      label_source: {words: 'Track B label inherits the modelled option P&L.'},
      track_c: {words: 'Track C (research only): practice 564 raw alerts = 564 unique opportunities + 0 duplicates.',
        rule: 'one opportunity = alerts of one session, symbol, side and family within 30 minutes of its first',
        regime_words: 'No regime fact is in Track C rows',
        practice: {per_setup: {BREAKOUT: {raw_alerts: 40, unique_opportunities: 38, target_first_share: 0.5}}}},
      locked: {'B-winner': {name: 'Track B locked 2024', words: 'Track B locked 2024: 209 items, 82 held and 127 failed',
        setups: {overall: {...SET, n: 209, holds: 82, fails: 127, hold_share: 0.3923}}}}}}],
};
const html = (body: unknown) => renderToStaticMarkup(createElement(Fragment, null,
  ...aiRoundCards(roundsView(body)).map((c) => createElement('div', {key: c.id, 'data-card': c.id}, c.body))));

describe('T-3655 round review figures', () => {
  it('maps the class mix, every reader line, the facts and the locked reads', () => {
    const r = roundsView(BODY).rounds[0].review!;
    expect(r.setups[0]).toMatchObject({setup: 'overall', words: 'All setups'});
    expect(r.setups[0].classes).toBe("422 items: 191 held, 231 failed (45% held); the set's own hold share every time scores Brier 0.248");
    expect(r.setups[0].readers[0]).toMatchObject({reader: 'Tuned model', balanced: '53%', holdRecall: '23%', failRecall: '84%', skill: '−0.004',
      confusion: 'said hold: 43 held, 37 failed; said fail: 148 held, 194 failed'});
    expect(r.facts.map((f) => f.label)).toEqual(['Sample sizes', 'Where the label comes from', 'Track C alerts', 'Track C practice by setup',
      'Track C by regime']);
    expect(r.facts[3].value).toBe('Unique of raw: BREAKOUT 38 of 40 (50% reached the target first).');
    expect(r.locked[0].setups[0].classes).toContain('209 items: 82 held, 127 failed');
  });

  it('draws it inside the round card, with no new card', () => {
    const cards = aiRoundCards(roundsView(BODY));
    expect(cards.map((c) => c.id)).toEqual(['rounds-trend', 'round-round-3-classifier']);
    const out = html(BODY);
    expect(out).toContain('data-testid="ai-round-review"');
    expect(out).toContain('Locked read: Track B locked 2024');
    expect(out).toContain('inherits the modelled option P&amp;L');
  });

  it('a round without a review shows none', () => {
    const body = {...BODY, rounds: [{...BODY.rounds[0], review: undefined}]};
    expect(roundsView(body).rounds[0].review).toBeNull();
    expect(html(body)).not.toContain('ai-round-review');
  });
});
