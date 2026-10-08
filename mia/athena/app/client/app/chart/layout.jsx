import { ChartConfigProvider } from '@/components/chart-v2/ChartSwitch';
import { loadDashboardConfig } from '@/components/dashboard-v2/server-config';

// T-398: the Live chart v2 (?chart=v2) labels the closing-auction freeze, the next session on a holiday and the
// quote-stale limit from MIA's config files (session_schedule.yaml, market_calendar.json, ideas.yaml), read on each
// request and never hard-coded. The current chart page ignores this; it renders exactly as before.
export const dynamic = 'force-dynamic';

export default async function ChartLayout({ children }) {
  const config = await loadDashboardConfig();
  return <ChartConfigProvider config={config}>{children}</ChartConfigProvider>;
}
