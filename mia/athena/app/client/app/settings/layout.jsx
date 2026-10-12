import {headers} from 'next/headers';
import {SettingsConfigProvider} from '@/components/settings-v2/config-context';
import {loadSettingsConfig} from '@/components/settings-v2/server-config';

// T-397: Settings reads this machine's configuration on each request (the Kite redirect URL, machine role and session schedule).
export const dynamic = 'force-dynamic';

export default async function SettingsLayout({children}) {
  const config = await loadSettingsConfig({headers: headers()});
  return <SettingsConfigProvider config={config}>{children}</SettingsConfigProvider>;
}
