'use client';
import { useContext } from 'react';
import s from './MarketInsight.module.css';
import AtmSignalsTable from './AtmSignalsTable';
import { DataStateBar, Dial, Panel, PageSpotContext, pageSpotOf } from './ui';
import { DASH, isNum, price } from './lib/format';
import { AGREEMENT_LABEL, AGREEMENT_NOTE, chipTone, DECISION_SUPPORT, RULE_MATCH, UNCALIBRATED } from './lib/labels';
import { plainText } from '@/lib/plain-words';
import Icon from '@/components/ui/Icon';
import { indexName } from '@/lib/indices';

// Original signal_radar.js (SIGNAL RADAR & TRADE GUIDE): the ATM ± 2 table on top, then per symbol: regime banner,
// confluence score dial, direction, state and four factor bars (T-898: the strategy tabs and cards are removed). T-372 wording: the banner's "CERTAINTY %" is the service's agreement index
// (market_certainty_pct is only an alias of it), "AI top pick" is the highest-scoring rule match, POP is a
// risk-neutral model value. Strategies are decision support, never orders.

const FACTORS = [['positioning_score', 'Positioning', 'positioning'], ['price_action_score', 'Price action', 'price_action'],
  ['wall_proximity_score', 'Largest-OI position (shown, not voted)', 'wall_proximity'], ['straddle_decay_score', 'Straddle decay', 'straddle_decay']];

// T-898 (audit M25b, lead decision 17 Oct 2026): the original radar's seller iron condor ("Sell … PE and … CE; buy …") and
// buyer card ("Buy … near …") with targets, stops and a model POP were strategy suggestions with advice verbs. They are
// removed here and in the service (signals_api STRATEGY_REMOVED); only the score breakdown stays, labelled UNCALIBRATED.
export const STRATEGIES_REMOVED = 'No strategy suggestion, target, stop or probability is shown here.';

export function SignalBlock({ symbol, sig, spot, error, loading, session, now }) {
  const pageSpot = useContext(PageSpotContext);   // T-4191: the page's one spot
  const d = sig || {};
  const dir = d.direction;
  const tone = dir === 'BULLISH' ? 'bull' : dir === 'BEARISH' ? 'bear' : undefined;
  const agreement = isNum(d.agreement_index) ? d.agreement_index : null;   // never the certainty alias under another name
  const weights = d.factor_notes?.weights_pct || d.weights?.groups || {};
  const cut = d.cutoffs || {};
  return (
    <div className={s.column}>
      <div className={s.colHead}>
        <span className={s.colTitle}><Icon name="bolt" size={13} /> {indexName(symbol)} rule readings</span>
        <span className={`${s.mono} ${s.small}`}>SPOT: {price(pageSpotOf(pageSpot, symbol, spot), 1)}</span>
      </div>
      <DataStateBar data={sig} error={error} loading={loading} session={session} now={now} />
      <Panel title={d.regime_title ? plainText(d.regime_title) : 'Readings not reported'}
        actions={<span className="ui-chip" data-tone="act" title={d.agreement_note || AGREEMENT_NOTE}>{AGREEMENT_LABEL}: {agreement === null ? DASH : `${Math.round(agreement)} / 100`}</span>}>
        <p className={s.small}>{d.regime_description ? plainText(d.regime_description) : DASH}</p>
        <p className={s.caveat}>{d.agreement_note || AGREEMENT_NOTE}</p>
      </Panel>
      <Panel title={`Confluence score & radar (${UNCALIBRATED})`}>
        <Dial value={d.confluence_score} label={`score / 100 (${UNCALIBRATED})`} tone={tone} />
        <div style={{ textAlign: 'center' }}>
          <span className="ui-chip" data-tone={chipTone(tone || 'watch')}>{dir || 'NO DIRECTION'} {dir === 'BULLISH' ? '▲' : dir === 'BEARISH' ? '▼' : '◆'}</span>
          <div className={s.small}>STATE: <strong>{d.operational_state || DASH}</strong></div>
          <div className={s.tiny}>Direction cut-offs ≥ {cut.direction_bullish_at_least ?? 60} / ≤ {cut.direction_bearish_at_most ?? 40}: {UNCALIBRATED}</div>
        </div>
        {FACTORS.map(([key, label, wkey]) => {
          const v = d.factors?.[key];
          return (
            <div key={key} className={s.factor}>
              <div className={s.colHead}><span className={s.tiny}>{label}{isNum(weights[wkey]) ? ` (${weights[wkey]}%)` : ''}</span><span className={`${s.mono} ${s.tiny}`}>{isNum(v) ? `${v} / 100` : key === 'wall_proximity_score' ? 'not scored' : DASH}</span></div>
              <div className={s.factorBar}><div className={s.factorFill} style={{ width: `${isNum(v) ? Math.max(0, Math.min(100, v)) : 0}%` }} /></div>
            </div>
          );
        })}
        {d.factor_notes?.scores ? <p className={s.caveat}>{d.factor_notes.scores}</p> : null}
        <p className={s.caveat}>{STRATEGIES_REMOVED} {RULE_MATCH}. {DECISION_SUPPORT}</p>
      </Panel>
    </div>
  );
}

export default function SignalRadarTab({ symbols, signals, oi, atm, session, now, onOpenChart }) {
  return (
    <div className={s.column}>
      <AtmSignalsTable {...atm} session={session} now={now} onOpenChart={onOpenChart} symbol={symbols[0]} />
      <div className={s.dual}>
        {symbols.map((sym, i) => (
          <SignalBlock key={sym} symbol={sym} sig={signals[i]?.data} error={signals[i]?.error} loading={signals[i]?.loading}
            spot={oi[i]?.data?.spot_price ?? signals[i]?.data?.spot_price} session={session} now={now} />
        ))}
      </div>
    </div>
  );
}
