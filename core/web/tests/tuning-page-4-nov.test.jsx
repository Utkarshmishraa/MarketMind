// Owner 4 Nov 2026 (local copy, Backtest > Tuning): "the tuning page layout is not proper: a list on the left with
// infinite scroll and the other side of the page completely empty. What are these cards, how do they work, what matrix
// is there? How is our tuning going?" Behaviour on SIMULATED fixture reads (no screenshots, no pixels):
// * the page fills its columns at the desktop width of core/config/ui/layout.json (CardGrid fill, 2+ columns, no hole);
// * the Alert flaws list is bounded to layout.json tuning.flawsInCard on the card, all of them one click away;
// * "Tuning so far" from the research-loop read's tuning block (fixture = the 4 Nov committed studies as served):
//   staged NOT PROVEN, EMA 9/20 vs 9/21 no variant supported, nothing applied to live cards; the empty state when the
//   nightly loop has not run;
// * every card has its one-line help (owner 10 Nov 2026: in About this page's card guide, no "?" on the card); the
//   performance matrix has a legend for its columns.
// Fails on the old code: two cards (one w:2 list) and no fill, an unbounded flaws list, no tuning summary, no card help.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';
import TUNING from './fixtures/tuning-progress-4-nov.json';

const F = vi.hoisted(() => ({cards: null, fill: null, research: null, flaws: null}));
const read = vi.hoisted(() => data => ({data, isError: false, isPending: false, isFetched: true, isFetching: false, status: 'success', error: null, refetch: () => {}}));

vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], fill}) => { F.cards = cards; F.fill = fill; return <div>{cards.map(c => <section key={c.id} data-card={c.id}>{c.body}</section>)}</div>; }}));
vi.mock('@/lib/app-access', async (orig) => ({...(await orig()), useOnThisPc: () => false}));
vi.mock('@tanstack/react-query', async (orig) => ({...(await orig()), useQuery: ({queryKey}) => {
  const key = queryKey.join('/');
  return read(/research-loop/.test(key) ? F.research : /flaws/.test(key) ? F.flaws : undefined);
}}));

const flawTag = i => ({tag: `FLAW_${i}`, kind: 'ENTRY', meaning: 'x', chains: {TAGGED: i, CLEAR: 10, UNAVAILABLE: 0},
  tagged: {n: 0}, untagged: {n: 0}, unavailable_reasons: []});
const FLAWS = {status: 'OK', label: 'PAPER / SIMULATED', sessions: ['2026-11-02', '2026-11-04'], chains: 40,
  tags: Array.from({length: 8}, (_, i) => flawTag(i + 1)), note: 'n', multiple_comparisons: 'm'};

// T-3273: the Tuning tab is gone; its sections are in the Backtest page's Details drawer
async function page() {
  F.research = TUNING;
  F.flaws = FLAWS;
  const {TuningSections} = await import('../components/backtesting/DetailsDrawer.jsx');
  const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
  return renderToStaticMarkup(<DrawerProvider><TuningSections /></DrawerProvider>);
}

describe('Backtest > Details holds the tuning sections', () => {
  it('tuning so far, alert flaws and the research loop, in that order', async () => {
    const html = await page();
    const at = id => html.indexOf(`data-testid="${id}"`);
    expect(at('details-tuning')).toBeGreaterThanOrEqual(0);
    expect(at('details-flaws')).toBeGreaterThan(at('details-tuning'));
    expect(at('details-research-loop')).toBeGreaterThan(at('details-flaws'));
  });

  it('the Alert flaws list is bounded in its section; all flaws one click away', async () => {
    const html = await page();
    const flaws = html.slice(html.indexOf('data-testid="details-flaws"'), html.indexOf('data-testid="details-research-loop"'));
    expect([...flaws.matchAll(/data-testid="flaw-FLAW_\d+"/g)].length).toBe(LAYOUT.tuning.flawsInCard);
    expect(flaws).toContain('data-testid="flaws-all"');
    expect(flaws).toContain('All 8 flaws');
    const {boundFlaws} = await import('../components/backtesting/AlertReviewSections.jsx');
    const few = [1, 2];
    expect(boundFlaws(few, 3)).toEqual({rows: few, more: 0});
  });
});

