import {beforeEach, describe, expect, it, vi} from 'vitest';

const {redirect} = vi.hoisted(() => ({redirect: vi.fn()}));
vi.mock('next/navigation', () => ({redirect}));

import HomeAlias from '../app/page.jsx';
import OptionChainPage from '../app/option-chain/page.jsx';

describe('canonical page aliases', () => {
  beforeEach(() => redirect.mockClear());

  // T-903: Next 15 passes searchParams as a Promise (async request APIs); a page that reads it directly sees no query
  it('sends the root route to Home and keeps its query parameters', async () => {
    await HomeAlias({searchParams: Promise.resolve({index: 'NIFTY', view: 'week'})});
    expect(redirect).toHaveBeenCalledWith('/home?index=NIFTY&view=week');
  });

  it('T-903: Option chain reads its deep link from the awaited searchParams, string values only', async () => {
    const page = await OptionChainPage({searchParams: Promise.resolve({symbol: 'RELIANCE', view: 'pvo', q: ['a', 'b']})});
    expect(page.props.searchParams).toMatchObject({symbol: 'RELIANCE', view: 'pvo', q: undefined});
  });
});
