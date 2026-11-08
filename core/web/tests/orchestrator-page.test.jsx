import { describe, expect, it, vi } from 'vitest';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';

// T-389.15: the Desk page shows its name ONCE. The shell names it (top-bar link, or the status strip when the bar is
// collapsed, T-385); the page itself keeps only a screen-reader <h1>. T-1645: the Desk is the React Desk (no frame).
vi.mock('next/navigation', () => ({ usePathname: () => '/orchestrator' }));

const { default: OrchestratorPage } = await import('../app/orchestrator/page.jsx');

describe('Desk page: one title (T-389.15), the React Desk and no frame (T-1645)', () => {
  const html = renderToStaticMarkup(<OrchestratorPage />);
  const visibleText = html.replace(/<h1[^>]*>.*?<\/h1>/s, '').replace(/<[^>]+>/g, ' ');
  it('keeps the page name for screen readers only, with no visible heading of its own', () => {
    const headings = [...html.matchAll(/<h([1-6])([^>]*)>(.*?)<\/h\1>/gs)];
    expect(headings).toHaveLength(1);
    expect(headings[0][1]).toBe('1');
    expect(headings[0][2]).toMatch(/srTitle/);
    expect(headings[0][3]).toBe('Desk');
    // T-1401 (owner 23 Oct: "no standalone application opening"): no link opens the Desk outside this shell
    expect(visibleText).not.toMatch(/Orchestrator/);
    expect(html).not.toMatch(/standalone/i);
  });
  it('is the Desk view (T-3266; its server render is the loading line), never a frame', () => {
    expect(html).toContain('data-desk="view"');
    expect(html).toContain('data-testid="desk-loading"');
    expect(html).not.toMatch(/<iframe|orchestrator-ui/);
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
