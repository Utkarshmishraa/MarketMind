// T-2415 (owner 30 Oct: "our UI should explicitly use no cache"): one cache rule for every HTML page. Next answers a page
// it prerenders at build time 's-maxage=31536000, stale-while-revalidate' (live 30 Oct: Desk /ideas, Dev board
// /development, Holdings /trades?tab=holdings, /kite-callback, /ui-fixture), and a page it renders per request
// 'private, no-cache, no-store, max-age=0, must-revalidate'. The rule: the root layout makes every page per-request, and
// no page or layout opts back into prerendering. The hashed /_next/static files keep Next's own
// 'public, max-age=31536000, immutable', so next.config.js sets no Cache-Control of its own. API answers are unchanged.
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { describe, expect, it } from 'vitest';
import nextConfig from '../next.config.js';

const require = createRequire(import.meta.url);
const ROUTES = require('../lib/front-door-routes.json');
const APP = path.resolve(__dirname, '..', 'app');

function files(directory, name) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) return entry.name === 'api' ? [] : files(full, name);
    return name.test(entry.name) ? [full] : [];
  });
}

const PAGE_FILES = files(APP, /^page\.(jsx?|tsx?)$/);
const LAYOUT_FILES = files(APP, /^layout\.(jsx?|tsx?)$/);
const routeOf = (file) => '/' + path.relative(APP, path.dirname(file)).split(path.sep).filter(Boolean).join('/');
const PAGE_ROUTES = PAGE_FILES.map(routeOf).sort();

// The route segment config a file declares (Next reads these named exports at build time)
function segmentConfig(file) {
  const source = readFileSync(file, 'utf8');
  const dynamic = source.match(/export\s+const\s+dynamic\s*=\s*['"]([^'"]+)['"]/)?.[1];
  return {
    dynamic,
    revalidate: /export\s+const\s+revalidate\s*=/.test(source),
    staticParams: /export\s+(async\s+)?function\s+generateStaticParams|export\s+const\s+generateStaticParams/.test(source),
    dynamicParams: /export\s+const\s+dynamicParams\s*=/.test(source),
    fetchCache: /export\s+const\s+fetchCache\s*=/.test(source),
  };
}

// The layouts above a page, root first (the root layout's config applies to every page under it)
function layoutsAbove(pageFile) {
  const chain = [];
  for (let dir = path.dirname(pageFile); dir.startsWith(APP); dir = path.dirname(dir)) {
    const layout = LAYOUT_FILES.find((file) => path.dirname(file) === dir);
    if (layout) chain.unshift(layout);
    if (dir === APP) break;
  }
  return chain;
}

describe('T-2415 every HTML page is answered no-cache / no-store', () => {
  it('finds every page, including the three that were answered with a year-long cache', () => {
    for (const route of ['/ideas', '/development', '/trades', '/research', '/option-chain', '/home', '/charts', '/kite-callback']) {
      expect(PAGE_ROUTES).toContain(route);
    }
    // every page a front-door redirect lands on is one of these pages (the redirect table names no other page list)
    for (const redirect of ROUTES.redirects) {
      expect(PAGE_ROUTES).toContain(redirect.destination.split('?')[0]);
    }
  });

  it('the root layout renders every page on each request', () => {
    const root = LAYOUT_FILES.find((file) => path.dirname(file) === APP);
    expect(root).toBeTruthy();
    expect(segmentConfig(root).dynamic).toBe('force-dynamic');
  });

  it.each(PAGE_ROUTES)('%s cannot be prerendered (no page or layout opts back into a cached page)', (route) => {
    const pageFile = PAGE_FILES.find((file) => routeOf(file) === route);
    const chain = [...layoutsAbove(pageFile), pageFile];
    expect(segmentConfig(chain[0]).dynamic).toBe('force-dynamic');
    for (const file of chain) {
      const config = segmentConfig(file);
      const where = path.relative(APP, file);
      expect([undefined, 'force-dynamic'], `${where} dynamic`).toContain(config.dynamic);
      expect(config.revalidate, `${where} revalidate`).toBe(false);
      expect(config.staticParams, `${where} generateStaticParams`).toBe(false);
      expect(config.dynamicParams, `${where} dynamicParams`).toBe(false);
      expect(config.fetchCache, `${where} fetchCache`).toBe(false);
    }
  });

  it('next.config.js sets no Cache-Control, so hashed /_next/static keeps Next\'s immutable year-long cache', async () => {
    const rules = await nextConfig.headers();
    for (const rule of rules) {
      for (const header of rule.headers) expect(header.key.toLowerCase()).not.toBe('cache-control');
    }
  });
});
