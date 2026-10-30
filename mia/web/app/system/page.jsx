import SystemHealth from '@/components/system/SystemHealth';
import SystemStatus from '@/components/system/SystemStatus';
import {routeMetadata} from '@/components/shell/nav';
import SystemView, {SystemAi} from '@/components/system/SystemViews';   // T-1655: each tab's code on demand
import {viewOf} from '@/components/system/system-tabs';
import {loadMachine} from '@/components/session/server-config';
import {loadKiteRedirect} from '@/components/settings/server-config';
import {loadConfigContext} from '@/lib/config-context';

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
  // T-2445: System › Health is the plain-word health screen; the per-service cards are System › Services
  if (view === 'services') return <SystemHealth config={config} kiteConfig={kiteConfig} />;
  if (view !== 'overview') return <SystemView view={view} config={config} kiteConfig={kiteConfig} />;   // T-1071
  return <SystemStatus config={config} kiteConfig={kiteConfig} />;
}
