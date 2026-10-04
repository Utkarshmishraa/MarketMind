'use client';

import { useState, useEffect, useCallback } from 'react';
import PageFrame from '@/components/sections/PageFrame';
import styles from './settings.module.css';
import {
getBrokerAccounts,
addBrokerAccount,
activateBrokerAccount,
updateBrokerAccount,
removeBrokerAccount,
getSettingsView,
syncHoldingsFromMcp,
importHoldingsManual,
getKiteStatus,
getKiteDiagnostics,
connectKiteAccount,
completeKiteWithSavedSecret,
disconnectKite,
} from '@/lib/api-client';

const BROKER_META = {
zerodha: {
label: 'Zerodha',
color: '#387ed1',
bg: 'rgba(56,126,209,0.12)',
defaultMcp: 'https://mcp.kite.trade/sse',
hint: 'Remote SSE endpoint (default: https://mcp.kite.trade/sse)',
},
groww: {
label: 'Groww',
color: '#00d09c',
bg: 'rgba(0,208,156,0.12)',
defaultMcp: 'groww-mcp-server',
hint: 'Groww MCP server name (default: groww-mcp-server)',
},
};

const inputStyle = {
padding: '7px 10px',
borderRadius: 8,
border: '1px solid var(--border)',
background: 'var(--surface-soft)',
color: 'var(--text)',
fontSize: 13,
outline: 'none',
width: '100%',
};

const codeStyle = {
background: 'rgba(255,255,255,0.07)',
padding: '1px 5px',
borderRadius: 4,
fontSize: 12,
};

const DEFAULT_KITE_STATUS = {
connected: false,
tokenExpired: false,
tokenValid: false,
hasCredentials: false,
hasApiKey: false,
hasAccessToken: false,
apiKeyHint: '',
apiKey: '',
};

const DEFAULT_KITE_DIAGNOSTICS = {
connected: false,
checks: [],
message: '',
};

const EMPTY_FORM = {
nickname: '',
broker: 'zerodha',
mcpServer: '',
};

function BrokerBadge({ broker }) {
const meta = BROKER_META[broker] || BROKER_META.zerodha;

return (
<span
style={{
fontSize: 12,
fontWeight: 700,
fontFamily: "'IBM Plex Mono', monospace",
padding: '2px 8px',
borderRadius: 999,
background: meta.bg,
color: meta.color,
border: `1px solid ${meta.color}33`,
textTransform: 'uppercase',
}}
>
{meta.label} </span>
);
}

function AccountCard({
account,
onActivate,
onRemove,
onSync,
onUpdate,
activating,
removing,
syncing,
syncResult,
}) {
const isSyncing = syncing === account.id;

const [editingMcp, setEditingMcp] = useState(false);
const [mcpDraft, setMcpDraft] = useState(account.mcpServer || '');
const [savingMcp, setSavingMcp] = useState(false);

useEffect(() => {
setMcpDraft(account.mcpServer || '');
}, [account.mcpServer]);

const handleSaveMcp = async () => {
const trimmed = mcpDraft.trim();

if (!trimmed || trimmed === account.mcpServer) {
  setEditingMcp(false);
  return;
}

setSavingMcp(true);

try {
  await onUpdate(account.id, {
    mcpServer: trimmed,
  });

  setEditingMcp(false);
} catch (error) {
  console.error('Failed to update MCP server:', error);
} finally {
  setSavingMcp(false);
}


};

const sourceLabel = (source) => {
if (source === 'mcp') return ' via MCP';
if (source === 'kite_api') return ' via Kite API';
return '';
};

return (
<div
style={{
border: account.active
? '1px solid rgba(56,126,209,0.6)'
: '1px solid var(--border)',
borderRadius: 12,
padding: '12px 14px',
background: account.active
? 'rgba(56,126,209,0.07)'
: 'var(--surface)',
display: 'flex',
flexDirection: 'column',
gap: 8,
position: 'relative',
}}
>
{account.active && (
<span
style={{
position: 'absolute',
top: -9,
right: 10,
fontSize: 12,
fontWeight: 700,
background: '#387ed1',
color: '#fff',
padding: '1px 7px',
borderRadius: 999,
fontFamily: "'IBM Plex Mono', monospace",
letterSpacing: '0.05em',
}}
>
ACTIVE </span>
)}


  <div
    style={{
      display: 'flex',
      alignItems: 'center',
      gap: 8,
      flexWrap: 'wrap',
    }}
  >
    <BrokerBadge broker={account.broker} />

    <span
      style={{
        fontSize: 14,
        fontWeight: 600,
        color: 'var(--text)',
      }}
    >
      {account.nickname}
    </span>
  </div>

  <div
    style={{
      display: 'flex',
      alignItems: 'center',
      gap: 5,
      flexWrap: 'wrap',
    }}
  >
    <span
      style={{
        fontSize: 12,
        color: 'var(--muted)',
        fontFamily: "'IBM Plex Mono', monospace",
        flexShrink: 0,
      }}
    >
      MCP
    </span>

    {editingMcp ? (
      <>
        <input
          aria-label="MCP server address"
          value={mcpDraft}
          onChange={(event) => setMcpDraft(event.target.value)}
          style={{
            ...inputStyle,
            fontSize: 12,
            padding: '3px 7px',
            flex: '1 1 160px',
            minWidth: 0,
          }}
          placeholder="https://mcp.kite.trade/sse"
          autoFocus
        />

        <button
          type="button"
          onClick={handleSaveMcp}
          disabled={savingMcp}
          style={{
            fontSize: 12,
            padding: '3px 9px',
            borderRadius: 5,
            border: 'none',
            background: '#18894f',
            color: '#fff',
            cursor: savingMcp ? 'not-allowed' : 'pointer',
            fontWeight: 700,
            flexShrink: 0,
            opacity: savingMcp ? 0.6 : 1,
          }}
        >
          {savingMcp ? '…' : 'Save'}
        </button>

        <button
          type="button"
          aria-label="Cancel MCP server edit"
          title="Cancel MCP server edit"
          onClick={() => {
            setEditingMcp(false);
            setMcpDraft(account.mcpServer || '');
          }}
          style={{
            fontSize: 12,
            padding: '3px 7px',
            borderRadius: 5,
            border: '1px solid var(--border)',
            background: 'transparent',
            color: 'var(--muted)',
            cursor: 'pointer',
            flexShrink: 0,
          }}
        >
          ✕
        </button>
      </>
    ) : (
      <>
        <span
          style={{
            fontSize: 12,
            color: 'var(--muted)',
            fontFamily: "'IBM Plex Mono', monospace",
            wordBreak: 'break-all',
            flex: 1,
            minWidth: 0,
          }}
        >
          {account.mcpServer || 'Not configured'}
        </span>

        <button
          type="button"
          onClick={() => {
            setEditingMcp(true);
            setMcpDraft(account.mcpServer || '');
          }}
          style={{
            fontSize: 12,
            padding: '2px 6px',
            borderRadius: 4,
            border: '1px solid var(--border)',
            background: 'transparent',
            color: 'var(--muted)',
            cursor: 'pointer',
            flexShrink: 0,
          }}
        >
          edit
        </button>
      </>
    )}
  </div>

  {account.addedAt && (
    <div
      style={{
        fontSize: 12,
        color: 'var(--muted)',
      }}
    >
      Added{' '}
      {new Date(account.addedAt).toLocaleDateString('en-IN', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      })}
    </div>
  )}

  {syncResult && syncResult.accountId === account.id && (
    <div
      style={{
        fontSize: 12,
        padding: '5px 8px',
        borderRadius: 6,
        background: syncResult.error
          ? 'rgba(185,59,44,0.12)'
          : 'rgba(24,137,79,0.12)',
        color: syncResult.error ? '#ef9f9f' : '#54d18a',
        border: `1px solid ${
          syncResult.error
            ? 'rgba(185,59,44,0.25)'
            : 'rgba(24,137,79,0.25)'
        }`,
      }}
    >
      {syncResult.error
        ? `⚠ ${syncResult.error}`
        : `✓ ${syncResult.synced || 0} holdings synced from ${
            syncResult.broker || account.broker
          }${sourceLabel(syncResult.source)}`}
    </div>
  )}

  <div
    style={{
      display: 'flex',
      gap: 8,
      marginTop: 2,
      flexWrap: 'wrap',
    }}
  >
    <button
      type="button"
      onClick={() => onSync(account.id)}
      disabled={isSyncing}
      style={{
        fontSize: 12,
        padding: '5px 12px',
        borderRadius: 6,
        cursor: isSyncing ? 'not-allowed' : 'pointer',
        background: 'rgba(24,137,79,0.15)',
        color: '#54d18a',
        border: '1px solid rgba(24,137,79,0.3)',
        fontWeight: 600,
        opacity: isSyncing ? 0.6 : 1,
      }}
    >
      {isSyncing ? '⟳ Syncing…' : '⟳ Sync Holdings'}
    </button>

    {!account.active && (
      <button
        type="button"
        onClick={() => onActivate(account.id)}
        disabled={activating === account.id}
        style={{
          fontSize: 12,
          padding: '5px 12px',
          borderRadius: 6,
          cursor:
            activating === account.id ? 'not-allowed' : 'pointer',
          background: '#387ed1',
          color: '#fff',
          border: 'none',
          fontWeight: 600,
          opacity: activating === account.id ? 0.6 : 1,
        }}
      >
        {activating === account.id
          ? 'Switching…'
          : 'Switch to this'}
      </button>
    )}

    <button
      type="button"
      onClick={() => onRemove(account.id)}
      disabled={removing === account.id}
      style={{
        fontSize: 12,
        padding: '5px 12px',
        borderRadius: 6,
        cursor:
          removing === account.id ? 'not-allowed' : 'pointer',
        background: 'rgba(185,59,44,0.15)',
        color: '#ef9f9f',
        border: '1px solid rgba(185,59,44,0.3)',
        fontWeight: 600,
        opacity: removing === account.id ? 0.6 : 1,
      }}
    >
      {removing === account.id ? 'Removing…' : 'Remove'}
    </button>
  </div>

  <details style={{ marginTop: 2 }}>
    <summary
      style={{
        fontSize: 12,
        color: 'var(--muted)',
        cursor: 'pointer',
      }}
    >
      How to connect MCP ▸
    </summary>

    <div
      style={{
        fontSize: 12,
        color: 'var(--muted)',
        marginTop: 6,
        lineHeight: 1.6,
      }}
    >
      {account.broker === 'zerodha' ? (
        <>
          The official Kite MCP server runs at{' '}
          <code style={codeStyle}>
            https://mcp.kite.trade/sse
          </code>{' '}
          — no local install needed.
          <br />
          Add this to your VS Code{' '}
          <code style={codeStyle}>settings.json</code>:
          <pre
            style={{
              margin: '4px 0',
              padding: '6px 8px',
              background: 'rgba(0,0,0,0.25)',
              borderRadius: 6,
              fontSize: 12,
              overflowX: 'auto',
            }}
          >


{`"mcp": {
  "inputs": [],
  "servers": {
    "kite": {
      "url": "https://mcp.kite.trade/sse"
    }
  }
}`} </pre>
VS Code will prompt you to log in with your Kite
credentials + TOTP when you first use it. <br />
Once authenticated, click{' '} <strong>Sync Holdings</strong> above.
</>
) : (
<>
1. Install & start{' '} <code style={codeStyle}>groww-mcp-server</code> <br />
2. Log in via the MCP client <br />
3. Click <strong>Sync Holdings</strong> above —
Athena will pull your Groww portfolio.
</>
)} </div> </details> </div>
);
}

