import PersonalTradesSwitch from '@/components/personal-v2/PersonalTradesSwitch';
import {loadPtConfig} from '@/components/personal-v2/server-config';

export const metadata = { title: 'Personal trades · MIA' };

// T-391: the current Personal trades page stays the default; ?pt=v2 (or the remembered choice) mounts Personal trades
// v2. The holiday calendar, plan exit, MIS square-off and entry rules are read from MIA's config files on each request
// (never hard-coded in the page).
export const dynamic = 'force-dynamic';

export default async function PersonalTradesPage({searchParams}) {
  const params = (await searchParams) || {};
  const config = await loadPtConfig();
  return <PersonalTradesSwitch query={params.pt ?? null} config={config} />;
}
