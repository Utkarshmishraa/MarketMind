import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement, Fragment} from 'react';
import {AiNoteView, explainerView} from '../components/desk/case/AiNote';
import {roundsView} from '../components/ai/ai-rounds';
import {aiRoundCards} from '../components/ai/AiRoundCards';

// T-3656 (owner 16 Nov 2026): the Ideas AI note's Round 3 explainer block and the AI page's live research card (SIMULATED
// bodies). Old app: no explainer block on the note and no live card, so none of this rendered. Checks the trader's needs
// (the verdict from the numbers only, the fallback words, the AI meta, the RESEARCH ONLY label, live figures apart from the
// round results), never layout values.
const block = (ai: Record<string, unknown>, read = 'FAILS') => ({kind: 'explainer', label: 'AI', alert_id: 'a1',
  verdict: {read, probability: 0.31, base_rate: 0.4, version: 'so-test'}, ai});
const OK = {status: 'ok', why: [{text: 'Alerts like this won 41 % of the time.', cites: ['similar']}], unknown: ['news'],
  model: 'code template (no language model)', prompt_version: 'template-1', at: '2026-11-16T05:00:00+00:00', latency_ms: 1,
  validation: 'passed'};

describe('T-3656 explainer block on the Ideas AI note', () => {
  it('draws the verdict from the numeric score only', () => {
    const v = explainerView(block({...OK, verdict: {read: 'WORKS'}}));
    expect(v?.verdict).toContain('less likely than not');
    expect(v?.verdict).toContain('31 %');
    expect(v?.meta).toContain('code template (no language model)');
    expect(v?.meta).toContain('prompt template-1');
    expect(v?.meta).toContain('1 ms');
    expect(v?.meta).toContain('check passed');
    expect(v?.lines[0].cites).toEqual(['similar']);
  });
  it('says explanation unavailable and keeps the verdict on any AI failure', () => {
    for (const ai of [{status: 'unavailable', words: 'explanation unavailable: TimeoutError'}, {status: 'rejected', why: [{text: 'x'}]}, {}]) {
      const v = explainerView(block(ai, 'WORKS'));
      expect(v?.ok).toBe(false);
      expect(v?.lines).toEqual([]);
      expect(v?.words).toMatch(/^explanation unavailable/);
      expect(v?.verdict).toContain('more likely than not');
    }
  });
  it('renders on the full note only, beside the existing note', () => {
    const body = {available: true, text: 'Why it fired: a breakout.', provider: 'local AI', explainer: block(OK)};
    const full = renderToStaticMarkup(createElement(AiNoteView, {body}));
    expect(full).toContain('data-testid="ai-explainer"');
    expect(full).toContain('Why it fired');
    expect(renderToStaticMarkup(createElement(AiNoteView, {body, brief: true}))).not.toContain('ai-explainer');
    expect(explainerView(null)).toBeNull();
  });
});

const LIVE = {schema: 'mm.ai_live_research.v1', label: 'RESEARCH ONLY - NOT A TRADING SIGNAL', model: 'round3-B2-runC-step100',
  mode: 'after-close batch', own_definition: 'net_after_costs', evaluated_at: '2026-11-16T11:00:00+00:00',
  counts: {raw_alerts: 5, unique_opportunities: 4, duplicates: 1, resolved: 3, unresolved: 1, ai_scored: 4},
  definitions: {net_after_costs: {provisional: true, groups: {overall: {
    ai: {n: 3, accuracy: 0.6667, balanced_accuracy: 0.75, hold_recall: 1, fail_recall: 0.5, brier: 0.18, prevalence_brier: 0.2222, skill: 0.19,
      confusion: {said_hold_held: 1, said_hold_failed: 1, said_fail_held: 0, said_fail_failed: 1}},
    numeric: {n: 3, accuracy: 0.3333, brier: 0.3, prevalence_brier: 0.2222, skill: -0.35, confusion: {}}}}}}};

describe('T-3656 live research card on the AI page', () => {
  it('shows the rolling figures in their own card, labelled research only', () => {
    const cards = aiRoundCards(roundsView({rounds: [], configured: true, live: LIVE}));
    expect(cards.map((c) => c.id)).toEqual(['rounds', 'live-research']);
    const html = renderToStaticMarkup(createElement(Fragment, null, cards[1].body));
    expect(html).toContain('RESEARCH ONLY - NOT A TRADING SIGNAL');
    expect(html).toContain('Unique opportunities');
    expect(html).toContain('PROVISIONAL');
    expect(html).toContain('said hold: 1 held, 1 failed');
    expect(html).toContain('Numeric reader');
  });
  it('has no live card when the service has no live figures', () => {
    expect(aiRoundCards(roundsView({rounds: [], configured: true})).map((c) => c.id)).toEqual(['rounds']);
  });
});
