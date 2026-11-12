// T-3404 (owner 12 Nov 2026: "backtesting cards and UI are still not looking proper"; "club backtesting multiple pages and
// consolidate into few pages"; "consolidate similar details into one"): Backtest is two pages here, Results and Test, plus
// Paper. Behaviour only, on SIMULATED fixture reads with no clock of their own; no pixels. Fails on the old code: six tabs,
// no Test page, ten "Scenario X · Experimental · off" rows, hashes, ticket ids and "trigger(s)" on screen, ISO dates on
// Test a day, and empty states that said nothing about what appears or when.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {plainText, screenTokens} from '../lib/ui-core/plain-words.js';
import {experimentalRows, winningNow} from '../components/backtesting/winning-now.js';
import {OLD_TABS, backtestProps, oldTabHome, tuneHref} from '../components/backtesting/backtest-routes.js';
import {hashCard} from '../components/backtesting/card-anchor.js';

const F = vi.hoisted(() => ({data: {}}));
vi.mock('@tanstack/react-query', async (orig) => ({...(await orig()), useQueryClient: () => ({invalidateQueries() {}}), useQuery: ({queryKey}) => {
  const key = queryKey.join('/');
  const data = Object.entries(F.data).find(([k]) => key.includes(k))?.[1];
  return {data, error: null, isError: false, isPending: !data, refetch: () => {}};
}}));
vi.mock('@/hooks/useTestMode', () => ({useTestMode: () => ({status: null})}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], top}) => <div>{top}{cards.map(c => <section key={c.id} data-card={c.id} data-help={c.help ? 'yes' : 'no'}><h2>{c.title}</h2>{c.chip}
    {c.state === 'na' ? <p>{c.reason}</p> : c.body}</section>)}</div>}));

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
const cardIds = html => [...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1]);

describe('served sentences read in plain words', () => {
  it('drops a config-version mismatch\'s two hashes and a ticket id inside a sentence; counts "(s)" in words', () => {
    expect(plainText('Could not be read: latest gate run is missing or for another config version (aa42e716243e vs 0638ad4c00ee)'))
      .toBe('Could not be read: latest gate run is missing or for another config version');
    expect(plainText('beats random sessions (T-3237, p 0.005) but not other candles')).toBe('beats random sessions (p 0.005) but not other candles');
    expect(plainText('as decided (T-3237)')).toBe('as decided');
    expect(plainText('14 expected trigger(s) neither reached nor refused by a check')).toBe('14 expected triggers neither reached nor refused by a check');
    expect(plainText('1 trigger(s) the lane first saw too late')).toBe('1 trigger the lane first saw too late');
    for (const s of ['(aa42e716243e vs 0638ad4c00ee)', 'sessions (T-3237, p 0.005)']) expect(screenTokens(plainText(s))).toEqual([]);
  });
});

describe('Winning now says each thing once', () => {
  const maturity = (n, on = 0) => ({status: 'ok', groups: [{maturity: 'EXPERIMENTAL', scenarios: Array.from({length: n}, (_, i) => ({id: `S${i}`, enabled: i < on}))}]});
  it('many experimental scenarios are one row, every scenario and its switch in the row\'s sentence', () => {
    const [row] = experimentalRows({maturity: maturity(10)});
    expect(row).toMatchObject({label: '10 experimental scenarios', value: 'Experimental · all off', level: 'watch'});
    for (let i = 0; i < 10; i += 1) expect(row.sentence).toContain(`Scenario S${i} off`);
    expect(experimentalRows({maturity: maturity(3, 1)})[0].value).toBe('Experimental · 1 on');
    expect(experimentalRows({maturity: maturity(1, 1)})[0]).toMatchObject({label: 'Scenario S0', value: 'Experimental · on'});
    expect(winningNow({rows: [], strategies: {maturity: maturity(10)}}).lines).toHaveLength(1);
  });
});

describe('the addresses: two pages, the old tabs land on their new page and card', () => {
  it('maps every old tab and keeps only a plain ?card=', () => {
    expect(Object.keys(OLD_TABS)).toEqual(['my-strategies', 'research-rules', 'test-day', 'setup-test']);
    expect(oldTabHome({tab: 'setup-test', card: 'late-day-index-calls'})).toBe('/backtesting?tab=test&card=late-day-index-calls#setup');
    expect(oldTabHome({tab: 'test'})).toBeNull();
    expect(oldTabHome({})).toBeNull();
    expect(backtestProps({tab: 'my-strategies', family: 'x', card: 'A B'})).toEqual({tab: null, family: null, card: null});
    expect(tuneHref('stock-breakout-ema-45')).toBe('/backtesting?tab=test&card=stock-breakout-ema-45#setup');
    expect(hashCard('#my-strategies')).toBe('my-strategies');
    expect(hashCard('#"><x')).toBe('');
  });
});

