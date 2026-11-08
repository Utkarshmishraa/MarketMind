'use client';
// One broker account: broker, nickname, its MCP server (editable), when it was added, the last sync's result, and the
// owner's actions (Sync holdings, Switch to this, Remove). How to connect its MCP server is behind a fold.
// Reads holdings through the account's MCP server only when the owner presses Sync; places, modifies or cancels no order.
import {useEffect, useState} from 'react';
import {addedText, brokerMeta, syncWords} from './broker-meta';
import styles from './Accounts.module.css';

export function BrokerBadge({broker}) {
  return <span className={styles.badge}>{brokerMeta(broker).label}</span>;
}

function McpServer({account, onUpdate}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(account.mcpServer || '');
  const [saving, setSaving] = useState(false);
  useEffect(() => { setDraft(account.mcpServer || ''); }, [account.mcpServer]);
  const save = async () => {
    const trimmed = draft.trim();
    if (!trimmed || trimmed === account.mcpServer) { setEditing(false); return; }
    setSaving(true);
    try { await onUpdate(account.id, {mcpServer: trimmed}); setEditing(false); } catch { /* the card shows the error */ } finally { setSaving(false); }
  };
  if (!editing) {
    return <div className={styles.row}><span className={styles.muted}>MCP</span>
      <span className={styles.mono}>{account.mcpServer || 'Not configured'}</span>
      <button type="button" className="ui-btn" onClick={() => setEditing(true)}>Edit</button></div>;
  }
  return <div className={styles.row}><span className={styles.muted}>MCP</span>
    <input aria-label="MCP server address" value={draft} onChange={e => setDraft(e.target.value)} placeholder={brokerMeta(account.broker).defaultMcp} autoFocus />
    <button type="button" className="ui-btn" onClick={save} disabled={saving}>{saving ? '…' : 'Save'}</button>
    <button type="button" className="ui-btn" aria-label="Cancel MCP server edit" title="Cancel MCP server edit"
      onClick={() => { setEditing(false); setDraft(account.mcpServer || ''); }}>Cancel</button>
  </div>;
}

const KITE_MCP = `"mcp": {
  "inputs": [],
  "servers": {
    "kite": {
      "url": "https://mcp.kite.trade/sse"
    }
  }
}`;

function HowToConnect({broker}) {
  return <details>
    <summary className={styles.muted}>How to connect MCP</summary>
    {broker === 'zerodha' ? <div className={styles.help}>
      The official Kite MCP server runs at <code>https://mcp.kite.trade/sse</code>; nothing to install. Add this to your VS Code
      settings:<pre>{KITE_MCP}</pre>VS Code asks for your Kite login and TOTP the first time; then press <strong>Sync holdings</strong>.
    </div> : <div className={styles.help}>
      1. Install and start <code>groww-mcp-server</code><br />2. Log in through the MCP client<br />
      3. Press <strong>Sync holdings</strong>: the MarketMind server reads your Groww portfolio.
    </div>}
  </details>;
}

export default function AccountItem({account, busy, syncResult, onActivate, onRemove, onSync, onUpdate}) {
  const syncing = busy.syncing === account.id, activating = busy.activating === account.id, removing = busy.removing === account.id;
  const result = syncResult && syncResult.accountId === account.id ? syncResult : null;
  const added = addedText(account.addedAt);
  return <div className={styles.account} data-active={account.active ? 'true' : 'false'} data-account={account.id}>
    {account.active ? <span className={styles.activeTag}>Active</span> : null}
    <div className={styles.title}><BrokerBadge broker={account.broker} /><span className={styles.name}>{account.nickname}</span></div>
    <McpServer account={account} onUpdate={onUpdate} />
    {added ? <div className={styles.muted}>{added}</div> : null}
    {result ? <div className={styles.result} data-error={result.error ? 'true' : 'false'} role="status">{syncWords(result, account)}</div> : null}
    <div className={styles.actions}>
      <button type="button" className="ui-btn" onClick={() => onSync(account.id)} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync holdings'}</button>
      {!account.active ? <button type="button" className="ui-btn" onClick={() => onActivate(account.id)} disabled={activating}>
        {activating ? 'Switching…' : 'Switch to this'}</button> : null}
      <button type="button" className={`ui-btn ${styles.danger}`} onClick={() => onRemove(account.id)} disabled={removing}>{removing ? 'Removing…' : 'Remove'}</button>
    </div>
    <HowToConnect broker={account.broker} />
  </div>;
}
