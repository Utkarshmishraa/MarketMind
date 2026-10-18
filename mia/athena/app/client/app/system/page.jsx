import SystemWorkspace from '@/components/system-v2/SystemWorkspace';
import {loadSessionConfig} from '@/components/session-v2/server-config';

export const metadata = { title: 'System · MIA' };
export const dynamic = 'force-dynamic';

export default async function SystemPage() {
  const config = await loadSessionConfig();
  return <SystemWorkspace config={config} />;
}
