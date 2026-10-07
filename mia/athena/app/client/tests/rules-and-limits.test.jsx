import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { RulesAndLimitsView } from '../components/RulesAndLimits.jsx';
import { filterRows, groupRows, loadSettingsOverview, readByCode, rowChips } from '../lib/settings-overview.js';

// R-091: fixture in the shape of GET /api/orchestrator/settings-overview. Read-only: no input edits a setting.
const row = (over) => ({
  id: 'x', group: 'limits', label: 'Label', meaning: 'Meaning.', unit: 'rupees', range: '> 0', risk_class: 'SAFETY_LIMIT',
  status: 'VALIDATED', enforcement: 'ENFORCED', decided_by: 'USER', how_to_change: 'Ask Claude: changes go through the validated config route (T-187) and are logged.',
  where: 'mia/config/risk.yaml : trading.x', default: 1, value: 1, display: '1', origin: 'file', observable: true, secret: false,
  differs_from_default: false, changed_since_last_release: false, changed_since_start: false, previous_value: null, note: null, ...over,
});

const FIXTURE = {
  read_only: true, notice: 'Settings are changed through the validated route, not here.',
  groups: [{ id: 'limits', title: 'Your limits', blurb: 'Loss and trade limits.', count: 2 }, { id: 'safety', title: 'Safety', blurb: 'Guards.', count: 2 }],
  glance: [
    // T-400: the old rupee limit rows are gone; 1R and the daily budget are computed (glance tags one_r, daily_budget).
    { tag: 'one_r', id: 'limits.risk_pct', label: '1R (risk per trade)', value: '2.0', unit: 'percent', meaning: '1R = this percent x the capital base (Kite start-of-day cash).', status: 'VALIDATED', decided_by: 'USER', how_to_change: 'Ask Claude.' },
    { tag: 'daily_budget', id: 'limits.daily_limit_r', label: 'Daily loss budget (in R)', value: '3', unit: 'R', meaning: 'Daily budget = this many 1R. Information only.', status: 'DECISION_PENDING', decided_by: 'USER', how_to_change: 'Ask Claude.' },
    { tag: 'forwarding', id: 'alerts.forwarding', label: 'Forward approvals to the Notifier', value: 'false', unit: 'yes/no', meaning: 'OFF: nothing goes to Telegram.', status: 'DECISION_PENDING', decided_by: 'USER', how_to_change: 'Ask Claude.' },
  ],
  changed_since_last_release: [row({ id: 'limits.risk_pct', label: 'Risk per trade (1R as a percent of the capital base)', unit: 'percent', display: '2.0', previous_value: '1.0', changed_since_last_release: true })],
  changed_since_start: [],
  settings: [
    row({ id: 'limits.risk_pct', label: 'Risk per trade (1R as a percent of the capital base)', meaning: '1R = this percent x the capital base.', unit: 'percent', where: 'mia/config/risk_budget.yaml : risk_budget.risk_pct', display: '2.0', value: 2, differs_from_default: true, changed_since_last_release: true }),
    row({ id: 'limits.max_trades', label: 'Trades per day', unit: 'trades', status: 'UNVALIDATED', enforcement: 'NOT_ENFORCED', display: '2', value: 2 }),
    row({ id: 'safety.token', group: 'safety', label: 'Kite access token', unit: 'secret', status: 'NOT_APPLICABLE', display: 'set', value: null, secret: true, secret_set: true, origin: 'environment', where: 'environment variable ZERODHA_ACCESS_TOKEN' }),
    row({ id: 'safety.x', group: 'safety', label: '<img src=x onerror=alert(1)>', meaning: '<script>alert(1)</script>', unit: 'text', status: 'UNCALIBRATED', display: '<b>bold</b>', value: 'v' }),
  ],
};

const html = (props = {}) => renderToStaticMarkup(<RulesAndLimitsView data={FIXTURE} {...props} />);
const text = (markup) => markup.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

