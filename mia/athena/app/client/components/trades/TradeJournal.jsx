'use client';
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {getTradeJournal, saveTradeReview} from '@/lib/api-client';
import Icon from '../ui/Icon';
import IconButton from '../ui/IconButton';
import styles from './TradeJournal.module.css';

const inr = value => Number.isFinite(Number(value))
  ? `${Number(value) < 0 ? '−' : ''}₹${Math.abs(Number(value)).toLocaleString('en-IN', {maximumFractionDigits: 2})}` : '—';
const istTime = iso => new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false});
const dayLabel = day => new Date(`${day}T12:00:00+05:30`).toLocaleDateString('en-IN', {timeZone: 'Asia/Kolkata', weekday: 'short', day: 'numeric', month: 'short'});
const tone = value => (Number(value) > 0 ? 'up' : Number(value) < 0 ? 'down' : 'flat');

export function useTradeJournal() {
  const [session, setSession] = useState('');
  const [state, setState] = useState({data: null, error: ''});
  const autoJumped = useRef(false);
  const latestRequest = useRef(0);
  const load = useCallback(async () => {
    const requestId = ++latestRequest.current;
    try {
      const data = await getTradeJournal(session);
      if (requestId !== latestRequest.current) return;
      // With no fills today (weekend, holiday, no trading), open the most recent captured session once.
      const latest = data.available_sessions?.[0];
      if (!session && !autoJumped.current && !data.items?.length && latest && latest !== data.session_date) {
        autoJumped.current = true;
        setSession(latest);
        return;
      }
      setState({data, error: ''});
    } catch {
      if (requestId === latestRequest.current) setState(previous => ({...previous, error: 'Trade capture unavailable'}));
    }
  }, [session]);
  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, 60_000);
    return () => clearInterval(timer);
  }, [load]);
  return {...state, session, setSession, reload: load};
}

export function summarise(data) {
  const items = data?.items || [], pairs = data?.pairs || [];
  const byId = new Map(items.map(item => [item.trade_id, item]));
  const trades = pairs.map(pair => {
    const entry = byId.get(pair.entry_trade_id), exit = byId.get(pair.exit_trade_id);
    const minutes = Math.max(0, Math.round((Date.parse(pair.exit_at) - Date.parse(pair.entry_at)) / 60000));
    return {...pair, side: entry?.side === 'SELL' ? 'Short' : 'Long', entryPrice: entry?.price, exitPrice: exit?.price, minutes};
  }).sort((a, b) => Date.parse(a.exit_at) - Date.parse(b.exit_at));
  const bySymbol = [...trades.reduce((map, trade) => {
    const row = map.get(trade.symbol) || {symbol: trade.symbol, pnl: 0, count: 0};
    row.pnl += trade.gross_pnl; row.count += 1; map.set(trade.symbol, row); return map;
  }, new Map()).values()].sort((a, b) => b.pnl - a.pnl);
  const decided = (data?.wins || 0) + (data?.losses || 0);
  const best = trades.reduce((top, trade) => (!top || trade.gross_pnl > top.gross_pnl ? trade : top), null);
  const worst = trades.reduce((low, trade) => (!low || trade.gross_pnl < low.gross_pnl ? trade : low), null);
  return {
    trades, bySymbol, best, worst,
    winRate: decided ? (data.wins / decided) * 100 : null,
    buys: items.filter(item => item.side === 'BUY').length, sells: items.filter(item => item.side === 'SELL').length,
  };
}

