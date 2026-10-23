import {routeMetadata} from '@/components/shell/nav';

import { ChartConfigProvider } from '@/components/chart/chart-config';
import { loadDashboardConfig } from '@/components/dashboard/server-config';

// The chart labels the closing-auction freeze, next session on a holiday, and quote-stale limit from MIA's config
// files (session_schedule.yaml, market_calendar.json, ideas.yaml), read on each request and never hard-coded.
export const metadata = routeMetadata('/chart');

export const dynamic = 'force-dynamic';

export default async function ChartLayout({ children }) {
  const config = await loadDashboardConfig();
  return <ChartConfigProvider config={config}>{children}</ChartConfigProvider>;
}
