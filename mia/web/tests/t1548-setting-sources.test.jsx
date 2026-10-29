// T-1548 (live 29 Oct): System > Kite 'Rules and limits' and System > Every setting showed the tick size and the Kite
// history limit without their source, and there was no Muhurat row; the citations were only in the page's data.
// Mocked overview rows in the server's shape (settings_overview: `evidence`, the special-session rows).
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { RulesRegistry } from '../components/settings/RulesSection.jsx';
import { keyRows } from '../components/settings/model.js';
import { settingsGroups } from '../components/system/model.js';
import { SourceLinks, citationLinks } from '../components/ui/SourceLinks.jsx';

const FAOP = 'https://nsearchives.nseindia.com/content/circulars/FAOP76940.pdf';
const ROWS = [
  { id: 'rules.costs_slippage', group: 'rules', label: 'Slippage assumed', status: 'UNCALIBRATED', enforcement: 'ENFORCED',
    value: { use_half_spread_when_quoted: true, fallback_pct_of_premium_per_side: 0.5, min_rupees_per_unit_per_side: 0.05 }, display: '3 keys',
    evidence: [{ url: 'https://nsearchives.nseindia.com/content/circulars/FAOP70382.pdf', title: 'NSE/FAOP/70382 (23 Sep 2025) Revision in tick size of Stock Options', retrieved: '2026-10-24' }] },
  { id: 'data.kite_history_max_days', group: 'data', label: 'Kite history days per request', status: 'UNVALIDATED', enforcement: 'ENFORCED',
    value: { minute: 60, '15minute': 100, day: 2000 }, display: '{...}',
    evidence: [{ url: 'https://kite.trade/docs/connect/v3/historical/', title: null, retrieved: '2026-10-24' }] },
  { id: 'schedule.special_session.2026-11-08', group: 'rules', label: 'Special session: Diwali Muhurat trading (Sun 08 Nov 2026)',
    status: 'VALIDATED', enforcement: 'ENFORCED', meaning: 'An NSE trading session on an otherwise closed day.',
    value: 'F&O 14:20-15:40; cash market (F&O stocks) 14:20-15:15 (whole session 14:05-15:50 IST)',
    display: 'F&O 14:20-15:40; cash market (F&O stocks) 14:20-15:15 (whole session 14:05-15:50 IST)',
    evidence: [{ url: FAOP, title: 'NSE/FAOP/76940, 19 Oct 2026: Muhurat Trading session on account of Diwali (F&O)', retrieved: '2026-10-24' }] },
];

describe('cited settings show their source on screen (T-1548)', () => {
  it('Rules and limits has tick size, Kite history limit and the Muhurat session, each with title, link and retrieved date', () => {
    const rows = keyRows(ROWS, { times: null });
    const by = Object.fromEntries(rows.map(r => [r.key, r]));
    expect(by.option_tick.value).toBe("each contract's own Kite tick size; ₹0.05 when it is not known");
    expect(by['data.kite_history_max_days'].value).toBe('minute 60 · 15minute 100 · day 2000 days');
    expect(by['data.kite_history_max_days'].rec).toBe('not validated: Kite publishes no limit');
    expect(by['schedule.special_session.2026-11-08'].value).toContain('F&O 14:20-15:40');
    const html = renderToStaticMarkup(<RulesRegistry overview={{ settings: ROWS }} rows={rows} learn={false} />);
    expect(html).toContain(`href="${FAOP}"`);
    expect(html).toContain('Muhurat Trading session on account of Diwali (F&amp;O)');
    expect(html).toContain('NSE/FAOP/70382');
    expect(html).toContain('kite.trade/docs/connect/v3/historical/');
    expect(html.match(/retrieved 2026-10-24/g).length).toBeGreaterThanOrEqual(3);
  });
  it('Every setting search finds Muhurat and keeps the sources on the row', () => {
    const [group] = settingsGroups(ROWS, 'muhurat');
    expect(group.rows).toHaveLength(1);
    const html = renderToStaticMarkup(<SourceLinks evidence={group.rows[0].evidence} />);
    expect(html).toContain(`href="${FAOP}"`);
    expect(html).toContain('retrieved 2026-10-24');
  });
  it('a row without a usable source shows nothing rather than a broken link', () => {
    expect(citationLinks([{ url: 'javascript:alert(1)' }, { title: 'no url' }])).toEqual([]);
    expect(citationLinks([{ url: 'https://x.example/a' }])[0].line).toBe('x.example/a · retrieved date not recorded');
  });
});
