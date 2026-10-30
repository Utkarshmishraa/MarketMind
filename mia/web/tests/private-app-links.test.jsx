// Private app links: loopback is local to this PC. T-1225: the separate AIAD web app is retired, so every AI and
// knowledge link is a same-origin page of this app (T-1403: /system?tab=ai, /news?tab=knowledge).
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { isTrustedAppLocation, onThisPc } from '../lib/app-access';
import {withSearchParams} from '../lib/page-routing';
import ResearchWorkspace from '../components/ResearchWorkspace.jsx';
import {DrawerBody} from '../components/dashboard/ResearchDrawer.jsx';
// T-1227: the containers read through React Query hooks, so a render needs a client (no request leaves a server render).
const withQuery = el => <QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>;

const CLIENT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const loc = (href) => new URL(href);
const PC = loc('http://127.0.0.1:3000/insight');
const PC_NAME = loc('http://localhost:3000/insight');
const TAILNET = loc('https://laptop.ts.net/insight');
const LOOPBACK_URL = /(127\.0\.0\.1|localhost|\[::1\])/;

describe('lib/app-access', () => {
  it('treats only loopback hosts as this PC', () => {
    expect(onThisPc(PC)).toBe(true);
    expect(onThisPc(PC_NAME)).toBe(true);
    expect(onThisPc(TAILNET)).toBe(false);
    expect(onThisPc(loc('http://mia-box.local:3010/'))).toBe(false);
    expect(onThisPc(null)).toBe(false);   // server render: never assume this PC
  });

  it('trusts the private app hostname for full MIA access', () => {
    expect(isTrustedAppLocation(PC)).toBe(true);
    expect(isTrustedAppLocation(TAILNET)).toBe(true);
    expect(isTrustedAppLocation(loc('https://untrusted.example/'))).toBe(false);
  });
});

describe('canonical local page routes', () => {
  it('preserves repeated and scalar search parameters when redirecting an old URL', () => {
    expect(withSearchParams('/market-insight', {view: 'oi', index: 'NIFTY', q: ['q2', 'q3'], strike: '25200CE'}))
      .toBe('/market-insight?view=oi&index=NIFTY&q=q2&q=q3&strike=25200CE');
    expect(withSearchParams('/dashboard')).toBe('/dashboard');
  });
});

describe('knowledge links in browser components (T-1225)', () => {
  it('Backtest page and research drawer link the in-app News & knowledge page, never a loopback or :3100 AIAD page', () => {
    // T-1403: Backtest › Run a test draws its cards after mount (the grid needs the screen width), so its links are read
    // from the component source; the rendered shell of the page must still carry no loopback link
    const shell = renderToStaticMarkup(withQuery(<ResearchWorkspace />));
    expect(shell).not.toMatch(LOOPBACK_URL);
    const page = readFileSync(new URL('../components/ResearchWorkspace.jsx', import.meta.url), 'utf8');
    const panel = renderToStaticMarkup(<DrawerBody symbol="NIFTY" item={null} indexName="NIFTY 50" now={Date.parse('2026-10-08T11:41:58+05:30')} research={null} error="" />);
    for (const html of [page, panel]) {
      expect(html).not.toMatch(LOOPBACK_URL);
      expect(html).not.toContain(':3100');
      expect(html).toContain('href="/system?tab=ai"');   // T-2448: AI library figures are on System › AI
    }
  });
});

describe('Orchestrator dashboard context panel (mia/web/lib/desk-logic/context-panel.js)', () => {
  const { insightLink } = createRequire(import.meta.url)(path.resolve(CLIENT, 'lib/desk-logic/context-panel.js'));

  it('opens the same-origin Market insights page on this PC too (T-1144: the :4173 UI is retired)', () => {
    expect(insightLink(loc('http://127.0.0.1:8001/')).href).toBe('/market-insight');
    expect(insightLink(loc('http://localhost:3000/orchestrator-ui')).href).toBe('/market-insight');
  });

  it('over Tailscale links to the same-origin Market insights page, never :4173', () => {
    const link = insightLink(loc('https://laptop.ts.net/orchestrator-ui'));
    expect(link.href).toBe('/market-insight');
    expect(link.href).not.toContain('4173');
  });
});

// Guard: browser code (components/, app/ pages; app/api route handlers are server-side and correctly use 127.0.0.1)
// must not contain a literal loopback URL, and every AIAD Knowledge link must sit behind an on-this-PC check.
function sources(dir, skip = []) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (skip.some(s => full.startsWith(s))) continue;
    if (statSync(full).isDirectory()) out.push(...sources(full, skip));
    else if (/\.(js|jsx|mjs)$/.test(name)) out.push(full);
  }
  return out;
}

describe('guard: no loopback URLs in browser code', () => {
  const files = [
    ...sources(path.join(CLIENT, 'components')),
    ...sources(path.join(CLIENT, 'app'), [path.join(CLIENT, 'app', 'api')]),
  ];
  const rel = f => path.relative(CLIENT, f).split(path.sep).join('/');

  it('has no quoted http(s)://127.0.0.1 or localhost URL', () => {
    const literal = /['"`]https?:\/\/(127\.0\.0\.1|localhost|\[::1\])/;
    expect(files.filter(f => literal.test(readFileSync(f, 'utf8'))).map(rel)).toEqual([]);
  });

  it('links no separate AIAD web page (T-1225: port 3100 and lib/aiad are retired)', () => {
    expect(files.filter(f => /:3100\b|lib\/aiad['"]/.test(readFileSync(f, 'utf8'))).map(rel)).toEqual([]);
  });
});
