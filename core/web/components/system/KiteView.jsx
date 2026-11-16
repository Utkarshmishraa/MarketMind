'use client';
// System › Kite and accounts, everything that connects MarketMind to the broker:
//   KPI strip   Kite login (state, good until) · Kite API use (the family nearest its limit) · Broker accounts
//   cards       Kite connection (key and secret, log in, permission checks; Disconnect) · Kite API use (each family
//               against its documented limit) · Broker accounts (accounts/AccountsCard.jsx) · Kite API list (T-3418,
//               owner only: KiteApiCard.jsx)
// The Kite reading and the API use are the prepared view (GET /api/ideas/view/system/kite: the operations board's
// readiness Kite item and its limiter counts); the login card's key status is the shell's Kite status read (never read
// on a development PC), the broker accounts are their own read (the account forms write to it) and the further Kite
// accounts share the header's read; owner 16 Nov 2026: every account is the same card, kiteAccountCard (T-3546: loading / available / unavailable with a retry / none, once a minute).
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
import {furtherKiteAccounts, kiteAccountsKpis} from './kite-accounts-model';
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
 *  `row` is the account's row of the accounts read (null: the main key before that read answers). */
export function kiteAccountCard({id, row, state, status, redirect, onChanged}) {
  return {id, title: row ? `Kite ${accountTitle(row)}` : 'Kite connection', urgency: state?.attention ? 'act' : 'info',
    chip: state ? <Chip tone={TONE[state.tone] || 'info'}>{state.tag}</Chip> : null, detail: <KiteHelp redirect={redirect} />,
    body: state ? <KiteConnection state={state} status={status} redirect={redirect} onChanged={onChanged} account={row} />
      : <p className="ui-state" role="status">Reading the Kite status…</p>};
}

/** T-3546: one card per further Kite account, or one card that says the accounts are loading, unavailable (with a retry)
 *  or that there is none; nothing on a development PC. Owner 16 Nov 2026: each is the same card as the main account's,
 *  its state in the same words (kiteTabView of its row). */
export function furtherAccountCards({dev, query, onChanged, redirect = null, phase = null, now = Date.now()}) {
  const got = furtherKiteAccounts({dev, query});
  const cards = got.rows.map(r => kiteAccountCard({id: `kite-account-${r.account}`, row: r, redirect, onChanged, status: accountStatus(r),
    state: kiteTabView({item: accountItem(r, dev), status: accountStatus(r), phase, now})}));
  if (got.state === 'off' || got.state === 'available') return cards;
  return [...cards, {id: 'kite-accounts-state', title: 'Further Kite accounts', urgency: got.state === 'unavailable' ? 'watch' : 'info',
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
  const primaryRow = (Array.isArray(kiteAccounts.data?.accounts) ? kiteAccounts.data.accounts : []).find(r => r.primary) || null;
  const header = board.body?.header;
  const item = header ? kiteItem(header) : null;
  const reason = board.failed && !board.body ? `the Kite reading could not be read: ${board.reason}` : item ? '' : 'the readiness answer did not arrive';
  const state = board.loading ? null
    : kiteTabView({item, status: kite.isError ? null : kite.data || null, error: reason, phase: phaseOf(config, now), now});
  const usage = board.loading ? undefined : header?.kite_usage || null;
  const boardFailed = board.failed && !board.body;
  const kpis = kiteAccountsKpis({state, usage, boardFailed, accounts: accounts.isError ? null : accounts.data, accountsFailed: accounts.isError});
  const summary = kiteUsageSummary(usage || null, boardFailed ? `the Kite use could not be read: ${board.reason}` : '');
  const cards = [
    // owner 16 Nov 2026: the main account and each further one are the same card (kiteAccountCard)
    kiteAccountCard({id: 'kite-connection', row: primaryRow, state, status: kite.isError ? null : kite.data, redirect: config?.kiteRedirect, onChanged: refetch}),
    // T-3313: each further registered Kite account has its own login card; T-3546: else its read's state
    ...furtherAccountCards({dev, query: kiteAccounts, onChanged: refetch, redirect: config?.kiteRedirect, phase: phaseOf(config, now), now}),
    {id: 'kite-use', title: 'Kite API use', urgency: summary.tone === 'critical' ? 'act' : summary.tone === 'action' && usage ? 'watch' : 'info',
      ...(board.body?.computed_at ? {asOf: board.body.computed_at, staleAfterS: 120} : {}),
      body: <div data-testid="kite-usage" data-status={usage?.status || (boardFailed ? 'UNAVAILABLE' : 'LOADING')}>
        <GlanceRows scope="kite-use" label="Kite API use" rows={usageRows(summary, kiteUsageRows(usage || null))} /></div>},
    {id: 'accounts', title: 'Broker accounts', urgency: 'info', body: <AccountsCard query={accounts} />},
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
