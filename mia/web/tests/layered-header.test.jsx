import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { refreshedAgo } from '../lib/ist-format.js';
import { MIA_REFRESH_EVENT, requestRefresh } from '../lib/mia-refresh.js';
import { buildControls } from '../lib/session-controls.js';
import PageHeader from '../components/ui/PageHeader.jsx';
import SectionDeck from '../components/SectionDeck.jsx';

vi.mock('next/navigation', () => ({ usePathname: () => '/session' }));

describe('layered header (6 Oct UI review)', () => {
  it('formats the refresh age', () => {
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
});

describe('session control manager', () => {
  const overview = { settings: [
    { id: 'engine.mode', display: 'observe', how_to_change: 'Signal Engine Mode icon', meaning: 'observe records' },
    { id: 'alerts.budget', display: '6 items' },
    { id: 'safety.test_mode', display: 'yes', value: true },
  ] };
  const today = { checks: [
    { name: 'Session recorder', status: 'FAIL', detail: 'no recording' },
  ] };
  const rows = buildControls({ overview, today, testMode: { enabled: true, active: false, reason: 'MARKET_SESSION_LIVE' }, remoteViewer: false });
  const row = (id) => rows.find((r) => r.id === id);

  it('lists every feature read-only with what it affects and where it is changed', () => {
    for (const id of ['engine', 'alert-budget', 'test-mode', 'recorder', 'batches', 'study', 'learn']) {
      expect(row(id)).toBeTruthy();
      expect(row(id).writable).toBe(false);
      expect(row(id).affects).toBeTruthy();
      expect(row(id).change).toBeTruthy();
    }
  });

  it('derives states from existing endpoints only', () => {
    expect(row('engine').state).toBe('off');
    expect(row('engine').change).toBe('Signal Engine Mode icon');
    expect(row('forwarding')).toBeUndefined();   // T-1183: nothing is forwarded, so there is no switch row
    expect(row('recorder').state).toBe('off');
    expect(row('test-mode').state).toBe('off');
    expect(row('test-mode').value).toContain('market session live');
    expect(row('study').state).toBe('unknown');
  });
});
