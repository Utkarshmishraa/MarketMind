// Owner 5 Nov 2026 (02:47, Backtest > Tuning): "Alert Flaws UI is too wide to display data which is not understandable
// to user... Fix it." Behaviour on SIMULATED fixture bodies shaped like the live 5 Nov board (no screenshots, no pixels):
// * one compact row per flaw: name, the plain meaning, "N of M alerts", "hit target 1 first X% vs Y% without it";
// * the verdict chip is the server's effect: "hurts · −14 pts" / "no clear effect" / "too few to tell" (no rate shown
//   when a side is below the minimum sample);
// * rows are ranked by harm; the word "ended" (it meant target 1 before the stop) is gone;
// * the card is one column (layout.json tuning.flawsW) and, with no tuning candidate waiting, there is no tall empty
//   Tuning candidates card: the flaws card ends "None waiting".
// Fails on the old code: five label/value rows per flaw card with an empty "What it means", "ended", no verdict, the
// review's own order, a two-column card and an always-present candidates card.
import {describe, expect, it, vi} from 'vitest';
import {createRequire} from 'node:module';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';

const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');

const F = vi.hoisted(() => ({cards: null, flaws: null, candidates: null}));
const read = vi.hoisted(() => data => ({data, isError: false, isPending: false, isFetched: true, isFetching: false, status: 'success', error: null, refetch: () => {}}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = []}) => { F.cards = cards; return <div>{cards.map(c => <section key={c.id} data-card={c.id}>{c.body}</section>)}</div>; }}));
vi.mock('@/components/backtesting/DeskLive', () => ({DeskLiveProvider: ({children}) => children, useDeskLive: () => ({readOnly: true})}));
vi.mock('@/lib/app-access', async (orig) => ({...(await orig()), useOnThisPc: () => false}));
vi.mock('@tanstack/react-query', async (orig) => ({...(await orig()), useQuery: ({queryKey}) => {
  const key = queryKey.join('/');
  return read(/flaws/.test(key) ? F.flaws : /alert-candidates/.test(key) ? F.candidates : undefined);
}}));

const BASIS = 'target 1 hit before the stop, share of decided paper outcomes (one per successor chain), flagged vs clear alerts; two-proportion test, Holm-adjusted across the 4 flaws with enough outcomes on both sides at alpha 0.05';
const cell = (hits, n) => (n >= 30 ? {status: 'OK', n, hits, stops: n - hits, expired: 0, min_n: 30, hit_rate: hits / n, ci_level: 0.95, hit_rate_ci: null, net_rupees_1_lot: null}
  : {status: 'INSUFFICIENT_SAMPLE', n, hits, stops: n - hits, expired: 0, min_n: 30, hit_rate: null});
const flaw = (tag, kind, meaning, chains, tagged, untagged, effect) => ({tag, kind, meaning, meaning_short: `Short ${tag.toLowerCase()}`, chains, tagged, untagged, unavailable_reasons: chains.UNAVAILABLE ? [{reason: 'no minute bars for the underlying', n: chains.UNAVAILABLE}] : [],
  effect: {basis: BASIS, p: null, p_adjusted: null, ...effect}});
const BOARD = {status: 'OK', label: 'PAPER / SIMULATED', sessions: ['2026-10-29', '2026-11-04'], chains: 525, note: 'n', multiple_comparisons: 'm',
  tags: [
    flaw('WICK_ACTIVATION', 'TUNABLE', 'entry bar only poked through the recent range', {TAGGED: 125, CLEAR: 220, UNAVAILABLE: 180}, cell(30, 114), cell(82, 217), {verdict: 'NO_CLEAR_EFFECT', diff_pts: -11.5}),
    flaw('PREMIUM_ONLY_TRIGGER', 'TUNABLE', 'entry fired on the option premium alone', {TAGGED: 188, CLEAR: 337, UNAVAILABLE: 0}, cell(53, 179), cell(133, 307), {verdict: 'HURTS', diff_pts: -13.7}),
    flaw('LEVELS_OUT_OF_SCALE', 'TUNABLE', 'stop distance is many times the 5-minute range', {TAGGED: 162, CLEAR: 27, UNAVAILABLE: 336}, cell(50, 157), cell(10, 26), {verdict: 'TOO_FEW', diff_pts: null}),
    flaw('RR_FAIL_SHOWN', 'SELECTION', 'shown to you although its reward:risk check failed', {TAGGED: 340, CLEAR: 185, UNAVAILABLE: 0}, cell(124, 311), cell(62, 175), {verdict: 'NO_CLEAR_EFFECT', diff_pts: 4.4}),
    flaw('REGIME_UNMAPPED', 'DEFECT', 'the market regime at entry has no name', {TAGGED: 22, CLEAR: 503, UNAVAILABLE: 0}, cell(5, 19), cell(181, 467), {verdict: 'TOO_FEW', diff_pts: null}),
    flaw('LATE', 'SELECTION', 'seen later than the 90-second target', {TAGGED: 66, CLEAR: 459, UNAVAILABLE: 0}, cell(19, 59), cell(167, 427), {verdict: 'NO_CLEAR_EFFECT', diff_pts: -6.9}),
  ]};

