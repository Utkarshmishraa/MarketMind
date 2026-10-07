'use client';
// T-397: the machine configuration that app/settings/layout.jsx reads on the server, handed to the client Settings
// page (current and v2). Null outside the layout (tests, other pages): every consumer then treats the viewer as the
// phone (read-only) and the redirect URL as NOT CONFIGURED.
import {createContext, useContext} from 'react';

const SettingsConfigContext = createContext(null);

export function SettingsConfigProvider({config, children}) {
  return <SettingsConfigContext.Provider value={config || null}>{children}</SettingsConfigContext.Provider>;
}

export function useSettingsConfig() {
  return useContext(SettingsConfigContext);
}
