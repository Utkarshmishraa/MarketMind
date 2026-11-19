'use client';
// System › Kite and accounts, everything that connects MarketMind to the broker:
//   KPI strip   Kite login (state, good until) · Kite API use (the family nearest its limit); the broker accounts are their card's
//   cards       Kite connection (key and secret, log in, permission checks; Disconnect) · Kite API use (each family
//               against its documented limit) · Broker accounts (accounts/AccountsCard.jsx) · Kite API list (T-3418,
//               owner only: KiteApiCard.jsx)
// The Kite reading and the API use are the prepared view (GET /api/ideas/view/system/kite: the operations board's
// readiness Kite item and its limiter counts). T-3852: the account cards are one per registered Kite account, the main
// book first, each from ITS OWN row of the accounts read (the header's read, once a minute; owner 16 Nov 2026: every
// account is the same card, kiteAccountCard), so no card shows another key's state. While that read has no rows (a
// development PC never reads it, loading, failed with a retry: T-3546) the one card is the app's Kite connection from
// the header's reading. The broker accounts are their own read (the account forms write to it).
// Writes only what the owner presses (save the key, log in, disconnect, the account forms); places no order. The API key
// is shown masked; the secret is never shown.
import {useEffect, useState} from 'react';
import {accountTitle} from '@/lib/account-choice';
import {PageLayout, Chip} from '@/components/ui';
import {useQuery} from '@tanstack/react-query';
import {completeKiteWithSavedSecret, readKiteAccounts} from '@/lib/api-client';
import {QUERY_KEYS} from '@/hooks/query-core';
import {KITE_ACCOUNTS_MS} from '@/lib/use-shell-status';
import {phaseOf} from '@/lib/session-phase';
import {kiteItem} from '@/lib/readiness';
import {useSystemView} from '@/hooks/useSystemView';
import {useBrokerAccounts, useKiteStatus} from '@/hooks/useSystem';
import {consumeRequestToken} from '../../app/kite-callback/consume';
import {KiteConnection, KiteHelp, accountItem, accountStatus} from '@/components/settings/KiteSection';
import GlanceRows from '@/components/ui/GlanceRows';
import {kiteTabView} from '@/components/settings/model';
import AccountsCard from './accounts/AccountsCard';
import KiteApiCard from './KiteApiCard';
import {useKiteApi} from '@/hooks/useKiteApi';
import {ownerOnlyRefusal} from './kite-api-model';
import {kiteAccountRows, kiteAccountsKpis} from './kite-accounts-model';
import {kiteUsageRows, kiteUsageSummary} from './kite-usage';
import styles from './SystemScreens.module.css';

const TONE = {ok: 'ok', act: 'act', crit: 'crit', info: 'info'};
const LEVEL = {ok: 'info', info: undefined, action: 'watch', critical: 'act'};

/** The verdict and each family as glance rows (its use now and peak); a row opens its sentence. */
const usageRows = (summary, rows) => [
  {key: 'verdict', label: 'All calls', value: summary.short, level: LEVEL[summary.tone], sentence: summary.text, testId: 'kite-usage-verdict'},
  ...rows.map(r => ({key: r.id, label: r.name, value: r.text, level: LEVEL[r.tone], sentence: r.title || undefined, testId: `kite-usage-${r.id}`})),
];

