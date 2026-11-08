'use client';
// System › Kite and accounts, everything that connects MarketMind to the broker:
//   KPI strip   Kite login (state, good until) · Kite API use (the family nearest its limit) · Broker accounts
//   cards       Kite connection (key and secret, log in, permission checks; Disconnect) · Kite API use (each family
//               against its documented limit) · Broker accounts (accounts/AccountsCard.jsx)
// The Kite reading and the API use are the prepared view (GET /api/ideas/view/system/kite: the operations board's
// readiness Kite item and its limiter counts); the login card's key status is the shell's Kite status read (never read
// on a development PC) and the accounts are their own read (the account forms write to it).
// Writes only what the owner presses (save the key, log in, disconnect, the account forms); places no order. The API key
// is shown masked; the secret is never shown.
import {useEffect, useState} from 'react';
import {PageLayout, Chip} from '@/components/ui';
import {completeKiteWithSavedSecret} from '@/lib/api-client';
import {phaseOf} from '@/lib/session-phase';
import {kiteItem} from '@/lib/readiness';
import {useSystemView} from '@/hooks/useSystemView';
import {useBrokerAccounts, useKiteStatus} from '@/hooks/useSystem';
import {consumeRequestToken} from '../../app/kite-callback/consume';
import {KiteConnection, KiteHelp} from '@/components/settings/KiteSection';
import GlanceRows from '@/components/ui/GlanceRows';
import {kiteTabView} from '@/components/settings/model';
import AccountsCard from './accounts/AccountsCard';
import {kiteAccountsKpis} from './kite-accounts-model';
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
    const {token} = consumeRequestToken(window);
    if (!token) return;
    completeKiteWithSavedSecret(token)
      .then(() => { setNotice('Kite connected. The request token was used once and discarded.'); onChanged(); })
      .catch(e => setNotice(`${e?.message || 'Kite did not accept the login'}. Open Kite login again (step 2).`));
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps -- once, on arrival
  return notice;
}

export default function KiteView({config}) {
  const dev = config?.machine?.role === 'dev';
  const kite = useKiteStatus({enabled: !dev});
  const view = useSystemView('kite');
  const board = view.part('board');
  const accounts = useBrokerAccounts();
  const refetch = () => { kite.refetch(); view.rebuild(['board']).catch(() => view.refetch()); };
  const notice = useTokenNotice(refetch);
  const now = Date.now();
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
    {id: 'kite-connection', title: 'Kite connection', urgency: state?.attention ? 'act' : 'info',
      chip: state ? <Chip tone={TONE[state.tone] || 'info'}>{state.tag}</Chip> : null, detail: <KiteHelp redirect={config?.kiteRedirect} />,
      body: state ? <KiteConnection state={state} status={kite.isError ? null : kite.data} redirect={config?.kiteRedirect} onChanged={refetch} />
        : <p className="ui-state" role="status">Reading the Kite status…</p>},
    {id: 'kite-use', title: 'Kite API use', urgency: summary.tone === 'critical' ? 'act' : summary.tone === 'action' && usage ? 'watch' : 'info',
      ...(board.body?.computed_at ? {asOf: board.body.computed_at, staleAfterS: 120} : {}),
      body: <div data-testid="kite-usage" data-status={usage?.status || (boardFailed ? 'UNAVAILABLE' : 'LOADING')}>
        <GlanceRows scope="kite-use" label="Kite API use" rows={usageRows(summary, kiteUsageRows(usage || null))} /></div>},
    {id: 'accounts', title: 'Broker accounts', urgency: 'info', body: <AccountsCard query={accounts} />},
  ];
  return <main className={styles.screen} data-page="system-kite" data-system-view="kite">
    <h1 className="ui-sr">System · Kite and accounts</h1>
    <PageLayout label="System · Kite and accounts" kpis={kpis} cards={cards}
      top={notice ? <p className="ui-state" role="status" data-testid="kite-notice">{notice}</p> : null} />
  </main>;
}
