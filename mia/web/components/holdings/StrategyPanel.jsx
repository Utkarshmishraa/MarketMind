'use client';

const STRAT_META = {
  ema_cross:      { color: '#ffd700', bg: 'rgba(255,215,0,0.1)' },
  bb_mean_revert: { color: '#00bcd4', bg: 'rgba(0,188,212,0.1)' },
  rsi_ema:        { color: '#9aa9bd', bg: 'rgba(154,169,189,0.1)' },
  macd_cross:     { color: '#f6f0a0', bg: 'rgba(246,240,160,0.1)' },
  supertrend:     { color: '#e040fb', bg: 'rgba(224,64,251,0.1)' },
  golden_cross:   { color: '#c9b3ff', bg: 'rgba(201,179,255,0.1)' },
};

function BacktestBar({ label, value, total, color }) {
  const pct = total > 0 ? Math.min(100, (value / total) * 100) : 0;
  return (
    <div style={{ marginBottom: 6 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--muted)', marginBottom: 3 }}>
        <span>{label}</span>
        <span style={{ color }}>{value}</span>
      </div>
      <div style={{ height: 5, background: 'var(--surface-soft)', borderRadius: 4 }}>
        <div style={{ width: `${pct}%`, height: '100%', background: color, borderRadius: 4 }} />
      </div>
    </div>
  );
}

export default function StrategyPanel({ strategies = [], activeSignals = [], formatPrice, onStrategyChange }) {
  return (
    <div className="strategy-panel">
      <div className="strategy-selector">
        {strategies.map(s => {
          const meta = STRAT_META[s.id] || { color: 'var(--muted)', bg: 'rgba(154,181,167,0.1)' };
          const isActive = activeSignals === s.signals;
          return (
            <button
              key={s.id}
              className={`strategy-btn${isActive ? ' active' : ''}`}
              style={{
                borderColor: meta.color,
                background: isActive ? meta.bg : undefined,
                color: isActive ? meta.color : undefined,
              }}
              onClick={() => onStrategyChange && onStrategyChange(s)}
              title={s.description}
            >
              {s.name}
            </button>
          );
        })}
      </div>

      {strategies.map(s => {
        const meta = STRAT_META[s.id] || { color: 'var(--muted)', bg: 'rgba(154,181,167,0.1)' };
        const bt = s.backtest || {};
        const isActive = activeSignals === s.signals;
        if (!isActive) return null;

        return (
          <div key={s.id} className="strategy-detail" style={{ borderColor: meta.color }}>
            <p className="strategy-desc">{s.description}</p>

            <div className="strategy-metrics">
              <div className="strat-metric">
                <div className="strat-metric-label">Total Trades</div>
                <div className="strat-metric-value" style={{ color: meta.color }}>{bt.totalTrades}</div>
              </div>
              <div className="strat-metric">
                <div className="strat-metric-label">Win Rate</div>
                <div className="strat-metric-value" style={{ color: bt.winRate >= 50 ? 'var(--up)' : 'var(--down)' }}>{bt.winRate}%</div>
              </div>
              <div className="strat-metric">
                <div className="strat-metric-label">Total Return</div>
                <div className="strat-metric-value" style={{ color: bt.totalReturnPct >= 0 ? 'var(--up)' : 'var(--down)' }}>{bt.totalReturnPct > 0 ? '+' : ''}{bt.totalReturnPct}%</div>
              </div>
              <div className="strat-metric">
                <div className="strat-metric-label">Wins / Losses</div>
                <div className="strat-metric-value">{bt.wins} / {bt.losses}</div>
              </div>
              {bt.openTradePnlPct != null && (
                <div className="strat-metric">
                  <div className="strat-metric-label">Open Trade PnL</div>
                  <div className="strat-metric-value" style={{ color: bt.openTradePnlPct >= 0 ? 'var(--up)' : 'var(--down)' }}>{bt.openTradePnlPct > 0 ? '+' : ''}{bt.openTradePnlPct}%</div>
                </div>
              )}
            </div>

            {bt.totalTrades > 0 && (
              <BacktestBar label="Win rate" value={bt.wins} total={bt.totalTrades} color={meta.color} />
            )}

            {(s.signals || []).length > 0 && (
              <div style={{ marginTop: 12 }}>
                <div className="strategy-sub-title">Recent Signals</div>
                <table className="signals-table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Signal</th>
                      <th>Price</th>
                      <th>Note</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...s.signals].reverse().slice(0, 8).map((sig, i) => (
                      <tr key={i}>
                        <td style={{ fontFamily: 'IBM Plex Mono, monospace', fontSize: 11 }}>{sig.date}</td>
                        <td>
                          <span className={`signal-pill ${sig.signal === 'BUY' ? 'sig-buy' : 'sig-sell'}`}>{sig.signal}</span>
                        </td>
                        <td style={{ fontFamily: 'IBM Plex Mono, monospace', fontSize: 11 }}>₹{formatPrice(sig.price)}</td>
                        <td style={{ color: 'var(--muted)', fontSize: 11 }}>{sig.note}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {bt.openTrade && (
              <div className="open-trade-banner">
                <span>🟢 Open trade entered {bt.openTrade.entryDate} at ₹{formatPrice(bt.openTrade.entry)}</span>
                {bt.openTradePnlPct != null && (
                  <strong style={{ color: bt.openTradePnlPct >= 0 ? 'var(--up)' : 'var(--down)', marginLeft: 10 }}>
                    {bt.openTradePnlPct > 0 ? '+' : ''}{bt.openTradePnlPct}% unrealised
                  </strong>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
