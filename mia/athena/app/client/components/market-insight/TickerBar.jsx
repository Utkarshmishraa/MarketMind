import s from './MarketInsight.module.css';
import { Empty, Pill } from './ui';
import { DASH, fixed, isNum, pct, price, signed, clamp } from './lib/format';

// Original ticker_bar.js: one card per index (name, % badge, last, change, day-range bar with Low/High tooltip);
// clicking a card selects its pair. The original filled in a hard-coded price list when fewer than four indices came
// back and invented a ±0.5% range when low/high were missing; this page shows what the service sent, nothing else.
export function rangePosition(item) {
  if (!item || !isNum(item.last) || !isNum(item.low) || !isNum(item.high) || item.high <= item.low) return null;
  return clamp(((item.last - item.low) / (item.high - item.low)) * 100, 0, 100);
}

export default function TickerBar({ indices, vix, breadth, activeSymbols = [], onSelect, error }) {
  const rows = Array.isArray(indices) ? indices : [];
  if (!rows.length) return <Empty>{error ? `Index levels unavailable: ${error}` : 'Waiting for index levels from the Insight data service…'}</Empty>;
  return (
    <div>
      <div className={s.ticker}>
        {rows.map(item => {
          const up = isNum(item.percent_change) ? item.percent_change >= 0 : null;
          const pos = rangePosition(item);
          return (
            <button key={item.symbol} type="button" className={s.tickerCard} aria-pressed={activeSymbols.includes(item.symbol)}
              onClick={() => onSelect && onSelect(item.symbol)} data-symbol={item.symbol}>
              <span className={s.tickerRow}>
                <span className={s.small}><strong>{item.name || item.symbol}</strong></span>
                <Pill tone={up === null ? 'neutral' : up ? 'bull' : 'bear'}>{up === null ? DASH : `${up ? '▲' : '▼'} ${pct(item.percent_change)}`}</Pill>
              </span>
              <span className={s.tickerRow}>
                <span className={`${s.tickerPrice} ${s.mono}`}>{price(item.last)}</span>
                <span className={`${s.mono} ${up === null ? '' : up ? s.bull : s.bear}`}>{signed(item.change)}</span>
              </span>
              <span className={s.rangeBar} title={pos === null ? 'Day range not reported' : `Low: ${fixed(item.low, 1)} | High: ${fixed(item.high, 1)}`}>
                {pos !== null && <span className={s.rangeFill} style={{ width: `${pos}%`, display: 'block' }} />}
              </span>
              <span className={`${s.tiny} ${s.muted}`}>L {fixed(item.low, 1)} · H {fixed(item.high, 1)}</span>
            </button>
          );
        })}
      </div>
      <div className={`${s.tiny} ${s.muted}`} style={{ marginTop: 4 }}>
        India VIX {fixed(vix?.current, 2)} ({pct(vix?.percent_change)}) · Breadth {breadth?.advances ?? DASH} advancing / {breadth?.declines ?? DASH} declining
        {isNum(breadth?.constituents_quoted) ? ` (${breadth.constituents_quoted} constituents quoted)` : ''}
      </div>
    </div>
  );
}
