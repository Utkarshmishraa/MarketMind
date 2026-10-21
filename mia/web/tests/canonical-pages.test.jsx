import {beforeEach, describe, expect, it, vi} from 'vitest';

const {redirect} = vi.hoisted(() => ({redirect: vi.fn()}));
vi.mock('next/navigation', () => ({redirect}));

import DashboardAlias from '../app/page.jsx';
import InsightAlias from '../app/insight/page.jsx';

describe('canonical page aliases', () => {
  beforeEach(() => redirect.mockClear());

  it('sends the home route to Dashboard and keeps its query parameters', () => {
    DashboardAlias({searchParams: {index: 'NIFTY', view: 'week'}});
    expect(redirect).toHaveBeenCalledWith('/dashboard?index=NIFTY&view=week');
  });

  it('sends the old Insight route to the native page and preserves repeated deep-link values', () => {
    InsightAlias({searchParams: {index: 'NIFTY', q: ['q2', 'q3'], strike: '25200CE'}});
    expect(redirect).toHaveBeenCalledWith('/market-insight?index=NIFTY&q=q2&q=q3&strike=25200CE');
  });
});
