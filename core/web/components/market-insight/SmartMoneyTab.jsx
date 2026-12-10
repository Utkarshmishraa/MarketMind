import s from './MarketInsight.module.css';
import { useContext } from 'react';
import { DataStateBar, Dial, Panel, Stat, PageSpotContext, pageSpotOf } from './ui';
import { chainWalls } from '@/lib/option-context';
import { DASH, enumLabel, isNum, price, strike as fmtStrike } from './lib/format';
import { exactMoney } from '@/lib/ui-core/money.js';
import { AGREEMENT_LABEL, AGREEMENT_NOTE, chipTone } from './lib/labels';
import { indexName } from '@/lib/indices';

// Original smart_money.js (SMART MONEY & WALLS), per symbol: header with spot, the "institutional conviction" dial
// with bias and label, net capital flow (PE writing flow, CE writing flow, bias) and defense walls & straddle (range,
// largest put OI, largest call OI, ATM straddle with decay; T-898: OI shows neither a floor nor a resistance). T-372: the dial is the service's agreement index of
// the classed OI-change premium (conviction_score is an alias of it), "writing flow" is the SHORT_BUILDUP class
// premium, consistent with writing, and nothing here is a statement about institutions. Walls come from OI analytics.

// R11-15 (T-2710): the one money format; a gain keeps its '+', a loss the true minus
export const crore = v => (isNum(v) ? `${exactMoney(v, { sign: true })} Cr` : DASH);

export function SmartMoneyBlock({ symbol, sm, oiData, error, loading, session, now }) {
  const pageSpot = useContext(PageSpotContext);   // T-4191: the page's one spot
  const d = sm || {};
  const walls = chainWalls(oiData);   // T-2507 audit M9: the one walls reader
  const straddle = oiData?.straddle || d.straddle || null;
  const agreement = isNum(d.agreement_index) ? d.agreement_index : null;
  const tone = d.bias === 'BULLISH' ? 'bull' : d.bias === 'BEARISH' ? 'bear' : undefined;
  return (
    <div className={s.column}>
      <div className={s.colHead}>
        <span className={s.colTitle}>{indexName(symbol)} OI-change premium flow</span>
        <span className={`${s.mono} ${s.small}`}>SPOT: {price(pageSpotOf(pageSpot, symbol, oiData?.spot_price), 1)}</span>
      </div>
      <DataStateBar data={sm} error={error} loading={loading} session={session} now={now} />
      <Panel title={`Flow ${AGREEMENT_LABEL.toLowerCase()}`}>
        <Dial value={agreement} label={`${AGREEMENT_LABEL} / 100`} tone={tone} />
        <div style={{ textAlign: 'center' }}><span className="ui-chip" data-tone={chipTone(tone || 'watch')}>{enumLabel(d.bias)}</span></div>
        <p className={`${s.small} ${s.muted}`} style={{ textAlign: 'center' }}>{d.label || DASH}</p>
        <p className={s.caveat}>{d.agreement_note || AGREEMENT_NOTE}</p>
      </Panel>
      <Panel title="Net classed premium flow" actions={<span className="ui-chip" data-tone={chipTone(tone)}>{crore(d.net_flow_cr)} net</span>}>
        <div className={s.stats}>
          <Stat label="PE short-buildup premium (consistent with put writing)" tone="bull" value={crore(d.pe_flow_cr)} />
          <Stat label="CE short-buildup premium (consistent with call writing)" tone="bear" value={crore(d.ce_flow_cr)} />
          <Stat label="Flow bias" tone={tone} value={enumLabel(d.bias)} sub={`bullish classes ${crore(d.bullish_flow_cr)} · bearish ${crore(d.bearish_flow_cr)}`} />
        </div>
        {d.by_class_cr ? <div className={`${s.tiny} ${s.muted}`}>By class: {Object.entries(d.by_class_cr).map(([k, v]) => `${enumLabel(k)} ${crore(v)}`).join(' · ')}</div> : null}
        {d.flow_definition ? <p className={s.caveat}>{d.flow_definition}</p> : null}
      </Panel>
      <Panel title="Largest OI & straddle" actions={<span className="ui-chip" data-tone="act">Range: {isNum(walls.rangePts) ? `${walls.rangePts} pts` : DASH}</span>}>
        <div className={s.stats}>
          <Stat label="Largest put OI" value={walls.put ? `${fmtStrike(walls.put.strike)} PE` : DASH} sub={enumLabel(walls.put?.strength)} />
          <Stat label="Largest call OI" value={walls.call ? `${fmtStrike(walls.call.strike)} CE` : DASH} sub={enumLabel(walls.call?.strength)} />
          <Stat label="ATM straddle" tone="watch" value={straddle ? `${exactMoney(straddle.combined_premium)} (${isNum(straddle.decay_pct) ? `${straddle.decay_pct}%` : DASH})` : DASH}
            sub={straddle ? `${enumLabel(straddle.status)}${isNum(straddle.atm_strike) ? ` · ATM ${fmtStrike(straddle.atm_strike)}` : ''}` : undefined} />
        </div>
        {walls.caveat ? <p className={s.caveat}>{walls.caveat}</p> : null}
        {isNum(d.max_pain) ? <p className={s.tiny}>Max pain (descriptive only): {fmtStrike(d.max_pain)}</p> : null}
      </Panel>
    </div>
  );
}

export default function SmartMoneyTab({ symbols, smartMoney, oi, session, now }) {
  return (
    <div className={s.dual}>
      {symbols.map((sym, i) => <SmartMoneyBlock key={sym} symbol={sym} sm={smartMoney[i]?.data} error={smartMoney[i]?.error}
        loading={smartMoney[i]?.loading} oiData={oi[i]?.data} session={session} now={now} />)}
    </div>
  );
}

