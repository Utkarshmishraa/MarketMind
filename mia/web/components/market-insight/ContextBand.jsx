'use client';
import s from './InsightScreen.module.css';
import { Fresh, Term } from './parts';
import { BAND_WHY } from './teach';
import { BUILDUP_GLYPH, BUILDUP_ORDER, BUILDUP_WORD, ageText, buildupCounts, cardState, countsWords, lotsText, pcrWindows } from './model';
import { DASH, fixed, isNum, lakhs, price, signed, strike as fmtStrike } from './lib/format';
import TickValue from './TickValue';

// T-392.2 context band, T-895 redesign: "what is the market doing near the money right now" in six cards. Each card is a
// label, one number, one short line or mini visual and its own freshness chip (glyph + word + age against the ONE shared
// stale limit). The explanation sits behind the card's ⓘ (one overlay at a time, never pushes the layout).

/** Kept for the closed-state wording of older callers: "closed · <close> · <age>". */
export function bandAgeLabel(st, closeTime) {
  if (!st) return DASH;
  const age = isNum(st.age) ? ` · ${ageText(st)}` : '';
  if (st.kind === 'CLOSED') return `closed${closeTime ? ` · ${closeTime}` : ''}${age}`;   // T-913: no constant close time
  return `${st.kind === 'LIVE' ? 'LIVE' : st.label}${age || (st.kind === 'LIVE' ? ` · ${ageText(st)}` : '')}`;
}

function BandCard({ id, symbol, head, value, tickValue = value, valueCls, sub, st, data, staleAfter, why, open, onWhy, term, onTerm }) {
  const stale = st && ['STALE', 'UNAVAILABLE', 'UNCHECKED'].includes(st.kind);
  const loading = st?.kind === 'LOADING';
  return (
    <div className={s.bandCard} data-stale={stale ? 'true' : 'false'} data-card={id}>
      <div className={s.bandHead}>
        <span className={s.bandLabel}>{head}</span>
        <button type="button" className={s.whyBtn} aria-expanded={open} aria-label={`Why: ${head}`} onClick={() => onWhy(open ? '' : id)}>ⓘ</button>
      </div>
      <div className={`${s.bandValue} ${valueCls ? s[valueCls] : ''}`}>
        {loading ? <span className={s.bandSkeleton} data-skeleton="value" aria-hidden="true"><span className={s.sr}>Loading</span></span>
          : <TickValue identity={`${symbol}:${id}`} value={tickValue}>{value}</TickValue>}
      </div>
      <div className={s.bandSub}>{loading ? <span className={`${s.bandSkeleton} ${s.bandSkeletonSub}`} data-skeleton="sub" aria-hidden="true"><span className={s.sr}>Loading</span></span> : sub}</div>
      <div className={s.bandAge}>{loading ? <span className={`${s.bandSkeleton} ${s.bandSkeletonAge}`} data-skeleton="age" aria-hidden="true"><span className={s.sr}>Loading</span></span>
        : <Fresh st={st} data={data} staleAfter={staleAfter} />}</div>
      {open ? (
        <div className={s.popover} role="dialog" aria-label={`Why: ${head}`}>
          <div>{why}</div>
          {term ? <div style={{ marginTop: 4 }}>Term: <Term id={term} onOpen={onTerm} /></div> : null}
        </div>
      ) : null}
    </div>
  );
}

/** The build-up counts of one side as glyphs ("◆2 ▼1"), each glyph naming its class on hover. */
export function GlyphCounts({ side }) {
  const keys = BUILDUP_ORDER.filter(k => side[k].length);
  if (!keys.length) return <span className={s.dim}>none</span>;
  return keys.map(k => <span key={k} className={s.glyphCount} title={`${BUILDUP_WORD[k]}: ${side[k].length} (${side[k].map(fmtStrike).join(', ')})`}>{BUILDUP_GLYPH[k]}{side[k].length}</span>);
}

