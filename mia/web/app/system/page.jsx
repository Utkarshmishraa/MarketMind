import SystemHealth from '@/components/system/SystemHealth';
import {SystemAi} from '@/components/ai/AiScreens';
import SystemView from '@/components/system/SystemViews';
import {viewOf} from '@/components/system/system-tabs';
import {loadSessionConfig} from '@/components/session/server-config';
import {loadSettingsConfig} from '@/components/settings/server-config';

export const dynamic = 'force-dynamic';

export default async function SystemPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'ai') return <SystemAi />;   // T-1403: System › AI (was /ai)
  const view = viewOf(params.view);
  const [config, kiteConfig] = await Promise.all([loadSessionConfig(), loadSettingsConfig()]);   // T-1068: Kite redirect URL + machine role
  if (view !== 'overview') return <SystemView view={view} config={config} kiteConfig={kiteConfig} />;   // T-1071
  return <SystemHealth config={config} kiteConfig={kiteConfig} />;   // T-1403 P5: System › Health on the template
}
