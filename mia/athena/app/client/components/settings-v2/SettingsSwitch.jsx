'use client';
// T-397: mounts the current Settings page (default) or Settings v2 (?settings=v2, or the remembered choice). Nothing
// renders (and nothing is fetched) until the choice is known after mount. `initialMode` is for tests only.
// Localhost and the private Tailscale Serve hostname render the same owner settings UI.
import {useEffect, useState} from 'react';
import SettingsV2 from './SettingsV2';
import {pickSettingsMode, settingsQuery} from './switch';

export default function SettingsSwitch({config, Legacy, initialMode = null}) {
  const [mode, setMode] = useState(initialMode);
  useEffect(() => {
    setMode(pickSettingsMode(settingsQuery(window.location.search)));
  }, []);
  if (!mode) return null;
  if (mode === 'v2') return <SettingsV2 config={config} />;
  return (
    <>
      <p style={{margin: '6px 16px 0', fontSize: 12}}>
        <a href="?settings=v2" title="Try the T-397 Settings layout; ?settings=v1 returns here (remembered in this browser)">Try the new Settings layout</a>
      </p>
      {Legacy ? <Legacy kiteRedirect={config?.kiteRedirect || null} /> : null}
    </>
  );
}
