import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import KpiStrip from '../components/personal/KpiStrip.jsx';
import { buildLanes, dayDiscipline, stripFigures } from '../components/personal-v2/model.js';
import { PersonalTradesView } from '../components/personal-v2/PersonalTradesV2.jsx';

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
    expect(d.giveBack).toMatchObject({ state: 'unavailable', text: 'UNAVAILABLE', sub: 'a closed leg has no fills (realised unknown)' });
    expect(d.entries.value).toBe(4);
    expect(dayDiscipline(null).giveBack.state).toBe('unavailable');
  });
  it('a day that never went above zero says start of day', () => {
    const d = dayDiscipline({ peak_realised_net: 0, peak_realised_net_at: null, given_back_from_peak: 320, given_back_from_peak_r: 0.32 });
    expect(d.giveBack.sub).toBe('from peak ₹0.00 (start of day) · net, closed legs');
  });
});

describe('Personal trades v2 strip', () => {
  it('renders the give-back tile and the entries count, with no limit, flag or account R', () => {
    const strip = stripFigures({ day: DAY, riskDay: null, phone: true, now: Date.parse('2026-10-08T11:00:00+05:30') });
    const html = renderToStaticMarkup(<PersonalTradesView strip={strip} lanes={buildLanes({ positions: { items: [] }, trades: { items: [] }, now: Date.parse('2026-10-08T11:00:00+05:30') })} phone
      range={{ from: '2026-10-01', to: '2026-10-08' }} ctx={{ now: Date.now(), phone: true, day: DAY, strip }} errors={{}} viewed={new Set()} />);
    const t = text(html);
    expect(html).toMatch(/data-testid="strip-giveback" data-state="ok"/);
    expect(t).toMatch(/Given back from peak ₹4,000\.00 from peak \+₹5,000\.00 at 10:40/);
    expect(html).not.toContain('data-reached');
    expect(t).toMatch(/Trades today 10 legs opened today/);
    expect(t).not.toContain(FLAG);
    expect(t).not.toMatch(/R \(acct\)|advisory limit|1R/);
    expect(t).not.toMatch(/blocked\b(?!\.)/);   // only "nothing is blocked."
  });
});

describe('v1 KPI strip', () => {
  it('renders the same two facts with the counting basis on hover, no limit or account R', () => {
    const html = renderToStaticMarkup(<KpiStrip day={DAY} analytics={null} />);
    const t = text(html);
    expect(t).toContain('Given back from peak ₹4,000.00');
    expect(t).toContain('Entries today 10 opened today, carried excluded');   // T-417
    expect(t).not.toMatch(/limit 10|reached \(advisory\)|R \(acct\)/);
    expect(html).not.toContain('data-testid="kpi-entries-flag"');
    expect(t).not.toContain(FLAG);
    expect(html).toMatch(/Counting basis: entry = a leg opened today/);
  });
  it('no flag; no day: dashes, no zeros', () => {
    const below = renderToStaticMarkup(<KpiStrip day={{ ...DAY, entries_today: 3, entries_advisory: { ...DAY.entries_advisory, reached: false, text: null } }} analytics={null} />);
    expect(below).not.toContain('kpi-entries-flag');
    const none = text(renderToStaticMarkup(<KpiStrip day={null} analytics={null} />));
    expect(none).toContain('Given back from peak UNAVAILABLE');
    expect(none).not.toMatch(/₹0\.00/);
  });
});
