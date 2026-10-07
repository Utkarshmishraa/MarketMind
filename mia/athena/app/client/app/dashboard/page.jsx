import DashSwitch from '@/components/dashboard-v2/DashSwitch';
import {loadDashboardConfig} from '@/components/dashboard-v2/server-config';

// T-395: the current dashboard stays the default; ?dash=v2 (or the remembered choice) mounts Dashboard v2. The session
// schedule, holiday calendar and the few labelled limits are read from MIA's config files on each request (never
// hard-coded in the page).
export const dynamic = 'force-dynamic';

export default async function DashboardPage({searchParams}) {
  const params = (await searchParams) || {};
  const config = await loadDashboardConfig();
  return <DashSwitch query={params.dash ?? null} config={config} />;
}
