// T-1943 (owner 26 Oct; live 29 Oct 03:20: the Morning brief / NIFTY plan / Evening recap / NIFTY 50 today drawers were
// raw rows with "KITE_CLOSED" and "as of UNAVAILABLE (session date ...)", 0 KPI tiles). Old code: the drawers repeated the
// card body (no tiles), FactSource printed the source code and the raw as-of text. Fixture = the live premarket-plan shape
// of 29 Oct (SIMULATED copy), fixed clock.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {factTile, sourceWords, stampWords} from '../lib/ui-core/fact-format.js';
import {SCREEN_FORBIDDEN_SOURCE} from '../lib/ui-core/plain-words.js';
import {briefTiles, indexTiles, niftyPlanTiles, recapTiles} from '../components/dashboard/drawerTiles.js';
import {niftyPlanView} from '../components/dashboard/NiftyPlanCard.jsx';
import MorningBrief, {factSourceText} from '../components/dashboard/MorningBrief.jsx';
import {FactTiles} from '../components/ui';

const NOW = Date.parse('2026-10-29T03:20:00+05:30');
const PLAN = {
  as_of: '2026-10-29T03:28:19+05:30', rebuilding: false,
  morning_brief: {
    bias: {value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: '2026-10-28T09:44:37+00:00', stale: false},
    levels: {
      above: {text: 'above 22,778.05 -> next 23,500', trigger: {label: 'previous-day high', text: '22,778.05', source: 'Kite daily candle of 2026-10-28 (stored)',
        as_of: 'UNAVAILABLE (session date 2026-10-28; close time not recorded)'},
      next: [{label: 'OI resistance', text: '23,500', source: 'KITE_CLOSED', as_of: '2026-10-28T16:49:28+05:30'}]},
      below: {text: 'below 22,497.7 -> next 22,000', trigger: {label: 'previous-day low', text: '22,497.7', source: 'Kite daily candle of 2026-10-28 (stored)',
        as_of: 'UNAVAILABLE (session date 2026-10-28; close time not recorded)'},
      next: [{label: 'OI support', text: '22,000', source: 'KITE_CLOSED', as_of: '2026-10-28T16:49:28+05:30'}]},
    },
    india_vix: {value: 16.25, source: 'KITE_CLOSED', as_of: '2026-10-28T12:05:05+00:00'},
    pcr: {value: 0.91, source: 'KITE_CLOSED', as_of: '2026-10-28T16:49:28+05:30'},
    events: {items: [], source: 'config/event_calendar.yaml', as_of: '2026-10-29T03:28:19+05:30', reason: 'no entries for today'},
    fno_ban: {items: ['KAYNES', 'SAIL'], source: 'F&O ban list', as_of: '2026-10-29T03:28:19+05:30'},
    yesterday: {session: '2026-10-28', total_r: -2.46, wins: 29, losses: 31, source: 'Orchestrator session outcomes', as_of: '2026-10-29T03:28:19+05:30'},
  },
  evening_recap: {visible: true, session: '2026-10-28', ideas: 129, hits: 29, stops: 31, total_r: null,
    biggest_mover: {symbol: 'KPITTECH', r: 2.328, source: 'Orchestrator session outcomes', as_of: '2026-10-29T03:28:19+05:30'},
    reasons: {total_r: 'no settled live idea has a computable R'}},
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
    brief: briefTiles(PLAN, NOW),
    plan: niftyPlanTiles(niftyPlanView(PLAN.session_plan, NOW), NOW),
    recap: recapTiles(PLAN.evening_recap, NOW),
    index: indexTiles({symbol: 'NIFTY', low: 22497.7, high: 22778.05, previous_close: 22737.25,
      timestamp: '2026-10-28T15:29:59+05:30'}, NOW),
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
  it('real times or "not read yet"; R to 2 decimals', () => {
    const brief = sets.brief;
    expect(brief.find(t => t.key === 'bias').value).toBe('Trend up');
    expect(brief.find(t => t.key === 'above').foot).toContain('as of close of 28 Oct');
    expect(brief.find(t => t.key === 'above-0').foot).toBe('Kite, last values at the close · as of 28 Oct 16:49 IST');
    const mover = sets.recap.find(t => t.key === 'mover');
    expect(mover.unit).toBe('2.33 R');
    expect(sets.recap.find(t => t.key === 'total_r').foot).toBe('Not available: no settled live idea has a computable R');
  });
  it('the card body says sources and times in words too', () => {
    const html = text(renderToStaticMarkup(<MorningBrief plan={PLAN} leaders={[]} laggards={[]} movers={{rising: [], falling: []}} />));
    expect(html).not.toMatch(/KITE_CLOSED|as of UNAVAILABLE|Orchestrator|STALE/);
    expect(html).toContain('Kite, last values at the close');
  });
  // Live 29 Oct 07:15 (build 32e4bf73): Key levels read "23,500 Kite, last values at the close · as of not read yet ·
  // older than the session" (an OI level from the closed option chain carries no as-of). Old code printed the missing
  // as-of as "as of not read yet" and repeated "older than the session" after a source that already says "at the close".
  it('a missing as-of reads "time not recorded" once; no "older" after a close source', () => {
    expect(factSourceText('KITE_CLOSED', null, true)).toBe('Kite, last values at the close · time not recorded');
    const html = text(renderToStaticMarkup(<MorningBrief plan={PLAN} leaders={[]} laggards={[]} movers={{rising: [], falling: []}} />));
    expect(html).not.toMatch(/as of not read yet/);
  });
  it('a known as-of is the time; a stale non-close source still says it is older', () => {
    expect(factSourceText('Orchestrator regime snapshot', '2026-10-28T15:29:00+05:30', true)).toMatch(/· as of .*15:29 IST · older than the session$/);
    expect(factSourceText('Kite daily candle of 2026-10-28 (stored)', 'UNAVAILABLE (session date 2026-10-28; close time not recorded)', false))
      .toMatch(/· as of close of 28 Oct$/);
  });
  it('the shared drawer is sized to its content, at most the visible page area', () => {
    const css = readFileSync(new URL('../lib/ui-core/ui.css', import.meta.url), 'utf8');
    expect(css).toMatch(/\.ui-drawer\[data-open\]\[role\] \{ bottom: auto; height: auto;/);
    expect(css).toMatch(/max-height: calc\(100% - var\(--shell-content-top, 0px\) - var\(--shell-content-bottom, 0px\)\)/);
  });
});
