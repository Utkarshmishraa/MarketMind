'use client';

import { useSettingsConfig } from '@/components/settings-v2/config-context';
import SettingsSwitch from '@/components/settings-v2/SettingsSwitch';
import { LegacySettingsPage } from '@/components/settings/LegacySettingsPage';

export default function SettingsPage() {
  const config = useSettingsConfig();
  return <SettingsSwitch config={config} Legacy={LegacySettingsPage} />;
}