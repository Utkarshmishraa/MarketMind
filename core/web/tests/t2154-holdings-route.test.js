// T-2154. Live check 29 Oct 03:20 (docs/reviews/2026-10-29-owner-requests-live-check.md, item 21): /holdings was a 404 page.
// Holdings is the /trades?tab=holdings page (Trades > Holdings); the one route table (lib/front-door-routes.json) now sends
// /holdings there, and no page links a path that has no page. Old code: no /holdings redirect.
import {existsSync, readFileSync, readdirSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import nextConfig from '../next.config.js';
import {PAGE_NAMES} from '../lib/page-names.js';

const WEB = path.resolve(__dirname, '..');
const files = dir => readdirSync(dir, {withFileTypes: true}).flatMap(e => {
  const full = path.join(dir, e.name);
  return e.isDirectory() ? (e.name === 'node_modules' ? [] : files(full)) : /\.(jsx?|tsx?)$/.test(e.name) ? [full] : [];
});

describe('/holdings', () => {
  it('redirects to the Holdings page (/trades?tab=holdings) through the route table', async () => {
    const redirects = await nextConfig.redirects();
    expect(redirects).toContainEqual(expect.objectContaining({source: '/holdings', destination: '/trades?tab=holdings'}));
    expect(existsSync(path.join(WEB, 'app', 'trades', 'page.jsx'))).toBe(true);   // T-3633: Holdings is a Trades tab
    expect(existsSync(path.join(WEB, 'app', 'portfolio'))).toBe(false);
    expect(PAGE_NAMES['/trades?tab=holdings']).toBe('Holdings');
  });
  it('no component links /holdings directly (the redirect is for old bookmarks)', () => {
    const offenders = [...files(path.join(WEB, 'components')), ...files(path.join(WEB, 'app')), ...files(path.join(WEB, 'lib'))]
      .filter(f => /href=\{?["'`]\/holdings\b|["'`]\/holdings["'`]/.test(readFileSync(f, 'utf8')));
    expect(offenders).toEqual([]);
  });
});
