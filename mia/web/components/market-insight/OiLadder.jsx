'use client';
import { useRef } from 'react';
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
const FILL = 78;   // % of a track the longest bar uses; the outer part holds the value label

/** The ±10 rows, high strike first, each with its markers. */
export function ladderRows(oi) {
  const list = (Array.isArray(oi?.strike_comparison) ? [...oi.strike_comparison] : []).filter(r => isNum(r?.strike)).sort((a, b) => a.strike - b.strike);
  const i = list.findIndex(r => r.strike === oi?.atm_strike);
  const near = i < 0 ? list.slice(0, RANGE * 2 + 1) : list.slice(Math.max(0, i - RANGE), i + RANGE + 1);
  const w = oi?.walls || {};
  return near.reverse().map(r => ({
    ...r,
    atm: r.strike === oi?.atm_strike || Boolean(r.is_atm),
    maxPain: isNum(oi?.max_pain) ? r.strike === oi.max_pain : Boolean(r.is_max_pain),
    largest: { CE: r.strike === w.resistance_strike, PE: r.strike === w.support_strike },
    runnerUp: { CE: r.strike === w.resistance_runner_up_strike, PE: r.strike === w.support_runner_up_strike },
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
      <h2 className={s.visualTitle}>OI ladder · ±{RANGE}</h2>
      <Info label="OI ladder">
        Open interest by strike in lakh units (Kite reports units; lots = units ÷ {lotSize ?? 'lot size, not reported'}). Calls left, puts right.
        ■ largest OI per side, ▨ runner-up, ◇ max pain (descriptive, recorded ATM ±20 window), ▸ATM◂, dashed line = spot.
        Largest OI ≠ support or resistance: OI shows where contracts are open, not who holds them. ΔOI on hover: {oi?.change_basis || baselineText}.
      </Info>
      <span className={s.grow} />
      {switching ? <span className={s.ladderSwitching} role="status">loading {switching}…</span> : <Fresh st={st} data={oi} staleAfter={staleAfter} />}
    </div>
  );
  if (!rows.length) {
    return (
      <section className={`${s.visualPanel} ${s.ladder}`} data-empty={st.kind === 'LOADING' ? 'loading' : 'unavailable'} aria-label="Open interest ladder" data-testid="mi-ladder">
        {head}
        <div className={s.ladderEmpty} role="status">
          {st.kind === 'LOADING' ? <span>Loading open interest…</span>
            : <p className={s.ladderGone}>OI UNAVAILABLE · {st.detail || 'no strikes in the OI payload'}</p>}
        </div>
      </section>
    );
  }
  const max = Math.max(1, ...rows.flatMap(r => [r.ce_oi, r.pe_oi]).filter(isNum));
  const width = v => (isNum(v) ? `${Math.max(1, (v / max) * FILL)}%` : '0%');
  const spot = frozen.frozen ? null : oi?.spot_price;
  const at = spotPosition(rows, spot);
  const tip = r => `${fmtStrike(r.strike)} · CE ${formatOiLakh(r.ce_oi)} L (${lotsText(r.ce_oi, lotSize)}) · PE ${formatOiLakh(r.pe_oi)} L (${lotsText(r.pe_oi, lotSize)})`
    + ` · ΔOI CE ${formatOiLakh(r.ce_oi_chg, { sign: true })} L · PE ${formatOiLakh(r.pe_oi_chg, { sign: true })} L`;
  const bar = (r, side) => {
    const v = side === 'CE' ? r.ce_oi : r.pe_oi;
    return (
      <span className={s.ladderTrack} data-side={side}>
        <i data-bar data-largest={r.largest[side] || undefined} data-runner={r.runnerUp[side] || undefined} style={{ width: width(v) }} />
        <em>{isNum(v) ? (v / 100000).toFixed(1) : '—'}</em>
      </span>
    );
  };
  return (
    <section className={`${s.visualPanel} ${s.ladder}`} aria-label="Open interest ladder" data-testid="mi-ladder" data-switching={switching || undefined}
      data-stale={switching || ['STALE', 'UNAVAILABLE', 'UNCHECKED'].includes(st.kind) || undefined}>
      {head}
      <div className={s.ladderCols} aria-hidden="true"><span>CE OI (L)</span><span>strike</span><span>PE OI (L)</span></div>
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
      <div className={s.ladderLegend} aria-hidden="true"><span>■ largest</span><span>▨ runner-up</span><span>◇ max pain</span><span>▸ATM◂</span><span>┄ spot</span></div>
    </section>
  );
}
