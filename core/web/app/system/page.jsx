import {redirect} from 'next/navigation';
import SystemHealth from '@/components/system/SystemHealth';
import SystemStatus from '@/components/system/SystemStatus';
import {routeMetadata} from '@/components/shell/nav';
import SystemView, {SystemAi} from '@/components/system/SystemViews';   // T-1655: each tab's code on demand
import {redirectFor, viewOf} from '@/components/system/system-tabs';
import {loadMachine} from '@/components/system/server-config';
import {loadKiteRedirect} from '@/components/settings/server-config';
import {loadConfigContext} from '@/lib/config-context';

// T-1011 / T-1399: the first title names the tab (System · AI, System · Kite and accounts), like the hydrated one
export async function generateMetadata({searchParams}) {
  return routeMetadata('/system', new URLSearchParams((await searchParams) || {}).toString());
}

export default async function SystemPage({searchParams}) {
  const params = (await searchParams) || {};
  // T-2507: an old view id (settings, accounts, jobs) lands on its new tab
  const moved = redirectFor(params);
  if (moved) redirect(moved);
  if (params.tab === 'ai') return <SystemAi />;   // T-1403: System › AI (was /ai)
  const view = viewOf(params.view);
  // T-2507 (design 4): System › Services and jobs is one tab; its cards read their own data
  if (view === 'services') return <SystemHealth />;
  // T-2509 W: System › Health reads the server's readiness answer on the board; it needs no config of its own
  if (view === 'overview') return <SystemStatus />;
  // T-1208: core/config values are the Orchestrator's config/context answer; the machine role and the Kite redirect URL
  // (T-1068) are this web server's environment
  const [context, machine, kiteRedirect] = await Promise.all([loadConfigContext(), loadMachine(), loadKiteRedirect()]);
  const config = {...context, machine};
  return <SystemView view={view} config={config} kiteConfig={{...config, kiteRedirect}} />;   // T-1071
}
