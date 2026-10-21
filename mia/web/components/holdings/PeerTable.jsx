'use client';

export default function PeerTable({ peers = [], holding = null, isOwned = false }) {
  if (!peers?.length) return null;

  const last = holding?.ltp ?? 0;
  const avg  = holding?.avgPrice ?? holding?.avgCost ?? 0;
  const pnlPct = avg > 0 ? ((last / avg) - 1) * 100 : 0;

  return (
    <div className="peer-table-wrap">
      <div className="peer-my-row">
        <div className="peer-my-symbol">{holding?.symbol || '—'}</div>
        <div className="peer-my-meta">
          {isOwned
            ? `Your position · LTP ₹${Number(last).toFixed(2)} · ${pnlPct >= 0 ? '+' : ''}${pnlPct.toFixed(2)}% vs cost`
            : `Selected stock · Current price ₹${Number(last).toFixed(2)}`}
        </div>
      </div>
      <table className="data-table peer-data-table">
        <thead>
          <tr>
            <th>Symbol</th>
            <th>Name</th>
            <th>Sector</th>
            <th>Relationship</th>
          </tr>
        </thead>
        <tbody>
          {peers.map((p) => (
            <tr key={p.symbol}>
              <td style={{ fontFamily: 'IBM Plex Mono, monospace', fontWeight: 700 }}>{p.symbol}</td>
              <td>{p.name}</td>
              <td><span className="peer-sector-tag">{p.sector}</span></td>
              <td style={{ color: '#9ab5a7', fontSize: 11 }}>Sector peer – monitor relative performance</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="peer-note">
        Live peer prices are enriched when the broker snapshot is refreshed. Use relative strength analysis to gauge {' '}
        {isOwned ? 'your position' : 'this stock'} versus the sector.
      </div>
    </div>
  );
}
