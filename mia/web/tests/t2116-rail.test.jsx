import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}})}));
vi.mock('../components/CardGuide', () => ({default: () => null, PageAbout: () => null}));

import Shell from '../components/shell/Shell.jsx';
import Strip, {AlertsButton} from '../components/shell/Strip.jsx';
import {PAGES} from '../components/shell/nav.js';
import {alertButtonView, criticalNotice, railInitial, railReducer} from '../lib/ui-core/rail.js';
import {tickerMode, tickerSeconds} from '../lib/ui-core/ticker.js';
import {LAYOUT} from '../lib/ui-layout.js';

// T-2116 / T-2117 (owner 29 Oct 2026): the alerts rail is closed on every load and opens only from the header's alert
// icon (its count, critical highlighted); the index prices are a thin strip under the header, not in the rail; the
// page menu is icons + short labels with the long words as tooltips. Fails on the old shell: the rail was always open
// with the Market panel inside it, the header had no alert icon and the page links had no icon or description.
const renderShell = (props = {}) => {
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  return renderToStaticMarkup(<QueryClientProvider client={client}><Shell {...props}>content</Shell></QueryClientProvider>);
};

describe('T-2116 the alerts rail rule (lib/ui-core/rail.js)', () => {
  it('starts closed on every load and nothing in the config opens it', () => {
    expect(LAYOUT.alertsRail.openOnLoad).toBe(false);
    expect(railInitial()).toEqual({open: false});
  });
  it('opens only by the icon; the icon again, Esc, a click outside and a page change close it', () => {
    const opened = railReducer(railInitial(), 'toggle');
    expect(opened.open).toBe(true);
    expect(railReducer(opened, 'toggle').open).toBe(false);
    for (const close of ['escape', 'outside', 'route', 'close']) expect(railReducer(opened, close).open, close).toBe(false);
    // closing a closed rail keeps the same state object (no re-render); an unknown action changes nothing
    const closed = railInitial();
    expect(railReducer(closed, 'outside')).toBe(closed);
    expect(railReducer(opened, {type: 'poll'})).toBe(opened);
  });
  it('T-2428: the icon that opens the rail and takes you to the Desk card keeps it open through that page change', () => {
    const going = railReducer(railInitial(), 'go');
    expect(going.open).toBe(true);
    const arrived = railReducer(going, 'route');
    expect(arrived.open, 'the page change the icon asked for').toBe(true);
    expect(railReducer(arrived, 'route').open, 'any later page change closes it').toBe(false);
    expect(railReducer(going, 'escape').open).toBe(false);
  });
  it('the icon shows the open count, highlights a critical one and says it in words', () => {
    expect(alertButtonView({open: 0, critical: 0, state: 'ok'})).toMatchObject({tone: 'info', count: '', critText: '', label: 'Open alerts (no open alert)'});
    expect(alertButtonView({open: 3, critical: 0, state: 'ok'})).toMatchObject({tone: 'watch', count: '3', label: 'Open alerts (3 open alerts)'});
    expect(alertButtonView({open: 3, critical: 1, state: 'ok'}, true)).toMatchObject({tone: 'crit', count: '3', critText: '1', label: 'Close alerts (3 open alerts, 1 critical)'});
    expect(alertButtonView(null).label).toBe('Open alerts (alerts: checking)');
    expect(alertButtonView({open: 1, critical: 5}).critical, 'never more critical than open').toBe(1);
  });
  it('a waiting critical shows the notice while the rail is closed, never while it is open', () => {
    const summary = {open: 2, critical: 1, top: {word: 'STOP HIT', contract: 'AXISBANK NOV 1200 PE', line: 'Exit now'}};
    expect(criticalNotice(summary, false)).toEqual({critical: 1, text: 'Critical alert: STOP HIT · AXISBANK NOV 1200 PE', line: 'Exit now'});
    expect(criticalNotice(summary, true)).toBeNull();
    expect(criticalNotice({open: 2, critical: 0}, false)).toBeNull();
    expect(criticalNotice({open: 3, critical: 2}, false).text).toBe('2 critical alerts');
  });
});

