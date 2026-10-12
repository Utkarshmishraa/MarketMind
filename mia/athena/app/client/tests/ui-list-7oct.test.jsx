import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import HeaderStatus from '../components/HeaderStatus.jsx';
import { pageInPrimaryNav, pageNameFor } from '../components/AppShell.jsx';
import KeyValueRows from '../components/ui/KeyValueRows.jsx';
import { RulesAndLimitsView } from '../components/RulesAndLimits.jsx';
import ManualTradeJournal from '../components/ManualTradeJournal.jsx';
import PersonalTrades from '../components/personal/PersonalTrades.jsx';
import SessionControl from '../components/SessionControl.jsx';
import { ALERT_CAP_PATH, READ_ONLY_TEXT, alertCapBody, alertCapChoices, buildControls } from '../lib/session-controls.js';

// T-385: the user's UI list of 7 Oct. SIMULATED fixtures; nothing here reaches a service.
vi.mock('next/navigation', () => ({ usePathname: () => '/orchestrator' }));
vi.mock('next/link', () => ({ default: ({ href, children, ...rest }) => <a href={href} {...rest}>{children}</a> }));

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

// Tiny cascade for CSS module text: the last declaration of `prop` for exactly `selector` that applies at a viewport
// width (only min-width / max-width media queries; enough for these files).
function cssValue(text, selector, prop, width) {
  const clean = text.replace(/\/\*[\s\S]*?\*\//g, '');
  let value = null;
  const visit = (body, applies) => {
    let i = 0;
    while (i < body.length) {
      const open = body.indexOf('{', i);
      if (open < 0) break;
      const head = body.slice(i, open).trim();
      let depth = 1, j = open + 1;
      while (j < body.length && depth) { if (body[j] === '{') depth += 1; else if (body[j] === '}') depth -= 1; j += 1; }
      const inner = body.slice(open + 1, j - 1);
      if (head.startsWith('@media')) {
        const min = /min-width:\s*(\d+)px/.exec(head), max = /max-width:\s*(\d+)px/.exec(head);
        const ok = (!min || width >= Number(min[1])) && (!max || width <= Number(max[1])) && !/max-height|min-height/.test(head);
        visit(inner, applies && ok);
      } else if (applies && head.split(',').map((s) => s.trim()).includes(selector)) {
        for (const decl of inner.split(';')) {
          const [k, ...v] = decl.split(':');
          if (k && k.trim() === prop) value = v.join(':').trim();
        }
      }
      i = j;
    }
  };
  visit(clean, true);
  return value;
}

describe('1. one page name only', () => {
  it('the status strip marks the name as "in the top bar" for pages that have a top-bar link', () => {
    expect(pageInPrimaryNav('/orchestrator')).toBe(true);
    expect(pageInPrimaryNav('/settings')).toBe(true);
    expect(pageInPrimaryNav('/system')).toBe(false);   // under "More": the strip keeps the name
    expect(pageInPrimaryNav('/')).toBe(false);
    const html = renderToStaticMarkup(<HeaderStatus pageName={pageNameFor('/orchestrator')} inNav />);
    expect(html).toMatch(/class="statusbar-page" data-in-nav="true"[^>]*>Desk</);
    expect(renderToStaticMarkup(<HeaderStatus pageName="System links" />)).not.toContain('data-in-nav');
  });
  it('globals.css hides that copy exactly where the top bar is visible (>= 1340 px)', () => {
    const css = read('../app/globals.css');
    expect(css).toMatch(/@media \(max-width: 1339px\) \{\s*\.topbar-nav \{ display: none; \}/);
    expect(cssValue(css, ".statusbar-page[data-in-nav='true']", 'display', 1366)).toBe('none');
    expect(cssValue(css, ".statusbar-page[data-in-nav='true']", 'display', 1024)).toBeNull();
  });
});

describe('2. compact dashboard heatmap (25-30% of the viewport height)', () => {
  const css = read('../components/dashboard/Dashboard.module.css');
  for (const width of [1366, 1920, 1100, 800, 390]) {
    it(`at ${width} px the heatmap band is 25-30vh, full width, one grid row`, () => {
      const height = cssValue(css, '.heatPanel', 'height', width);
      expect(height).toMatch(/^\d+(\.\d+)?vh$/);
      const vh = parseFloat(height);
      expect(vh).toBeGreaterThanOrEqual(25);
      expect(vh).toBeLessThanOrEqual(30);
      expect(cssValue(css, '.heatPanel', 'grid-column', width)).toBe('1 / -1');
      const row = cssValue(css, '.heatPanel', 'grid-row', width);
      expect(row === null || !row.includes('/')).toBe(true);   // never spans the rows of the other panels again
      expect(cssValue(css, '.heatPanel .heatScroll', 'max-height', width)).toBe('none'); // scrolls inside the band
    });
  }
});

describe('3. settings text as label / value rows', () => {
  it('KeyValueRows renders a wrapping <dl> and skips empty values', () => {
    const html = renderToStaticMarkup(<KeyValueRows rows={[{ label: 'Where', value: 'mia/config/risk.yaml : trading.a_very_long_key_name', mono: true }, { label: 'Empty', value: '' }]} />);
    expect(html).toContain('<dl');
    expect(html).toContain('<dt');
    expect(html).toMatch(/<dd[^>]*data-mono="true"[^>]*>mia\/config\/risk\.yaml/);
    expect(html).not.toContain('Empty');
    const css = read('../components/ui/ui.module.css');
    expect(cssValue(css, '.kvValue', 'overflow-wrap', 1366)).toBe('anywhere');
    expect(cssValue(css, '.kvValue', 'white-space', 1366)).toBe('normal');
  });
  it('Rules & limits lists each setting as label / value rows, not a 3-column table', () => {
    // T-400: the old rupee limit rows are gone; the 1R row (limits.risk_pct) is the example now.
    const row = { id: 'limits.risk_pct', group: 'limits', label: 'Risk per trade (1R as a percent of the capital base)', meaning: '1R = this percent x the capital base.', unit: 'percent', range: '> 0',
      risk_class: 'DISPLAY', status: 'DECISION_PENDING', enforcement: 'ADVISORY', enforcement_evidence: 'orchestrator/risk_budget.py (display only, D-006)',
      decided_by: 'USER', how_to_change: 'Ask Claude.', where: 'mia/config/risk_budget.yaml : risk_budget.risk_pct', value: 2, display: '2.0', origin: 'file' };
    const html = renderToStaticMarkup(<RulesAndLimitsView data={{ groups: [{ id: 'limits', title: 'Limits', blurb: '', count: 1 }], glance: [], settings: [row],
      changed_since_last_release: [], changed_since_start: [] }} />);
    expect(html).not.toContain('<table');
    for (const label of ['Value now', 'Decided by', 'Read by code', 'Evidence', 'How to change', 'Where']) expect(html).toContain(`>${label}</dt>`);
    expect(html).toContain('2.0 percent');
    expect(html).toContain('mia/config/risk_budget.yaml : risk_budget.risk_pct');
  });
  it('System Status in Settings uses the label / value rows (no fixed two-column table)', () => {
    const page = read('../components/settings/LegacySettingsPage.jsx');
    const status = page.slice(page.indexOf('{/* System Status */}'));
    expect(status).toContain('<KeyValueRows label="System status"');
    expect(status).not.toContain('<table');
  });
});

describe('4. session control: a real control only where a safe endpoint exists', () => {
  const overview = { settings: [{ id: 'engine.mode', display: 'observe' }, { id: 'alerts.forwarding', display: 'false', value: 'false' }] };
  const cap = { value: 20, choices: [5, 10, 20, 30, 50], set_at: '2026-10-07T10:00:00+00:00', source: 'desktop', rule: 'Display cap.' };
  const rows = buildControls({ overview, alertCap: cap, remoteViewer: false });
  const row = (id) => rows.find((r) => r.id === id);

  it('the alerts-per-day display cap is writable, backed by the existing ui-prefs endpoint', () => {
    expect(ALERT_CAP_PATH).toBe('/api/orchestrator/ui-prefs/alert-cap');
    expect(row('alert-cap')).toMatchObject({ writable: true, readOnly: null, selected: '20', state: 'on' });
    expect(row('alert-cap').choices).toEqual(['', '5', '10', '20', '30', '50']);
    expect(alertCapChoices({ value: 7, choices: [5, 10] })).toEqual(['', '5', '7', '10']);
    expect(alertCapBody('')).toEqual({ value: null, source: 'athena' });
    expect(alertCapBody('30')).toEqual({ value: 30, source: 'athena' });
    expect(() => alertCapBody('1.5')).toThrow();
    expect(() => alertCapBody('-3')).toThrow();
  });
  it('when the endpoint cannot be read, the cap is read-only and says so (no guessed value)', () => {
    const offline = buildControls({ overview, alertCap: null }).find((r) => r.id === 'alert-cap');
    expect(offline).toMatchObject({ writable: false, readOnly: 'no-endpoint', state: 'unknown' });
    expect(offline.value).toContain('not reported');
  });
  it('SHADOW mode, Telegram forwarding and the signal engine stay read-only as safe defaults; the rest say "no endpoint"', () => {
    for (const id of ['engine', 'forwarding', 'trading-mode']) expect(row(id)).toMatchObject({ writable: false, readOnly: 'safety' });
    for (const id of ['alert-budget', 'personal-alerts', 'test-mode', 'recorder', 'batches', 'study', 'lan', 'phone-writes', 'learn', 'ai']) {
      expect(row(id)).toMatchObject({ writable: false, readOnly: 'no-endpoint' });
    }
    expect(rows.filter((r) => r.writable).map((r) => r.id)).toEqual(['alert-cap']);
    expect(READ_ONLY_TEXT.safety).toMatch(/never from a browser/);
  });
  it('the page renders read-only rows as state tags with the reason, not as look-alike switches', () => {
    const html = renderToStaticMarkup(<SessionControl />);
    expect(html).not.toMatch(/class="[^"]*switch/);
    expect(html).toContain('Read-only on purpose: a safe default');
    expect(html).toContain('Read-only: no safe write endpoint exists for this yet.');
    expect(html).toContain('Alerts shown per day (display cap)');
  });
  it('the page posts only to the alert-cap endpoint (no mode, forwarding or Telegram write)', () => {
    const src = read('../components/SessionControl.jsx');
    const posts = [...src.matchAll(/method: 'POST'[^\n]*/g)];
    expect(posts).toHaveLength(1);
    expect(src).toContain('`${orchestratorBaseUrl()}${ALERT_CAP_PATH}`');
    expect(src).not.toMatch(/trading[-_]mode['"`]?\s*,\s*\{\s*method|forwarding['"`]?\s*,\s*\{\s*method|engine\/mode/);
  });
});

describe('5. ManualTradeJournal mounted on Personal trades', () => {
  it('the Personal trades page renders the journal (MANUAL, evidence only) without a second copy of the Kite rows', () => {
    const html = renderToStaticMarkup(<PersonalTrades />);
    expect(html).toContain('id="manual-journal-title"');
    expect(html).toContain('Manual trade journal');
    expect(html).toContain('MANUAL · evidence only');
    expect(html).toContain('Add a trade not in this Kite account');
    expect(html).not.toContain('From your Kite account (automatic)');   // the page lists Kite positions itself
  });
  it('standalone the journal still shows the Kite section (default unchanged)', () => {
    expect(renderToStaticMarkup(<ManualTradeJournal session="2026-10-07" />)).toContain('From your Kite account (automatic)');
  });
});
