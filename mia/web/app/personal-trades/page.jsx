import PersonalTrades from '@/components/personal/PersonalTrades';
import {loadPtConfig} from '@/components/personal/server-config';
import AfterMount from '@/components/ui/AfterMount';

// Personal trades is the only Trades layout (T-1198: the v1 page and its ?pt= switch are retired; a ?pt=v1 bookmark renders this page).
// T-910: it mounts after hydration behind a stable placeholder. The holiday calendar, plan exit, MIS square-off and entry
// rules are read from MIA's config files on each request (never hard-coded in the page).
export const dynamic = 'force-dynamic';

export default async function PersonalTradesPage() {
  const config = await loadPtConfig();
  return <AfterMount placeholder={<div data-testid="pt-placeholder" aria-busy="true" />}><PersonalTrades config={config} /></AfterMount>;
}
