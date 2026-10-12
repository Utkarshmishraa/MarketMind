import {beforeEach, describe, expect, it, vi} from 'vitest';

const {redirect} = vi.hoisted(() => ({redirect: vi.fn()}));
vi.mock('next/navigation', () => ({redirect}));

import DashboardAlias from '../app/page.jsx';
import InsightAlias from '../app/insight/page.jsx';

describe('canonical page aliases', () => {
  beforeEach(() => redirect.mockClear());

  it('sends the home route to Dashboard and keeps layout query parameters', () => {
    DashboardAlias({searchParams: {dash: 'v2', shell: 'v2'}});
    expect(redirect).toHaveBeenCalledWith('/dashboard?dash=v2&shell=v2');
  });

  it('sends the old Insight route to the native page and preserves repeated deep-link values', () => {
    InsightAlias({searchParams: {mi: 'v2', index: 'NIFTY', q: ['q2', 'q3'], strike: '25200CE'}});
    expect(redirect).toHaveBeenCalledWith('/market-insight?mi=v2&index=NIFTY&q=q2&q=q3&strike=25200CE');
  });
});