describe('Alert flaws: one compact row per flaw with a verdict', () => {
  const rows = REVIEW.flawsView(BOARD).rows;
  const by = Object.fromEntries(rows.map(r => [r.tag, r]));

  it('a flaw that hurts says so with the point drop; the comparison is in plain words', () => {
    expect(by.PREMIUM_ONLY_TRIGGER.verdict).toMatchObject({key: 'HURTS', text: 'hurts · −14 pts', tone: 'act'});
    expect(by.PREMIUM_ONLY_TRIGGER.count).toBe('188 of 525 alerts');
    expect(by.PREMIUM_ONLY_TRIGGER.compare).toEqual(['hit target 1: 30%', 'vs 43% without it']);
  });

  it('no clear effect when the difference is within chance; too few never shows a rate', () => {
    expect(by.WICK_ACTIVATION.verdict).toMatchObject({key: 'NO_CLEAR_EFFECT', text: 'no clear effect'});
    expect(by.WICK_ACTIVATION.verdict.title).toMatch(/−11\.5 points/);
    expect(by.LEVELS_OUT_OF_SCALE.verdict).toMatchObject({key: 'TOO_FEW', text: 'too few to tell'});
    expect(by.LEVELS_OUT_OF_SCALE.compare).toEqual(['without it: 26 decided', 'too few to compare']);
    expect(by.REGIME_UNMAPPED.compare).toEqual(['with it: 19 decided', 'too few to compare']);
    for (const r of [by.LEVELS_OUT_OF_SCALE, by.REGIME_UNMAPPED]) expect(`${r.verdict.text} ${r.compare.join(' ')}`).not.toMatch(/\d+\s*%|pts/);
  });

  it('ranks by harm: hurts, then no clear effect by the larger drop, then too few by flagged count', () => {
    expect(rows.map(r => r.tag)).toEqual(['PREMIUM_ONLY_TRIGGER', 'WICK_ACTIVATION', 'LATE', 'RR_FAIL_SHOWN', 'LEVELS_OUT_OF_SCALE', 'REGIME_UNMAPPED']);
  });

  it('draws the meaning under the name, "not checkable" muted, and never the word "ended"', async () => {
    const {FlawList} = await import('../components/backtesting/AlertReviewSections.jsx');
    const html = renderToStaticMarkup(<FlawList rows={rows} />);
    expect(html).toContain('>Short premium only trigger</p>');                              // the few-word meaning on the face
    expect(html).toContain('title="Entry fired on the option premium alone"');              // the full meaning its tooltip
    expect(html).toContain('hit target 1: 30%');
    expect([...html.matchAll(/data-testid="flaw-meaning"/g)].length).toBe(rows.length);
    expect(html).toMatch(/title="180 × no minute bars for the underlying"> · 180 not checkable/);
    expect(html).not.toMatch(/ended/i);
    expect(JSON.stringify(REVIEW.flawsView(BOARD))).not.toMatch(/\bended\b/);
  });

  it('a body from before the verdict existed says "not compared yet", never a guess', () => {
    const old = {...BOARD, tags: BOARD.tags.map(({effect, ...t}) => t)};
    expect(new Set(REVIEW.flawsView(old).rows.map(r => r.verdict.text))).toEqual(new Set(['not compared yet']));
  });
});

describe('the Tuning page: a narrow flaws card and no empty candidates column', () => {
  async function page(candidates) {
    F.flaws = BOARD;
    F.candidates = candidates;
    const V = (await import('../components/backtesting/BacktestAlertReview.jsx')).default;
    return renderToStaticMarkup(<V />);
  }

  it('no candidate waiting: no candidates card; the flaws card ends "None waiting"; one column wide', async () => {
    const html = await page({label: 'REPLAY / SIMULATED', candidates: [], note: 'n'});
    expect(F.cards.map(c => c.id)).not.toContain('candidates');
    const flaws = F.cards.find(c => c.id === 'flaws');
    expect(flaws.w).toBe(LAYOUT.tuning.flawsW);
    expect(LAYOUT.tuning.flawsW).toBe(1);
    expect(html).toContain('data-testid="flaw-candidates"');
    expect(html).toContain('None waiting');
    expect(html).not.toMatch(/not built/i);
    expect(flaws.provenance).toBeTruthy();   // the REPLAY / PAPER label stays on the card
  });

  it('a candidate waiting gets its own card again', async () => {
    await page({label: 'REPLAY / SIMULATED', note: 'n', candidates: [{evaluation_id: 'e1', tag: 'WICK_ACTIVATION', param: 'wick_max', value: 0.4, approve_allowed: false, result: {}}]});
    expect(F.cards.map(c => c.id)).toContain('candidates');
    expect(F.cards.find(c => c.id === 'candidates').urgency).toBe('watch');
  });
});
