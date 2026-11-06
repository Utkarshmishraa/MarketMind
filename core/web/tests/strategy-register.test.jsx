import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import StatusChip from '../components/ui/StatusChip';
import {registerCards} from '../components/backtesting/StrategyRegister.jsx';
import {backtestView, changelogView, liveView, registerView, stageChip, trendView} from '../lib/strategy-register.js';
import {REGISTER} from './e2e/support/strategy-register-fixture';

// Owner 22 Oct 2026: the app lists rules and strategies with their results and rule changes; T-2507 (design 3): their one
// home is Backtest › My strategies (it was a System › Kite section). The view model maps the server's register (fixture,
// SIMULATED) to words; it computes no statistic.
vi.mock('@/hooks/useBacktest', () => ({useStrategyRegister: () => ({data: REGISTER, error: null})}));
const RegisterBody = props => <>{registerCards(props).map(c => <section key={c.id} data-card={c.id}><h3>{c.title}</h3>{c.chip}{c.body}</section>)}</>;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const ID = /\b(?:T|R|D|Q|S|L|B)-\d{3}/;
const fam = id => REGISTER.families.find(f => f.family === id);

describe('strategy register view model', () => {
  it('maps every stage to a chip with a word; UNCALIBRATED keeps its own word', () => {
    expect(stageChip('LIVE')).toEqual({state: 'LIVE'});
    expect(stageChip('UNCALIBRATED')).toEqual({state: 'UNCALIBRATED'});   // its own chip state (word + amber outline)
    expect(stageChip('SHADOW').state).toBe('SHADOW');
    expect(stageChip('OFF').state).toBe('OFF');
    expect(stageChip('SOMETHING')).toEqual({state: 'UNAVAILABLE', label: 'SOMETHING'});
  });

  it('shows the server interval and expectancy as given, INSUFFICIENT with its n, UNAVAILABLE with the reason', () => {
    const ok = liveView(fam('BREAKOUT').live);
    expect(ok.line).toBe('T1 before stop 55% (95% 40%–69%) · expectancy +0.12 R after costs (95% −0.05 to +0.30) · n 42');
    const small = liveView(fam('INTRADAY_44EMA_PULLBACK').live);
    expect(small.chip.state).toBe('INSUFFICIENT');
    expect(small.line).toBe('7 decided of 30 needed: no rate shown yet');
    expect(liveView(fam('POSITIONAL_FOLLOWUP').live)).toMatchObject({chip: {state: 'UNAVAILABLE'}, line: 'the paper ledger has not been built yet'});
    expect(liveView(fam('S01_ORB').live).chip.label).toBe('NO LIVE RESULT');
  });

  it('trend comes from the server state only; anything else is INSUFFICIENT', () => {
    expect(trendView(fam('BREAKOUT').trend)).toMatchObject({state: 'IMPROVING', delta: {direction: 'up'}});
    expect(trendView({state: 'DEGRADING'}).delta.direction).toBe('down');
    expect(trendView({}).state).toBe('INSUFFICIENT');
    expect(trendView(fam('S01_ORB').trend).line).toBe('no scored sample per version for research strategies yet');
  });

  it('backtest sides keep the certification word; changelog ids go to the tooltip only', () => {
    expect(backtestView(fam('BREAKOUT').backtest).sides[0]).toMatchObject({side: 'BUY', certification: 'FAILED', result: 'failed',
      line: '260 modelled trades · +₹14.2 per trade after costs · T1 44%'});
    expect(backtestView(fam('BREAKOUT').backtest).short).toMatch(/^BUY failed/);   // T-2532: the glance answer, in words
    expect(backtestView({state: 'UNAVAILABLE', reason: 'no cache'}).line).toBe('no cache');
    const [latest] = changelogView(fam('BREAKOUT').changelog);
    expect(latest.what).toBe('Setup score weights moved into config.');
    expect(latest.title).toMatch(/References: T-876, T-871/);
  });

  it('counts per stage in order and names unreadable sources', () => {
    const v = registerView(REGISTER);
    expect(v.counts.map(([key, n]) => [key, n])).toEqual([['UNCALIBRATED', 1], ['SHADOW', 2], ['OFF', 1]]);
    expect(v.unavailable).toEqual(['research ledger']);
    expect(registerView(null).rows).toEqual([]);
  });
});

