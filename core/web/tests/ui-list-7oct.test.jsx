import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it, vi } from 'vitest';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import KeyValueRows from '../components/ui/KeyValueRows.jsx';
import ManualTradeJournal from '../components/ManualTradeJournal.jsx';
import { ALERT_CAP_PATH, alertCapBody, alertCapChoices, buildControls } from '../lib/session-controls.js';

// T-385: the user's UI list of 7 Oct. SIMULATED fixtures; nothing here reaches a service. T-1198: the v1 shell strip,
// Rules & limits, Session control and Personal trades pages are retired; their checks moved to the v2 components or went.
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

describe('3. settings text as label / value rows', () => {
  it('KeyValueRows renders a wrapping <dl> and skips empty values', () => {
    const html = renderToStaticMarkup(<KeyValueRows rows={[{ label: 'Where', value: 'core/config/risk.yaml : trading.a_very_long_key_name', mono: true }, { label: 'Empty', value: '' }]} />);
    expect(html).toContain('<dl');
    expect(html).toContain('<dt');
    expect(html).toMatch(/<dd[^>]*data-mono="true"[^>]*>core\/config\/risk\.yaml/);
    expect(html).not.toContain('Empty');
    const css = read('../components/ui/ui.module.css');
    expect(cssValue(css, '.kvValue', 'overflow-wrap', 1366)).toBe('break-word');   // T-2357: between words first
    expect(cssValue(css, '.kvValue', 'white-space', 1366)).toBe('normal');
  });
  // T-2507: the Accounts "System status" table is deleted (Health has the machine facts; Every setting has every value)
  it('the broker accounts card has no System status table any more', () => {
    const page = ['AccountsCard.jsx', 'AccountItem.jsx'].map(f => read(`../components/system/accounts/${f}`)).join('\n');
    expect(page).not.toMatch(/System Status|sysSettings|KeyValueRows/);
  });
});

describe('4. session control: a real control only where a safe endpoint exists', () => {
  const overview = { settings: [{ id: 'engine.mode', display: 'observe' }] };
  const cap = { value: 20, choices: [5, 10, 20, 30, 50], set_at: '2026-10-07T10:00:00+00:00', source: 'desktop', rule: 'Display cap.' };
  const rows = buildControls({ overview, alertCap: cap, remoteViewer: false });
  const row = (id) => rows.find((r) => r.id === id);

  it('the alerts-per-day display cap is writable, backed by the existing ui-prefs endpoint', () => {
    expect(ALERT_CAP_PATH).toBe('/api/ideas/ui-prefs/alert-cap');
    expect(row('alert-cap')).toMatchObject({ writable: true, readOnly: null, selected: '20', state: 'on' });
    expect(row('alert-cap').choices).toEqual(['', '5', '10', '20', '30', '50']);
    expect(alertCapChoices({ value: 7, choices: [5, 10] })).toEqual(['', '5', '7', '10']);
    expect(alertCapBody('')).toEqual({ value: null, source: 'web' });
    expect(alertCapBody('30')).toEqual({ value: 30, source: 'web' });
    expect(() => alertCapBody('1.5')).toThrow();
    expect(() => alertCapBody('-3')).toThrow();
  });
  it('when the endpoint cannot be read, the cap is read-only and says so (no guessed value)', () => {
    const offline = buildControls({ overview, alertCap: null }).find((r) => r.id === 'alert-cap');
    expect(offline).toMatchObject({ writable: false, readOnly: 'no-endpoint', state: 'unknown' });
    expect(offline.value).toContain('not reported');
  });
  it('the signal engine stays read-only as a safe default; the rest say "no endpoint"; no trading-mode row (T-2122)', () => {
    expect(row('engine')).toMatchObject({ writable: false, readOnly: 'safety' });
    expect(row('trading-mode')).toBeUndefined();
    expect(row('forwarding')).toBeUndefined();   // T-1183
    expect(row('personal-alerts')).toBeUndefined();   // T-2122: the never-set PERSONAL_TRADES_ENABLED switch is deleted
    for (const id of ['alert-budget', 'test-mode', 'recorder', 'batches', 'study', 'learn', 'ai']) {
      expect(row(id)).toMatchObject({ writable: false, readOnly: 'no-endpoint' });
    }
    expect(rows.filter((r) => r.writable).map((r) => r.id)).toEqual(['alert-cap']);
  });
  // T-2507: the cap is set on System › Storage and settings › Every setting (Checks retired)
  it('Every setting writes only the alert cap, never the mode or the engine', () => {
    const src = read('../components/system/EverySetting.jsx');
    expect(src).toContain('`${orchestratorBaseUrl()}${ALERT_CAP_PATH}`');
    expect(src).not.toMatch(/trading[-_]mode['"`]?\s*,\s*\{\s*method|engine\/mode/);
  });
});

describe('5. ManualTradeJournal', () => {
  it('standalone the journal still shows the Kite section (default unchanged)', () => {
    expect(renderToStaticMarkup(<ManualTradeJournal session="2026-10-07" />)).toContain('From your Kite account (automatic)');
  });
});
