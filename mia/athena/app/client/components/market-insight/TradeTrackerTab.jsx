'use client';
import s from './MarketInsight.module.css';
import AtmSignalsTable from './AtmSignalsTable';
import { insightApi } from './lib/api';
import { usePoll } from './usePoll';
import { DataStateBar, Empty, Panel, Pill, Stat } from './ui';
import { DASH, rupees } from './lib/format';
import { DECISION_SUPPORT } from './lib/labels';

// Original trade_tracker.js (SMART TRADE BOT): a paper-trading bot with pause / resume, square-off buttons, P&L decks,
// per-index and time-of-day breakdowns, open positions with MFE / MAE, learning gates and a closed-trades journal.
// MIA's Insight never trades: the service answers NOT_APPLICABLE with its reason and no numbers. Every section of the
// original is listed with that status, so nothing looks like a running bot, and there is no toggle or square-off
// control (decision support only; MarketMind never places, modifies or cancels an order).

export const JOURNAL_COLUMNS = ['Symbol', 'Role', 'Strategy name', 'Time (in/out)', 'Entry ₹', 'Exit ₹', 'Score', 'Peak (MFE)',
  'Max DD (MAE)', 'Gross P&L', 'Brokerage', 'Net P&L', 'Exit reason'];

export function TrackerView({ dash, history, atm, session, now, onOpenChart, compact = false }) {
  const d = dash.data?.data || {};
  const s0 = d.summary || {};
  const na = dash.data?.status === 'NOT_APPLICABLE';
  const val = v => (na ? 'n/a' : v == null ? DASH : rupees(v));
  const trades = Array.isArray(history.data?.data) ? history.data.data : [];
  return (
    <div className={s.column}>
      <Panel title="Smart trade bot (paper trading)" actions={<Pill tone={na ? 'neutral' : 'watch'}>{na ? 'NOT APPLICABLE' : dash.data?.status || 'status n/a'}</Pill>}>
        <DataStateBar data={dash.data} error={dash.error} loading={dash.loading} session={session} now={now} />
        <p className={s.small}>{dash.data?.reason || 'No tracker status from the Insight data service.'}</p>
        <p className={s.caveat}>{DECISION_SUPPORT} Approved setups are tracked by the Trade Tracker (Orchestrator desk), not here. No pause / resume or square-off control exists on this page.</p>
        <div className={s.stats}>
          <Stat label="Bot status" value={na ? 'Not applicable' : d.is_active ? 'Running' : 'Paused'} />
          <Stat label="Day P&L / limit" value={val(d.risk_status?.today_realized_pnl_inr)} sub={na ? 'n/a' : `limit ${rupees(d.risk_status?.daily_loss_limit_inr)}`} />
          <Stat label="Concurrency" value={na ? 'n/a' : `${d.concurrency?.active_count ?? DASH} / ${d.concurrency?.max_concurrent ?? DASH} active`} />
          <Stat label="Net combined P&L (after brokerage)" value={val(s0.net_combined_pnl_inr)} sub={na ? 'gross · brokerage · MTM: n/a' : undefined} />
          <Stat label="Win rate & expectancy" value={na ? 'n/a' : s0.overall_win_rate_pct ?? DASH} sub={na ? 'expectancy · profit factor · max drawdown: n/a' : undefined} />
          <Stat label="Buyer rule P&L" value={val(s0.by_role?.BUYER?.net_pnl)} />
          <Stat label="Seller rule P&L" value={val(s0.by_role?.SELLER?.net_pnl)} />
        </div>
      </Panel>
      <Panel title="Category-wise P&L by index">
        <div className={s.stats}>{['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(x => <Stat key={x} label={x} value={val(s0.by_symbol?.[x]?.net_pnl)} sub={na ? 'trades · win rate · OTT · ADX: n/a' : undefined} />)}</div>
      </Panel>
      <Panel title="Time-of-day session performance (net P&L)">
        <div className={s.stats}>
          <Stat label="Morning (09:15 - 11:30)" value={val(s0.by_session?.MORNING?.net_pnl)} />
          <Stat label="Midday (11:30 - 13:30)" value={val(s0.by_session?.MIDDAY?.net_pnl)} />
          <Stat label="Afternoon (13:30 - 15:35)" value={val(s0.by_session?.AFTERNOON?.net_pnl)} />
        </div>
      </Panel>
      <AtmSignalsTable {...atm} session={session} now={now} onOpenChart={onOpenChart} compact={compact} />
      <Panel title="Active live positions">
        <Empty>{na ? 'Not applicable: no paper positions exist in MIA Insight.' : 'No active positions reported.'}</Empty>
      </Panel>
      <Panel title="Adaptive learning & quality gates">
        <Empty>{na ? 'Not applicable: no learning loop runs in MIA Insight (buyer / seller minimum score, daily loss breaker, ADX floor, OTT channel).' : DASH}</Empty>
      </Panel>
      <Panel title="Completed trades journal">
        {compact ? <div className={s.trackerCards}>
          {trades.length ? trades.map((t, i) => <article className={s.trackerTrade} key={t.id || i}>
            <strong>{t.symbol || DASH} · {t.role || DASH}</strong>
            <span>{t.strategy_type || DASH} · {String(t.entry_time || '').slice(11, 16) || DASH} → {String(t.exit_time || '').slice(11, 16) || DASH}</span>
            <span>Entry {rupees(t.entry_net_price, 1)} · Exit {rupees(t.exit_net_price, 1)} · Net {rupees(t.realized_pnl_inr)}</span>
            <span>{t.exit_reason || DASH}</span>
          </article>) : <Empty>{history.data?.reason || (na ? 'Not applicable.' : 'No closed trades recorded.')}</Empty>}
        </div> : <div className={s.tableWrap}>
          <table className={s.table}>
            <thead><tr>{JOURNAL_COLUMNS.map(c => <th key={c} className="left">{c}</th>)}</tr></thead>
            <tbody>
              {trades.length ? trades.map((t, i) => (
                <tr key={t.id || i}>
                  <td className="left">{t.symbol || DASH}</td><td className="left">{t.role || DASH}</td><td className="left">{t.strategy_type || DASH}</td>
                  <td className="left">{String(t.entry_time || '').slice(11, 16) || DASH} → {String(t.exit_time || '').slice(11, 16) || DASH}</td>
                  <td>{rupees(t.entry_net_price, 1)}</td><td>{rupees(t.exit_net_price, 1)}</td><td>{t.tqs_score ?? DASH}</td>
                  <td>{rupees(t.mfe_inr)}</td><td>{rupees(t.mae_inr)}</td><td>{rupees(t.gross_realized_pnl_inr)}</td>
                  <td>{rupees(t.brokerage_inr)}</td><td>{rupees(t.realized_pnl_inr)}</td><td className="left">{t.exit_reason || DASH}</td>
                </tr>))
                : <tr><td colSpan={JOURNAL_COLUMNS.length} className="center">{history.data?.reason || (na ? 'Not applicable.' : 'No closed trades recorded.')}</td></tr>}
            </tbody>
          </table>
        </div>}
      </Panel>
    </div>
  );
}

export default function TradeTrackerTab({ atm, session, now, onOpenChart, compact = false }) {
  const dash = usePoll(() => insightApi.trackerDashboard(), 'tracker', 30000);
  const history = usePoll(() => insightApi.trackerHistory(), 'tracker-history', 60000);
  return <TrackerView {...{ dash, history, atm, session, now, onOpenChart, compact }} />;
}