export default function SettingsPage() {
const [accounts, setAccounts] = useState([]);
const [sysSettings, setSysSettings] = useState([]);
const [loading, setLoading] = useState(true);

const [form, setForm] = useState(EMPTY_FORM);
const [adding, setAdding] = useState(false);
const [activating, setActivating] = useState(null);
const [removing, setRemoving] = useState(null);
const [syncing, setSyncing] = useState(null);
const [syncResult, setSyncResult] = useState(null);
const [formError, setFormError] = useState('');
const [lastUpdated, setLastUpdated] = useState(null);

const [showAdd, setShowAdd] = useState(false);
const [showImport, setShowImport] = useState(false);
const [importText, setImportText] = useState('');
const [importBroker, setImportBroker] = useState('zerodha');
const [importing, setImporting] = useState(false);
const [importResult, setImportResult] = useState(null);

const [kiteStatus, setKiteStatus] = useState(
DEFAULT_KITE_STATUS
);

const [kiteForm, setKiteForm] = useState({
apiKey: '',
apiSecret: '',
requestToken: '',
});

const [kiteConnecting, setKiteConnecting] = useState(false);
const [kiteError, setKiteError] = useState('');
const [kiteSuccess, setKiteSuccess] = useState('');
const [kiteDisconnecting, setKiteDisconnecting] = useState(false);
const [kiteAutoConnecting, setKiteAutoConnecting] = useState(false);

const [kiteDiagnostics, setKiteDiagnostics] = useState(
DEFAULT_KITE_DIAGNOSTICS
);

const [kiteDiagnosticsLoading, setKiteDiagnosticsLoading] =
useState(false);

const isUsedOrExpiredTokenError = useCallback((message) => {
return /token is invalid or has expired|invalid or has expired|request[_\s-]?token/i.test(
String(message || '')
);
}, []);

const refresh = useCallback(async () => {
setLoading(true);


try {
  const [
    accountsResult,
    settingsResult,
    kiteResult,
    diagnosticsResult,
  ] = await Promise.all([
    getBrokerAccounts().catch((error) => {
      console.error(
        '[settings] getBrokerAccounts failed:',
        error
      );
      return [];
    }),

    getSettingsView().catch((error) => {
      console.error(
        '[settings] getSettingsView failed:',
        error
      );
      return { settings: [] };
    }),

    getKiteStatus().catch((error) => {
      console.error(
        '[settings] getKiteStatus failed:',
        error
      );
      return DEFAULT_KITE_STATUS;
    }),

    getKiteDiagnostics().catch((error) => {
      console.error(
        '[settings] getKiteDiagnostics failed:',
        error
      );
      return DEFAULT_KITE_DIAGNOSTICS;
    }),
  ]);

  setAccounts(
    Array.isArray(accountsResult)
      ? accountsResult
      : []
  );

  setSysSettings(
    Array.isArray(settingsResult?.settings)
      ? settingsResult.settings
      : []
  );

  setKiteStatus({
    ...DEFAULT_KITE_STATUS,
    ...(kiteResult || {}),
  });

  setKiteDiagnostics({
    ...DEFAULT_KITE_DIAGNOSTICS,
    ...(diagnosticsResult || {}),
  });

  if (
    kiteResult?.hasApiKey ||
    kiteResult?.tokenExpired
  ) {
    setKiteForm((current) => ({
      ...current,
      apiKey:
        current.apiKey ||
        kiteResult.apiKey ||
        '',
    }));
  }

  setLastUpdated(new Date());
} finally {
  setLoading(false);
}


}, []);

/*

* Restore Kite credentials/request token after OAuth redirect.
*
* These values are intentionally read only on the client.
  */
  useEffect(() => {
  const restoreFromStorage = () => {
  const savedApiKey =
  localStorage.getItem(
  'kite_pending_apiKey'
  ) || '';

  const savedApiSecret =
  localStorage.getItem(
  'kite_pending_apiSecret'
  ) || '';

  const savedRequestToken =
  localStorage.getItem(
  'kite_pending_requestToken'
  ) || '';

  if (
  savedApiKey ||
  savedApiSecret ||
  savedRequestToken
  ) {
  setKiteForm((current) => ({
  apiKey:
  savedApiKey ||
  current.apiKey,

  
   apiSecret:
     savedApiSecret ||
     current.apiSecret,

   requestToken:
     savedRequestToken ||
     current.requestToken,
  

  }));

  localStorage.removeItem(
  'kite_pending_apiKey'
  );

  localStorage.removeItem(
  'kite_pending_apiSecret'
  );

  localStorage.removeItem(
  'kite_pending_requestToken'
  );
  }

  /*

  * Callback page can write the final OAuth result.
    */
    const oauthResult =
    localStorage.getItem(
    'kite_oauth_result'
    );

  if (oauthResult) {
  localStorage.removeItem(
  'kite_oauth_result'
  );

  try {
  const parsed = JSON.parse(
  oauthResult
  );

  
   if (parsed?.ok) {
     setKiteSuccess(
       parsed.message ||
         'Kite connected successfully.'
     );

     setKiteError('');

     refresh();
   } else if (parsed?.message) {
     setKiteError(
       parsed.message
     );
   }
  

  } catch (error) {
  console.error(
  'Invalid kite_oauth_result:',
  error
  );
  }
  }

  /*

  * Also support direct redirect to:
  *
  * /settings?request_token=xxxxx
    */
    const params =
    new URLSearchParams(
    window.location.search
    );

  const tokenFromUrl =
  (
  params.get(
  'request_token'
  ) || ''
  ).trim();

  if (tokenFromUrl) {
  setKiteForm((current) => ({
  ...current,
  requestToken:
  current.requestToken ||
  tokenFromUrl,
  }));

  localStorage.setItem(
  'kite_pending_requestToken',
  tokenFromUrl
  );

  localStorage.setItem(
  'kite_oauth_in_progress',
  '1'
  );
  }
  };


restoreFromStorage();



const handleStorage = (event) => {
  if (
    event.key &&
    event.key.startsWith(
      'kite_pending_'
    )
  ) {
    restoreFromStorage();
  }

  if (
    event.key ===
    'kite_oauth_result'
  ) {
    restoreFromStorage();
  }
};

window.addEventListener(
  'storage',
  handleStorage
);

return () => {
  window.removeEventListener(
    'storage',
    handleStorage
  );
};


}, [refresh]);

/*

* Initial page load.
  */
  useEffect(() => {
  refresh();
  }, [refresh]);

const handleActivate = async (id) => {
setActivating(id);


try {
  await activateBrokerAccount(id);
  await refresh();
} catch (error) {
  console.error(
    'Failed to activate broker account:',
    error
  );
} finally {
  setActivating(null);
}


};

const handleRemove = async (id) => {
if (
!window.confirm(
'Remove this broker account from Athena? This only removes the configuration — your actual broker account is unaffected.'
)
) {
return;
}


setRemoving(id);

try {
  await removeBrokerAccount(id);
  await refresh();
} catch (error) {
  console.error(
    'Failed to remove broker account:',
    error
  );
} finally {
  setRemoving(null);
}


};

const handleSync = async (id) => {
setSyncing(id);
setSyncResult(null);


try {
  const result =
    await syncHoldingsFromMcp(id);

  setSyncResult({
    ...result,
    accountId: id,
  });
} catch (error) {
  setSyncResult({
    accountId: id,
    error:
      error?.message ||
      'Sync failed',
    synced: 0,
  });
} finally {
  setSyncing(null);
}


};

const handleImport = async (event) => {
event.preventDefault();


setImportResult(null);
setImporting(true);

try {
  let parsed;

  try {
    parsed = JSON.parse(
      importText.trim()
    );
  } catch {
    setImportResult({
      error:
        'Invalid JSON — paste a valid JSON array.',
    });

    return;
  }

  const holdings =
    Array.isArray(parsed)
      ? parsed
      : parsed?.holdings ||
        parsed?.data ||
        [];

  if (!Array.isArray(holdings)) {
    setImportResult({
      error:
        'Invalid holdings format. Expected an array or an object containing holdings.',
    });

    return;
  }

  const result =
    await importHoldingsManual(
      holdings,
      importBroker,
      'manual'
    );

  setImportResult(result);
  setImportText('');
  setShowImport(false);
} catch (error) {
  setImportResult({
    error:
      error?.message ||
      'Import failed',
  });
} finally {
  setImporting(false);
}


};

const handleAdd = async (event) => {
event.preventDefault();


if (!form.nickname.trim()) {
  setFormError(
    'Nickname is required'
  );
  return;
}

setFormError('');
setAdding(true);

try {
  const mcpServer =
    form.mcpServer.trim() ||
    BROKER_META[
      form.broker
    ]?.defaultMcp ||
    '';

  await addBrokerAccount({
    nickname:
      form.nickname.trim(),

    broker:
      form.broker,

    mcpServer,
  });

  setForm(EMPTY_FORM);
  setShowAdd(false);

  await refresh();
} catch (error) {
  setFormError(
    error?.message ||
      'Failed to add account'
  );
} finally {
  setAdding(false);
}


};

const handleUpdate = async (
id,
fields
) => {
try {
await updateBrokerAccount(
id,
fields
);


  await refresh();
} catch (error) {
  console.error(
    'Failed to update broker account:',
    error
  );

  throw error;
}


};

/*

* Open Zerodha OAuth login.
  */
  const handleKiteOpenLogin = () => {
  const apiKey =
  kiteForm.apiKey.trim();


const apiSecret =



  kiteForm.apiSecret.trim();

if (!apiKey || !apiSecret) {
  setKiteError(
    'Enter both Kite API Key and API Secret first.'
  );

  return;
}

setKiteError('');
setKiteSuccess('');

/*
 * Persist credentials before redirect.
 * API secret stays local to this browser and is
 * submitted to the backend only after OAuth returns.
 */
localStorage.setItem(
  'kite_pending_apiKey',
  apiKey
);

localStorage.setItem(
  'kite_pending_apiSecret',
  apiSecret
);

localStorage.setItem(
  'kite_oauth_in_progress',
  '1'
);

const url =
  `https://kite.zerodha.com/connect/login?api_key=${encodeURIComponent(
    apiKey
  )}&v=3`;

window.location.assign(url);


};

/*

* Quick reconnect uses the saved API key/secret.
  */
  const handleQuickReconnect = () => {
  const apiKey =
  kiteStatus.apiKey ||
  kiteForm.apiKey.trim();


if (!apiKey) {



  setKiteError(
    'Saved API key not found. Enter it in the form below.'
  );

  return;
}

setKiteError('');
setKiteSuccess('');

localStorage.setItem(
  'kite_oauth_in_progress',
  '1'
);

const url =
  `https://kite.zerodha.com/connect/login?api_key=${encodeURIComponent(
    apiKey
  )}&v=3`;

window.location.assign(url);


};

/*

* Complete connection when API key + secret are available.
  */
  const completeKiteConnection =
  useCallback(
  async ({
  apiKey,
  apiSecret,
  requestToken,
  auto = false,
  }) => {
  setKiteError('');

  if (!auto) {
  setKiteSuccess('');
  }

  if (auto) {
  setKiteAutoConnecting(
  true
  );
  } else {
  setKiteConnecting(true);
  }

  try {
  const result =
  await connectKiteAccount({
  api_key:
  apiKey.trim(),

  
       api_secret:
         apiSecret.trim(),

       request_token:
         requestToken.trim(),
     });

   setKiteSuccess(
     `Connected as ${
       result?.user_name ||
       result?.user_id ||
       'Kite user'
     }. Holdings sync will now use the Kite API directly.`
   );

   setKiteForm({
     apiKey: '',
     apiSecret: '',
     requestToken: '',
   });

   setKiteStatus({
     connected: true,
     tokenExpired: false,
     tokenValid: true,
     hasCredentials: true,
     hasApiKey: true,
     hasAccessToken: true,
     apiKeyHint:
       apiKey.trim().slice(0, 4) +
       '…',
     apiKey:
       apiKey.trim(),
   });

   localStorage.removeItem(
     'kite_pending_apiKey'
   );

   localStorage.removeItem(
     'kite_pending_apiSecret'
   );

   localStorage.removeItem(
     'kite_pending_requestToken'
   );

   localStorage.removeItem(
     'kite_oauth_in_progress'
   );

   await refresh();

   return true;
  

  } catch (error) {
  const message =
  error?.message ||
  'Connection failed. Check your request token — it expires in a few minutes.';

  
   if (
     isUsedOrExpiredTokenError(
       message
     )
   ) {
     try {
       const status =
         await getKiteStatus();

       if (status?.connected) {
         setKiteSuccess(
           'Kite is already connected. A previous attempt likely consumed this request token.'
         );

         setKiteStatus(
           status
         );

         setKiteForm({
           apiKey: '',
           apiSecret: '',
           requestToken: '',
         });

         localStorage.removeItem(
           'kite_pending_requestToken'
         );

         localStorage.removeItem(
           'kite_oauth_in_progress'
         );

         return true;
       }
     } catch (statusError) {
       console.error(
         'Failed to verify Kite status after token error:',
         statusError
       );
     }
   }

   setKiteError(message);

   return false;
  

  } finally {
  if (auto) {
  setKiteAutoConnecting(
  false
  );
  } else {
  setKiteConnecting(
  false
  );
  }
  }
  },
  [
  refresh,
  isUsedOrExpiredTokenError,
  ]
  );

/*

* Complete OAuth using the API secret already stored by
* the backend/browser flow.
  */
  const completeKiteFromSaved =
  useCallback(
  async ({
  requestToken,
  auto = false,
  }) => {
  setKiteError('');

  if (!auto) {
  setKiteSuccess('');
  }

  if (auto) {
  setKiteAutoConnecting(
  true
  );
  } else {
  setKiteConnecting(true);
  }

  try {
  const result =
  await completeKiteWithSavedSecret(
  requestToken.trim()
  );

  
   setKiteSuccess(
     `Connected as ${
       result?.user_name ||
       result?.user_id ||
       'Kite user'
     }. Holdings sync will now use the Kite API directly.`
   );

   setKiteForm({
     apiKey: '',
     apiSecret: '',
     requestToken: '',
   });

   setKiteStatus(
     (current) => ({
       ...current,
       connected: true,
       tokenExpired: false,
       tokenValid: true,
       hasCredentials: true,
       hasApiKey: true,
       hasAccessToken: true,
     })
   );

   localStorage.removeItem(
     'kite_pending_requestToken'
   );

   localStorage.removeItem(
     'kite_pending_apiKey'
   );

   localStorage.removeItem(
     'kite_pending_apiSecret'
   );

   localStorage.removeItem(
     'kite_oauth_in_progress'
   );

   await refresh();

   return true;
  

  } catch (error) {
  const message =
  error?.message ||
  'Connection failed.';

  
   if (
     isUsedOrExpiredTokenError(
       message
     )
   ) {
     try {
       const status =
         await getKiteStatus();

       if (status?.connected) {
         setKiteSuccess(
           'Kite is already connected. A previous attempt likely consumed this request token.'
         );

         setKiteStatus(
           status
         );

         setKiteForm({
           apiKey: '',
           apiSecret: '',
           requestToken: '',
         });

         localStorage.removeItem(
           'kite_pending_requestToken'
         );

         localStorage.removeItem(
           'kite_oauth_in_progress'
         );

         return true;
       }
     } catch (statusError) {
       console.error(
         'Failed to verify Kite status after token error:',
         statusError
       );
     }
   }

   if (!auto) {
     setKiteError(
       message
     );
   }

   return false;
  

  } finally {
  if (auto) {
  setKiteAutoConnecting(
  false
  );
  } else {
  setKiteConnecting(
  false
  );
  }
  }
  },
  [
  refresh,
  isUsedOrExpiredTokenError,
  ]
  );

/*

* Manual Kite connection.
  */
  const handleKiteConnect = async (
  event
  ) => {
  event.preventDefault();


const {



  apiKey,
  apiSecret,
  requestToken,
} = kiteForm;

if (!requestToken.trim()) {
  setKiteError(
    'Request token is required to complete the connection.'
  );

  return;
}

/*
 * First try the saved-secret endpoint.
 */
const savedDone =
  await completeKiteFromSaved({
    requestToken,
    auto: false,
  });

if (savedDone) {
  return;
}

/*
 * Fallback to explicit API credentials.
 */
if (
  !apiKey.trim() ||
  !apiSecret.trim()
) {
  setKiteError(
    'Saved API secret not found. Enter API Key + API Secret once, then retry.'
  );

  return;
}

await completeKiteConnection({
  apiKey,
  apiSecret,
  requestToken,
  auto: false,
});


};

/*

* Single OAuth auto-completion effect.
*
* IMPORTANT:
* * No localStorage access during render.
* * No conditional hook.
* * OAuth marker is removed before making the request.
* * The request is made only once per OAuth attempt.
    */
    useEffect(() => {
    if (
    kiteConnecting ||
    kiteAutoConnecting
    ) {
    return;
    }


/*



 * If already connected and token is valid,
 * there is nothing to auto-complete.
 */
if (
  kiteStatus.connected &&
  !kiteStatus.tokenExpired
) {
  return;
}

const inProgress =
  localStorage.getItem(
    'kite_oauth_in_progress'
  ) === '1';

if (!inProgress) {
  return;
}

const requestToken =
  kiteForm.requestToken?.trim();

if (!requestToken) {
  /*
   * Request token may arrive shortly after
   * the callback page restores localStorage.
   */
  return;
}

/*
 * Consume marker BEFORE API request.
 */
localStorage.removeItem(
  'kite_oauth_in_progress'
);

let cancelled = false;

const completeAfterOAuth =
  async () => {
    if (cancelled) {
      return;
    }

    try {
      const savedDone =
        await completeKiteFromSaved({
          requestToken,
          auto: true,
        });

      if (savedDone) {
        return;
      }

      /*
       * Fallback if saved-secret endpoint
       * isn't available.
       */
      const apiKey =
        kiteForm.apiKey?.trim();

      const apiSecret =
        kiteForm.apiSecret?.trim();

      if (
        apiKey &&
        apiSecret
      ) {
        await completeKiteConnection(
          {
            apiKey,
            apiSecret,
            requestToken,
            auto: true,
          }
        );
      }
    } catch (error) {
      if (!cancelled) {
        console.error(
          'Kite OAuth auto-complete failed:',
          error
        );
      }
    }
  };

completeAfterOAuth();

return () => {
  cancelled = true;
};


}, [
kiteForm.requestToken,
kiteForm.apiKey,
kiteForm.apiSecret,
kiteStatus.connected,
kiteStatus.tokenExpired,
kiteConnecting,
kiteAutoConnecting,
completeKiteFromSaved,
completeKiteConnection,
]);

const handleKiteDisconnect =
async () => {
if (
!window.confirm(
'Remove saved Kite API credentials from Athena?'
)
) {
return;
}


  setKiteDisconnecting(
    true
  );

  try {
    await disconnectKite();

    setKiteStatus(
      DEFAULT_KITE_STATUS
    );

    setKiteForm({
      apiKey: '',
      apiSecret: '',
      requestToken: '',
    });

    setKiteSuccess('');
    setKiteError('');

    localStorage.removeItem(
      'kite_pending_apiKey'
    );

    localStorage.removeItem(
      'kite_pending_apiSecret'
    );

    localStorage.removeItem(
      'kite_pending_requestToken'
    );

    localStorage.removeItem(
      'kite_oauth_in_progress'
    );
  } catch (error) {
    setKiteError(
      `Disconnect failed: ${
        error?.message ||
        'Unknown error'
      }`
    );
  } finally {
    setKiteDisconnecting(
      false
    );
  }
};


const handleRunKiteDiagnostics =
async () => {
setKiteDiagnosticsLoading(
true
);


  try {
    const diagnostics =
      await getKiteDiagnostics();

    setKiteDiagnostics({
      ...DEFAULT_KITE_DIAGNOSTICS,
      ...(diagnostics || {}),
    });
  } catch (error) {
    setKiteDiagnostics({
      connected: false,
      checks: [],
      message:
        error?.message ||
        'Diagnostics unavailable',
    });
  } finally {
    setKiteDiagnosticsLoading(
      false
    );
  }
};


const brokerGroups =
accounts.reduce(
(groups, account) => {
const broker =
account.broker ||
'unknown';


    if (!groups[broker]) {
      groups[broker] = [];
    }

    groups[broker].push(
      account
    );

    return groups;
  },
  {}
);


return ( <PageFrame
   title="Settings"
   lastUpdated={lastUpdated}
   onRefresh={refresh}
 >
<div className={styles.refreshBar}>
  <span>Manage connections, imports and service settings.</span>
  <button type="button" onClick={refresh} disabled={loading} title="Reload broker accounts, connection diagnostics and system settings">
    {loading ? 'Refreshing…' : 'Refresh settings'}
  </button>
</div>
{/* Broker Connections */}
<section className={styles.section}
style={{
marginBottom: 0,
}}
>
<div
style={{
display: 'flex',
alignItems: 'center',
justifyContent:
'space-between',
marginBottom: 12,
gap: 12,
flexWrap: 'wrap',
}}
> <div> <div className="panel-title">
Broker Connections </div>


        <div className="panel-sub">
          Switch between Zerodha
          and Groww accounts via
          MCP. No credentials are
          stored here — only the
          account nickname and MCP
          server name.
        </div>
      </div>

      <button
        type="button"
        onClick={() =>
          setShowAdd(
            (value) => !value
          )
        }
        style={{
          fontSize: 12,
          padding: '7px 16px',
          borderRadius: 8,
          cursor: 'pointer',
          background:
            'rgba(24,137,79,0.15)',
          color: '#54d18a',
          border:
            '1px solid rgba(24,137,79,0.35)',
          fontWeight: 600,
          whiteSpace:
            'nowrap',
        }}
      >
        {showAdd
          ? '✕ Cancel'
          : '+ Add account'}
      </button>
    </div>

    {showAdd && (
      <form
        onSubmit={handleAdd}
        style={{
          border:
            '1px solid rgba(24,137,79,0.3)',
          borderRadius: 12,
          padding: 16,
          background:
            'rgba(24,137,79,0.06)',
          marginBottom: 16,
          display: 'grid',
          gridTemplateColumns:
            'repeat(auto-fit, minmax(min(100%, 180px), 1fr))',
          gap: 12,
        }}
      >
        <div
          style={{
            display: 'flex',
            flexDirection:
              'column',
            gap: 4,
          }}
        >
          <label htmlFor="account-nickname"
            style={{
              fontSize: 12,
              color: 'var(--muted)',
              fontFamily:
                "'IBM Plex Mono', monospace",
            }}
          >
            Nickname *
          </label>

          <input id="account-nickname"
            value={
              form.nickname
            }
            onChange={(event) =>
              setForm(
                (current) => ({
                  ...current,
                  nickname:
                    event.target
                      .value,
                })
              )
            }
            placeholder="e.g. Zerodha Primary"
            style={inputStyle}
            required
          />
        </div>

        <div
          style={{
            display: 'flex',
            flexDirection:
              'column',
            gap: 4,
          }}
        >
          <label htmlFor="account-broker"
            style={{
              fontSize: 12,
              color: 'var(--muted)',
              fontFamily:
                "'IBM Plex Mono', monospace",
            }}
          >
            Broker
          </label>

          <select id="account-broker"
            value={
              form.broker
            }
            onChange={(event) =>
              setForm(
                (current) => ({
                  ...current,
                  broker:
                    event.target
                      .value,
                  mcpServer:
                    '',
                })
              )
            }
            style={inputStyle}
          >
            <option value="zerodha">
              Zerodha (Kite)
            </option>

            <option value="groww">
              Groww
            </option>
          </select>
        </div>

        <div
          style={{
            display: 'flex',
            flexDirection:
              'column',
            gap: 4,
          }}
        >
          <label htmlFor="account-mcp"
            style={{
              fontSize: 12,
              color: 'var(--muted)',
              fontFamily:
                "'IBM Plex Mono', monospace",
            }}
          >
            MCP Server{' '}
            <span
              style={{
                opacity: 0.65,
              }}
            >
              (optional)
            </span>
          </label>

          <input id="account-mcp"
            value={
              form.mcpServer
            }
            onChange={(event) =>
              setForm(
                (current) => ({
                  ...current,
                  mcpServer:
                    event.target
                      .value,
                })
              )
            }
            placeholder={
              BROKER_META[
                form.broker
              ]?.defaultMcp
            }
            style={inputStyle}
          />

          <span
            style={{
              fontSize: 12,
              color: 'var(--muted)',
            }}
          >
            {
              BROKER_META[
                form.broker
              ]?.hint
            }
          </span>
        </div>

        <div
          style={{
            display: 'flex',
            flexDirection:
              'column',
            justifyContent:
              'flex-end',
            gap: 6,
          }}
        >
          {formError && (
            <span
              style={{
                fontSize: 12,
                color: '#ef9f9f',
              }}
            >
              {formError}
            </span>
          )}

          <button
            type="submit"
            disabled={adding}
            style={{
              padding:
                '8px 16px',
              borderRadius: 8,
              cursor: adding
                ? 'not-allowed'
                : 'pointer',
              background:
                '#18894f',
              color: '#fff',
              border: 'none',
              fontWeight: 700,
              opacity: adding
                ? 0.6
                : 1,
              fontSize: 13,
            }}
          >
            {adding
              ? 'Adding…'
              : 'Add account'}
          </button>
        </div>
      </form>
    )}

    {loading ? (
      <div
        style={{
          color: 'var(--muted)',
          fontSize: 13,
          padding:
            '20px 0',
        }}
      >
        Loading accounts…
      </div>
    ) : accounts.length ===
      0 ? (
      <div
        style={{
          border:
            '1px dashed var(--border)',
          borderRadius: 12,
          padding:
            '28px 20px',
          textAlign: 'center',
          color: 'var(--muted)',
        }}
      >
        <div
          style={{
            fontSize: 28,
            marginBottom: 8,
          }}
        >
          🔗
        </div>

        <div
          style={{
            fontSize: 14,
            fontWeight: 600,
            marginBottom: 4,
            color: 'var(--muted)',
          }}
        >
          No broker accounts
          connected
        </div>

        <div
          style={{
            fontSize: 12,
          }}
        >
          Click "+ Add account"
          to connect your
          Zerodha or Groww
          account via MCP.
        </div>
      </div>
    ) : (
      <div
        style={{
          display: 'flex',
          flexDirection:
            'column',
          gap: 20,
        }}
      >
        {Object.entries(
          brokerGroups
        ).map(
          ([broker, brokerAccounts]) => (
            <div
              key={broker}
            >
              <div
                style={{
                  marginBottom: 8,
                }}
              >
                <BrokerBadge
                  broker={
                    broker
                  }
                />
              </div>

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns:
                    'repeat(auto-fill, minmax(min(100%, 280px), 1fr))',
                  gap: 10,
                }}
              >
                {brokerAccounts.map(
                  (account) => (
                    <AccountCard
                      key={
                        account.id
                      }
                      account={
                        account
                      }
                      onActivate={
                        handleActivate
                      }
                      onRemove={
                        handleRemove
                      }
                      onSync={
                        handleSync
                      }
                      onUpdate={
                        handleUpdate
                      }
                      activating={
                        activating
                      }
                      removing={
                        removing
                      }
                      syncing={
                        syncing
                      }
                      syncResult={
                        syncResult
                      }
                    />
                  )
                )}
              </div>
            </div>
          )
        )}
      </div>
    )}
  </section>

  {/* Zerodha Direct API */}
  <section className={styles.section}
    style={{
      marginBottom: 0,
      border:
        '1px solid var(--border)',
      borderRadius: 12,
      overflow: 'hidden',
    }}
  >
    <div
      style={{
        padding:
          '12px 16px',
        background:
          'var(--surface)',
        borderBottom:
          '1px solid var(--border)',
        display: 'flex',
        alignItems:
          'center',
        justifyContent:
          'space-between',
        flexWrap: 'wrap',
        gap: 8,
      }}
    >
      <div>
        <div
          className="panel-title"
          style={{
            marginBottom: 2,
            display: 'flex',
            alignItems:
              'center',
            gap: 8,
            flexWrap:
              'wrap',
          }}
        >
          Zerodha API Connection

          {kiteStatus.connected && (
            <span
              style={{
                fontSize: 12,
                fontWeight: 700,
                background:
                  'rgba(24,137,79,0.2)',
                color:
                  '#54d18a',
                border:
                  '1px solid rgba(24,137,79,0.35)',
                padding:
                  '1px 8px',
                borderRadius:
                  999,
                fontFamily:
                  "'IBM Plex Mono', monospace",
              }}
            >
              CONNECTED ·{' '}
              {
                kiteStatus.apiKeyHint
              }
            </span>
          )}

          {kiteStatus.tokenExpired &&
            !kiteStatus.connected && (
              <span
                style={{
                  fontSize: 12,
                  fontWeight: 700,
                  background:
                    'rgba(220,160,0,0.15)',
                  color:
                    '#f5c842',
                  border:
                    '1px solid rgba(220,160,0,0.35)',
                  padding:
                    '1px 8px',
                  borderRadius:
                    999,
                  fontFamily:
                    "'IBM Plex Mono', monospace",
                }}
              >
                TOKEN EXPIRED ·{' '}
                {
                  kiteStatus.apiKeyHint
                }
              </span>
            )}

          {!kiteStatus.connected &&
            !kiteStatus.tokenExpired && (
              <span
                style={{
                  fontSize: 12,
                  fontWeight: 700,
                  background:
                    'rgba(185,59,44,0.12)',
                  color:
                    '#ef9f9f',
                  border:
                    '1px solid rgba(185,59,44,0.25)',
                  padding:
                    '1px 8px',
                  borderRadius:
                    999,
                  fontFamily:
                    "'IBM Plex Mono', monospace",
                }}
              >
                NOT CONNECTED
              </span>
            )}
        </div>

        <div className="panel-sub">
          Connect directly via
          Kite API — no MCP
          server required. Once
          connected, Holdings
          Sync will use the Kite
          API as a fallback when
          MCP is unavailable.
        </div>

        {kiteStatus.connected && (
          <div
            className="panel-sub"
            style={{
              marginTop: 4,
            }}
          >
            Token is valid. Kite
            tokens expire daily at
            midnight IST — use
            Quick Reconnect
            tomorrow.
          </div>
        )}

        {kiteStatus.tokenExpired && (
          <div
            className="panel-sub"
            style={{
              marginTop: 4,
              color: '#f5c842',
            }}
          >
            ⚠ Your access token
            has expired. Click{' '}
            <strong>
              Quick Reconnect
            </strong>{' '}
            to refresh it.
          </div>
        )}
      </div>

      <div
        style={{
          display: 'flex',
          gap: 8,
          flexShrink: 0,
          flexWrap: 'wrap',
        }}
      >
        {kiteStatus.tokenExpired && (
          <button
            type="button"
            onClick={
              handleQuickReconnect
            }
            style={{
              fontSize: 12,
              padding:
                '7px 16px',
              borderRadius: 8,
              cursor:
                'pointer',
              background:
                '#d4920a',
              color: '#fff',
              border: 'none',
              fontWeight: 700,
              whiteSpace:
                'nowrap',
            }}
          >
            ⚡ Quick Reconnect
          </button>
        )}

        {(kiteStatus.connected ||
          kiteStatus.tokenExpired) && (
          <button
            type="button"
            onClick={
              handleKiteDisconnect
            }
            disabled={
              kiteDisconnecting
            }
            style={{
              fontSize: 12,
              padding:
                '5px 12px',
              borderRadius: 6,
              cursor:
                kiteDisconnecting
                  ? 'not-allowed'
                  : 'pointer',
              background:
                'rgba(185,59,44,0.12)',
              color:
                '#ef9f9f',
              border:
                '1px solid rgba(185,59,44,0.25)',
              fontWeight: 600,
              opacity:
                kiteDisconnecting
                  ? 0.6
                  : 1,
            }}
          >
            {kiteDisconnecting
              ? 'Removing…'
              : 'Disconnect'}
          </button>
        )}
      </div>
    </div>

    <div
      style={{
        padding: 16,
        background:
          'rgba(56,126,209,0.04)',
      }}
    >
      {kiteSuccess && (
        <div
          style={{
            marginBottom: 12,
            fontSize: 12,
            padding:
              '8px 12px',
            borderRadius: 8,
            background:
              'rgba(24,137,79,0.12)',
            color:
              '#54d18a',
            border:
              '1px solid rgba(24,137,79,0.25)',
          }}
        >
          ✓ {kiteSuccess}
        </div>
      )}

      <div
        style={{
          fontSize: 12,
          color: 'var(--muted)',
          marginBottom: 14,
          lineHeight: 1.7,
          padding:
            '10px 12px',
          background:
            'rgba(255,255,255,0.03)',
          borderRadius: 8,
          border:
            '1px solid rgba(255,255,255,0.07)',
        }}
      >
        <strong
          style={{
            color: 'var(--text)',
          }}
        >
          How to connect
          Zerodha:
        </strong>

        <ol
          style={{
            margin:
              '6px 0 0 16px',
            padding: 0,
          }}
        >
          <li>
            Get a{' '}
            <strong
              style={{
                color:
                  'var(--text)',
              }}
            >
              Kite API Key
            </strong>{' '}
            and{' '}
            <strong
              style={{
                color:
                  'var(--text)',
              }}
            >
              API Secret
            </strong>{' '}
            from{' '}
            <a
              href="https://developers.kite.trade/apps"
              target="_blank"
              rel="noopener noreferrer"
              style={{
                color:
                  '#387ed1',
              }}
            >
              developers.kite.trade/apps
            </a>
            . Set the redirect
            URL to{' '}
            <code
              style={
                codeStyle
              }
            >
              http://localhost:3000/kite-callback
            </code>
            .
          </li>

          <li>
            Enter your API Key
            + Secret below and
            click{' '}
            <strong
              style={{
                color:
                  'var(--text)',
              }}
            >
              Open Kite Login
            </strong>
            .
          </li>

          <li>
            After login, Kite
            redirects back to
            Athena and the
            connection is
            completed
            automatically.
          </li>
        </ol>
      </div>

      <form
        onSubmit={
          handleKiteConnect
        }
        style={{
          display: 'flex',
          flexDirection:
            'column',
          gap: 12,
        }}
      >
        <div
          style={{
            display: 'flex',
            gap: 10,
            alignItems:
              'flex-end',
            flexWrap:
              'wrap',
          }}
        >
          <div
            style={{
              flex:
                '1 1 200px',
              display: 'flex',
              flexDirection:
                'column',
              gap: 4,
            }}
          >
            <label htmlFor="kite-api-key"
              style={{
                fontSize: 12,
                color:
                  'var(--muted)',
                fontFamily:
                  "'IBM Plex Mono', monospace",
              }}
            >
              Kite API Key{' '}
              <span
                style={{
                  color:
                    'var(--muted)',
                }}
              >
                (from
                developers.kite.trade)
              </span>
            </label>

            <input id="kite-api-key"
              type="text"
              value={
                kiteForm.apiKey
              }
              onChange={(
                event
              ) =>
                setKiteForm(
                  (current) => ({
                    ...current,
                    apiKey:
                      event
                        .target
                        .value,
                  })
                )
              }
              placeholder="e.g. abcd1234efgh5678"
              style={
                inputStyle
              }
              autoComplete="off"
            />
          </div>

          <button
            type="button"
            onClick={
              handleKiteOpenLogin
            }
            style={{
              padding:
                '8px 16px',
              borderRadius: 8,
              cursor:
                'pointer',
              whiteSpace:
                'nowrap',
              background:
                '#387ed1',
              color: '#fff',
              border: 'none',
              fontWeight: 700,
              fontSize: 12,
              flexShrink: 0,
            }}
          >
            Open Kite Login
          </button>
        </div>

        <div
          style={{
            fontSize: 12,
            color: 'var(--muted)',
            paddingLeft: 2,
          }}
        >
          ↑ This tab opens Kite
          login. After login, Kite
          redirects back and Athena
          completes the connection.
        </div>

        <div
          style={{
            display: 'grid',
            gridTemplateColumns:
              'repeat(auto-fit, minmax(min(100%, 200px), 1fr))',
            gap: 10,
          }}
        >
          <div
            style={{
              display: 'flex',
              flexDirection:
                'column',
              gap: 4,
            }}
          >
            <label htmlFor="kite-api-secret"
              style={{
                fontSize: 12,
                color:
                  'var(--muted)',
                fontFamily:
                  "'IBM Plex Mono', monospace",
              }}
            >
              API Secret
            </label>

            <input id="kite-api-secret"
              type="password"
              value={
                kiteForm.apiSecret
              }
              onChange={(
                event
              ) =>
                setKiteForm(
                  (current) => ({
                    ...current,
                    apiSecret:
                      event
                        .target
                        .value,
                  })
                )
              }
              placeholder="Your Kite API secret"
              style={
                inputStyle
              }
              autoComplete="current-password"
            />
          </div>

          <div
            style={{
              display: 'flex',
              flexDirection:
                'column',
              gap: 4,
            }}
          >
            <label htmlFor="kite-request-token"
              style={{
                fontSize: 12,
                color:
                  'var(--muted)',
                fontFamily:
                  "'IBM Plex Mono', monospace",
              }}
            >
              Request Token{' '}
              <span
                style={{
                  color:
                    'var(--muted)',
                }}
              >
                (from callback URL)
              </span>
            </label>

            <input id="kite-request-token"
              type="text"
              value={
                kiteForm.requestToken
              }
              onChange={(
                event
              ) =>
                setKiteForm(
                  (current) => ({
                    ...current,
                    requestToken:
                      event
                        .target
                        .value,
                  })
                )
              }
              placeholder="Paste request_token here"
              style={
                inputStyle
              }
              autoComplete="off"
            />
          </div>
        </div>

        {kiteError && (
          <div
            style={{
              fontSize: 12,
              padding:
                '8px 10px',
              borderRadius: 8,
              background:
                'rgba(185,59,44,0.12)',
              color:
                '#ef9f9f',
              border:
                '1px solid rgba(185,59,44,0.25)',
            }}
          >
            ⚠ {kiteError}
          </div>
        )}

        <div
          style={{
            border:
              '1px solid rgba(255,255,255,0.08)',
            borderRadius: 10,
            padding:
              '10px 12px',
            background:
              'rgba(0,0,0,0.16)',
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems:
                'center',
              justifyContent:
                'space-between',
              gap: 10,
              marginBottom: 8,
              flexWrap:
                'wrap',
            }}
          >
            <strong
              style={{
                fontSize: 12,
                color:
                  'var(--text)',
              }}
            >
              Kite Permission
              Diagnostics
            </strong>

            <button
              type="button"
              onClick={
                handleRunKiteDiagnostics
              }
              disabled={
                kiteDiagnosticsLoading
              }
              style={{
                fontSize: 12,
                padding:
                  '5px 10px',
                borderRadius: 6,
                cursor:
                  kiteDiagnosticsLoading
                    ? 'not-allowed'
                    : 'pointer',
                background:
                  'rgba(56,126,209,0.2)',
                color:
                  '#8fc3ff',
                border:
                  '1px solid rgba(56,126,209,0.35)',
                fontWeight: 600,
                opacity:
                  kiteDiagnosticsLoading
                    ? 0.6
                    : 1,
              }}
            >
              {kiteDiagnosticsLoading
                ? 'Checking…'
                : 'Run Checks'}
            </button>
          </div>

          <div
            style={{
              fontSize: 12,
              color: 'var(--muted)',
              marginBottom:
                kiteDiagnostics
                  ?.checks
                  ?.length
                  ? 8
                  : 0,
            }}
          >
            {kiteDiagnostics?.message ||
              'Runs profile, margins, quote, LTP and historical probes with the current Kite credentials.'}
          </div>

          {Array.isArray(
            kiteDiagnostics?.checks
          ) &&
            kiteDiagnostics
              .checks
              .length > 0 && (
              <div
                style={{
                  display:
                    'grid',
                  gap: 6,
                }}
              >
                {kiteDiagnostics.checks.map(
                  (check) => (
                    <div
                      key={
                        check.name
                      }
                      style={{
                        fontSize: 12,
                        color:
                          'var(--text)',
                        display:
                          'flex',
                        alignItems:
                          'center',
                        gap: 8,
                        flexWrap:
                          'wrap',
                      }}
                    >
                      <span
                        style={{
                          fontFamily:
                            "'IBM Plex Mono', monospace",
                          minWidth: 74,
                        }}
                      >
                        {
                          check.name
                        }
                      </span>

                      <span
                        style={{
                          color:
                            check.ok
                              ? '#54d18a'
                              : '#ef9f9f',
                          fontWeight: 700,
                        }}
                      >
                        {check.ok
                          ? 'PASS'
                          : 'FAIL'}
                      </span>

                      <span
                        style={{
                          color:
                            'var(--muted)',
                        }}
                      >
                        HTTP{' '}
                        {check.httpStatus ||
                          '-'}
                      </span>

                      {!check.ok &&
                        check.message && (
                          <span
                            style={{
                              color:
                                '#efb4b4',
                            }}
                          >
                            {
                              check.message
                            }
                          </span>
                        )}
                    </div>
                  )
                )}
              </div>
            )}
        </div>

        <div>
          <button
            type="submit"
            disabled={
              kiteConnecting ||
              kiteAutoConnecting
            }
            style={{
              padding:
                '9px 20px',
              borderRadius: 8,
              border: 'none',
              fontWeight: 700,
              cursor:
                kiteConnecting ||
                kiteAutoConnecting
                  ? 'not-allowed'
                  : 'pointer',
              background:
                '#18894f',
              color: '#fff',
              opacity:
                kiteConnecting ||
                kiteAutoConnecting
                  ? 0.6
                  : 1,
              fontSize: 13,
            }}
          >
            {kiteConnecting
              ? 'Connecting…'
              : 'Complete Connection'}
          </button>

          <span
            style={{
              fontSize: 12,
              color: 'var(--muted)',
              marginLeft: 10,
            }}
          >
            {kiteAutoConnecting
              ? 'Completing automatically…'
              : 'Request tokens expire in minutes — paste and click promptly.'}
          </span>
        </div>
      </form>

      <div
        style={{
          marginTop: 16,
          padding:
            '10px 12px',
          borderRadius: 8,
          background:
            'rgba(0,208,156,0.05)',
          border:
            '1px solid rgba(0,208,156,0.15)',
          fontSize: 12,
          color: 'var(--muted)',
          lineHeight: 1.6,
        }}
      >
        <strong
          style={{
            color: '#00d09c',
          }}
        >
          Groww:
        </strong>{' '}
        Groww does not offer a
        public API for direct
        access. Use the{' '}
        <strong
          style={{
            color: 'var(--text)',
          }}
        >
          groww-mcp-server
        </strong>{' '}
        with the MCP accounts
        above to sync Groww
        holdings.
      </div>
    </div>
  </section>

  {/* Manual Holdings Import */}
  <section className={styles.section}
    style={{
      marginBottom: 0,
      border:
        '1px solid var(--border)',
      borderRadius: 12,
      overflow: 'hidden',
    }}
  >
    <button
      type="button"
      aria-expanded={showImport}
      aria-controls="manual-holdings-import"
      onClick={() =>
        setShowImport(
          (value) => !value
        )
      }
      style={{
        width: '100%',
        padding:
          '12px 16px',
        background:
          'var(--surface)',
        border: 'none',
        cursor: 'pointer',
        display: 'flex',
        alignItems:
          'center',
        justifyContent:
          'space-between',
        gap: 12,
      }}
    >
      <div
        style={{
          textAlign: 'left',
        }}
      >
        <div
          className="panel-title"
          style={{
            marginBottom: 2,
          }}
        >
          Manual Holdings
          Import
        </div>

        <div className="panel-sub">
          MCP not running? Paste
          your holdings JSON
          directly to use Athena
          right now.
        </div>
      </div>

      <span
        style={{
          fontSize: 18,
          color: 'var(--muted)',
        }}
      >
        {showImport
          ? '▲'
          : '▼'}
      </span>
    </button>

    {showImport && (
      <div id="manual-holdings-import"
        style={{
          padding:
            '0 16px 16px',
          borderTop:
            '1px solid var(--border)',
        }}
      >
        <div
          style={{
            fontSize: 12,
            color: 'var(--muted)',
            margin:
              '12px 0 8px',
            lineHeight: 1.7,
          }}
        >
          Paste a JSON array
          of holdings.

          <br />

          <strong
            style={{
              color:
                'var(--text)',
            }}
          >
            Kite CSV export
            converted to JSON:
          </strong>{' '}
          <code
            style={codeStyle}
          >
            [
            {'{'}
            "tradingsymbol":"INFY",
            "quantity":10,
            "average_price":1500,
            "last_price":1620,
            "pnl":1200
            {'}'}
            ]
          </code>

          <br />

          <strong
            style={{
              color:
                'var(--text)',
            }}
          >
            Simple format:
          </strong>{' '}
          <code
            style={codeStyle}
          >
            [
            {'{'}
            "symbol":"INFY",
            "quantity":10,
            "avgPrice":1500,
            "ltp":1620
            {'}'}
            ]
          </code>

          <br />

          <strong
            style={{
              color:
                'var(--text)',
            }}
          >
            Or wrap in an
            object:
          </strong>{' '}
          <code
            style={codeStyle}
          >
            {'{"holdings":[...]}'}
          </code>
        </div>

        <form
          onSubmit={
            handleImport
          }
          style={{
            display: 'flex',
            flexDirection:
              'column',
            gap: 10,
          }}
        >
          <div
            style={{
              display: 'flex',
              gap: 10,
              alignItems:
                'center',
            }}
          >
            <label htmlFor="import-broker"
              style={{
                fontSize: 12,
                color:
                  'var(--muted)',
                fontFamily:
                  "'IBM Plex Mono', monospace",
                whiteSpace:
                  'nowrap',
              }}
            >
              Broker
            </label>

            <select id="import-broker"
              value={
                importBroker
              }
              onChange={(
                event
              ) =>
                setImportBroker(
                  event.target
                    .value
                )
              }
              style={{
                ...inputStyle,
                width: 'auto',
              }}
            >
              <option value="zerodha">
                Zerodha
              </option>

              <option value="groww">
                Groww
              </option>
            </select>
          </div>

          <textarea
            aria-label="Holdings JSON"
            value={importText}
            onChange={(
              event
            ) =>
              setImportText(
                event.target
                  .value
              )
            }
            placeholder={`[


{"symbol": "INFY", "quantity": 10, "avgPrice": 1500, "ltp": 1620},
{"symbol": "TCS", "quantity": 5, "avgPrice": 3400, "ltp": 3550}
]`}
rows={8}
style={{
...inputStyle,
fontFamily:
"'IBM Plex Mono', monospace",
fontSize: 12,
resize: 'vertical',
lineHeight: 1.5,
}}
required
/>


          {importResult && (
            <div
              style={{
                fontSize: 12,
                padding:
                  '8px 10px',
                borderRadius: 8,
                background:
                  importResult.error
                    ? 'rgba(185,59,44,0.12)'
                    : 'rgba(24,137,79,0.12)',
                color:
                  importResult.error
                    ? '#ef9f9f'
                    : '#54d18a',
                border: `1px solid ${
                  importResult.error
                    ? 'rgba(185,59,44,0.3)'
                    : 'rgba(24,137,79,0.3)'
                }`,
              }}
            >
              {importResult.error
                ? `⚠ ${importResult.error}`
                : `✓ ${
                    importResult.imported ||
                    0
                  } holdings saved (${(
                    importResult.symbols ||
                    []
                  )
                    .slice(0, 5)
                    .join(', ')}${
                    (
                      importResult.symbols ||
                      []
                    ).length > 5
                      ? '…'
                      : ''
                  }). Reload the Holdings page.`}
            </div>
          )}

          <div
            style={{
              display: 'flex',
              gap: 8,
            }}
          >
            <button
              type="submit"
              disabled={
                importing ||
                !importText.trim()
              }
              style={{
                padding:
                  '8px 18px',
                borderRadius: 8,
                border: 'none',
                fontWeight: 700,
                cursor:
                  importing
                    ? 'not-allowed'
                    : 'pointer',
                background:
                  '#18894f',
                color: '#fff',
                opacity:
                  importing
                    ? 0.6
                    : 1,
                fontSize: 13,
              }}
            >
              {importing
                ? 'Saving…'
                : 'Save as my holdings'}
            </button>

            <button
              type="button"
              onClick={() => {
                setShowImport(
                  false
                );
                setImportText(
                  ''
                );
                setImportResult(
                  null
                );
              }}
              style={{
                padding:
                  '8px 14px',
                borderRadius: 8,
                border:
                  '1px solid var(--border)',
                background:
                  'transparent',
                color:
                  'var(--muted)',
                cursor:
                  'pointer',
                fontSize: 12,
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      </div>
    )}
  </section>

  {/* Mutual Funds */}
  <section className={styles.section}
    style={{
      marginBottom: 0,
      border:
        '1px solid rgba(84,209,138,0.2)',
      borderRadius: 12,
      padding:
        '12px 16px',
      background:
        'rgba(84,209,138,0.05)',
    }}
  >
    <div
      className="panel-title"
      style={{
        marginBottom: 4,
      }}
    >
      Mutual Funds in
      Portfolio Analysis
    </div>

    <div className="panel-sub">
      Athena automatically
      includes mutual fund
      holdings in portfolio
      analysis. Place a file
      at{' '}
      <code
        style={codeStyle}
      >
        data/zerodha/mutual_funds_snapshot.json
      </code>{' '}
      with structure{' '}
      <code
        style={codeStyle}
      >
        {'{"mutual_funds": [{symbol, fundName, units, navPrice, currentValue, pnl, category}]}'}
      </code>
      , or embed a{' '}
      <code
        style={codeStyle}
      >
        mutual_funds
      </code>{' '}
      key in your{' '}
      <code
        style={codeStyle}
      >
        holdings_snapshot.json
      </code>
      . Both Zerodha and Groww
      fund snapshots are
      supported.
    </div>
  </section>

  {/* System Status */}
  {sysSettings.length >
    0 && (
    <section className={`table-panel ${styles.section}`}>
      <div
        className="panel-title"
        style={{
          marginBottom: 8,
        }}
      >
        System Status
      </div>

      <table className="data-table">
        <thead>
          <tr>
            <th>
              Setting
            </th>
            <th>
              Current Value
            </th>
          </tr>
        </thead>

        <tbody>
          {sysSettings.map(
            (row) => (
              <tr
                key={row.key}
              >
                <td>
                  {row.key}
                </td>

                <td
                  style={{
                    fontFamily:
                      "'IBM Plex Mono', monospace",
                    fontSize: 12,
                  }}
                >
                  {String(
                    row.value ??
                      ''
                  )}
                </td>
              </tr>
            )
          )}
        </tbody>
      </table>
    </section>
  )}
</PageFrame>
);
}