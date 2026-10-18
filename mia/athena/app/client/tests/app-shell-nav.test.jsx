import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard' }));
vi.mock('../components/CardGuide', () => ({ default: () => null }));

import AppShell from '../components/AppShell.jsx';

// 6 Oct: the left rail is gone; every link lives in a sticky top header (rare ones under "More", a menu on phones).
// This is the v1 shell; since D-30 (9 Oct) v2 is the default, so v1 is asked for explicitly (?shell=v1 = initialShell v1).
// The v2 shell's navigation is covered in shell-v2.test.jsx.
describe('top header navigation (shell v1)', () => {
  const html = renderToStaticMarkup(<AppShell initialShell="v1">content</AppShell>);   // effects do not run: local is still unknown

  it('has no side rail and keeps every primary link in the header', () => {
    expect(html).not.toContain('class="sidebar"');
    expect(html).toContain('<header class="topbar"');
    for (const label of ['System', 'Trades', 'Dashboard', 'O/I Data', 'Desk', 'News', 'Portfolio', 'Backtest', 'Charts']) {
      expect(html).toContain(`>${label}</a>`);
    }
    expect(html).not.toContain('>System Check</a>');
    expect(html).not.toContain('>Settings</a>');
    expect(html).toContain('Read-only');
  });

  it('highlights the active page and offers density and phone menu controls without a More menu', () => {
    expect(html).toMatch(/aria-current="page"[^>]*class="topbar-link active"|class="topbar-link active"[^>]*aria-current="page"/);
    expect(html).not.toContain('data-nav-more');
    expect(html).toContain('aria-label="Display density"');
    expect(html).toContain('data-nav-toggle');
  });

  it('hides local-only links (AIAD, Development) before local access is known; closed menus are not rendered', () => {
    expect(html).not.toContain('AI &amp; Data');
    expect(html).not.toContain('>Development<');
    expect(html).not.toContain('id="topbar-more-menu"');
    expect(html).not.toContain('id="topbar-mobile-menu"');
  });
});