describe('Rules and strategies on Backtest › My strategies', () => {
  it('renders one card per family with stage words, results, links and no ticket id in visible text', () => {
    const html = renderToStaticMarkup(<RegisterBody data={REGISTER} error="" />);
    const visible = text(html);
    // T-2532: each fact is a glance row (a short answer in words); its line is the row's tooltip and drawer
    const reachable = text(html.replace(/<[^>]*\stitle="([^"]*)"[^>]*>/g, (tag, title) => `${tag} ${title} `));
    expect((html.match(/data-family=/g) || []).length).toBe(4);
    expect(visible).toContain('Live, not certified');
    expect(visible).toContain('7 of 30 decided');
    expect(visible).toContain('Better');
    expect(visible).toContain('version not recorded');
    expect(visible).not.toMatch(/\b(UNCALIBRATED|INSUFFICIENT|IMPROVING|NOT_APPLICABLE|UNVALIDATED)\b|\b[A-Z]+_[A-Z_]+\b/);   // no codes on the face
    expect(visible).not.toContain('6 of 15 reached 1R before the stop');
    expect(reachable).toContain('6 of 15 reached 1R before the stop');
    expect(reachable).toContain("research ledger: the signal engine's research ledger is not readable from this service");
    expect(reachable).toContain('7 decided of 30 needed: no rate shown yet');
    expect(reachable).toContain('The current rule version is not recorded');
    expect(html).toContain('href="/backtesting"');
    expect(html).toContain('href="/paper-ledger"');
    expect(visible).not.toMatch(ID);
  });

  it('states a failed read and a pending one in words', () => {
    expect(text(renderToStaticMarkup(<RegisterBody data={null} error="HTTP 503" />))).toContain('HTTP 503');
    expect(renderToStaticMarkup(<RegisterBody data={null} error="" />)).toContain('Loading rules and strategies');
  });

  it('is a card of Backtest › My strategies', async () => {
    vi.doMock('@/components/ui', async () => ({...(await vi.importActual('@/components/ui')),
      PageLayout: ({cards}) => <div>{cards.map(c => <section key={c.id} data-card={c.id}><h3>{c.title}</h3>{c.body}</section>)}</div>}));
    vi.doMock('../components/backtesting/MyStrategies', () => ({default: () => null}));
    vi.doMock('../components/backtesting/MyStrategyCards', () => ({useMyStrategyCards: () => []}));
    vi.doMock('../components/backtesting/NamedSetups', () => ({useNamedSetupCards: () => []}));
    const {default: MyStrategiesTab} = await import('../components/backtesting/MyStrategiesTab.jsx');
    const html = renderToStaticMarkup(<MyStrategiesTab />);
    expect(html).toMatch(/data-card="register"><h3>Rules and strategies<\/h3><div data-testid="strategies-section"/);
    expect((html.match(/data-card="register-/g) || []).length).toBe(4);   // T-3100: each one its own card of the page's grid
    expect((html.match(/data-family=/g) || []).length).toBe(4);
  });

});

// T-3042 (live 6 Nov: 4 SHADOW badges on Backtest > My strategies although the owner ended shadow mode on 5 Nov): the
// server's stage code stays data; the chip, its reason and the change notes read the current plain words. Fails on the
// old code: the chip word and the reason said SHADOW.
describe('T-3042 no SHADOW word on the screen', () => {
  const family = {family: 'S01', label: 'Opening range', kind: 'RESEARCH_STRATEGY', stage: 'SHADOW',
    stage_reason: 'research strategies stage SHADOW: observe-only, research ledger and observed board',
    changelog: [{to_version: 'v1', date: '2026-10-01', what: 'Declared as a research strategy, observe-only (SHADOW); every threshold untested.'}]};
  it('the chip says Watched only, in its word and its accessible name', () => {
    const html = renderToStaticMarkup(<StatusChip {...stageChip('SHADOW')} />);
    expect(html).toContain('WATCHED ONLY');
    expect(html).not.toContain('>SHADOW<');
    expect(html).toContain('aria-label="WATCHED ONLY"');
  });
  it('the reason and the change note the server sends read without the old word', () => {
    const [row] = registerView({families: [family]}).rows;
    expect(row.stageReason).toBe('research strategies stage watched only: observe-only, research ledger and observed board');
    expect(row.changelog[0].what).toBe('Declared as a research strategy, observe-only; every threshold untested.');
  });
});
