'use client';
// The add-account form: nickname, broker, MCP server (optional: the broker's default). No credentials are asked or stored.
import {useState} from 'react';
import {addBrokerAccount} from '@/lib/api-client';
import {EMPTY_FORM, brokerMeta} from './broker-meta';
import styles from './Accounts.module.css';

export default function AddAccountForm({onAdded}) {
  const [form, setForm] = useState(EMPTY_FORM);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState('');
  const set = patch => setForm(current => ({...current, ...patch}));
  const submit = async event => {
    event.preventDefault();
    if (!form.nickname.trim()) { setError('Nickname is required'); return; }
    setError('');
    setAdding(true);
    try {
      await addBrokerAccount({nickname: form.nickname.trim(), broker: form.broker, mcpServer: form.mcpServer.trim() || brokerMeta(form.broker).defaultMcp});
      setForm(EMPTY_FORM);
      await onAdded();
    } catch (e) {
      setError(e?.message || 'Failed to add account');
    } finally {
      setAdding(false);
    }
  };
  return <form className={styles.form} onSubmit={submit} data-testid="add-account-form">
    <div className={styles.field}><label htmlFor="account-nickname">Nickname</label>
      <input id="account-nickname" value={form.nickname} onChange={e => set({nickname: e.target.value})} placeholder="e.g. Zerodha Primary" required /></div>
    <div className={styles.field}><label htmlFor="account-broker">Broker</label>
      <select id="account-broker" value={form.broker} onChange={e => set({broker: e.target.value, mcpServer: ''})}>
        <option value="zerodha">Zerodha (Kite)</option><option value="groww">Groww</option></select></div>
    <div className={styles.field}><label htmlFor="account-mcp">MCP server (optional)</label>
      <input id="account-mcp" value={form.mcpServer} onChange={e => set({mcpServer: e.target.value})} placeholder={brokerMeta(form.broker).defaultMcp} />
      <span className={styles.muted}>{brokerMeta(form.broker).hint}</span></div>
    <div className={styles.field}>
      {error ? <span role="alert" className={styles.error}>{error}</span> : null}
      <button type="submit" className="ui-btn" disabled={adding}>{adding ? 'Adding…' : 'Add account'}</button></div>
  </form>;
}