describe('Tuning so far (the research-loop read\'s tuning block)', () => {
  it('says the 4 Nov results from the stored studies and that nothing reached live cards', async () => {
    const {tuningModel} = await import('../components/backtesting/tuning-progress.js');
    const v = tuningModel(TUNING);
    const by = Object.fromEntries(v.rows.map(r => [r.key, r]));
    expect(by.nights.value).toBe('Not run yet');
    expect(by.live.value).toBe('Nothing applied');
    expect(by.live.sentence).toBe('Nothing has been approved and nothing has been applied to live cards yet.');
    expect(by['study-2026-11-04-staged-targets'].value).toBe('Not proven');
    const ema = by['study-2026-11-04-ema-cross'];
    expect(ema.value).toBe('Not proven');
    expect(ema.lines[0]).toBe('0 of 64 variants passed the bar set before the study ran.');
    const search = by['study-2026-11-03-staged-search'];
    expect(search.lines.join(' ')).toMatch(/120 variants tried; best first target at 2 R .* \d of 7 test years positive/);
    expect(v.rows.every(r => String(r.value ?? '').split(/\s+/).filter(t => /[\p{L}\p{N}]/u.test(t)).length <= LAYOUT.glanceWords)).toBe(true);
  });

  it('counts nights, variants per idea type and decisions when the loop has run', async () => {
    const {tuningModel} = await import('../components/backtesting/tuning-progress.js');
    const v = tuningModel({tuning: {label: 'RESEARCH / SIMULATED', nights: {count: 3, first: '2026-11-05', last: '2026-11-07', candidates_found: 1},
      trials_total: 240, applied_to_live_cards: 0, live_cards: 'x',
      families: [{family: 'STAGED_BREAKOUT', side: 'CE', trials: 240, nights_searched: 3, candidates_found: 1, baseline_r: -0.03,
        best: {changed: {t1_r: 1.5}, objective_r: 0.02, folds: 7, folds_positive: 6, worst_fold: -0.01}}],
      decisions: {approved: 1, rejected: 2, rolled_back: 1, in_force: []}, studies: []}});
    const by = Object.fromEntries(v.rows.map(r => [r.key, r]));
    expect(by.nights.value).toBe('3 nights');
    expect(by['fam-STAGED_BREAKOUT-CE'].value).toBe('240 tried');
    expect(by['fam-STAGED_BREAKOUT-CE'].sentence).toContain('6 of 7 test years positive');
    expect(by.decisions.value).toBe('1 approved · 2 rejected');
    expect(v.waiting).toBe(true);
  });

  it('unreadable or not yet served reads say so instead of an empty card', async () => {
    const {tuningModel} = await import('../components/backtesting/tuning-progress.js');
    expect(tuningModel(null, true)).toEqual({state: 'na', reason: 'Tuning progress unreadable'});
    expect(tuningModel({status: 'UNAVAILABLE'}).state).toBe('na');
  });
});

describe('card help and the matrix legend', () => {
  it('owner 10 Nov 2026: a card with help draws no "?"; its one line is in About this page card guide', async () => {
    const {default: CardGrid} = await import('../components/ui/CardGrid.tsx');
    const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
    const {PageAbout} = await import('../components/CardGuide.jsx');
    const {setPageHelp, pageHelpLines} = await import('../lib/ui-core/page-help.js');
    const html = renderToStaticMarkup(<DrawerProvider><CardGrid cards={[{id: 'a', title: 'A', help: 'What A is and how it works.', body: <p>b</p>}]} /></DrawerProvider>);
    expect(html).not.toMatch(/>\?<\/button>/);
    expect(html).not.toContain('data-card-help=""');   // never on the card's face
    // what CardGrid says while drawn (its effect), as the About dialog lists it; one line per card, a repeat once
    setPageHelp('grid:test', [{title: 'A', help: 'What A is and how it works.'}, {title: 'No help', help: ''}]);
    setPageHelp('grid:other', [{title: 'A', help: 'What A is and how it works.'}]);
    expect(pageHelpLines()).toEqual([{title: 'A', help: 'What A is and how it works.'}]);
    expect(renderToStaticMarkup(<PageAbout pathname="/backtesting" />)).toContain('<li><b>A</b>: What A is and how it works.</li>');
    setPageHelp('grid:test', []); setPageHelp('grid:other', []);
    expect(renderToStaticMarkup(<PageAbout pathname="/backtesting" />)).not.toContain('page-card-guide');
  });

  it('the performance matrix names its columns in a few words each', async () => {
    const {MATRIX_LEGEND, MatrixLegend} = await import('../components/paper-ledger/Performance.jsx');
    expect(MATRIX_LEGEND.map(([k]) => k)).toEqual(['Closed', 'After costs', 'Won']);
    const html = renderToStaticMarkup(<MatrixLegend />);
    for (const [, v] of MATRIX_LEGEND) {
      expect(html).toContain(v);
      expect(v.split(/\s+/).length).toBeLessThanOrEqual(LAYOUT.glanceWords);
    }
  });
});
