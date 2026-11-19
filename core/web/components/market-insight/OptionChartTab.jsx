'use client';
import { useEffect, useState } from 'react';
import s from './MarketInsight.module.css';
import { indexName } from '@/lib/indices';
import AtmSignalsTable from './AtmSignalsTable';
import { cleanCandles } from './CandlesChart';
import PairedChart from '@/components/chart/PairedChart';
import { underlyingIdentity } from '@/components/chart/pairing';
import { INSIGHT_QUERIES, useInsight } from '@/hooks/useMarketInsight';
import { BtnGroup, BuildupPill, DataStateBar, Panel, Stat } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, isNum, lakhs, strike as fmtStrike } from './lib/format';
import { exactMoney, fixed } from '@/lib/ui-core/money.js';
import { chipTone, SYMBOLS } from './lib/labels';
import { plainCode } from '@/lib/plain-words';

// Original option_chart.js (OPTION PINESCRIPT CHART): index, CALLS / PUTS, ATM ± 2 strike pills (strike, tag, LTP,
// OTT state), the contract status banner (premium, OTT line, distance from OTT, OI and change, build-up, option ADX),
// the 5-minute candle chart with OTT / MAVG lines and buy / exit markers, the ADX & DMI panel and the ATM ± 2 table.
// MIA's service returns the candles but no option OTT / MAVG / ADX series or markers (indicators {}, signals []), so
// those parts say so instead of drawing invented lines; the OTT state per strike comes from the ATM signals payload.

export function strikePills(active, optionType) {
  return (active?.active_contracts || []).filter(c => c.option_type === optionType);
}

/** OTT reading of one contract from the ATM signals payload (null when that strike is outside ATM ± 2). */
export function ottFor(atmData, symbol, strike, optionType) {
  const entry = (atmData?.data || []).find(e => e.symbol === symbol);
  const row = (entry?.strikes_matrix || []).find(r => r.strike === strike);
  if (!row) return null;
  return optionType === 'CE' ? row.call : row.put;
}

export function optionCandles(payload) {
  return cleanCandles((payload?.data?.candles || []).map(c => ({
    time: c.timestamp ? Math.floor(Date.parse(c.timestamp) / 1000) : null, open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume, oi: c.oi,
  })));
}