describe('T-2116 the index ticker rule (lib/ui-core/ticker.js)', () => {
  it('is static when it fits, moves when it does not, and never moves with reduced motion', () => {
    expect(tickerMode({trackW: 900, viewW: 1200})).toBe('static');
    expect(tickerMode({trackW: 900, viewW: 300})).toBe('marquee');
    expect(tickerMode({trackW: 900, viewW: 300, reducedMotion: true})).toBe('scroll');
    expect(tickerMode({trackW: 900, viewW: 0}), 'not measured yet').toBe('static');
  });
  it('one loop takes (row + gap) / speed seconds, never under the minimum', () => {
    const {pxPerSec, gap, minSeconds} = LAYOUT.ticker;
    expect(tickerSeconds(2000, LAYOUT.ticker)).toBeCloseTo((2000 + gap) / pxPerSec, 1);
    expect(tickerSeconds(10, LAYOUT.ticker)).toBe(minSeconds);
  });
});

describe('T-2116 / T-2117 the shell markup', () => {
  it('draws the rail closed with the Alert box mounted, the alert icon in the header and the Market strip outside the rail', () => {
    const html = renderShell({pathname: '/backtesting', local: true});
    expect(html).toMatch(/id="shell-rail"[^>]*data-testid="shell-rail"[^>]*data-open="false"/);
    expect(html).toContain('data-testid="alert-box-pending"');   // still mounted: alerts are read and sounded while closed
    const rail = html.slice(html.indexOf('data-testid="shell-rail"'));
    expect(rail).not.toContain('data-testid="market-panel"');
    const header = html.slice(html.indexOf('data-testid="shell-header"'), html.indexOf('</header>'));
    expect(header).toMatch(/data-control="alerts"[^>]*aria-expanded="false"[^>]*aria-controls="shell-rail"/);
    // the strip comes right after the header, before the page content
    expect(html.indexOf('data-testid="market-panel"')).toBeGreaterThan(html.indexOf('</header>'));
    expect(html.indexOf('data-testid="market-panel"')).toBeLessThan(html.indexOf('id="shell-content"'));
    // the critical announcement lives outside the rail, so a closed rail never mutes it
    expect(html.indexOf('data-testid="global-alert-announcer"')).toBeLessThan(html.indexOf('data-testid="shell-rail"'));
    expect(LAYOUT.header.end).toEqual(['clock', 'refresh', 'alerts', 'help']);
  });
  it('the alert icon renders the count and the critical count', () => {
    const html = renderToStaticMarkup(<AlertsButton alerts={{open: 4, critical: 2, state: 'ok'}} open={false} onClick={() => {}} />);
    expect(html).toContain('data-tone="crit"');
    expect(html).toMatch(/data-testid="alerts-button-count"[^>]*>4</);
    expect(html).toMatch(/data-testid="alerts-button-critical"[^>]*>2</);
  });
  it('T-2117: every page link has an icon and its short label; the long description is only the tooltip', () => {
    for (const p of PAGES) {
      expect(p.icon, p.id).toBeTruthy();
      expect(p.desc.length, p.id).toBeGreaterThan(p.label.length);
      expect(p.label.length, `${p.id}: a short label`).toBeLessThanOrEqual(10);
    }
    const html = renderToStaticMarkup(<Strip pages={PAGES.map((p) => ({...p, active: p.id === 'desk'}))} tabs={[]} now={null} pollMs={5000} />);
    for (const p of PAGES) {
      expect(html).toContain(`title="${p.desc}"`);
      expect(html.replace(/title="[^"]*"/g, '')).not.toContain(p.desc);   // never as menu text
    }
    expect((html.match(/<svg/g) || []).length).toBeGreaterThanOrEqual(PAGES.length);
  });
});
