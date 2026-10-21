import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import StrategiesSection from '../components/settings/StrategiesSection.jsx';
import {SECTIONS, SettingsView} from '../components/settings/Settings.jsx';
import {backtestView, changelogView, liveView, registerView, stageChip, trendView} from '../lib/strategy-register.js';
import {REGISTER} from './e2e/support/strategy-register-fixture';

// Owner 22 Oct 2026: Settings lists rules and strategies with their results and rule changes. The view model maps the
// server's register (fixture, SIMULATED) to words; it computes no statistic.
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
    expect(ok.line).toBe('T1 before stop 55% (95% 40%–69%) · expectancy +0.12 R after costs (95% -0.05 to +0.30) · n 42');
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
    expect(backtestView(fam('BREAKOUT').backtest).sides[0]).toEqual({side: 'BUY', certification: 'FAILED',
      line: '260 modelled trades · ₹+14.2 per trade after costs · T1 44%'});
    expect(backtestView({state: 'UNAVAILABLE', reason: 'no cache'}).line).toBe('no cache');
    const [latest] = changelogView(fam('BREAKOUT').changelog);
    expect(latest.what).toBe('Setup score weights moved into config.');
    expect(latest.title).toMatch(/References: T-876, T-871/);
  });

  it('counts per stage in order and names unreadable sources', () => {
    const v = registerView(REGISTER);
    expect(v.counts).toEqual([['UNCALIBRATED', 1], ['SHADOW', 2], ['OFF', 1]]);
    expect(v.unavailable).toEqual(['research ledger']);
    expect(registerView(null).rows).toEqual([]);
  });
});

describe('Rules and strategies section', () => {
  it('renders one card per family with stage words, results, links and no ticket id in visible text', () => {
    const html = renderToStaticMarkup(<StrategiesSection register={{data: REGISTER, error: ''}} />);
    const visible = text(html);
    expect((html.match(/data-family=/g) || []).length).toBe(4);
    expect(visible).toContain('UNCALIBRATED');
    expect(visible).toContain('INSUFFICIENT');
    expect(visible).toContain('IMPROVING');
    expect(visible).toContain('6 of 15 reached 1R before the stop');
    expect(visible).toContain("research ledger: the signal engine's research ledger is not readable from this service");
    expect(visible).toContain('current version not recorded');
    expect(html).toContain('href="/backtesting"');
    expect(html).toContain('href="/paper-ledger"');
    expect(html).toContain('data-ui="page-grid"');
    expect(visible).not.toMatch(ID);
  });

  it('states a failed read and a pending one in words', () => {
    expect(text(renderToStaticMarkup(<StrategiesSection register={{data: null, error: 'HTTP 503'}} />))).toContain('HTTP 503');
    expect(renderToStaticMarkup(<StrategiesSection register={{data: null, error: ''}} />)).toContain('Loading rules and strategies');
  });

  it('is a Settings section of its own', () => {
    expect(SECTIONS.map(([, id]) => id)).toContain('strategies');
    const html = renderToStaticMarkup(<SettingsView config={{machine: {role: 'dev'}}} section="strategies" register={{data: REGISTER, error: ''}} />);
    expect(html).toContain('data-testid="strategies-section"');
    expect(html).toContain('Rules and strategies');
  });
});
