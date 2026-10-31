import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import QuoteAge from '../components/portfolio/QuoteAge';

const {NOW} = vi.hoisted(() => ({NOW: Date.parse('2026-10-22T06:32:00Z')}));
vi.mock('../components/ui/use-now', () => ({useNow: () => NOW}));

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();

describe('T-1331 holdings quote freshness', () => {
  it('shows the exchange quote time age when present', () => {
    const html = renderToStaticMarkup(<QuoteAge at={new Date(NOW - 8000).toISOString()}
      checkedAt={new Date(NOW - 12_000).toISOString()} />);
    expect(text(html)).toBe('8 s old');
  });

  it('keeps snapshot read age separate when exchange quote time is absent', () => {
    const html = renderToStaticMarkup(<QuoteAge checkedAt={new Date(NOW - 12_000).toISOString()} />);
    expect(text(html)).toBe('Quote time unavailable · snapshot read 12 s ago');
  });
});
