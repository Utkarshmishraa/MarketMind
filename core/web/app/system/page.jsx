import {redirect} from 'next/navigation';
import {routeMetadata} from '@/components/shell/nav';
import SystemView from '@/components/system/SystemViews';
import {redirectFor, viewOf} from '@/components/system/system-tabs';
import {loadMachine} from '@/components/system/server-config';
import {loadKiteRedirect} from '@/components/settings/server-config';
import {loadConfigContext} from '@/lib/config-context';

// the first title names the page (System · Kite and accounts, System · Settings), like the hydrated one
export async function generateMetadata({searchParams}) {
  return routeMetadata('/system', new URLSearchParams((await searchParams) || {}).toString());
}

// T-3409: three pages (Health, Kite and accounts, Setup); an old tab address lands on its new page and card, and
// System › AI on the AI page (/ai) (components/system/system-tabs.jsx redirectFor).
export default async function SystemPage({searchParams}) {
  const params = (await searchParams) || {};
  const moved = redirectFor(params);
  if (moved) redirect(moved);
  const view = viewOf(params.view);
  if (view !== 'setup') return <SystemView view={view} />;
  // the Kite card needs the session times (config/context), this machine's role and the Kite redirect URL
  const [context, machine, kiteRedirect] = await Promise.all([loadConfigContext(), loadMachine(), loadKiteRedirect()]);
  return <SystemView view="setup" config={{...context, machine, kiteRedirect}} />;
}
