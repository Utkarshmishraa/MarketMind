import Dashboard from '@/components/dashboard/Dashboard';
import {loadDashboardConfig} from '@/components/dashboard/server-config';

// One dashboard. Retired query/local preferences cannot mount the deleted layout.
export const dynamic = 'force-dynamic';

export default async function DashboardPage() {
  const config = await loadDashboardConfig();
  return <Dashboard config={config} />;
}
