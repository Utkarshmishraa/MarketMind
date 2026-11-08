import {redirect} from 'next/navigation';
import {routeMetadata} from '@/components/shell/nav';
import SystemView, {SystemAi} from '@/components/system/SystemViews';
import {redirectFor, viewOf} from '@/components/system/system-tabs';
import {loadMachine} from '@/components/system/server-config';
import {loadKiteRedirect} from '@/components/settings/server-config';
import {loadConfigContext} from '@/lib/config-context';

// the first title names the tab (System · Jobs, System · Kite and accounts), like the hydrated one
export async function generateMetadata({searchParams}) {
  return routeMetadata('/system', new URLSearchParams((await searchParams) || {}).toString());
}

export default async function SystemPage({searchParams}) {
  const params = (await searchParams) || {};
  const moved = redirectFor(params);   // an old view id lands on its new tab
  if (moved) redirect(moved);
  if (params.tab === 'ai') return <SystemAi />;
  const view = viewOf(params.view);
  if (view !== 'kite') return <SystemView view={view} />;
  // the Kite card needs the session times (config/context), this machine's role and the Kite redirect URL
  const [context, machine, kiteRedirect] = await Promise.all([loadConfigContext(), loadMachine(), loadKiteRedirect()]);
  return <SystemView view="kite" config={{...context, machine, kiteRedirect}} />;
}
