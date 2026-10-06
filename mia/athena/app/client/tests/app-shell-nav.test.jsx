import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard' }));
vi.mock('../components/CardGuide', () => ({ default: () => null }));

import AppShell from '../components/AppShell.jsx';

// 6 Oct: the left rail is gone; every link lives in a sticky top header (rare ones under "More", a menu on phones).
describe('top header navigation', () => {
  const html = renderToStaticMarkup(<AppShell>content</AppShell>);   // effects do not run: local is still unknown

  it('has no side rail and keeps every primary link in the header', () => {
    expect(html).not.toContain('class="sidebar"');
    expect(html).toContain('<header class="topbar"');
    for (const label of ['Session control', 'Personal trades', 'Dashboard', 'Market insights', 'Orchestrator', 'News', 'Portfolio', 'Research lab', 'Live chart', 'Settings']) {
      expect(html).toContain(`>${label}</a>`);
    }
    expect(html).toContain('Read-only');
  });

  it('highlights the active page and offers a More menu, a density toggle and a phone menu button', () => {
    expect(html).toMatch(/aria-current="page"[^>]*class="topbar-link active"|class="topbar-link active"[^>]*aria-current="page"/);
    expect(html).toContain('data-nav-more');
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
