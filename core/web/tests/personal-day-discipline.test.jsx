import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { buildLanes, dayDiscipline, stripFigures } from '../components/personal/model.js';
import { PersonalTradesView } from '../components/personal/PersonalTrades.jsx';
import { tradesKpis } from '../components/personal/trades-kpis.jsx';

// User decision 8 Oct 2026 (second risk opinion §3): the entries today, shown as a plain fact (D-006: no threshold,
// nothing blocked). T-885 (T-882 client half): no personal trades-per-day limit or flag and no account R; an older
// Tracker body that still carries entries_advisory is ignored. T-993: Profit given back reads the trades service's
// recorded best point of the day net (kept_today); the realised-only peak is retired. SIMULATED Tracker day blocks.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
const FLAG = '10th entry today — your advisory limit is 10; trades 11+ lost ₹29,908.00 in total on 5-8 Oct. Information only: nothing is blocked.';
const DAY = {
  trades: 9, open_legs: 1, entries_today: 10, closed_gross: 1200, costs: 200, closed_net: 1000, unrealised: 150, total: 1350,
  kept_today: {session: '2026-10-08', state: 'OK', best: 5000, best_at: '2026-10-08T05:10:00+00:00', now: 1000, kept_pct: 20,
    given_back: 4000, trades_since: 3, basis: 'the day net every screen shows'},
  entries_advisory: { limit: 10, entries_today: 10, reached: true, text: FLAG, source: 'guardrails.yaml trades_per_day',
    basis: 'entry = a leg opened today (first fill); legs carried in from an earlier day are not entries',
    history: { basis: 'your stored legs, per session day in entry order' } },
};

describe('dayDiscipline (pure)', () => {
  it('entries as a count only, with no limit or flag', () => {
    const d = dayDiscipline(DAY);
    expect(d.entries).toMatchObject({ value: 10, sub: 'legs opened today' });
    expect(d.entries).not.toHaveProperty('limit');
    expect(d.entries).not.toHaveProperty('flag');
    expect(d).not.toHaveProperty('giveBack');   // T-993: the realised-only peak is retired
    expect(JSON.stringify(d)).not.toMatch(/R \(acct\)|advisory|limit/);
  });
  it('a missing day block is no count, never zero', () => {
    expect(dayDiscipline(null).entries.value).toBeNull();
  });
});

describe('Personal trades v2 strip', () => {
  it('T-1402 / T-2507 / T-993: Profit given back from the recorded best point and the entries count, with no limit, flag or account R', () => {
    const now = Date.parse('2026-10-08T11:00:00+05:30');
    const strip = stripFigures({ day: DAY, riskDay: null, phone: true, now });
    const lanes = buildLanes({ positions: { items: [] }, trades: { items: [] }, now });
    const kpis = tradesKpis({ day: DAY, strip, lanes, ctx: { now, day: DAY, strip } });
    expect(kpis.find(k => k.id === 'giveback')).toMatchObject({ label: 'Profit given back', value: '₹4,000',
      change: 'Best today ₹5,000 at 10:40 · kept 20% · 3 trades since' });
    const html = renderToStaticMarkup(<PersonalTradesView kpis={kpis} strip={strip} lanes={lanes}
      range={{ from: '2026-10-01', to: '2026-10-08' }} ctx={{ now, day: DAY, strip }} errors={{}} viewed={new Set()} />);
    const t = `${text(html)} ${text(renderToStaticMarkup(kpis.find(k => k.id === 'net').detail))}`;
    expect(html).not.toContain('data-reached');
    expect(t).toMatch(/Trades opened today: 10 \(count only, no limit\)/);
    expect(t).not.toContain(FLAG);
    expect(t).not.toMatch(/R \(acct\)|advisory limit|1R/);
    expect(t).not.toMatch(/blocked\b(?!\.)/);   // only "nothing is blocked."
  });
});
