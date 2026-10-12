'use client';
// T-397: the machine configuration that app/settings/layout.jsx reads on the server, handed to the client Settings
// page (current and v2). Null outside the layout (tests, other pages): the redirect URL is NOT CONFIGURED and only a
// loopback or Tailscale Serve hostname is eligible for management controls.
import {createContext, useContext} from 'react';

const SettingsConfigContext = createContext(null);

export function SettingsConfigProvider({config, children}) {
  return <SettingsConfigContext.Provider value={config || null}>{children}</SettingsConfigContext.Provider>;
}

export function useSettingsConfig() {
  return useContext(SettingsConfigContext);
}
