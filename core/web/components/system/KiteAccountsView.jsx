'use client';
// T-2507 (design 4 and 8.2): System › Kite and accounts, one tab for everything that connects MarketMind to the broker:
//   KPI strip   Kite login (state, good until) · Kite API use ("0.4 of 1/s", the family nearest its limit) · Broker accounts
//   cards       Kite connection (the three login steps: key and secret, log in, permission checks; Disconnect) ·
//               Kite API use (each family against its documented limit) · Broker accounts and holdings import
// Was the Kite tab (settings/Settings.jsx: account facts, the key-rule table, the strategies register, the data and system
// sections) and the Accounts tab: account cash is the Desk Size card's (8.1), every setting is on Storage and settings,
// the register is Backtest's, the machine facts are Health's. Container only: the operations board (T-2514: its
// header.readiness kite item is the one Kite reading; its limiter counts), the broker's Kite status (key saved, login
// time) and the broker accounts -> kite-accounts-model.js / settings/model.js kiteTabView -> PageLayout.
// Writes only what the owner presses (save the key, log in, disconnect, the account forms); places no order.
import {useEffect, useState} from 'react';
import {PageLayout, Chip} from '@/components/ui';
import {completeKiteWithSavedSecret} from '@/lib/api-client';
import {phaseOf} from '@/lib/session-phase';
import {kiteItem} from '@/lib/readiness';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {useBrokerAccounts, useKiteStatus} from '@/hooks/useSystem';
import {consumeRequestToken} from '../../app/kite-callback/consume';
import {KiteConnection, KiteHelp} from '@/components/settings/KiteSection';
import GlanceRows from '@/components/ui/GlanceRows';
import {kiteTabView} from '@/components/settings/model';
import AccountsView from './AccountsView';
import {kiteAccountsKpis} from './kite-accounts-model';
import {kiteUsageRows, kiteUsageSummary} from './kite-usage';
import styles from './SystemScreens.module.css';

const TONE = {ok: 'ok', act: 'act', crit: 'crit', info: 'info'};
const LEVEL = {ok: 'info', info: undefined, action: 'watch', critical: 'act'};

/** T-2532: the verdict and each family as glance rows (its use now and peak); a row opens its sentence. */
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

export default function KiteAccountsView({config}) {
  const dev = config?.machine?.role === 'dev';
  const kite = useKiteStatus({enabled: !dev});
  const board = useOpsBoard();
  const accounts = useBrokerAccounts();
  const refetch = () => { kite.refetch(); board.refetch(); };
  const notice = useTokenNotice(refetch);
  const now = Date.now();
  const item = board.isError ? null : kiteItem(board.data?.header);
  const state = !item && board.isPending ? null
    : kiteTabView({item, status: kite.isError ? null : kite.data || null, error: board.error?.message || (item ? '' : 'the readiness answer did not arrive'),
      phase: phaseOf(config, now), now});
  const usage = board.isError ? null : board.data ? board.data.header?.kite_usage || null : undefined;
  const kpis = kiteAccountsKpis({state, usage, boardFailed: board.isError, accounts: accounts.isError ? null : accounts.data,
    accountsFailed: accounts.isError});
  const summary = kiteUsageSummary(usage || null, board.isError ? 'the operations board did not answer' : '');
  const cards = [
    {id: 'kite-connection', title: 'Kite connection', urgency: state?.attention ? 'act' : 'info',
      chip: state ? <Chip tone={TONE[state.tone] || 'info'}>{state.tag}</Chip> : null, detail: <KiteHelp redirect={config?.kiteRedirect} />,
      body: state ? <KiteConnection state={state} status={kite.isError ? null : kite.data} redirect={config?.kiteRedirect} onChanged={refetch} />
        : <p className="ui-state" role="status">Reading the Kite status…</p>},
    {id: 'kite-use', title: 'Kite API use', urgency: summary.tone === 'critical' ? 'act' : summary.tone === 'action' && usage ? 'watch' : 'info',
      ...(board.data?.computed_at ? {asOf: board.data.computed_at, staleAfterS: 120} : {}),
      body: <div data-testid="kite-usage" data-status={usage?.status || (board.isError ? 'UNAVAILABLE' : 'LOADING')}>
        <GlanceRows scope="kite-use" label="Kite API use" rows={usageRows(summary, kiteUsageRows(usage || null))} /></div>},
    {id: 'accounts', title: 'Broker accounts and holdings import', urgency: 'info', body: <AccountsView />},
  ];
  return <main className={styles.screen} data-page="system-kite" data-system-view="kite">
    <h1 className="ui-sr">System · Kite and accounts</h1>
    <PageLayout label="System · Kite and accounts" kpis={kpis} cards={cards}
      top={notice ? <p className="ui-state" role="status" data-testid="kite-notice">{notice}</p> : null} />
  </main>;
}