/** The request token Kite may hand back to this tab is used once and dropped (the callback page normally takes it). */
function useTokenNotice(onChanged) {
  const [notice, setNotice] = useState('');
  useEffect(() => {
    const {token, account} = consumeRequestToken(window);   // T-3313: a further account's login names it
    if (!token) return;
    completeKiteWithSavedSecret(token, account)
      .then(() => { setNotice('Kite connected. The request token was used once and discarded.'); onChanged(); })
      .catch(e => setNotice(`${e?.message || 'Kite did not accept the login'}. Open Kite login again (step 2).`));
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps -- once, on arrival
  return notice;
}

/** T-3313: every registered Kite account's login (id, label, connected). T-3546: the header's one read of it (the same
 *  query key and pace, lib/use-shell-status.js), so a failed read is an error with its reason, never a missing card. */
function useKiteAccounts(enabled) {
  return useQuery({queryKey: QUERY_KEYS.kiteAccounts, queryFn: readKiteAccounts, enabled, retry: false,   // never read on a development PC
    staleTime: KITE_ACCOUNTS_MS / 2, refetchInterval: enabled ? KITE_ACCOUNTS_MS : false});
}

/** Owner 16 Nov 2026: the ONE Kite account card (every account: the same title form, state chip, body and drawer).
 *  `row` is the account's row of the accounts read (null: the app's Kite connection while that read has no rows). */
export function kiteAccountCard({id, row, state, status, redirect, onChanged}) {
  return {id, title: row ? `Kite ${accountTitle(row)}` : 'Kite connection', urgency: state?.attention ? 'act' : 'info',
    chip: state ? <Chip tone={TONE[state.tone] || 'info'}>{state.tag}</Chip> : null, detail: <KiteHelp redirect={redirect} />,
    body: state ? <KiteConnection state={state} status={status} redirect={redirect} onChanged={onChanged} account={row} />
      : <p className="ui-state" role="status">Reading the Kite status…</p>};
}

/** T-3852 (17 Nov 2026: the first card was built from the primary row, Account A, with the header's state of the key
 *  that runs the app, Account B, so A's card could say 'Connected' while A was logged out, and B, the main book, sat
 *  under 'Further Kite accounts'): one card per registered account, the main book first, each with its own state in the
 *  same words (kiteTabView of ITS row). `main` = {state, status} of the app's Kite connection (the header's reading and
 *  the broker's Kite status): the one card while the accounts read has no rows, and the key hint of the account that
 *  status belongs to. T-3546: a read that is loading, unavailable (with a retry) or lists no account says so in a card
 *  of its own; nothing is read on a development PC. */
export function accountCards({dev, query, main = null, onChanged, redirect = null, phase = null, now = Date.now()}) {
  const got = kiteAccountRows({dev, query});
  const cards = got.rows.map(r => {
    // the broker's Kite status read is the primary account's own (its key hint and Kite user): that account's card only
    const status = r.primary && main?.status ? {...main.status, ...accountStatus(r), apiKeyHint: main.status.apiKeyHint || null} : accountStatus(r);
    return kiteAccountCard({id: `kite-account-${r.account}`, row: r, redirect, onChanged, status,
      state: kiteTabView({item: accountItem(r, dev), status, phase, now})});
  });
  if (!cards.length && main) cards.push(kiteAccountCard({id: 'kite-connection', row: null, state: main.state, status: main.status, redirect, onChanged}));
  if (got.state === 'off' || got.state === 'available') return cards;
  return [...cards, {id: 'kite-accounts-state', title: 'Kite accounts', urgency: got.state === 'unavailable' ? 'watch' : 'info',
    body: <div data-testid="kite-accounts-state" data-state={got.state}><p className="ui-state" role="status">{got.text}</p>
      {got.state === 'unavailable' ? <button type="button" className="ui-btn" onClick={() => query.refetch()}>Try again</button> : null}</div>}];
}

export default function KiteView({config}) {
  const dev = config?.machine?.role === 'dev';
  const kite = useKiteStatus({enabled: !dev});
  const view = useSystemView('kite');
  const board = view.part('board');
  const accounts = useBrokerAccounts();
  const kiteApi = useKiteApi();   // T-3418: owner only (403 for anyone else: no card)
  const kiteAccounts = useKiteAccounts(!dev);
  const refetch = () => { kite.refetch(); if (!dev) kiteAccounts.refetch(); view.rebuild(['board']).catch(() => view.refetch()); };
  const notice = useTokenNotice(refetch);
  const now = Date.now();
  const header = board.body?.header;
  const item = header ? kiteItem(header) : null;
  const reason = board.failed && !board.body ? `the Kite reading could not be read: ${board.reason}` : item ? '' : 'the readiness answer did not arrive';
  const state = board.loading ? null
    : kiteTabView({item, status: kite.isError ? null : kite.data || null, error: reason, phase: phaseOf(config, now), now});
  const usage = board.loading ? undefined : header?.kite_usage || null;
  const boardFailed = board.failed && !board.body;
  const kpis = kiteAccountsKpis({state, usage, boardFailed, at: board.body?.computed_at || null, accounts: kiteAccounts.data?.accounts});   // T-4139: each tile's read time
  const summary = kiteUsageSummary(usage || null, boardFailed ? `the Kite use could not be read: ${board.reason}` : '');
  const cards = [
    // T-3852: one card per Kite account, the main book first, each with its own verified state (owner 16 Nov 2026: the
    // same card for every account); T-3546: else the app's Kite connection and the accounts read's state
    ...accountCards({dev, query: kiteAccounts, main: {state, status: kite.isError ? null : kite.data}, onChanged: refetch,
      redirect: config?.kiteRedirect, phase: phaseOf(config, now), now}),
    {id: 'kite-use', title: 'Kite API use', urgency: summary.tone === 'critical' ? 'act' : summary.tone === 'action' && usage ? 'watch' : 'info',
      ...(board.body?.computed_at ? {asOf: board.body.computed_at, staleAfterS: 120} : {}),
      body: <div data-testid="kite-usage" data-status={usage?.status || (boardFailed ? 'UNAVAILABLE' : 'LOADING')}>
        <GlanceRows scope="kite-use" label="Kite API use" rows={usageRows(summary, kiteUsageRows(usage || null))} /></div>},
    {id: 'accounts', title: 'Broker accounts', urgency: 'info', body: <AccountsCard query={accounts} kite={dev ? null : kiteAccounts} />},
    // T-3418: every Kite API as used / helpful / future / never, the readers' switches and a one-call test (owner only)
    ...(kiteApi.data ? [{id: 'kite-api', title: 'Kite API list', urgency: 'info', body: <KiteApiCard body={kiteApi.data} />}]
      : kiteApi.isError && !ownerOnlyRefusal(kiteApi.error) ? [{id: 'kite-api', title: 'Kite API list', urgency: 'info',
        body: <p className="ui-state" role="status">The Kite API list could not be read: {kiteApi.error?.message}</p>}] : []),
  ];
  return <main className={styles.screen} data-page="system-kite" data-system-view="kite">
    <h1 className="ui-sr">System · Kite and accounts</h1>
    <PageLayout label="System · Kite and accounts" kpis={kpis} cards={cards}
      top={notice ? <p className="ui-state" role="status" data-testid="kite-notice">{notice}</p> : null} />
  </main>;
}