function ReviewForm({fill, data, onSaved}) {
  const [note, setNote] = useState(data?.notes?.[fill.trade_id] || {system_decision_id: '', liquid_observation: '', lesson: ''});
  const [status, setStatus] = useState('');
  async function save(event) {
    event.preventDefault();
    try { await saveTradeReview(fill.trade_id, {...note, session_date: data?.session_date}); setStatus('Saved'); onSaved(); }
    catch { setStatus('Could not save review'); }
  }
  return (
    <form className={styles.review} onSubmit={save} aria-label={`Review ${fill.symbol} ${fill.side}`}>
      <strong>{fill.symbol} · {fill.side} {fill.quantity} @ {inr(fill.price)} · {istTime(fill.at)}</strong>
      {[['lesson', 'What to repeat or improve', 1000], ['liquid_observation', 'What Liquid showed (optional)', 1000], ['system_decision_id', 'System decision ID (optional)', 120]].map(([key, label, max]) => (
        <label key={key}>{label}<input maxLength={max} value={note[key] || ''} onChange={e => setNote({...note, [key]: e.target.value})} /></label>
      ))}
      <div className={styles.reviewActions}><button type="submit">Save review</button><span role="status">{status}</span></div>
    </form>
  );
}

export function TradeJournalDialog({journal, onClose}) {
  const {data, error, session, setSession, reload} = journal;
  const [reviewing, setReviewing] = useState('');
  const closeRef = useRef(null);
  const dialogRef = useRef(null);
  const summary = useMemo(() => summarise(data), [data]);
  useEffect(() => {
    const previous = document.activeElement;
    closeRef.current?.querySelector('button')?.focus();
    const onKey = event => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== 'Tab') return;
      const controls = [...(dialogRef.current?.querySelectorAll('button:not([disabled]),a[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])') || [])]
        .filter(node => node.getClientRects().length);
      if (!controls.length) {
        event.preventDefault();
        return;
      }
      const first = controls[0], last = controls[controls.length - 1];
      if (!dialogRef.current?.contains(document.activeElement)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
        return;
      }
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      if (previous?.isConnected) previous.focus?.();
    };
  }, [onClose]);
  const sessions = (data?.available_sessions || []).slice(0, 8);
  const selected = data?.session_date || session;
  const unavailable = error || data?.status === 'UNAVAILABLE' || data?.status === 'UNCONFIGURED';
  const items = data?.items || [];
  const reviewed = data?.report?.reviewed_fills || 0;
  const fill = items.find(item => item.trade_id === reviewing);

  return (
    <div className={styles.backdrop} onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
      <section ref={dialogRef} className={styles.dialog} role="dialog" aria-modal="true" aria-labelledby="trade-journal-title">
        <header className={styles.head}>
          <h2 id="trade-journal-title">My trades</h2>
          <span className={styles.info} tabIndex={0} title={(data?.limitations || ['Gross results before fees; same-day FIFO matching only.']).join(' ')}>
            <Icon name="info" size={14} /> Gross · before fees
          </span>
          <nav className={styles.sessions} aria-label="Captured sessions">
            {sessions.map(day => <button key={day} type="button" aria-pressed={day === selected} onClick={() => setSession(day)}>{dayLabel(day)}</button>)}
            <input type="date" aria-label="Choose another session" value={session} max={new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'})} onChange={e => setSession(e.target.value)} />
          </nav>
          <span ref={closeRef} className={styles.close}><IconButton icon="close" label="Close" onClick={onClose} /></span>
        </header>

        {unavailable ? (
          <p className={styles.notice} role="alert">Trade capture is unavailable{data?.status === 'UNCONFIGURED' ? ' — no Kite credentials are configured' : ' — the Kite session may need a refresh in Settings'}. Previously captured sessions appear once the broker read succeeds.</p>
        ) : !data ? <p className={styles.empty}>Loading trades…</p> : (
          <>
            <section className={styles.stats} aria-label="Session summary">
              <div data-tone={tone(data.gross_pnl)}><span>Gross P&amp;L</span><strong>{inr(data.gross_pnl)}</strong><small>{summary.trades.length} round trips</small></div>
              <div><span>Win rate</span><strong>{summary.winRate == null ? '—' : `${summary.winRate.toFixed(0)}%`}</strong>
                <small>{data.wins || 0} won · {data.losses || 0} lost{data.flat ? ` · ${data.flat} flat` : ''}</small>
                {summary.winRate != null && <i className={styles.bar}><b style={{width: `${summary.winRate}%`}} /></i>}</div>
              <div data-tone={tone(summary.best?.gross_pnl)}><span>Best</span><strong>{summary.best ? inr(summary.best.gross_pnl) : '—'}</strong><small>{summary.best?.symbol || 'No round trips'}</small></div>
              <div data-tone={tone(summary.worst?.gross_pnl)}><span>Worst</span><strong>{summary.worst ? inr(summary.worst.gross_pnl) : '—'}</strong><small>{summary.worst?.symbol || 'No round trips'}</small></div>
              <div><span>Fills</span><strong>{items.length}</strong><small>{summary.buys} buy · {summary.sells} sell</small></div>
              <div><span>Reviewed</span><strong>{reviewed}/{items.length}</strong><small>{items.length && reviewed < items.length ? 'Add lessons below' : items.length ? 'All reviewed' : '—'}</small></div>
            </section>

            {!items.length ? (
              <p className={styles.empty}>No fills captured for {dayLabel(selected)}.{sessions.length ? ' Pick a captured session above.' : ' Fills are captured from Kite during market days; earlier history is not available.'}</p>
            ) : (
              <div className={styles.body}>
                <section aria-label="Round trips" className={styles.tableWrap}>
                  <h3>Round trips <small>same-day FIFO</small></h3>
                  {summary.trades.length ? (
                    <table>
                      <thead><tr><th>Symbol</th><th>Side</th><th>Qty</th><th>Entry → exit</th><th>Held</th><th className={styles.num}>Gross</th></tr></thead>
                      <tbody>{summary.trades.map(trade => (
                        <tr key={`${trade.entry_trade_id}-${trade.exit_trade_id}`}>
                          <td><b>{trade.symbol}</b></td><td>{trade.side}</td><td>{trade.quantity}</td>
                          <td title={`${istTime(trade.entry_at)} → ${istTime(trade.exit_at)} IST`}>{inr(trade.entryPrice)} → {inr(trade.exitPrice)}</td>
                          <td>{trade.minutes < 60 ? `${trade.minutes}m` : `${Math.floor(trade.minutes / 60)}h ${trade.minutes % 60}m`}</td>
                          <td className={styles.num} data-tone={tone(trade.gross_pnl)}>{inr(trade.gross_pnl)}</td>
                        </tr>))}
                      </tbody>
                    </table>
                  ) : <p className={styles.emptySmall}>No closed round trips — positions may be open or carried overnight.</p>}
                </section>

                <aside className={styles.side}>
                  {summary.bySymbol.length > 0 && (
                    <section aria-label="By symbol">
                      <h3>By symbol</h3>
                      <ul className={styles.symbols}>{summary.bySymbol.map(row => {
                        const scale = Math.max(...summary.bySymbol.map(r => Math.abs(r.pnl)), 1);
                        return <li key={row.symbol} data-tone={tone(row.pnl)}><span>{row.symbol} <small>×{row.count}</small></span><i style={{width: `${(Math.abs(row.pnl) / scale) * 100}%`}} /><b>{inr(row.pnl)}</b></li>;
                      })}</ul>
                    </section>
                  )}
                  <section aria-label="Fills">
                    <h3>Fills <small>{reviewed} reviewed</small></h3>
                    <ol className={styles.fills}>{items.slice().sort((a, b) => Date.parse(a.at) - Date.parse(b.at)).map(item => (
                      <li key={item.trade_id} data-reviewed={Boolean(data.notes?.[item.trade_id]) || undefined}>
                        <time>{istTime(item.at)}</time><b>{item.symbol}</b><span data-side={item.side}>{item.side} {item.quantity}</span><span>{inr(item.price)}</span>
                        <IconButton icon={data.notes?.[item.trade_id] ? 'list' : 'news'} label={data.notes?.[item.trade_id] ? 'Edit review' : 'Add review'} pressed={reviewing === item.trade_id}
                          onClick={() => setReviewing(reviewing === item.trade_id ? '' : item.trade_id)} />
                      </li>))}
                    </ol>
                    {fill && <ReviewForm key={fill.trade_id} fill={fill} data={data} onSaved={reload} />}
                  </section>
                </aside>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
