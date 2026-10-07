'use client';
// T-397 Data → market data sources (health only: no switch while there is one provider, R-067), holdings import and
// mutual funds; System → machine identity, safe defaults and the MCP broker accounts (nickname and server only).
import {istClock} from '@/lib/ist-format';
import {UNAVAILABLE} from './model';
import {Banner, LearnLine, Tag} from './parts';
import {LEARN} from './teaching';
import styles from './SettingsV2.module.css';

export function DataSection({health, error = '', learn, phone = false}) {
  return (
    <>
      <section className={styles.card} aria-labelledby="data-h">
        <h2 id="data-h" className={styles.h2}>Market data sources <span className={styles.from}>health only; moved here from the dashboard</span></h2>
        <LearnLine on={learn}>{LEARN.data}</LearnLine>
        {error ? <Banner tone="warn" word={UNAVAILABLE}>Data sources unreadable: {error}</Banner> : null}
        {health ? (
          <div className={styles.wrapx}>
            <table className={styles.tbl}>
              <thead><tr><th>Data</th><th>Source now</th><th>Health</th></tr></thead>
              <tbody>
                {health.rows.map(r => (
                  <tr key={r.label}><td>{r.label}<div className={styles.mu}>{r.detail}</div></td><td>{r.source}</td>
                    <td><Tag tone={r.health === 'OK' ? 'ok' : 'act'}>{r.health}</Tag></td></tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        <p className={styles.note}>
          {health?.switchHidden !== false
            ? 'With one provider there is nothing to switch; the selector returns when a second source exists (R-067).'
            : 'More than one provider is reported: switching stays on the current Settings page (?settings=v1) until T-397.4 adds it here.'}
        </p>
      </section>
      <section className={styles.card} aria-labelledby="imp-h">
        <h2 id="imp-h" className={styles.h2}>Holdings import (manual) and mutual funds</h2>
        <p className={styles.note}>Used by Portfolio only; never by trading decisions.{' '}
          {phone ? 'Imports are made on the desk PC.' : <>This PC only: imports and MCP account edits stay on the <a href="?settings=v1">current Settings page</a> for now.</>}</p>
      </section>
    </>
  );
}

export function SystemSection({config, overview, accounts, accountsError = '', learn, phone = false}) {
  const byId = Object.fromEntries((overview?.settings || []).map(r => [r.id, r]));
  const machine = config?.machine;
  const role = machine?.role === 'live' ? 'Live machine' : machine?.role === 'dev' ? 'Development PC: never log in to Kite here' : 'Machine role not set';
  const rows = [
    ['Machine', `${role} (${machine?.source || 'unreadable'})`],
    ['Trading mode', byId['rules.trading_mode']?.display ?? UNAVAILABLE],
    ['Telegram forwarding', byId['alerts.forwarding']?.display ?? UNAVAILABLE],
    ['Signal engine', byId['engine.mode']?.display ?? UNAVAILABLE],
    ['Settings read', overview?.generated_at ? `${istClock(overview.generated_at)} IST` : UNAVAILABLE],
    ['Machine configuration read', config?.loadedAt ? `${istClock(config.loadedAt)} IST` : UNAVAILABLE],
  ];
  return (
    <>
      <section className={styles.card} aria-labelledby="sys-h">
        <h2 id="sys-h" className={styles.h2}>System status</h2>
        <LearnLine on={learn}>{LEARN.system}</LearnLine>
        <dl className={styles.kv}>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <p className={styles.note}>The safe defaults change only on the machine, never from a browser or a phone.</p>
      </section>
      {!phone ? (
        <section className={styles.card} aria-labelledby="mcp-h">
          <h2 id="mcp-h" className={styles.h2}>Broker accounts (MCP, read-only)</h2>
          <p className={styles.note}>Nickname and MCP server only; no credentials are stored in this section. Kept only if it adds something the Kite API does not (today it duplicates holdings).</p>
          {accountsError ? <Banner tone="warn" word={UNAVAILABLE}>Broker accounts unreadable: {accountsError}</Banner> : null}
          {Array.isArray(accounts) && accounts.length ? (
            <ul className={styles.list}>{accounts.map(a => <li key={a.id}>{a.nickname || a.id} · {a.broker || 'broker ?'}{a.mcpServer ? ` · ${a.mcpServer}` : ''}{a.active ? ' · active' : ''}</li>)}</ul>
          ) : (!accountsError ? <p className={styles.note}>No MCP broker accounts.</p> : null)}
        </section>
      ) : null}
    </>
  );
}
