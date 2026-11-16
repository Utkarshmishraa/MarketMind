// T-996: the "Direction by index" card of the Options page: one row per index, its word (leans up / neutral / leans down)
// and a down-to-up scale with the service's score marked; the inputs that agree are the row's tooltip and the card's drawer.
// Pure render of direction-meter.js; every value is the market-data service's rule decision. Read-only.
import {METER_NOTE, SCORE_UNTESTED, scoreWords} from './direction-meter';
import s from './InsightScreen.module.css';

const tip = m => (m.score === null ? m.reason
  : `S${scoreWords(m.score, m.time).slice(1)}. Inputs: ${m.inputs.map(i => `${i.label} ${i.vote}`).join('; ')}`);

export function DirectionMeters({meters}) {
  return <div data-testid="direction-meters">
    <ul className={s.meters}>{meters.map(m => <li key={m.symbol} data-meter={m.symbol} data-lean={m.lean || ''} title={tip(m)}>
      <span className={s.meterName}>{m.name}</span>
      <span className={s.meterWord} data-tone={m.tone}>{m.word}</span>
      <span className={s.meterScale} aria-hidden="true">
        {m.at !== null ? <b className={s.meterMark} data-tone={m.tone} style={{left: `${m.at}%`}} /> : null}
      </span>
      {/* UI WP-2 (spec OC9): "Untested" once in the footnote, not on every row; the row's tooltip still says it */}
      <span className={s.meterAgree}>{m.score === null ? m.reason : m.agreement}</span>
    </li>)}</ul>
    <p className={s.meterEnds} aria-hidden="true"><span>Down</span><span>Neutral</span><span>Up</span></p>
    <p className={s.cardNote} data-testid="direction-note">{meters.some(m => m.score !== null) ? <><span data-untested>{SCORE_UNTESTED}</span>: every score here. </> : null}{METER_NOTE}</p>
  </div>;
}

/** The drawer: every index's inputs and its vote, in words. */
export function DirectionDetail({meters}) {
  return <div data-testid="direction-detail">
    {meters.map(m => <div key={m.symbol}>
      <p><b>{m.name}</b>: {m.word}{m.score !== null ? `, ${scoreWords(m.score, m.time)}` : ` (${m.reason})`}
        {m.cuts ? ` · leans up at ${m.cuts.up} or more, down at ${m.cuts.down} or less` : ''}</p>
      {m.inputs.length ? <ul>{m.inputs.map(i => <li key={i.id}>{i.label}: {i.vote}{i.reason ? ` (${i.reason})` : ''}</li>)}</ul> : null}
    </div>)}
    <p className="ui-state">The service&rsquo;s own rule from weighted inputs. Weights and cut-offs: no primary source.</p>
    <p className="ui-state">{METER_NOTE}</p>
  </div>;
}
