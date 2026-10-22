import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';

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
const dashboard = path.resolve(__dirname, '../../orchestrator/dashboard');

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

  it('the dashboard hides its own "Orchestrator" brand when it runs inside the frame', () => {
    const page = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
    const css = fs.readFileSync(path.join(dashboard, 'dashboard.css'), 'utf8');
    expect(page).toContain("if (window.self !== window.top) document.body.classList.add('embedded-workspace');");
    expect(page).toMatch(/<header class="topbar compact-topbar[^"]*">[\s\S]*?<span class="brand-name">Orchestrator<\/span>/);
    expect(css).toMatch(/\.embedded-workspace \.compact-topbar \.brand,[\s\S]*?\{ display:none; \}/);
  });
});

// T-803 RECURRING: a gesture before hydration is kept by an inline head script in the root layout (effects add the
// real listeners only after hydration). Runs the rendered script against a stub document.
describe('Root layout keeps the first gesture made before hydration (T-803)', async () => {
  vi.doMock('@/components/shell/Shell', () => ({ default: ({ children }) => children }));
  vi.doMock('@/components/QueryProvider', () => ({ default: ({ children }) => children }));
  const { default: RootLayout } = await import('../app/layout.jsx');
  const html = renderToStaticMarkup(<RootLayout><p>page</p></RootLayout>);
  const script = html.match(/<head><script>(.*?)<\/script>/s)?.[1];

  it('runs from <head>, before any bundle, and records only the first pointer/key gesture (capture, once)', () => {
    expect(script).toBeTruthy();
    expect(script).not.toMatch(/userActivation/);
    const listeners = new Map();
    const document = {
      addEventListener: (type, fn, capture) => { expect(capture).toBe(true); listeners.set(type, fn); },
      removeEventListener: (type, fn, capture) => { expect(capture).toBe(true); if (listeners.get(type) === fn) listeners.delete(type); },
    };
    const window = {};
    new Function('window', 'document', script)(window, document);
    expect([...listeners.keys()].sort()).toEqual(['keydown', 'pointerdown']);
    expect(window.__mmGesture).toBeUndefined();
    const target = { id: 'clock' };
    listeners.get('pointerdown')({ type: 'pointerdown', target });
    expect(window.__mmGesture).toEqual({ type: 'pointerdown', target });
    expect(listeners.size).toBe(0);
  });
});
