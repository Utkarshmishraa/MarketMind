'use client';
import s from './MarketInsightV2.module.css';
import { Term } from './parts';
import { BAND_WHY } from './teach';
import { ageText, buildupCounts, cardState, countsShort, countsWords, lotsText, pcrWindows } from './model';
import { DASH, fixed, isNum, lakhs, price, signed, strike as fmtStrike } from '../lib/format';
import TickValue from './TickValue';

// T-392.2 context band: "what is the market doing near the money right now", six cards, each with its window, its age
// against the ONE shared stale limit, and a "why?" overlay (one at a time, never pushes the layout).

function stepOf(rows) {
  const ks = (rows || []).map(r => r?.strike).filter(isNum).sort((a, b) => a - b);
  let step = null;
  for (let i = 1; i < ks.length; i += 1) { const d = ks[i] - ks[i - 1]; if (d > 0 && (step === null || d < step)) step = d; }
  return step;
}

export function bandAgeLabel(st, closeTime) {
  if (!st) return DASH;
  const age = isNum(st.age) ? ` · ${ageText(st)}` : '';
  if (st.kind === 'CLOSED') return `closed · ${closeTime || '15:30'}${age}`;
  return `${st.kind === 'LIVE' ? 'LIVE' : st.label}${age || (st.kind === 'LIVE' ? ` · ${ageText(st)}` : '')}`;
}

function BandCard({ id, symbol, head, value, tickValue = value, valueCls, visual, sub, st, closeTime, why, open, onWhy, term, onTerm }) {
  const stale = st && ['STALE', 'UNAVAILABLE', 'UNCHECKED'].includes(st.kind);
  const loading = st?.kind === 'LOADING';
  return (
    <div className={s.bandCard} data-stale={stale ? 'true' : 'false'} data-card={id}>
      <div className={s.bandHead}>
        <span>{head}</span>
        <button type="button" className={s.whyBtn} aria-expanded={open} aria-label={`Why: ${head}`} onClick={() => onWhy(open ? '' : id)}>why?</button>
      </div>
      <div className={`${s.bandValue} ${valueCls ? s[valueCls] : ''}`}>
        {loading ? <span className={s.bandSkeleton} data-skeleton="value" aria-hidden="true"><span className={s.sr}>Loading</span></span>
          : <TickValue identity={`${symbol}:${id}`} value={tickValue}>{value}</TickValue>}
      </div>
      {visual ? visual : null}
      <div className={s.bandSub}>{loading ? <span className={`${s.bandSkeleton} ${s.bandSkeletonSub}`} data-skeleton="sub" aria-hidden="true"><span className={s.sr}>Loading</span></span> : sub}</div>
      <div className={s.bandAge} title={st?.title}>{loading ? <span className={`${s.bandSkeleton} ${s.bandSkeletonAge}`} data-skeleton="age" aria-hidden="true"><span className={s.sr}>Loading</span></span> : bandAgeLabel(st, closeTime)}</div>
      {open ? (
        <div className={s.popover} role="dialog" aria-label={`Why: ${head}`}>
          <div>{why}</div>
          {term ? <div style={{ marginTop: 6 }}>Term: <Term id={term} onOpen={onTerm} /></div> : null}
        </div>
      ) : null}
    </div>
  );
}

