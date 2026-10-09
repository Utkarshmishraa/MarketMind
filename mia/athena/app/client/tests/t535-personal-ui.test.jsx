import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { renderToStaticMarkup } from 'react-dom/server';
import KpiStrip from '../components/personal/KpiStrip.jsx';
import { CLOSED_OPEN_KEY, defaultClosedOpen, readClosedOpen, writeClosedOpen } from '../components/personal/closed-preference.js';
import nextConfig from '../next.config.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const source = relative => readFileSync(path.resolve(HERE, relative), 'utf8');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('T-535 Personal trades v1 audit fixes', () => {
  it('renders two labelled KPI groups and uses equal-width, equal-height tiles with two-line notes', () => {
    const html = renderToStaticMarkup(<KpiStrip day={null} analytics={null} periodLabel="this month" />);
    expect(text(html)).toContain('Today');
    expect(text(html)).toContain('This month');
    const css = source('../components/personal/PersonalTrades.module.css');
    expect(css).toMatch(/\.kpis\s*\{[^}]*grid-template-columns:\s*repeat\(auto-fit, minmax\(min\(100%, 150px\), 1fr\)\)/);
    expect(css).toMatch(/\.kpis\s*>\s*\.kpi\s*\{[^}]*height:\s*100%/);
    expect(css).toMatch(/\.kpi small\s*\{[^}]*-webkit-line-clamp:\s*2/);
    expect(html).toContain('Given back from today');
  });

  it('visually separates Verdict from T2 and styles the v2 link as a pill', () => {
    const css = source('../components/personal/PersonalTrades.module.css');
    expect(css).toMatch(/\.openTable \.cVerdict\s*\{[^}]*padding-left:\s*16px;[^}]*border-left:/);
    const globalCss = source('../app/globals.css');
    expect(globalCss).toMatch(/p:has\(> a\[href="\?pt=v2"\]\)[^{]*\{[^}]*border-radius:\s*999px/);
    expect(globalCss).toMatch(/a:hover\s*\{\s*text-decoration:underline/);
  });

  it('redirects the F&O analytics bookmark to the Dashboard', async () => {
    const redirects = await nextConfig.redirects();
    expect(redirects).toContainEqual({ source: '/fno/:path*', destination: '/dashboard', permanent: false });
  });

  it('remembers the closed-table preference and defaults from whether positions are open', () => {
    const values = new Map();
    const storage = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
    expect(defaultClosedOpen(null, true, true)).toBe(false);
    expect(defaultClosedOpen(null, false, true)).toBe(true);
    expect(defaultClosedOpen(null, false, false)).toBe(false);
    expect(writeClosedOpen(true, storage)).toBe(true);
    expect(values.get(CLOSED_OPEN_KEY)).toBe('true');
    expect(readClosedOpen(storage)).toBe(true);
    expect(defaultClosedOpen(readClosedOpen(storage), true, true)).toBe(true);
  });
});
