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
// core's service returns the candles but no option OTT / MAVG / ADX series or markers (indicators {}, signals []), so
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

/** T-3986 (live 17 Nov 2026: 'The data service sends no option OTT line value' and 'OTT line: not available' beside
 *  'Option above its OTT', and 'OTT n/a' on every BANKEX strike): what the service's OTT reading of one option says.
 *  The service sends the reading (above or under its OTT) and, while above, the distance; it never sends the line's
 *  value. No reading (the strike or the index is outside the readings sent) = null: no verdict, no arrow, no "n/a". */
export function ottReading(ott) {
  const above = ott?.opt_above_ott;
  if (above !== true && above !== false) return null;
  return {above, arrow: above ? '▲ OTT' : '▼ OTT', short: above ? 'Above its OTT' : 'Under its OTT',
    words: `Option ${above ? 'above' : 'under'} its OTT (rule reading, unvalidated)`,
    distance: above && isNum(ott.opt_distance) ? `+${fixed(ott.opt_distance, 2)} pts` : null};
}

/** Owner 19 Nov 2026: the session the candles are of, in words, when it is not today's (core market_data/chain.option_candle_session: a chain
 *  served stale reads the latest session and says which); '' for today's session or an older read without the field. Pure. */
export function otherSession(data) {
  const words = typeof data?.session_words === 'string' ? data.session_words : '';
  return words && words !== "today's session" ? words : '';
}

/** T-3986 ('Waiting for 5-minute candles for BANKEX 70300 CE' two hours into the session): the candle pane's empty
 *  state. Waiting only while the read is out; a read that answered with no candles says so; a failed read says why. */
export function candlesEmpty(candles, label) {
  const when = otherSession(candles?.data?.data);
  if (candles?.error) return {state: 'unavailable', title: `5-minute candles for ${label} could not be read`, reason: String(candles.error)};
  if (candles?.data && !candles.loading) {
    return {state: 'none', title: `No 5-minute candles for ${label} ${when ? `in ${when}` : 'today'}`,
      reason: `The data service answered with no candles: no trade is recorded for this contract ${when ? `in ${when}` : 'today'}.`};
  }
  return {state: 'waiting', what: `5-minute candles for ${label}`};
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
  const reading = ottReading(ott);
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
            const o = ottReading(ottFor(atm.data, symbol, c.strike, optionType));
            return (
              <button key={c.strike} type="button" className={s.btn} aria-pressed={c.strike === strike} onClick={() => setStrike(c.strike)}>
                <strong>{fmtStrike(c.strike)}</strong> <span className="ui-chip">{c.strike_tag}</span> {exactMoney(c.ltp, { digits: 1 })}{' '}
                {o ? <span className={s.tiny} data-ott={o.above ? 'above' : 'under'}>{o.arrow}</span> : null}
              </button>
            );
          }) : <span className={s.muted}>{active.error ? `Strikes unavailable: ${active.error}` : 'Loading ATM ± 2 strikes…'}</span>}
        </div>
        <DataStateBar data={active.data} error={active.error} loading={active.loading} session={session} now={now} />
      </Panel>
      <Panel title={`${label} (5-min option chart)`} actions={reading ? <span className="ui-chip" data-testid="option-ott-verdict" data-tone={chipTone(reading.above ? 'bull' : 'neutral')}>{reading.words}</span> : null}>
        <div className={s.stats}>
          <Stat label="Option premium (LTP)" value={exactMoney(contract?.ltp ?? last?.close)} sub={contract ? `bid ${exactMoney(contract.bid)} / ask ${exactMoney(contract.ask)}` : last ? 'last candle close' : undefined} />
          <Stat label="OTT line" value={reading ? reading.short : DASH}
            sub={reading ? 'The service’s reading only: it sends no line value, so no line is drawn' : 'No OTT reading is sent for this option'} />
          <Stat label="Distance from OTT" value={reading?.distance || DASH}
            sub={!reading ? 'No OTT reading for this option' : reading.above ? 'Above its OTT by this much' : 'Sent only while the option is above its OTT'} />
          <Stat label="Open interest (OI)" value={lakhs(contract?.oi ?? last?.oi)} sub={`change ${lakhs(contract?.oi_chg, { sign: true })} (vs previous session close)`} />
          <div className={s.stat}><span className={s.statLabel}>Build-up (backend class)</span><BuildupPill value={contract?.buildup} side={optionType} />
            {contract?.iv != null ? <span className={s.statSub}>IV {fixed(contract.iv, 1)}</span> : null}</div>
          <Stat label="Option ADX" value={DASH} sub="Not provided for options by the data service" />
        </div>
        <div className={s.legend}>
          <span>OTT line: not drawn (the service sends its reading, not the line)</span><span>MAVG line: not available</span><span>Buy / exit markers: not available (no option signals from the service)</span>
          {meta.tradingsymbol ? <span title={meta.tradingsymbol}>{label} · {meta.timeframe && meta.timeframe !== '5m' ? meta.timeframe : '5-minute'} candles{otherSession(meta) ? ` · ${otherSession(meta)}, not today` : ''}</span> : null}
        </div>
        <DataStateBar data={candles.data ? { provider: meta.provider, source: meta.source } : null}
          error={candles.error} loading={candles.loading} session={session} now={now} />
        {/* T-1510 (owner 23 Oct: "chart should always show underlying and option charts together"): the option's own
            Insight candles below, its index on top (the paired chart: one time window, one crosshair, the same bar times) */}
        {bars.length ? <PairedChart pair={{mode: 'pair', underlying: underlyingIdentity(symbol),
          contract: {symbol: meta.tradingsymbol || label, exchange: 'NFO', label, kind: 'option', freezeKind: null}}}
          range="1D" timeframe="5minute" paneHeight={240}
          panes={{contract: {key: `${symbol}|${strike}|${optionType}`, closed: bars, candles: bars, label: `${label} candles`, title: label,
            meta: <p className={s.tiny}>Insight 5-minute candles{otherSession(meta) ? ` · ${otherSession(meta)}` : ''}{meta.source ? ` · ${plainCode(meta.source)}` : ''}</p>}}} />
          : <EmptyState {...candlesEmpty(candles, label)} />}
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
