'use client';
import EmptyState from '@/components/ui/EmptyState';
import { useRef } from 'react';
import { chainWalls } from '@/lib/option-context';
import s from './InsightScreen.module.css';
import { Fresh, Info } from './parts';
import { cardState, lotsText } from './model';
import { formatOiLakh } from './oi-format';
import { isNum, price, strike as fmtStrike } from './lib/format';

// T-895 OI ladder (replaces the ATM ±4 butterfly): ATM ±10 strikes, high strikes on top, calls left and puts right, the
// spot line at its true place between two strikes, ATM, max pain, the largest OI per side and its runner-up marked on the
// strike axis. Built only from the OI payload (strike_comparison, walls, max_pain, spot_price); nothing is computed here
// except the bar lengths. Largest OI is where contracts are open, never support or resistance (options.py WALLS_CAVEAT).

const RANGE = 10;
const FILL = 100;   // % of the bar area the longest bar uses; the value has its own column beside it (T-1534)

/** OI in lakh for the value column: one decimal under 100 L, whole lakh from 100 L (never clipped: "189", not "189."). */
export const ladderValue = v => (isNum(v) ? (v / 100000 >= 100 ? String(Math.round(v / 100000)) : (v / 100000).toFixed(1)) : '—');

/** T-1534: the largest-OI strike of each side that is NOT one of the drawn rows, with the edge it lies beyond. */
export function offLadderWalls(rows, oi) {
  const w = chainWalls(oi);   // T-2507 audit M9: the one walls reader
  if (!rows.length) return [];
  const top = rows[0].strike, bottom = rows[rows.length - 1].strike;
  return [['CE', 'call', w.call?.strike, w.call?.oi], ['PE', 'put', w.put?.strike, w.put?.oi]]
    .filter(([, , k]) => isNum(k) && (k > top || k < bottom))
    .map(([side, word, strike, value]) => ({ side, word, strike, oi: value, edge: strike > top ? 'above' : 'below' }));
}

/** The ±10 rows, high strike first, each with its markers. */
export function ladderRows(oi) {
  const list = (Array.isArray(oi?.strike_comparison) ? [...oi.strike_comparison] : []).filter(r => isNum(r?.strike)).sort((a, b) => a.strike - b.strike);
  const i = list.findIndex(r => r.strike === oi?.atm_strike);
  const near = i < 0 ? list.slice(0, RANGE * 2 + 1) : list.slice(Math.max(0, i - RANGE), i + RANGE + 1);
  const w = chainWalls(oi);
  return near.reverse().map(r => ({
    ...r,
    atm: r.strike === oi?.atm_strike || Boolean(r.is_atm),
    maxPain: isNum(oi?.max_pain) ? r.strike === oi.max_pain : Boolean(r.is_max_pain),
    largest: { CE: r.strike === w.call?.strike, PE: r.strike === w.put?.strike },
    runnerUp: { CE: r.strike === w.call?.runnerUp, PE: r.strike === w.put?.runnerUp },
  }));
}

/** Where the spot line sits, as a fraction of the ladder height (rows high to low), or null when spot is outside it. */
export function spotPosition(rows, spot) {
  if (!isNum(spot) || rows.length < 2) return null;
  const n = rows.length;
  for (let j = 0; j < n - 1; j += 1) {
    const hi = rows[j].strike, lo = rows[j + 1].strike;
    if (spot <= hi && spot >= lo) return (j + 0.5 + (hi - spot) / (hi - lo)) / n;
  }
  return null;
}

