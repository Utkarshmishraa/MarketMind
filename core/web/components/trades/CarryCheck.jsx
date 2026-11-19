'use client';
// T-3772 (Roadmap Phase 1): the carry check of the selected open position, built by the trades service once a session at
// its carry time (core/trades/carry_check.py; served in the open row's file, `file.carry_check`). Four facts, each a
// figure and a short word with the service's sentence behind its ?: the gap risk tonight, the events before the next
// open, the time decay to the next open and your own hold rule (advisory). Every figure is the service's; "not
// measured" stays "not measured". It decides nothing: no carry-or-close line, no button, no order.
import {Chip} from '@/components/ui';
import {istClock, istDateTime} from '@/lib/ist-format';
import {sentenceMoney} from '@/lib/ui-core/money.js';
import Help from './Help';
import styles from './Trades.module.css';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const NOT_MEASURED = 'not measured';

/** When the read was built: "today 14:45" for this session's read, else "last read 17 Nov, 14:45". */
export function carryWhen(read) {
  if (!read?.as_of) return 'time not known';
  return read.current ? `today ${istClock(read.as_of)}` : `last read ${istDateTime(read.as_of)}`;
}

function gapFact(g) {
  if (!g || g.state !== 'MEASURED') return {value: NOT_MEASURED, sub: null};
  const share = isNum(g.down_share_pct) ? `${g.down_share_pct}% of the position` : null;
  return {value: `${sentenceMoney(g.down, {sign: true})} / ${sentenceMoney(g.up, {sign: true})}`, sub: [`${g.gap_pct}% gap down / up`, share].filter(Boolean).join(' · ')};
}

function eventsFact(e) {
  if (!e || e.state === 'UNAVAILABLE') return {value: 'not read', sub: null};
  const list = Array.isArray(e.events) ? e.events : [];
  // T-3811 (live 19 Nov: yesterday's read still listed an event that had passed): the service serves the events still
  // ahead and how many of the read's have passed; none ahead says so, never the passed event's name
  const passed = isNum(e.passed) && e.passed > 0 ? `${e.passed} listed at the read ${e.passed === 1 ? 'has' : 'have'} passed` : null;
  if (!list.length) return {value: passed ? 'none ahead' : 'none listed', sub: passed};
  return {value: `${list.length} event${list.length === 1 ? '' : 's'}`, sub: [list.map(x => x.name).join(', '), passed].filter(Boolean).join(' · ')};
}

function thetaFact(t) {
  if (!t) return {value: NOT_MEASURED, sub: null};
  if (t.state === 'NOT_APPLICABLE') return {value: 'none', sub: 'no time value'};
  if (t.state !== 'MODELLED') return {value: NOT_MEASURED, sub: null};
  const shown = isNum(t.trading_clock) ? t.trading_clock : t.calendar_clock;
  return isNum(shown) ? {value: sentenceMoney(shown, {sign: true}), sub: 'model'} : {value: NOT_MEASURED, sub: null};
}

function holdFact(h) {
  if (!h) return {value: NOT_MEASURED, sub: null};
  if (h.state === 'NOT_APPLICABLE') return {value: 'not covered', sub: null};
  if (h.state !== 'MEASURED') return {value: 'day not known', sub: Array.isArray(h.span) ? `your rule ${h.span[0]}-${h.span[1]} days` : null};
  const [low, high] = h.span;
  return {value: `day ${h.day} of ${low === high ? high : `${low}-${high}`}`,
    sub: h.days_left > 0 ? `${h.days_left} more day${h.days_left === 1 ? '' : 's'} in your rule` : 'your rule, advisory'};
}

/** The four facts of one read: [{key, label, value, sub, help}] (pure; the card draws them). */
export function carryFacts(read) {
  if (!read || read.intraday) return [];
  const at = carryWhen(read);
  const help = part => [part?.text, part?.basis, `As of ${at}.`].filter(Boolean).join(' · ');
  return [
    {key: 'gap', label: 'Gap tonight', ...gapFact(read.gap), help: help(read.gap)},
    {key: 'events', label: 'Before the next open', ...eventsFact(read.events), help: help(read.events)},
    {key: 'theta', label: 'Decay to the open', ...thetaFact(read.theta), help: help(read.theta)},
    {key: 'hold', label: 'Your hold rule', ...holdFact(read.hold), help: help(read.hold)},
  ];
}

export default function CarryCheck({read}) {
  if (!read) return null;
  const account = read.account?.label || read.account?.letter || null;
  return <section data-testid="carry-check" data-current={read.current ? 'true' : 'false'}>
    <p className={styles.chips}>
      <Chip tone={read.current ? 'info' : 'act'} data-testid="carry-when">{carryWhen(read)}</Chip>
      {account ? <Chip data-testid="carry-account" data-account={read.account?.letter || undefined}>{account}</Chip> : null}
      <Help text={read.label} label="What the carry check is" />
    </p>
    {read.intraday ? <p className="ui-state" data-testid="carry-intraday">{read.text}</p>
      : <dl className={styles.signals} data-testid="carry-facts">
        {carryFacts(read).map(f => <div key={f.key} data-fact={f.key}>
          <dt>{f.label}</dt>
          <dd className={styles.num} data-testid={`carry-${f.key}`}><b>{f.value}</b>{f.sub ? <small>{f.sub}</small> : null}<Help text={f.help} /></dd>
        </div>)}
      </dl>}
  </section>;
}
