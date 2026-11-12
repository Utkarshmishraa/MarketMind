// @vitest-environment node
// Owner 4 Nov 2026 (looking at the local copy): (1) the state chips ("CLOSED", "Dev PC", "Prices closed · capture
// down", "2 to fix", "No open trades", "No alerts") floated in the Market strip banner under the header on every page;
// they are drawn ONCE, in the header next to the clock, by one component (StatusChips), and the alert count is the
// header's bell, never a second chip. (2) The Desk's "Monitored · 0 in the last 30 days" section is gone (owner 5 Nov:
// the Monitored concept is retired everywhere: tests/owner-5nov-desk-verified-only.test.jsx). Each case fails on
// the old code (the chips were in market-status under the header, the alerts chip existed, the Desk drew
// desk-monitored). SIMULATED bodies, a fixed clock; behaviour only, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync, readdirSync, statSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {servedData, servedReadiness} from './support/served-readiness.js';
import {shellHealth} from '../lib/shell-health.js';

vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
vi.mock('../components/CardGuide', () => ({default: () => null, PageAbout: () => null}));
vi.mock('../lib/get-json.js', () => ({getJson: () => new Promise(() => {})}));

const NOW = Date.parse('2026-11-04T23:20:00+05:30');
const ago = s => new Date(NOW - s * 1000).toISOString();
const STATUS = {session: undefined, at: NOW, busy: false, reload: () => {}, machine: {access: 'owner'},
  operations: shellHealth({schema: 'mm.operations_board.v1', computed_at: ago(5),
    header: {readiness: servedReadiness({kite: {state: 'dev', level: 'info', words: 'Dev PC'}}), data: servedData({market_open: false, capture: 'DOWN'})}})};
// T-3410 (owner 12 Nov 2026: "remove more from the header"): the row keeps Session and the one Kite chip; Data, Ready and
// Open risk are in the Status button's details (drawn only while they are open)
const CHIPS = ['phase', 'kite'];
const count = (html, re) => (html.match(re) || []).length;
const WEB = fileURLToPath(new URL('..', import.meta.url));

describe('the status chips: once, in the header next to the clock', () => {
  it('the shell draws each chip exactly once, inside the header, before the clock; the strip under it has none', async () => {
    vi.doMock('@/lib/use-shell-status', () => ({useShellStatus: () => STATUS}));
    const {default: Shell} = await import('../components/shell/Shell.jsx');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><Shell pathname="/dashboard" local>page</Shell></QueryClientProvider>);
    const header = html.slice(html.indexOf('<header'), html.indexOf('</header>'));
    const strip = html.slice(html.indexOf('data-testid="market-panel"'), html.indexOf('id="shell-content"'));
    for (const chip of CHIPS) {
      expect(count(html, new RegExp(`data-chip="${chip}"`, 'g'))).toBe(1);
      expect(header).toContain(`data-chip="${chip}"`);
    }
    expect(html).not.toMatch(/data-chip="(data|ready|risk)"/);   // in the closed Status details, not the row
    expect(count(html, /data-control="status-why"/g)).toBe(1);
    expect(count(html, /data-testid="status-chips"/g)).toBe(1);
    expect(header.indexOf('data-testid="status-chips"')).toBeLessThan(header.indexOf('data-chip="clock"'));
    expect(strip).toContain('data-testid="index-ticker"');
    expect(strip).not.toMatch(/data-chip=|data-testid="market-status"|data-control="status-why"|data-testid="shell-signs"/);
    // plain, compact words; the alert count is the bell only (no second "No alerts" chip); capture down is one to check
    expect(header).toMatch(/data-chip="kite"[^>]*>Dev PC</);
    expect(header).toMatch(/data-control="status-why"[^>]*data-look="[^"]*\bdata\b[^"]*"/);
    expect(html).not.toMatch(/data-chip="alerts"|>No alerts</);
    expect(count(html, /data-testid="alerts-button"/g)).toBe(1);
    vi.doUnmock('@/lib/use-shell-status');
  });

  it('the chips wrap and are never cut (no fixed width, no ellipsis on a chip)', () => {
    const css = readFileSync(path.join(WEB, 'components/shell/Shell.module.css'), 'utf8');
    expect(css.match(/\n\.chips \{([^}]*)\}/)[1]).toMatch(/flex-wrap: wrap/);
    const chip = css.match(/\n\.chip \{([^}]*)\}/)[1];
    expect(chip).not.toMatch(/(^|[;\s])width:|text-overflow|overflow: hidden/);
    expect(css).not.toMatch(/\.mktFixed|\.slotKite|\.slotData|\.alertsChip/);
  });

  it('no page or component other than StatusChips (and its Status details, MarketWhy) draws a status chip of its own', () => {
    const files = [];
    const walk = (dir) => readdirSync(dir).forEach((n) => {
      const p = path.join(dir, n);
      if (statSync(p).isDirectory()) { if (n !== 'node_modules' && !n.startsWith('.')) walk(p); } else if (/\.(jsx?|tsx?)$/.test(n)) files.push(p);
    });
    ['app', 'components'].forEach((d) => walk(path.join(WEB, d)));
    const own = files.filter((f) => /data-chip="(phase|kite|data|ready|risk|alerts)"/.test(readFileSync(f, 'utf8')))
      .map((f) => path.relative(WEB, f).replace(/\\/g, '/'));
    expect(own.sort()).toEqual(['components/shell/MarketWhy.jsx', 'components/shell/StatusChips.jsx']);
  });
});