describe('Backtest › Test: Test a day and Test a setup on one page', () => {
  const RUNS = {configured: true, runs: [{id: 'r1', session: '2026-11-09', state: 'DONE', text: '14 expected trigger(s) neither reached nor refused by a check'}],
    days: ['2026-11-12', '2026-11-09'], label: 'TEST / HISTORICAL REPLAY (SIMULATED)', freeze: '08:15–15:45 IST on trading days'};
  const NAMED = {line: 'Live on alerts (T-3237, p 0.005).', source: 'Saved reports', refreshed: '12 Nov', cards: [
    {id: 'a', name: 'Stock breakout, DEMA 9/20, 45 min', live: true, status: 'Not proven', status_why: 'no holdout', evidence: 'tuned', result: {net_r: -0.025}, sample: {trades: 10649}, tries: {}, tuning: {}}]};

  async function renderTest() {
    const {default: TestTab} = await import('../components/backtesting/TestTab.jsx');
    const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
    return renderToStaticMarkup(<DrawerProvider><TestTab /></DrawerProvider>);
  }

  it('draws the test-day cards, the setup cards and ONE named setups card; the old tabs\' landing cards exist', async () => {
    F.data = {'test-day-runs': RUNS, 'setup-test-named': NAMED};
    const html = await renderTest();
    const ids = cardIds(html);
    for (const id of ['test-day', 'test-day-runs', 'option-lane', 'setup', 'setup-run', 'setup-runs', 'setup-compare', 'named']) expect(ids).toContain(id);
    expect(ids.filter(id => id.startsWith('named'))).toEqual(['named']);
    for (const old of Object.values(OLD_TABS).filter(o => o.tab === 'test')) expect(ids).toContain(old.at);
    expect(new Set(ids).size).toBe(ids.length);   // no two cards share an id on the merged page
  });

  it('every card has a title; the test-day and setup cards carry their one plain line', async () => {
    F.data = {'test-day-runs': RUNS, 'setup-test-named': NAMED};
    const html = await renderTest();
    expect((html.match(/<h2>[^<]+<\/h2>/g) || []).length).toBe(cardIds(html).length);
    for (const id of ['test-day', 'test-day-runs', 'option-lane', 'setup', 'named']) expect(html).toContain(`data-card="${id}" data-help="yes"`);
  });

  it('days read "Mon 9 Nov", the server\'s sentence in words; no ticket id, code or ALL_CAPS chip on screen', async () => {
    F.data = {'test-day-runs': RUNS, 'setup-test-named': NAMED};
    const visible = text(await renderTest());
    expect(visible).toContain('Mon 9 Nov');
    expect(visible).not.toMatch(/2026-11-09|trigger\(s\)/);
    expect(visible).not.toMatch(/\bT-\d|\b[A-Z]{2,}_[A-Z0-9_]+\b|LIVE ON ALERTS|\bRESEARCH\b|\bTEST\b/);
  });

  it('empty states say what will appear and when', async () => {
    F.data = {'test-day-runs': {configured: true, runs: [], days: []}, 'setup-test-named': {...NAMED, cards: []}, 'setup-test-runs': {runs: []},
      'setup-test-form': {groups: [], defaults: {}, does_not_change_alerts: 'This does not change your alerts.', starting_values: 'Starting values.'}};
    const visible = text(await renderTest());
    expect(visible).toMatch(/No finished run yet: the first replayed day after the close shows its options lane check here/);
    expect(visible).toMatch(/No run yet: a setup you run here is listed with its result, newest first/);
    expect(visible).toMatch(/Needs two finished runs: after your second run, pick any two here/);
    expect(visible).toMatch(/No named setup yet: a setup added to your list shows here/);
  });
});

// Live 12 Nov 2026 20:41: the stacked tables shared the class `.stack` with the 12 px proportion bar (display:flex,
// height 12px, overflow hidden), so My strategies, Idea types, Named setups and Research cells drew as one clipped line.
describe('T-3404 stacked tables never share the 12 px bar class', () => {
  it('the backtest tables use .stackTable and the bar keeps .stack', async () => {
    const {readFileSync} = await import('node:fs');
    const css = readFileSync(new URL('../components/backtesting/BacktestScreens.module.css', import.meta.url), 'utf8');
    expect(css).toMatch(/\.stack \{ display: flex; height: 12px/);
    expect(css).not.toMatch(/\.stack th|\.stack td|\.stack tr|\.stack thead/);
    expect(css).toMatch(/\.stackTable thead \{ display: none; \}/);
    for (const f of ['FamiliesTab.jsx', 'MyStrategyCards.jsx', 'NamedSetups.jsx', 'ResearchRulesCard.jsx']) {
      const src = readFileSync(new URL(`../components/backtesting/${f}`, import.meta.url), 'utf8');
      expect(src, f).toMatch(/\.stackTable\}/);
      expect(src, f).not.toMatch(/\.stack\}/);
    }
  });
});