export default function ContextBand({ ctx, open, onWhy, onTerm, tour }) {
  const { symbol, data, entry, walls, frozen, expiry, baselineText, staleAfter, session, now, lotSize, config } = ctx;
  const stOf = q => cardState(q, { session, now, staleAfter });
  const row = (data.indices?.data?.indices || []).find(r => r?.symbol === symbol) || null;
  const oi = data.oi?.data || null;
  const spot = isNum(oi?.spot_price) ? oi.spot_price : row?.last;
  const atmStrike = oi?.atm_strike ?? entry?.atm_strike;
  const step = stepOf(oi?.strike_comparison);
  const pcr = pcrWindows(entry, oi);
  const counts = buildupCounts(entry);
  const sm = data.smartMoney?.data || null;
  const flow = isNum(sm?.agreement_index) ? sm.agreement_index : null;
  const vix = data.indices?.data?.vix;
  const up = isNum(row?.change) ? row.change >= 0 : null;
  const rangePos = isNum(spot) && isNum(row?.low) && isNum(row?.high) && row.high > row.low
    ? Math.max(0, Math.min(100, (spot - row.low) / (row.high - row.low) * 100)) : null;

  const wallSide = (w, name) => {
    if (!w) return `${name} n/a`;
    const d = w.distance === null ? 'distance UNAVAILABLE' : `${signed(w.distance, 1)} pts`;
    return `${name} ${d}${w.weak ? ` (WEAK, margin ${w.margin}%)` : ''}${w.near ? ' · near' : ''}`;
  };
  const cards = [
    { id: 'spot', symbol, head: 'Spot · ATM', term: frozen.frozen ? 'frozen' : 'atm', st: stOf(data.indices), tickValue: spot,
      value: frozen.frozen ? `FROZEN ${price(spot)}` : price(spot), valueCls: frozen.frozen ? 'act' : up === null ? undefined : up ? 'up' : 'down',
      visual: rangePos === null ? null : <span className={s.microTrack} role="img" aria-label={`Spot is ${Math.round(rangePos)} percent through the reported day range`}><i className={s.microMarker} style={{left: `${rangePos}%`}} /></span>,
      sub: frozen.frozen ? `since ${frozen.since || '15:15'} · ${symbol} FUT UNAVAILABLE (not in the Insight feed)`
        : `${up === null ? DASH : `${up ? '▲' : '▼'} ${signed(row.change)} (${signed(row.percent_change, 2, '%')})`} vs previous close · ATM ${fmtStrike(atmStrike)}${step ? ` · step ${step}` : ''}`,
      why: BAND_WHY.spot },
    { id: 'expiry', symbol, head: 'Expiry', term: 'atm', st: stOf(data.oi),
      value: expiry.known ? expiry.label : 'UNAVAILABLE',
      visual: expiry.sessionsLeft === null ? null : <span className={s.sessionDots} role="img" aria-label={`${expiry.sessionsLeft} trading sessions to expiry`}>{Array.from({length: Math.min(10, expiry.sessionsLeft)}, (_, i) => <i key={i} />)}</span>,
      sub: !expiry.known ? expiry.reason : [
        expiry.isExpiryDay ? 'expiry day · settles on the index close' : expiry.sessionsLeft !== null ? `${expiry.sessionsLeft} trading sessions incl. today` : `sessions left n/a (${expiry.holidaysReason})`,
        expiry.shift ? `holiday shift: ${expiry.shift.label} is an exchange holiday` : null,
        expiry.next ? `next series ${expiry.next.label}` : null,
      ].filter(Boolean).join(' · '),
      why: `${BAND_WHY.expiry}${expiry.shift ? ` This series expires on ${expiry.label} because ${expiry.shift.label} is an exchange holiday (${config?.holiday_source || 'market_calendar.json'}).` : ''}` },
    { id: 'pcr', symbol, head: 'PCR by window', term: 'pcr', st: stOf(data.atm),
      value: `${fixed(pcr.corridor, 2)} · ${fixed(pcr.recorded, 2)}`, sub: `${pcr.corridorWindow} · ${pcr.recordedWindow}`,
      visual: isNum(pcr.corridor) ? <span className={s.microScale} role="img" aria-label={`Corridor PCR ${fixed(pcr.corridor, 2)} on the 0.5 to 1.5 scale`}><i style={{left: `${Math.max(0, Math.min(100, (pcr.corridor - 0.5) * 100))}%`}} /></span> : null,
      why: `${fixed(pcr.corridor, 2)} puts per call over the ${pcr.corridorWindow}; ${fixed(pcr.recorded, 2)} over the ${pcr.recordedWindow}. ${BAND_WHY.pcr}` },
    { id: 'walls', symbol, head: 'Largest OI', term: 'wall', st: stOf(data.oi),
      value: walls ? `${fmtStrike(walls.put?.strike)} / ${fmtStrike(walls.call?.strike)}` : 'UNAVAILABLE',
      visual: walls ? <span className={s.wallBars} role="img" aria-label={`Put margin ${walls.put?.margin ?? 'unavailable'} percent; call margin ${walls.call?.margin ?? 'unavailable'} percent`}><i style={{width: `${Math.max(0, Math.min(100, Number(walls.put?.margin) || 0))}%`}} /><i style={{width: `${Math.max(0, Math.min(100, Number(walls.call?.margin) || 0))}%`}} /></span> : null,
      sub: walls ? `${wallSide(walls.put, 'put')} · ${wallSide(walls.call, 'call')}` : 'not in the OI payload',
      why: walls ? `${BAND_WHY.walls} Put ${fmtStrike(walls.put?.strike)}: ${lakhs(walls.put?.oi)} units (${lotsText(walls.put?.oi, lotSize)}), runner-up ${fmtStrike(walls.put?.runnerUp)}, margin ${walls.put?.margin ?? DASH}%. Call ${fmtStrike(walls.call?.strike)}: ${lakhs(walls.call?.oi)} units (${lotsText(walls.call?.oi, lotSize)}), runner-up ${fmtStrike(walls.call?.runnerUp)}, margin ${walls.call?.margin ?? DASH}%.${isNum(config?.near_wall_pct) ? ` "near" = within ${config.near_wall_pct}% of spot (market_context.yaml).` : ''}` : BAND_WHY.walls },
    { id: 'buildup', symbol, head: 'Build-up ATM ±2', term: 'buildup', st: stOf(data.atm),
      value: counts.strikes ? `C ${countsShort(counts.ce)} | P ${countsShort(counts.pe)}` : 'UNAVAILABLE', sub: counts.strikes ? `calls | puts · ${baselineText}` : 'no ATM ±2 rows',
      visual: counts.strikes ? <span className={s.countDots} role="img" aria-label={`${counts.strikes} strike build-up observations`}>{['LONG_BUILDUP', 'SHORT_BUILDUP', 'SHORT_COVERING', 'LONG_UNWINDING'].map(k => <i key={k} data-empty={!counts.ce[k].length && !counts.pe[k].length || undefined} title={`${k}: ${counts.ce[k].length + counts.pe[k].length}`} />)}</span> : null,
      why: counts.strikes ? `${BAND_WHY.buildup} Calls: ${countsWords(counts.ce)}. Puts: ${countsWords(counts.pe)}.` : BAND_WHY.buildup },
    { id: 'data', symbol, head: 'Flow agreement · data', term: 'flow', st: stOf(data.smartMoney), tickValue: flow,
      value: flow === null ? DASH : `${Math.round(flow)} / 100`,
      visual: flow === null ? null : <span className={s.microScale} role="img" aria-label={`Flow agreement index ${Math.round(flow)} out of 100, not a probability`}><i style={{left: `${Math.max(0, Math.min(100, flow))}%`}} /></span>,
      sub: `flow index, not a probability · VIX ${fixed(vix?.current, 2)} context only · ${data.oi?.data?.source || 'source n/a'} · ${staleAfter === null ? 'stale limit not loaded' : `stale limit ${staleAfter} s`} · Kite-derived`,
      why: `${BAND_WHY.data} Stale limit: ${staleAfter === null ? 'not loaded (ages shown, nothing called LIVE)' : `${staleAfter} s from ${config?.stale_source || 'market_context.yaml'}`}.` },
  ];
  return (
    <section className={`${s.band} ${tour ? s.tourTarget : ''}`} data-tour="band" aria-label={`Market context: ${symbol}`}>
      {cards.map(c => <BandCard key={c.id} {...c} closeTime={config?.schedule?.expiry_instant} open={open === c.id} onWhy={onWhy} onTerm={onTerm} />)}
    </section>
  );
}
