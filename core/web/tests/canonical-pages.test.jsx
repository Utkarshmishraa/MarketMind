import {beforeEach, describe, expect, it, vi} from 'vitest';

const {redirect} = vi.hoisted(() => ({redirect: vi.fn()}));
vi.mock('next/navigation', () => ({redirect}));

import DashboardAlias from '../app/page.jsx';
import InsightAlias from '../app/insight/page.jsx';
import MarketInsightPage from '../app/market-insight/page.jsx';

describe('canonical page aliases', () => {
  beforeEach(() => redirect.mockClear());

  // T-903: Next 15 passes searchParams as a Promise (async request APIs); a page that reads it directly sees no query
  it('sends the home route to Dashboard and keeps its query parameters', async () => {
    await DashboardAlias({searchParams: Promise.resolve({index: 'NIFTY', view: 'week'})});
    expect(redirect).toHaveBeenCalledWith('/dashboard?index=NIFTY&view=week');
  });

  it('sends the old Insight route to the native page and preserves repeated deep-link values', async () => {
    await InsightAlias({searchParams: Promise.resolve({index: 'NIFTY', q: ['q2', 'q3'], strike: '25200CE'})});
    expect(redirect).toHaveBeenCalledWith('/market-insight?index=NIFTY&q=q2&q=q3&strike=25200CE');
  });

  it('T-903: Market insight reads its deep link from the awaited searchParams, string values only', async () => {
    const page = await MarketInsightPage({searchParams: Promise.resolve({symbol: 'RELIANCE', view: 'pvo', q: ['a', 'b']})});
    expect(page.props.searchParams).toMatchObject({symbol: 'RELIANCE', view: 'pvo', q: undefined});
  });
});
