'use client';
import { useState } from 'react';
import s from './MarketInsight.module.css';
import CandlesChart, { cleanCandles, istEpoch } from './CandlesChart';
import { INSIGHT_QUERIES, useInsight } from '@/hooks/useMarketInsight';
import { BtnGroup, DataStateBar, Panel, Pill } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import {  } from './lib/format';
import { fixed } from '@/lib/ui-core/money.js';
import { SYMBOLS } from './lib/labels';

// Original index_chart.js (INDEX PINESCRIPT CHART): index (4) and interval (1/3/5/15 min) selectors, live candles.
// The original read `trend` from /api/smart-oi/trend, which MIA's service does not return (it returns `candles`), so
// the MIA copy of the original drew nothing; this page reads `candles`. They are built from the recorded minute
// snapshots of the index level, not exchange OHLC bars, and are labelled so.

export function indexCandles(payload) {
  const day = payload?.trade_date;
  return cleanCandles((payload?.candles || []).map(c => ({ time: istEpoch(day, c.time), open: c.open, high: c.high, low: c.low, close: c.close })));
}

export function IndexChartView({ symbol, setSymbol, interval, setInterval, data, error, loading, session, now }) {
  const candles = indexCandles(data);
  const last = candles[candles.length - 1];
  return (
    <div className={s.column}>
      <Panel title="Index chart" actions={<Pill tone={data?.source === 'KITE_LIVE' ? 'live' : 'neutral'}>{data?.source === 'KITE_LIVE' ? 'LIVE CANDLES' : 'RECORDED CANDLES'}</Pill>}>
        <div className={s.headerGroup}>
          <span className={s.tiny}>Index:</span>
          <BtnGroup label="Index chart symbol" value={symbol} onChange={setSymbol} options={SYMBOLS.map(x => [x, x])} />
          <span className={s.tiny}>Interval:</span>
          <BtnGroup label="Index chart interval" value={interval} onChange={setInterval} options={[1, 3, 5, 15].map(m => [m, `${m}M`])} />
        </div>
        <DataStateBar data={data} error={error} loading={loading} session={session} now={now} />
        <p className={s.caveat}>Candles are built from the recorded minute snapshots of the index level ({data?.trade_date || 'no day'}), not exchange OHLC bars.</p>
        {last ? <div className={s.hud}>
          <span>{symbol} last candle {data?.candles?.[data.candles.length - 1]?.time} IST</span>
          <span>O <b>{fixed(last.open, 1)}</b></span><span>H <b>{fixed(last.high, 1)}</b></span>
          <span>L <b>{fixed(last.low, 1)}</b></span><span>C <b>{fixed(last.close, 1)}</b></span><span>{candles.length} candles</span>
        </div> : null}
      </Panel>
      <Panel>
        {candles.length ? <CandlesChart candles={candles} contractKey={`${symbol}|${interval}`} height={420} label={`${symbol} ${interval}-minute candles`} />
          : <EmptyState state="waiting" what={`recorded candles for ${symbol}`} reason={data?.reason} />}
      </Panel>
    </div>
  );
}

export default function IndexChartTab({ session, now, initialSymbol = 'NIFTY' }) {
  const [symbol, setSymbol] = useState(initialSymbol);
  const [interval, setIntervalMin] = useState(5);
  const q = useInsight(INSIGHT_QUERIES.smartOiTrend(symbol, interval, null, 'ALL', 5000));
  return <IndexChartView symbol={symbol} setSymbol={setSymbol} interval={interval} setInterval={setIntervalMin} session={session} now={now} {...q} />;
}
