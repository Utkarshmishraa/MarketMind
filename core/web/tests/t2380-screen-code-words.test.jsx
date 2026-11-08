import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {DrawerBody} from '../components/dashboard/ResearchDrawer.jsx';

// T-2380: served codes are words on screen. (The Desk's fact rows and NIFTY drawer went with the old Desk, T-3266; the
// new Desk's words are tests/t3266-desk-view.test.jsx's.)
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();

describe('T-2380 Dashboard fact words', () => {
  it('renders Dashboard quote status codes as words', () => {
    const html = renderToStaticMarkup(<DrawerBody symbol="NIFTY" item={{currentPrice: 22000, quoteTimestamp: '2026-10-30T03:00:00Z', quoteStatus: 'LAST_CLOSE'}} indexName="NIFTY 50" now={Date.parse('2026-10-30T03:01:00Z')} />);
    expect(text(html)).toContain('last close');
    expect(text(html)).not.toContain('LAST_CLOSE');
  });
});
