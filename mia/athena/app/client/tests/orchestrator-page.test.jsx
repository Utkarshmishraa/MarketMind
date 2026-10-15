import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

// T-389.15: the Orchestrator page shows its name ONCE. The shell names it (top-bar link, or the status strip when the bar is
// collapsed, T-385); the page itself keeps only a screen-reader <h1>; the embedded dashboard hides its own brand in a frame.
const EMBED_URL = 'http://127.0.0.1:3300/orchestrator-ui';   // T-771: same origin, never the unpublished :8001
// The page decides the dashboard URL in the browser (useState('') + useEffect). Static rendering runs no effects, so the
// test hands the page its decided URL through useState; every other useState call is the real one.
vi.mock('react', async (importOriginal) => {
  const react = await importOriginal();
  return { ...react, useState: (initial) => (initial === '' ? [EMBED_URL, () => {}] : react.useState(initial)) };
});
vi.mock('next/navigation', () => ({ usePathname: () => '/orchestrator' }));

const { default: OrchestratorPage } = await import('../app/orchestrator/page.jsx');
const { default: HeaderStatus } = await import('../components/HeaderStatus.jsx');
const dashboard = path.resolve(__dirname, '../../../../orchestrator/dashboard');

describe('Orchestrator page: one title (T-389.15)', () => {
  const html = renderToStaticMarkup(<OrchestratorPage />);
  const visibleText = html.replace(/<h1[^>]*>.*?<\/h1>/s, '').replace(/<[^>]+>/g, ' ');

  it('keeps the page name for screen readers only, with no visible heading of its own', () => {
    const headings = [...html.matchAll(/<h([1-6])([^>]*)>(.*?)<\/h\1>/gs)];
    expect(headings).toHaveLength(1);
    expect(headings[0][1]).toBe('1');
    expect(headings[0][2]).toMatch(/srTitle/);
    expect(headings[0][3]).toBe('Desk');
    // the only other "Orchestrator" words are the standalone link's tooltip, never a second title
    expect(visibleText.match(/Orchestrator/g) || []).toEqual(['Orchestrator']);
    expect(visibleText).toContain('Open Orchestrator standalone');
  });

  it('still embeds the Orchestrator dashboard', () => {
    expect(html).toMatch(/<iframe[^>]*class="insight-embed-frame"/);
    expect(html).toContain(`src="${EMBED_URL}"`);
    expect(html).toContain('title="Market Orchestrator dashboard"');
    expect(html).toContain('allow="autoplay"');   // the dashboard's alert tones need it inside the frame
    expect(html).toContain(`href="${EMBED_URL}"`);
  });

  it('the status strip marks its copy of the name as hidden while the top bar shows it (T-385)', () => {
    const strip = renderToStaticMarkup(<HeaderStatus pageName="Desk" inNav />);
    expect(strip).toMatch(/<span class="statusbar-page" data-in-nav="true"[^>]*>Desk<\/span>/);
    const css = fs.readFileSync(path.resolve(__dirname, '../app/globals.css'), 'utf8');
    expect(css).toMatch(/\.statusbar-page\[data-in-nav='true'\] \{ display: none; \}/);
  });

  it('the dashboard hides its own "Orchestrator" brand when it runs inside the frame', () => {
    const page = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
    const css = fs.readFileSync(path.join(dashboard, 'dashboard.css'), 'utf8');
    expect(page).toContain("if (window.self !== window.top) document.body.classList.add('embedded-workspace');");
    expect(page).toMatch(/<header class="topbar compact-topbar[^"]*">[\s\S]*?<span class="brand-name">Orchestrator<\/span>/);
    expect(css).toMatch(/\.embedded-workspace \.compact-topbar \.brand,[\s\S]*?\{ display:none; \}/);
  });
});
