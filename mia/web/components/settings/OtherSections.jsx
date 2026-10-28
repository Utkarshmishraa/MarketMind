'use client';
// T-397 Data → where market data comes from (Kite only, T-1166: no source selector), holdings import and
// mutual funds; System → machine identity, safe defaults and the MCP broker accounts (nickname and server only).
import {istClock} from '@/lib/ist-format';
import {UNAVAILABLE} from './model';
import {Banner, LearnLine} from './parts';
import {LEARN} from './teaching';
import styles from './Settings.module.css';

export function DataSection({learn}) {
  return (
    <>
      <section className={styles.card} aria-labelledby="data-h">
        <h2 id="data-h" className={styles.h2}>Market data</h2>
        <LearnLine on={learn}>{LEARN.data}</LearnLine>
        <p className={styles.note}>
          Every price, option chain and candle comes from Kite through MIA&apos;s own market-data service; there is no other
          source to choose. Replay and simulated data are always labelled where they appear. The Kite login and its
          health are in the Kite section.
        </p>
      </section>
      <section className={styles.card} aria-labelledby="imp-h">
        <h2 id="imp-h" className={styles.h2}>Holdings import (manual) and mutual funds</h2>
        <p className={styles.note}>Used by Portfolio only; never by trading decisions. Imports and MCP account edits are under <a href="/system?view=accounts">System › Accounts</a>.</p>
      </section>
    </>
  );
}

export function SystemSection({config, overview, accounts, accountsError = '', learn}) {
  const byId = Object.fromEntries((overview?.settings || []).map(r => [r.id, r]));
  const machine = config?.machine;
  const role = machine?.role === 'live' ? 'Live machine' : machine?.role === 'dev' ? 'Development PC: never log in to Kite here' : 'Machine role not set';
  const rows = [
    ['Machine', `${role} (${machine?.source || 'unreadable'})`],
    ['Orders', 'Decision support only: MarketMind never places orders.'],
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
        <p className={styles.note}>The safe defaults change only through the validated machine settings route.</p>
      </section>
      <section className={styles.card} aria-labelledby="mcp-h">
        <h2 id="mcp-h" className={styles.h2}>Broker accounts (MCP, read-only)</h2>
        <p className={styles.note}>Nickname and MCP server only; no credentials are stored in this section. Kept only if it adds something the Kite API does not (today it duplicates holdings).</p>
        {accountsError ? <Banner tone="warn" word={UNAVAILABLE}>Broker accounts unreadable: {accountsError}</Banner> : null}
        {Array.isArray(accounts) && accounts.length ? (
          <ul className={styles.list}>{accounts.map(a => <li key={a.id}>{a.nickname || a.id} · {a.broker || 'broker ?'}{a.mcpServer ? ` · ${a.mcpServer}` : ''}{a.active ? ' · active' : ''}</li>)}</ul>
        ) : (!accountsError ? <p className={styles.note}>No MCP broker accounts.</p> : null)}
      </section>
    </>
  );
}
