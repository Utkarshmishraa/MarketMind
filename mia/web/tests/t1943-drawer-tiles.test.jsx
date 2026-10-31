// T-1943 (owner 26 Oct; live 29 Oct 03:20: the Morning brief / NIFTY plan / Evening recap / NIFTY 50 today drawers were
// raw rows with "KITE_CLOSED" and "as of UNAVAILABLE (session date ...)", 0 KPI tiles). Old code: the drawers repeated the
// card body (no tiles), FactSource printed the source code and the raw as-of text. Fixture = the live premarket-plan shape
// of 29 Oct (SIMULATED copy), fixed clock. T-2507: the Morning brief and Evening recap drawers left with their cards.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {factTile, sourceWords, stampWords} from '../lib/ui-core/fact-format.js';
import {SCREEN_FORBIDDEN_SOURCE} from '../lib/ui-core/plain-words.js';
import {indexTiles, niftyPlanTiles} from '../components/dashboard/drawerTiles.js';
import {niftyPlanView} from '../components/dashboard/NiftyPlanCard.jsx';
import {FactTiles} from '../components/ui';

const NOW = Date.parse('2026-10-29T03:20:00+05:30');
const PLAN = {
  as_of: '2026-10-29T03:28:19+05:30', rebuilding: false,
  session_plan: {bias: {value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: '2026-10-28T09:44:37+00:00', stale: true},
    today: {status: 'LAPSED', set_at: '2026-10-28T09:30:00+05:30', set_at_ist: '09:30',
      levels: {bullish_above: 22829.75, bearish_below: 22551.95, upside: [22906], downside: [22476]},
      contracts: {CE: {label: 'NIFTY 3rd w NOV 22800 CE', lot_size: 65}}}, history: []},
};
const forbidden = new RegExp(SCREEN_FORBIDDEN_SOURCE);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&amp;/g, '&');

describe('T-1943 shared fact words', () => {
  it('says every source code and stamp in words, never the raw code', () => {
    expect(sourceWords('KITE_CLOSED')).toBe('Kite, last values at the close');
    expect(sourceWords('Orchestrator regime snapshot')).not.toMatch(/Orchestrator/);
    expect(stampWords('UNAVAILABLE (session date 2026-10-28; close time not recorded)', NOW)).toBe('close of 28 Oct');
    expect(stampWords(null, NOW)).toBe('not read yet');
    expect(stampWords('UNAVAILABLE', NOW)).toBe('not read yet');
    expect(stampWords('2026-10-28T16:49:28+05:30', NOW)).toBe('28 Oct 16:49 IST');
    expect(factTile({label: 'R', value: null, reason: 'UNAVAILABLE (no fills)'}, NOW).foot).toBe('Not available: no fills');
  });
});

describe('T-1943 Dashboard drawers as KPI tiles', () => {
  const sets = {
    plan: niftyPlanTiles(niftyPlanView(PLAN.session_plan), NOW),
    index: indexTiles({symbol: 'NIFTY', low: 22497.7, high: 22778.05, previous_close: 22737.25,
      timestamp: '2026-10-28T15:29:59+05:30'}, NOW, {high: 22800, low: 22400}),
  };
  it.each(Object.keys(sets))('%s: tiles with a value or a reason, every word plain', name => {
    const tiles = sets[name];
    expect(tiles.length).toBeGreaterThanOrEqual(4);
    const html = renderToStaticMarkup(<FactTiles tiles={tiles} label={name} />);
    expect(html.match(/data-ui="stat-tile"/g)).toHaveLength(tiles.length);
    const shown = text(html);
    expect(shown).not.toMatch(forbidden);
    expect(shown).not.toMatch(/KITE_CLOSED|Orchestrator|as of UNAVAILABLE/);
  });
  // T-2507: the plan card's face is three lines; the drawer keeps its status, set time, next levels and contracts
  it('the plan drawer keeps what left the card face; the index drawer adds yesterday\'s high and low', () => {
    expect(sets.plan.map(t => t.key)).toEqual(['status', 'set', 'above', 'below', 'CE']);
    expect(sets.plan.find(t => t.key === 'above').unit).toBe('then 22,906');
    expect(sets.index.find(t => t.key === 'pdh').value).toBe('22,800.00');
    expect(sets.index.find(t => t.key === 'pdl').value).toBe('22,400.00');
  });
  it('the shared drawer is sized to its content, at most the visible page area', () => {
    const css = readFileSync(new URL('../lib/ui-core/ui.css', import.meta.url), 'utf8');
    expect(css).toMatch(/\.ui-drawer\[data-open\]\[role\] \{ bottom: auto; height: auto;/);
    expect(css).toMatch(/max-height: calc\(100% - var\(--shell-content-top, 0px\) - var\(--shell-content-bottom, 0px\)\)/);
  });
});
