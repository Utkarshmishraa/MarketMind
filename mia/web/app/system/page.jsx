import SystemHealth from '@/components/system/SystemHealth';
import {SystemAi} from '@/components/ai/AiScreens';
import {routeMetadata} from '@/components/shell/nav';
import SystemView from '@/components/system/SystemViews';
import {viewOf} from '@/components/system/system-tabs';
import {loadMachine} from '@/components/session/server-config';
import {loadKiteRedirect} from '@/components/settings/server-config';
import {loadConfigContext} from '@/lib/config-context';

export const dynamic = 'force-dynamic';

// T-1011 / T-1399: the first title names the tab (System · AI, System · Jobs), like the hydrated one
export async function generateMetadata({searchParams}) {
  return routeMetadata('/system', new URLSearchParams((await searchParams) || {}).toString());
}

export default async function SystemPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'ai') return <SystemAi />;   // T-1403: System › AI (was /ai)
  const view = viewOf(params.view);
  // T-1208: mia/config values are the Orchestrator's config/context answer; the machine role and the Kite redirect URL
  // (T-1068) are this web server's environment
  const [context, machine, kiteRedirect] = await Promise.all([loadConfigContext(), loadMachine(), loadKiteRedirect()]);
  const config = {...context, machine};
  const kiteConfig = {...context, machine, kiteRedirect};
  if (view !== 'overview') return <SystemView view={view} config={config} kiteConfig={kiteConfig} />;   // T-1071
  return <SystemHealth config={config} kiteConfig={kiteConfig} />;   // T-1403 P5: System › Health on the template
}
