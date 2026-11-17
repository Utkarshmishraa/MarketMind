'use client';
// System › Kite and accounts, the Broker accounts card: every account by broker (add, switch to, edit its MCP server,
// sync holdings, remove) and the card's help rows. `query` is the broker accounts read (hooks/useSystem
// useBrokerAccounts); a failed read says so. Places, modifies or cancels no order.
import {useEffect, useState} from 'react';
import {markRefreshed} from '@/lib/mia-refresh';
import {activateBrokerAccount, removeBrokerAccount, syncHoldingsFromMcp, updateBrokerAccount} from '@/lib/api-client';
import GlanceRows from '@/components/ui/GlanceRows';
import {accountsView} from '../model';
import AccountItem, {BrokerBadge} from './AccountItem';
import AddAccountForm from './AddAccountForm';
import {ACCOUNT_HELP} from './broker-meta';
import {accountTitle} from '@/lib/account-choice';
import styles from './Accounts.module.css';

const REMOVE_ASK = 'Remove this broker account from MarketMind? This only removes the configuration — your actual broker account is unaffected.';

/** T-3943 (live 17 Nov 2026: "No broker accounts connected" while both Kite accounts were logged in): the Kite accounts
 *  are the Kite accounts read's (GET /api/broker/kite/accounts, the same read as the Kite account cards and the header
 *  chip): each one's label, role and login state, never a key or token. `kite` is that query; null on a development PC. */
export function kiteAccountRows(kite) {
  if (!kite || kite.isError || !Array.isArray(kite.data?.accounts)) return [];
  return kite.data.accounts.map(a => ({id: a.account, title: accountTitle(a),
    state: a.connected === true ? 'logged in' : a.tokenExpired ? 'login expired' : 'not logged in'}));
}

function KiteAccountList({kite}) {
  const rows = kiteAccountRows(kite);
  if (kite?.isError) return <p role="alert" className={styles.error}>The Kite accounts could not be read: {kite.error?.message || 'no answer'}</p>;
  if (!rows.length) return null;
  return <div className={styles.group} data-testid="kite-account-list"><div><BrokerBadge broker="zerodha" /></div>
    <ul className="ui-state">{rows.map(r => <li key={r.id} data-account={r.id} data-state={r.state}>Kite · {r.title}: {r.state}</li>)}</ul></div>;
}

export default function AccountsCard({query, kite = null}) {
  const {accounts, brokerGroups} = accountsView(query.isError ? null : query.data);
  const kiteRows = kiteAccountRows(kite);
  const [busy, setBusy] = useState({});
  const [syncResult, setSyncResult] = useState(null);
  const [error, setError] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  useEffect(() => { if (query.dataUpdatedAt) markRefreshed(); }, [query.dataUpdatedAt]);
  const refresh = () => query.refetch();
  /** One owner action on an account: marks it busy, says a failure on the card, reads the accounts again. */
  const act = (kind, words, run) => async id => {
    setBusy(b => ({...b, [kind]: id}));
    setError('');
    try { await run(id); await refresh(); } catch (e) { setError(`${words}: ${e?.message || 'failed'}`); throw e; }
    finally { setBusy(b => ({...b, [kind]: null})); }
  };
  const quiet = fn => id => fn(id).catch(() => {});   // the failure is on the card already
  const onActivate = quiet(act('activating', 'Not switched', activateBrokerAccount));
  const onRemove = id => (window.confirm(REMOVE_ASK) ? quiet(act('removing', 'Not removed', removeBrokerAccount))(id) : undefined);
  const onUpdate = (id, fields) => act('updating', 'Not saved', i => updateBrokerAccount(i, fields))(id);
  const onSync = async id => {
    setBusy(b => ({...b, syncing: id}));
    setSyncResult(null);
    try { setSyncResult({...(await syncHoldingsFromMcp(id)), accountId: id}); }
    catch (e) { setSyncResult({error: e?.message || 'Sync failed', accountId: id}); }
    finally { setBusy(b => ({...b, syncing: null})); }
  };
  return <div className={styles.stack} data-testid="system-accounts">
    <div className={styles.head}><b>Broker connections</b>
      <button type="button" className="ui-btn" onClick={() => setShowAdd(v => !v)}>{showAdd ? 'Cancel' : '+ Add account'}</button></div>
    {showAdd ? <AddAccountForm onAdded={async () => { setShowAdd(false); await refresh(); }} /> : null}
    {error ? <p role="alert" className={styles.error}>{error}</p> : null}
    <KiteAccountList kite={kite} />
    {query.isError ? <p role="alert" className={styles.error}>The broker accounts could not be read: {query.error?.message || 'no answer'}</p>
      : query.isPending ? <p role="status" className="ui-state">Loading accounts…</p>
        : !accounts.length ? (kiteRows.length || kite?.isError || kite?.isPending ? null : <div className={styles.empty}>No broker accounts connected</div>)
          : Object.entries(brokerGroups).map(([broker, list]) => <div key={broker} className={styles.group}>
            <div><BrokerBadge broker={broker} /></div>
            <div className={styles.grid}>{list.map(account => <AccountItem key={account.id} account={account} busy={busy} syncResult={syncResult}
              onActivate={onActivate} onRemove={onRemove} onSync={onSync} onUpdate={onUpdate} />)}</div>
          </div>)}
    <GlanceRows scope="accounts" label="About broker accounts" rows={ACCOUNT_HELP} />
  </div>;
}
