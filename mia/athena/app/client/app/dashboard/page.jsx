import DashboardV2 from '@/components/dashboard-v2/DashboardV2';
import {loadDashboardConfig} from '@/components/dashboard-v2/server-config';

// One dashboard. Retired query/local preferences cannot mount the deleted layout.
export const dynamic = 'force-dynamic';

export default async function DashboardPage() {
  const config = await loadDashboardConfig();
  return <DashboardV2 config={config} />;
}