export function OptionChartView({ symbol, setSymbol, optionType, setOptionType, strike, setStrike, active, candles, atm, session, now, onOpenChart }) {
  const pills = strikePills(active.data, optionType);
  const contract = pills.find(c => c.strike === strike);
  const bars = optionCandles(candles.data);
  const last = bars[bars.length - 1];
  const ott = ottFor(atm.data, symbol, strike, optionType);
  const meta = candles.data?.data || {};
  const label = `${indexName(symbol)} ${fmtStrike(strike)} ${optionType}`;
  const trigger = ott?.opt_above_ott === true ? 'Option above its OTT (rule reading, unvalidated)' : ott?.opt_above_ott === false ? 'Option under its OTT' : 'OTT reading n/a';
  return (
    <div className={s.column}>
      <Panel title="Option chart" actions={<span className="ui-chip" data-tone="ok">5-MIN CANDLES</span>}>
        <div className={s.headerGroup}>
          <span className={s.tiny}>Index:</span>
          <BtnGroup label="Option chart index" value={symbol} onChange={setSymbol} options={SYMBOLS.map(x => [x, indexName(x)])} />
          <span className={s.tiny}>Option:</span>
          <BtnGroup label="Option side" value={optionType} onChange={setOptionType} options={[['CE', 'Calls (CE)'], ['PE', 'Puts (PE)']]} />
        </div>
        <div className={s.headerGroup}>
          <span className={s.tiny}>ATM ± 2 strikes:</span>
          {pills.length ? pills.map(c => {
            const o = ottFor(atm.data, symbol, c.strike, optionType);
            return (
              <button key={c.strike} type="button" className={s.btn} aria-pressed={c.strike === strike} onClick={() => setStrike(c.strike)}>
                <strong>{fmtStrike(c.strike)}</strong> <span className="ui-chip">{c.strike_tag}</span> {exactMoney(c.ltp, { digits: 1 })}{' '}
                <span className={s.tiny}>{o?.opt_above_ott === true ? '▲ OTT' : o?.opt_above_ott === false ? '▼ OTT' : 'OTT n/a'}</span>
              </button>
            );
          }) : <span className={s.muted}>{active.error ? `Strikes unavailable: ${active.error}` : 'Loading ATM ± 2 strikes…'}</span>}
        </div>
        <DataStateBar data={active.data} error={active.error} loading={active.loading} session={session} now={now} />
      </Panel>
      <Panel title={`${label} (5-min option chart)`} actions={<span className="ui-chip" data-tone={chipTone(ott?.opt_above_ott ? 'bull' : 'neutral')}>{trigger}</span>}>
        <div className={s.stats}>
          <Stat label="Option premium (LTP)" value={exactMoney(contract?.ltp ?? last?.close)} sub={contract ? `bid ${exactMoney(contract.bid)} / ask ${exactMoney(contract.ask)}` : last ? 'last candle close' : undefined} />
          <Stat label="OTT line" value={DASH} sub="The data service sends no option OTT line value" />
          <Stat label="Distance from OTT" value={isNum(ott?.opt_distance) ? `+${fixed(ott.opt_distance, 2)} pts` : DASH} sub={ott ? trigger : 'Strike outside the ATM ± 2 signals'} />
          <Stat label="Open interest (OI)" value={lakhs(contract?.oi ?? last?.oi)} sub={`change ${lakhs(contract?.oi_chg, { sign: true })} (vs previous session close)`} />
          <div className={s.stat}><span className={s.statLabel}>Build-up (backend class)</span><BuildupPill value={contract?.buildup} side={optionType} />
            {contract?.iv != null ? <span className={s.statSub}>IV {fixed(contract.iv, 1)}</span> : null}</div>
          <Stat label="Option ADX" value={DASH} sub="Not provided for options by the data service" />
        </div>
        <div className={s.legend}>
          <span>OTT line: not available</span><span>MAVG line: not available</span><span>Buy / exit markers: not available (no option signals from the service)</span>
          {meta.tradingsymbol ? <span title={meta.tradingsymbol}>{label} · {meta.timeframe && meta.timeframe !== '5m' ? meta.timeframe : '5-minute'} candles</span> : null}
        </div>
        <DataStateBar data={candles.data ? { provider: meta.provider, source: meta.source } : null}
          error={candles.error} loading={candles.loading} session={session} now={now} />
        {/* T-1510 (owner 23 Oct: "chart should always show underlying and option charts together"): the option's own
            Insight candles below, its index on top (the paired chart: one time window, one crosshair, the same bar times) */}
        {bars.length ? <PairedChart pair={{mode: 'pair', underlying: underlyingIdentity(symbol),
          contract: {symbol: meta.tradingsymbol || label, exchange: 'NFO', label, kind: 'option', freezeKind: null}}}
          range="1D" timeframe="5minute" paneHeight={240}
          panes={{contract: {key: `${symbol}|${strike}|${optionType}`, closed: bars, candles: bars, label: `${label} candles`, title: label,
            meta: <p className={s.tiny}>Insight 5-minute candles{meta.source ? ` · ${plainCode(meta.source)}` : ''}</p>}}} />
          : <EmptyState state="waiting" what={`5-minute candles for ${label}`} />}
      </Panel>
      <Panel title="Option premium ADX & DMI momentum (5-min)">
        <EmptyState state="unavailable" title="ADX not available per option" reason="ADX is computed for the index only, not per option." />
      </Panel>
      <AtmSignalsTable {...atm} session={session} now={now} onOpenChart={onOpenChart} symbol={symbol} />
    </div>
  );
}

export default function OptionChartTab({ request, atm, session, now, onOpenChart }) {
  const [symbol, setSymbol] = useState(request?.symbol || 'NIFTY');
  const [optionType, setOptionType] = useState(request?.optionType || 'CE');
  const [strike, setStrike] = useState(request?.strike ?? null);
  useEffect(() => {
    if (!request) return;
    setSymbol(request.symbol); setOptionType(request.optionType); setStrike(request.strike);
  }, [request]);
  const active = useInsight(INSIGHT_QUERIES.activeStrikes(symbol));
  useEffect(() => {
    if (strike == null && active.data?.atm_strike != null) setStrike(active.data.atm_strike);
  }, [active.data, strike]);
  const candles = useInsight(INSIGHT_QUERIES.optionCandles(symbol, strike, optionType));
  const pickSymbol = v => { setSymbol(v); setStrike(null); };
  return <OptionChartView {...{ symbol, setSymbol: pickSymbol, optionType, setOptionType, strike, setStrike, active, candles, atm, session, now, onOpenChart }} />;
}
