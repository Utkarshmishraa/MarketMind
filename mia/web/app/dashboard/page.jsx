import Dashboard from '@/components/dashboard/Dashboard';
import {loadConfigContext} from '@/lib/config-context';

// One dashboard. Retired query/local preferences cannot mount the deleted layout. T-1208: the schedule, holiday calendar,
// entry rules and stale limit are the Orchestrator's config/context answer, read on each request.
export const dynamic = 'force-dynamic';

export default async function DashboardPage() {
  const config = await loadConfigContext();
  return <Dashboard config={config} />;
}