export default function ContextBand({ ctx, open, onWhy, onTerm, tour }) {
  const { symbol, data, entry, walls, frozen, expiry, windowText, staleAfter, session, now, lotSize, config } = ctx;
  const stOf = q => cardState(q, { session, now, staleAfter });
  const row = (data.indices?.data?.indices || []).find(r => r?.symbol === symbol) || null;
  const oi = data.oi?.data || null;
  const prior = row?.last_session;
  const validPrior = [prior?.close, prior?.change, prior?.change_pct].every(value => value !== null && value !== undefined && Number.isFinite(Number(value)));
  const useLastSessionSpot = Boolean(validPrior && !['OPEN', 'POST-CLOSE'].includes(session?.session_state));
  const spot = useLastSessionSpot ? prior.close : isNum(oi?.spot_price) ? oi.spot_price : row?.last;
  const spotChange = useLastSessionSpot ? prior.change : row?.change;
  const spotChangePct = useLastSessionSpot ? prior.change_pct : row?.percent_change;
  const atmStrike = oi?.atm_strike ?? entry?.atm_strike;
  const pcr = pcrWindows(entry, oi);
  const counts = buildupCounts(entry);
  const up = isNum(spotChange) ? spotChange >= 0 : null;
  const rangePos = isNum(spot) && isNum(row?.low) && isNum(row?.high) && row.high > row.low
    ? Math.max(0, Math.min(100, (spot - row.low) / (row.high - row.low) * 100)) : null;
  const pts = v => (v === null || v === undefined ? 'n/a' : signed(Math.round(v), 0));
  const atmSt = stOf(data.atm), oiSt = stOf(data.oi);
  // P4: the two PCR numbers come from two payloads; the ±20 one gets its own chip when its state or age differs
  const pcrTwoAges = atmSt && oiSt && (atmSt.kind !== oiSt.kind
    || (isNum(atmSt.age) && isNum(oiSt.age) && isNum(staleAfter) && Math.abs(atmSt.age - oiSt.age) > staleAfter));
  const maxPain = isNum(oi?.max_pain) ? oi.max_pain : null;
  const painPts = maxPain !== null && !frozen.frozen && isNum(spot) ? Math.round((maxPain - spot) * 10) / 10 : null;

  const cards = [
    { id: 'spot', head: 'Spot', term: frozen.frozen ? 'frozen' : 'atm', st: stOf(data.indices), data: data.indices?.data, tickValue: spot,
      value: frozen.frozen ? `FROZEN ${price(spot)}` : price(spot), valueCls: frozen.frozen ? 'act' : up === null ? undefined : up ? 'up' : 'down',
      sub: <>
        <span className={s.num}>{frozen.frozen ? (frozen.since ? `since ${frozen.since}` : 'start time not in the schedule') : up === null ? DASH : <>{useLastSessionSpot ? `last session · ${prior.date} · ` : ''}{up ? '▲' : '▼'} {signed(spotChange)} {signed(spotChangePct, 2, '%')}</>}</span>
        {rangePos === null ? null : <span className={s.microTrack} role="img" aria-label={`Spot is ${Math.round(rangePos)} percent through the reported day range`} title={`day range ${price(row.low)} – ${price(row.high)}`}><i className={s.microMarker} style={{ left: `${rangePos}%` }} /></span>}
      </>,
      why: <>{BAND_WHY.spot} ATM {fmtStrike(atmStrike)}.{frozen.frozen ? ` ${symbol} FUT as a live proxy: UNAVAILABLE (not in the Insight feed).` : ''}</> },
    { id: 'expiry', head: 'Expiry', term: 'atm', st: oiSt, data: oi,
      value: expiry.known ? expiry.label : 'UNAVAILABLE',
      sub: !expiry.known ? <span className={s.dim}>not in the payload</span> : expiry.isExpiryDay ? <span className={s.act}>EXPIRY DAY · settles {config?.schedule?.expiry_instant || 'at the index close (time not in the schedule)'}</span> : <>
        {expiry.sessionsLeft === null ? <span className={s.dim}>sessions n/a</span> : <>
          <span className={s.sessionDots} role="img" aria-label={`${expiry.sessionsLeft} trading sessions to expiry`}>{Array.from({ length: Math.min(10, expiry.sessionsLeft) }, (_, i) => <i key={i} />)}</span>
          <span>{expiry.sessionsLeft} sessions</span></>}
        {expiry.shift ? <span className={s.act} title={`holiday shift: ${expiry.shift.label} is an exchange holiday`}>shift ⓘ</span> : null}
      </>,
      why: `${BAND_WHY.expiry}${expiry.sessionsLeft !== null ? ` ${expiry.sessionsLeft} trading sessions incl. today.` : expiry.known ? ` Sessions left n/a (${expiry.holidaysReason}).` : ` ${expiry.reason}.`}${expiry.shift ? ` holiday shift: ${expiry.shift.label} is an exchange holiday; this series expires on ${expiry.label} because ${expiry.shift.label} is an exchange holiday (${config?.holiday_source || 'market_calendar.json'}).` : ''}${expiry.next ? ` Next series ${expiry.next.label}.` : ''}` },
    { id: 'pcr', head: 'PCR (OI)', term: 'pcr', st: atmSt, data: entry || data.atm?.data, tickValue: pcr.corridor,
      value: <>{fixed(pcr.corridor, 2)} <small className={s.win}>±2</small></>,
      sub: <><span className={s.num}>{fixed(pcr.recorded, 2)}</span> <span className={s.dim}>±20</span>{pcrTwoAges ? <Fresh st={oiSt} data={oi} staleAfter={staleAfter} /> : null}</>,
      why: `${fixed(pcr.corridor, 2)} puts per call over the ${pcr.corridorWindow}; ${fixed(pcr.recorded, 2)} over the ${pcr.recordedWindow}. ${BAND_WHY.pcr}` },
    { id: 'walls', head: 'Largest OI', term: 'wall', st: oiSt, data: oi,
      value: walls ? `${fmtStrike(walls.put?.strike)} / ${fmtStrike(walls.call?.strike)}` : 'UNAVAILABLE',
      sub: walls ? <>
        <span className={s.num}>PE {frozen.frozen ? 'n/a' : pts(walls.put?.distance)} · CE {frozen.frozen ? 'n/a' : pts(walls.call?.distance)}</span>
        {walls.call?.weak || walls.put?.weak ? <span className={s.weak} title={`WEAK: the service's flag, margin over the runner-up ${walls.call?.weak ? `${walls.call.margin}% (CE)` : `${walls.put.margin}% (PE)`}; UNCALIBRATED`}>WEAK</span> : null}
      </> : <span className={s.dim}>not in the OI payload</span>,
      why: walls ? `${BAND_WHY.walls} Put ${fmtStrike(walls.put?.strike)}: ${lakhs(walls.put?.oi)} units (${lotsText(walls.put?.oi, lotSize)}), runner-up ${fmtStrike(walls.put?.runnerUp)}, margin ${walls.put?.margin ?? DASH}%. Call ${fmtStrike(walls.call?.strike)}: ${lakhs(walls.call?.oi)} units (${lotsText(walls.call?.oi, lotSize)}), runner-up ${fmtStrike(walls.call?.runnerUp)}, margin ${walls.call?.margin ?? DASH}%${walls.call?.weak ? ' (WEAK)' : ''}.${frozen.frozen ? ' Distance UNAVAILABLE (spot frozen).' : ''}${isNum(config?.near_wall_pct) ? ` "near" = within ${config.near_wall_pct}% of spot (market_context.yaml).` : ''}` : BAND_WHY.walls },
    { id: 'maxpain', head: 'Max pain', term: 'maxpain', st: oiSt, data: oi, tickValue: maxPain,
      value: maxPain === null ? 'UNAVAILABLE' : fmtStrike(maxPain),
      sub: <><span className={s.num}>{frozen.frozen ? 'distance n/a' : painPts === null ? DASH : `${signed(painPts, 1)} pts`}</span><span className={s.dim}>descriptive</span></>,
      why: BAND_WHY.maxpain },
    { id: 'buildup', head: 'Build-up ±2', term: 'buildup', st: atmSt, data: entry || data.atm?.data, tickValue: counts.strikes ? countsWords(counts.ce) + countsWords(counts.pe) : null,
      value: counts.strikes ? <span className={s.glyphRow}><span className={s.side}>CE</span><GlyphCounts side={counts.ce} /><span className={s.side}>PE</span><GlyphCounts side={counts.pe} /></span> : 'UNAVAILABLE',
      sub: counts.strikes ? <span>{windowText}</span> : <span className={s.dim}>no ATM ±2 rows</span>,
      why: counts.strikes ? `${BAND_WHY.buildup} Calls: ${countsWords(counts.ce)}. Puts: ${countsWords(counts.pe)}. ◆ long build-up · ▼ short build-up · ◇ short covering · △ long unwinding · □ unclassified.` : BAND_WHY.buildup },
  ];
  const columns = [cards.slice(0, 2), cards.slice(2, 4), cards.slice(4, 6)];
  return (
    <section className={`${s.band} ${tour ? s.tourTarget : ''}`} data-tour="band" aria-label={`Market context: ${symbol}`}>
      {columns.map((column, index) => <div className={s.bandColumn} key={index} data-testid="mi-context-column">
        {column.map(c => <BandCard key={c.id} symbol={symbol} staleAfter={staleAfter} {...c} open={open === c.id} onWhy={onWhy} onTerm={onTerm} />)}
      </div>)}
    </section>
  );
}
