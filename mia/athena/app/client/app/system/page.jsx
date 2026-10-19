import SystemWorkspace from '@/components/system-v2/SystemWorkspace';
import SystemView from '@/components/system-v2/SystemViews';
import {viewOf} from '@/components/system-v2/system-tabs';
import {loadSessionConfig} from '@/components/session-v2/server-config';
import {loadSettingsConfig} from '@/components/settings-v2/server-config';

export const dynamic = 'force-dynamic';

export default async function SystemPage({searchParams}) {
  const params = (await searchParams) || {};
  const view = viewOf(params.view);
  const [config, kiteConfig] = await Promise.all([loadSessionConfig(), loadSettingsConfig()]);   // T-1068: Kite redirect URL + machine role
  if (view !== 'overview') return <SystemView view={view} config={config} kiteConfig={kiteConfig} />;   // T-1071
  return <SystemWorkspace config={config} kiteConfig={kiteConfig} />;
}