export default function OiLadder({ ctx }) {
  const { data, lotSize, frozen, baselineText, staleAfter } = ctx;
  const st = cardState(data.oi, ctx);
  // T-1145 RECURRING (owner 20 Oct: "oi ladder disappears for some secs" when another index is picked): while the next
  // index's OI loads, the last ladder stays drawn, dimmed and labelled, instead of a blank column; only an index that
  // really has no OI shows the reason
  const keep = useRef(null);
  const fresh = data.oi?.data || null;
  let oi = fresh, switching = '';
  if (ladderRows(fresh).length) keep.current = { oi: fresh, symbol: ctx.symbol };
  else if (st.kind === 'LOADING' && keep.current) { oi = keep.current.oi; switching = ctx.symbol || 'the next index'; }
  const rows = ladderRows(oi);
  const head = (
    <div className={s.ladderHead}>
      <h2 className={s.visualTitle}>±{RANGE} strikes around the price</h2>
      <Info label="Positions by strike">
        Open interest by strike in lakh units (Kite reports units; lots = units ÷ {lotSize ?? 'lot size, not reported'}). Calls left, puts right.
        Outlined bar = largest OI per side, ▨ runner-up, ◇ max pain (descriptive, recorded ATM ±20 window), ▸ATM◂, dashed line = spot.
        A largest strike outside these rows is named above or below the ladder.
        Largest OI ≠ support or resistance: OI shows where contracts are open, not who holds them. ΔOI on hover: {oi?.change_basis || baselineText}.
      </Info>
      {/* T-2428: the chip follows the title (its start never moves when its words change from loading to an age) */}
      {switching ? <span className={s.ladderSwitching} role="status">loading {switching}…</span> : <Fresh st={st} data={oi} staleAfter={staleAfter} />}
      <span className={s.grow} />
    </div>
  );
  // T-2561: while the first OI read is pending the ladder is drawn as its own skeleton (the head, the columns, the 21 rows
  // and the legend of an answer, with no values), so its card is the answer's height at every width and nothing moves
  // when the rows land
  if (!rows.length && st.kind === 'LOADING') {
    return (
      <section className={`${s.visualPanel} ${s.ladder}`} data-empty="loading" aria-label="Open interest ladder" data-testid="mi-ladder" aria-busy="true">
        {head}
        <div className={s.ladderCols} aria-hidden="true"><span>Calls (lakh)</span><span>Strike</span><span>Puts (lakh)</span></div>
        {/* the same children in the same places as the answer's (its edge lines are empty lists here), so React keeps each
            box when the rows land instead of moving one into another's place */}
        {[]}
        <div className={s.ladderBody} role="status" aria-label="Loading open interest" style={{ gridTemplateRows: `repeat(${RANGE * 2 + 1}, minmax(0, 1fr))` }}>
          {Array.from({ length: RANGE * 2 + 1 }, (_, i) => (
            <div key={i} className={s.ladderRow} data-skeleton="">
              <span className={s.ladderTrack} data-side="CE"><span><i data-bar style={{ width: '0%' }} /></span><em>&nbsp;</em></span>
              <b>&nbsp;</b>
              <span className={s.ladderTrack} data-side="PE"><span><i data-bar style={{ width: '0%' }} /></span><em>&nbsp;</em></span>
            </div>
          ))}
        </div>
        {[]}
        <div className={s.ladderLegend} aria-hidden="true">
          <span data-key="largest"><i className={s.ladderKey} data-largest /> largest</span><span data-key="runner"><i className={s.ladderKey} data-runner /> runner-up</span>
          <span>◇ least paid out at expiry</span><span>▸nearest◂</span><span>┄ price</span></div>
      </section>
    );
  }
  if (!rows.length) {
    return (
      <section className={`${s.visualPanel} ${s.ladder}`} data-empty={st.kind === 'LOADING' ? 'loading' : 'unavailable'} aria-label="Open interest ladder" data-testid="mi-ladder">
        {head}
        <div className={s.ladderEmpty} role="status">
          {st.kind === 'LOADING' ? <span>Loading open interest…</span>
            : st.kind === 'UNAVAILABLE' ? <p className={s.ladderGone}>Could not load open interest: {st.detail || 'the latest read failed'}</p>
              : <EmptyState title="No strike data in this open-interest snapshot."
                reason="Strike rows appear when the selected index has a recorded option snapshot." today />}
        </div>
      </section>
    );
  }
  const max = Math.max(1, ...rows.flatMap(r => [r.ce_oi, r.pe_oi]).filter(isNum));
  const off = offLadderWalls(rows, oi);
  const edge = where => off.filter(o => o.edge === where).map(o => (
    <p key={o.side} className={s.ladderEdge} data-off-ladder={o.side} title={`${o.strike}: ${formatOiLakh(o.oi)} L, outside the ±${RANGE} rows`}>
      {where === 'above' ? '▲' : '▼'} Most {o.word} positions {fmtStrike(o.strike)} · {ladderValue(o.oi)} L, {where} these rows
    </p>));
  const drawn = side => rows.some(r => r.largest[side]);
  const runner = rows.some(r => r.runnerUp.CE || r.runnerUp.PE);
  const width = v => (isNum(v) ? `${Math.max(1, (v / max) * FILL)}%` : '0%');
  const spot = frozen.frozen ? null : oi?.spot_price;
  const at = spotPosition(rows, spot);
  const tip = r => `${fmtStrike(r.strike)} · CE ${formatOiLakh(r.ce_oi)} L (${lotsText(r.ce_oi, lotSize)}) · PE ${formatOiLakh(r.pe_oi)} L (${lotsText(r.pe_oi, lotSize)})`
    + ` · ΔOI CE ${formatOiLakh(r.ce_oi_chg, { sign: true })} L · PE ${formatOiLakh(r.pe_oi_chg, { sign: true })} L`;
  const bar = (r, side) => {
    const v = side === 'CE' ? r.ce_oi : r.pe_oi;
    return (
      <span className={s.ladderTrack} data-side={side}>
        <span><i data-bar data-largest={r.largest[side] || undefined} data-runner={r.runnerUp[side] || undefined} style={{ width: width(v) }} /></span>
        <em>{ladderValue(v)}</em>
      </span>
    );
  };
  return (
    <section className={`${s.visualPanel} ${s.ladder}`} aria-label="Open interest ladder" data-testid="mi-ladder" data-switching={switching || undefined} data-edge={off.length || undefined}
      data-stale={switching || ['STALE', 'UNAVAILABLE', 'UNCHECKED'].includes(st.kind) || undefined}>
      {head}
      <div className={s.ladderCols} aria-hidden="true"><span>Calls (lakh)</span><span>Strike</span><span>Puts (lakh)</span></div>
      {edge('above')}
      <div className={s.ladderBody} data-viz="oi-ladder" role="img" aria-label={`OI ladder: ${rows.length} strikes, calls left, puts right`} style={{ gridTemplateRows: `repeat(${rows.length}, minmax(0, 1fr))` }}>
        {rows.map(r => (
          <div key={r.strike} className={s.ladderRow} data-strike={r.strike} data-atm={r.atm || undefined} data-maxpain={r.maxPain || undefined}
            data-largest={r.largest.PE ? 'PE' : r.largest.CE ? 'CE' : undefined} data-runner-up={r.runnerUp.PE ? 'PE' : r.runnerUp.CE ? 'CE' : undefined} title={tip(r)}>
            {bar(r, 'CE')}
            <b>{r.maxPain ? '◇' : ''}{r.atm ? '▸' : ''}{fmtStrike(r.strike)}{r.atm ? '◂' : ''}</b>
            {bar(r, 'PE')}
          </div>
        ))}
        {at !== null ? <div className={s.spotLine} data-spot-line style={{ top: `${at * 100}%` }} title={`spot ${price(spot)} (the price itself is in the Market panel)`}><span>spot</span></div> : null}
      </div>
      {edge('below')}
      {/* T-1534: the legend names only the marks that are drawn, each with a swatch styled like its bar */}
      <div className={s.ladderLegend} aria-hidden="true">
        {drawn('CE') || drawn('PE') ? <span data-key="largest"><i className={s.ladderKey} data-largest /> largest</span> : null}{runner ? <span data-key="runner"><i className={s.ladderKey} data-runner /> runner-up</span> : null}
        <span title="max pain: the strike where option holders would collect the least at expiry">◇ least paid out at expiry</span><span title="the at-the-money strike">▸nearest◂</span><span>┄ price</span></div>
    </section>
  );
}
