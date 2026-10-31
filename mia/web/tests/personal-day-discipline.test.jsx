import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { buildLanes, dayDiscipline, stripFigures } from '../components/personal/model.js';
import { PersonalTradesView } from '../components/personal/PersonalTrades.jsx';
import { tradesKpis } from '../components/personal/trades-kpis.jsx';

// User decision 8 Oct 2026 (second risk opinion §3): give-back from today's peak and the entries today, shown as plain
// facts (D-006: no threshold, nothing blocked). T-885 (T-882 client half): no personal trades-per-day limit or flag and
// no account R; an older Tracker body that still carries entries_advisory / given_back_from_peak_r is ignored.
// SIMULATED Tracker day blocks.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
const FLAG = '10th entry today — your advisory limit is 10; trades 11+ lost ₹29,908.00 in total on 5-8 Oct. Information only: nothing is blocked.';
const DAY = {
  trades: 9, open_legs: 1, entries_today: 10, closed_gross: 1200, costs: 200, closed_net: 1000, unrealised: 150, total: 1350,
  peak_realised_net: 5000, peak_realised_net_at: '2026-10-08T05:10:00+00:00', realised_net_closed: 1000,
  given_back_from_peak: 4000, given_back_from_peak_r: 2, given_back_pct_of_peak: 80,
  give_back_basis: "today's CLOSED legs only, in exit order (FIFO from fills), net of charges",
  entries_since_peak: 3, minutes_since_last_exit: 4.8,
  reentry_record: {within_5_minutes: 7, wins: 1},
  gave_back_days: [{day: '2026-10-07', peak_realised_net: 5000, given_back_from_peak: 4000}],
  entries_advisory: { limit: 10, entries_today: 10, reached: true, text: FLAG, source: 'guardrails.yaml trades_per_day',
    basis: 'entry = a leg opened today (first fill); legs carried in from an earlier day are not entries',
    history: { basis: 'your stored legs, per session day in entry order' } },
};

describe('dayDiscipline (pure)', () => {
  it('peak, time, ₹ given back, percent of the peak; entries as a count only', () => {
    const d = dayDiscipline(DAY);
    expect(d.giveBack.state).toBe('ok');
    expect(d.giveBack.text).toBe('₹4,000.00');
    expect(d.giveBack.sub).toBe('from peak +₹5,000.00 at 10:40 · 80.0% of the peak · net, closed legs');
    expect(d.entries).toMatchObject({ value: 10, sub: 'legs opened today' });
    expect(d.entries).not.toHaveProperty('limit');
    expect(d.entries).not.toHaveProperty('flag');
    expect(JSON.stringify(d)).not.toMatch(/R \(acct\)|advisory|limit/);
  });
  it('unknown figures are UNAVAILABLE with the reason', () => {
    const d = dayDiscipline({ entries_today: 4, give_back_reason: 'a closed leg has no fills (realised unknown)',
      entries_advisory: { limit: 10, reached: false, text: null } });
    expect(d.giveBack).toMatchObject({ state: 'unavailable', text: 'Not available', sub: 'a closed leg has no fills (realised unknown)' });
    expect(d.entries.value).toBe(4);
    expect(dayDiscipline(null).giveBack.state).toBe('unavailable');
  });
  it('a day that never went above zero says start of day', () => {
    const d = dayDiscipline({ peak_realised_net: 0, peak_realised_net_at: null, given_back_from_peak: 320, given_back_from_peak_r: 0.32 });
    expect(d.giveBack.sub).toBe('from peak ₹0.00 (start of day) · net, closed legs');
  });
  it('kept today cannot go below zero when later losses pass the best result', () => {
    expect(dayDiscipline({peak_realised_net: 2000, given_back_from_peak: 3500}).keepGains).toMatchObject({kept: 0, current: -1500});
  });
});

describe('Personal trades v2 strip', () => {
  it('T-1402 / T-2507: the Profit given back KPI and the entries count (Net today drawer), with no limit, flag or account R', () => {
    const now = Date.parse('2026-10-08T11:00:00+05:30');
    const strip = stripFigures({ day: DAY, riskDay: null, phone: true, now });
    const lanes = buildLanes({ positions: { items: [] }, trades: { items: [] }, now });
    const kpis = tradesKpis({ day: DAY, strip, lanes, ctx: { now, day: DAY, strip } });
    expect(kpis.find(k => k.id === 'giveback')).toMatchObject({ label: 'Profit given back', value: '₹4,000', change: "from today's best ₹5,000" });
    expect(strip.discipline.giveBack.sub).toMatch(/^from peak \+₹5,000\.00 at 10:40/);
    const html = renderToStaticMarkup(<PersonalTradesView kpis={kpis} strip={strip} lanes={lanes}
      range={{ from: '2026-10-01', to: '2026-10-08' }} ctx={{ now, day: DAY, strip }} errors={{}} viewed={new Set()} />);
    const t = `${text(html)} ${text(renderToStaticMarkup(kpis.find(k => k.id === 'net').detail))}`;
    const gainsText = text(renderToStaticMarkup(kpis.find(k => k.id === 'giveback').detail));
    expect(gainsText).toContain('Kept today ₹1,000 of the ₹5,000 best result · 3 trades opened since');
    expect(gainsText).toContain('Just exited · 4 min ago');
    expect(gainsText).toContain('Re-entries within 5 minutes: 1 of 7 won.');
    expect(gainsText).toContain('2026-10-07: kept ₹1,000 of ₹5,000');
    expect(html).not.toContain('data-reached');
    expect(t).toMatch(/Trades opened today: 10 \(count only, no limit\)/);
    expect(t).not.toContain(FLAG);
    expect(t).not.toMatch(/R \(acct\)|advisory limit|1R/);
    expect(t).not.toMatch(/blocked\b(?!\.)/);   // only "nothing is blocked."
  });
});
