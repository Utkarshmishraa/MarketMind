import SessionSwitch from '@/components/session-v2/SessionSwitch';
import {loadSessionConfig} from '@/components/session-v2/server-config';

export const metadata = { title: 'Session control · MIA' };

// T-396: the current Session control stays the default; ?session=v2 (or the remembered choice) mounts Session and
// checks v2. The session schedule, holiday calendar and the labelled limits are read from MIA's config files on each
// request (never hard-coded in the page).
export const dynamic = 'force-dynamic';

export default async function SessionPage({searchParams}) {
  const params = (await searchParams) || {};
  const config = await loadSessionConfig();
  return <SessionSwitch query={params.session ?? null} config={config} />;
}
