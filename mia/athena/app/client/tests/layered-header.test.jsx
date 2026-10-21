import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { istHeaderClock, refreshedAgo } from '../lib/ist-format.js';
import { MIA_REFRESH_EVENT, requestRefresh } from '../lib/mia-refresh.js';
import { buildControls } from '../lib/session-controls.js';
import PageHeader from '../components/ui/PageHeader.jsx';
import SectionDeck from '../components/SectionDeck.jsx';
import { dataSourceChip } from '../components/HeaderStatus.jsx';

vi.mock('next/navigation', () => ({ usePathname: () => '/session' }));

describe('layered header (6 Oct UI review)', () => {
  it('formats the one IST clock and the refresh age', () => {
    expect(istHeaderClock('2026-10-06T06:53:00Z')).toBe('12:23 · 6 Oct 2026');
    expect(refreshedAgo(1_000_000, 1_015_000)).toBe('refreshed 15 s ago');
    expect(refreshedAgo(1_000_000, 1_000_000 + 180_000)).toBe('refreshed 3 min ago');
    expect(refreshedAgo(null)).toBe('');
  });

  it('broadcasts one window event for the central refresh', () => {
    const seen = [];
    globalThis.window = globalThis.window || new EventTarget();
    const handler = (e) => seen.push(e.detail.source);
    window.addEventListener(MIA_REFRESH_EVENT, handler);
    requestRefresh('test');
    window.removeEventListener(MIA_REFRESH_EVENT, handler);
    expect(seen).toEqual(['test']);
  });

  it('page header keeps the title for screen readers only and folds the purpose', () => {
    const html = renderToStaticMarkup(<PageHeader title="Settings" purpose="What this page is for" />);
    expect(html).toMatch(/<h1 class="[^"]*srTitle[^"]*">Settings<\/h1>/);
    expect(html).toContain('<details');
    expect(renderToStaticMarkup(<PageHeader title="Only title" />)).not.toContain('<header');
  });

  it('section deck opens the requested tab first and lists it first', () => {
    const html = renderToStaticMarkup(
      <SectionDeck initial="Zerodha API Connection">
        <section><h2>Broker connections</h2></section>
        <section><h2>Zerodha API Connection</h2></section>
      </SectionDeck>,
    );
    expect(html.indexOf('Zerodha API Connection</button>')).toBeLessThan(html.indexOf('Broker connections</button>'));
    expect(html).toMatch(/aria-pressed="true"[^>]*>Zerodha API Connection/);
    expect(html).toContain('section-tabs');
  });

  it('data-source chip names the provider and marks one that is not Kite', () => {
    expect(dataSourceChip({ selection: { indices: 'KITE', option_chain: 'KITE' } }).label).toBe('Data: Kite');
    expect(dataSourceChip({ selection: { indices: 'REPLAY' } }).notKite).toBe(true);
    expect(dataSourceChip({ selection: { indices: 'KITE' } }).notKite).toBe(false);
    expect(dataSourceChip(null)).toBeNull();
  });
});

describe('session control manager', () => {
  const overview = { settings: [
    { id: 'engine.mode', display: 'observe', how_to_change: 'Signal Engine Mode icon', meaning: 'observe records' },
    { id: 'alerts.forwarding', display: 'false', value: 'false' },
    { id: 'alerts.budget', display: '6 items' },
    { id: 'safety.test_mode', display: 'yes', value: true },
  ] };
  const today = { checks: [
    { name: 'Telegram forwarding OFF', status: 'PASS', detail: 'off' },
    { name: 'Session recorder', status: 'FAIL', detail: 'no recording' },
  ] };
  const rows = buildControls({ overview, today, testMode: { enabled: true, active: false, reason: 'MARKET_SESSION_LIVE' }, remoteViewer: false });
  const row = (id) => rows.find((r) => r.id === id);

  it('lists every feature read-only with what it affects and where it is changed', () => {
    for (const id of ['engine', 'forwarding', 'alert-budget', 'test-mode', 'recorder', 'batches', 'study', 'learn']) {
      expect(row(id)).toBeTruthy();
      expect(row(id).writable).toBe(false);
      expect(row(id).affects).toBeTruthy();
      expect(row(id).change).toBeTruthy();
    }
  });

  it('derives states from existing endpoints only', () => {
    expect(row('engine').state).toBe('off');
    expect(row('engine').change).toBe('Signal Engine Mode icon');
    expect(row('forwarding').state).toBe('off');
    expect(row('recorder').state).toBe('off');
    expect(row('test-mode').state).toBe('off');
    expect(row('test-mode').value).toContain('market session live');
    expect(row('study').state).toBe('unknown');
  });
});