describe('Rules & limits view', () => {
  it('opens with the read-only banner, the glance strip and the changed list', () => {
    const out = text(html());
    expect(out).toContain('Rules & limits');
    expect(out).toContain('Settings are changed through the validated route, not here.');
    expect(out).toContain('Your limits at a glance');
    expect(out).toContain('1R (risk per trade) 2.0 percent');
    expect(out).toContain('Daily loss budget (in R) 3 R');
    expect(out).toContain('Forward approvals to the Notifier false');
    expect(out).toContain('Changed since last release');
    expect(out).toContain('Risk per trade (1R as a percent of the capital base): 1.0 → 2.0');
  });

  it('lists every setting grouped, with meaning, value, status chips, decided by and how to change', () => {
    const out = text(html());
    expect(out).toContain('Your limits');
    expect(out).toContain('1R = this percent x the capital base.');
    expect(out).toContain('2.0 percent');
    expect(out).toContain('differs from default');
    expect(out).toContain('changed since last release');
    expect(out).toContain('unvalidated');
    expect(out).toContain('Decided by you');
    expect(out).toContain('changes go through the validated config route (T-187)');
  });

  it('shows a secret only as set / not set and has no way to edit a setting', () => {
    const markup = html();
    expect(text(markup)).toContain('Kite access token');
    expect(text(markup)).toContain('set');
    expect(markup).not.toContain('<textarea');
    expect(markup).not.toContain('type="password"');
    expect((markup.match(/<input/g) || []).length).toBe(1);   // the search box only
  });

  it('renders hostile text as text, never as markup', () => {
    const markup = html();
    expect(markup).not.toContain('<script>');
    expect(markup).not.toContain('<img src=x');
    expect(markup).toContain('&lt;img src=x onerror=alert(1)&gt;');
    expect(markup).toContain('&lt;b&gt;bold&lt;/b&gt;');
  });

  it('filters by search text and by group', () => {
    expect(text(html({ query: 'trades' }))).not.toContain('Kite access token');
    expect(text(html({ query: 'trades' }))).toContain('Trades per day');
    expect(text(html({ group: 'safety' }))).not.toContain('Trades per day');
    expect(text(html({ query: 'nothing matches this' }))).toContain('No setting matches.');
  });

  it('mentions an edit that has not been applied by a restart yet', () => {
    const pending = { ...FIXTURE, changed_since_start: [row({ id: 'limits.max_trades', label: 'Trades per day', changed_since_start: true })] };
    expect(text(renderToStaticMarkup(<RulesAndLimitsView data={pending} />))).toContain('Edited since the services started');
  });

  it('says so when nothing changed', () => {
    expect(text(renderToStaticMarkup(<RulesAndLimitsView data={{ ...FIXTURE, changed_since_last_release: [] }} />))).toContain('No setting has changed since the last release.');
  });
});

describe('enforcement chip (S-030..032, T-363)', () => {
  it('shows the enforcement chip and read-by-code per row, from the registry field', () => {
    const out = text(html());
    expect(out).toContain('enforced');
    expect(out).toContain('NOT enforced');
    expect(out).toContain('Read by code yes');
    expect(out).toContain('Read by code no');
  });

  it('no longer shows a green validated chip: VALIDATED reads "set by you", in a neutral tone', () => {
    const chips = rowChips(FIXTURE.settings[0]);
    const status = chips.find((c) => c.key === 'status');
    expect(status.label).toBe('set by you');
    expect(status.tone).toBe('plain');
    expect(html()).not.toMatch(/>validated</);
    expect(chips.find((c) => c.key === 'enforcement').tone).toBe('ok');
  });

  it('a row with no enforcement field is flagged, never treated as enforced', () => {
    const chips = rowChips({ ...FIXTURE.settings[0], enforcement: undefined });
    expect(chips.find((c) => c.key === 'enforcement').label).toBe('enforcement unknown');
    expect(readByCode({ enforcement: undefined })).toBeNull();
    expect(readByCode({ enforcement: 'ADVISORY' })).toBe('yes');
    expect(readByCode({ enforcement: 'NOT_ENFORCED' })).toBe('no');
  });

  it('NOT_ENFORCED glance cells say so and are not presented as live protections', () => {
    const data = { ...FIXTURE, glance: [{ ...FIXTURE.glance[0], enforcement: 'NOT_ENFORCED' }] };
    expect(text(renderToStaticMarkup(<RulesAndLimitsView data={data} />))).toContain('NOT enforced');
  });
});

describe('settings helpers', () => {
  it('filterRows and groupRows', () => {
    expect(filterRows(FIXTURE.settings, { query: 'CAPITAL BASE' }).map((r) => r.id)).toEqual(['limits.risk_pct']);
    expect(filterRows(FIXTURE.settings, { group: 'safety' })).toHaveLength(2);
    expect(groupRows(FIXTURE.settings, FIXTURE.groups).map((g) => [g.id, g.rows.length])).toEqual([['limits', 2], ['safety', 2]]);
  });

  it('rowChips puts a change before the status', () => {
    expect(rowChips(FIXTURE.settings[0]).map((c) => c.key)).toEqual(['changed', 'differs', 'enforcement', 'status']);
    expect(rowChips(FIXTURE.settings[2]).map((c) => c.key)).toEqual(['enforcement']);
  });

  it('loadSettingsOverview reads the same-origin route and surfaces errors', async () => {
    const ok = vi.fn().mockResolvedValue({ ok: true, json: async () => FIXTURE });
    expect(await loadSettingsOverview({ fetchImpl: ok, base: '/mia-backend/orchestrator' })).toBe(FIXTURE);
    expect(ok.mock.calls[0][0]).toBe('/mia-backend/orchestrator/api/orchestrator/settings-overview');
    const bad = vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({ detail: 'Orchestrator down' }) });
    await expect(loadSettingsOverview({ fetchImpl: bad, base: '' })).rejects.toThrow('Orchestrator down');
  });
});
