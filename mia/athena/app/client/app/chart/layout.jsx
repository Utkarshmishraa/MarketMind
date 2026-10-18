import {pageMetadata} from '@/lib/page-names';

import { ChartConfigProvider } from '@/components/chart-v2/ChartSwitch';
import { loadDashboardConfig } from '@/components/dashboard-v2/server-config';

// The chart labels the closing-auction freeze, next session on a holiday, and quote-stale limit from MIA's config
// files (session_schedule.yaml, market_calendar.json, ideas.yaml), read on each request and never hard-coded.
export const metadata = pageMetadata('/chart');

export const dynamic = 'force-dynamic';

export default async function ChartLayout({ children }) {
  const config = await loadDashboardConfig();
  return <ChartConfigProvider config={config}>{children}</ChartConfigProvider>;
}
