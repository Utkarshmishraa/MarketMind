'use client';
import styles from './MorningBrief.module.css';
import {morningBriefView} from './morningBriefModel';
import {InfoNote} from './parts';
import {sourceWords, stampWords} from '@/lib/ui-core/fact-format.js';
import {plain} from '@/lib/plain-words';
import rFormat from '@/lib/r-format.js';   // T-2155: the one R text

/** T-1536 / T-1943: a service time stamp reads as IST HH:MM ("22 Oct 15:14 IST" on another day), a stored daily value
 * as "close of 28 Oct", anything else as "not read yet" (lib/ui-core/fact-format stampWords); the raw stamp stays in the
 * tooltip. */
export const stampText = asOf => stampWords(asOf);

/** One source line: where the fact came from and when, in words (never a raw code such as KITE_CLOSED). Live 29 Oct
 * 07:15: an OI level read "Kite, last values at the close · as of not read yet · older than the session" (a missing
 * as-of printed as words, and "older" repeating a source that already says "at the close"). The as-of time when known;
 * when not, "time not recorded" once; the older-than-the-session note only when the source does not already say it. */
export function factSourceText(source, asOf, stale) {
  const words = sourceWords(source);
  const when = stampText(asOf);
  const parts = [words, when === 'not read yet' ? 'time not recorded' : `as of ${when}`];
  if (stale && !/at the close/i.test(words)) parts.push('older than the session');
  return parts.join(' · ');
}
export function FactSource({source, asOf, stale}) {
  return <small className={styles.source} title={[source, asOf].filter(Boolean).join(' · ') || undefined}>{factSourceText(source, asOf, stale)}</small>;
}

/** The bias block (T-1448: the Dashboard's NIFTY plan card shows the same block all session). */
export function Bias({bias, testid = 'brief-bias', children = null}) {
  // T-1473 (live 24 Oct: 'Bias TREND_DOWN'): the regime code in words ('Trend down'), the raw code in the tooltip
  const word = plain(bias?.value || 'Not available');
  const text = word.title ? word.text.charAt(0).toUpperCase() + word.text.slice(1) : word.text;
  return <div className={styles.bias}><span>Bias</span><strong data-testid={testid} title={word.title}>{text}</strong>
    {bias?.reason && <small>{bias.reason}</small>}
    {children}
    <FactSource source={bias?.source} asOf={bias?.as_of} stale={bias?.stale} />
  </div>;
}

export function Level({value}) {
  if (!value) return null;
  return <span className={styles.level} data-stale={value.stale || undefined}>
    <strong>{value.text || `Not available (${value.reason || 'level not held'})`}</strong>
    <FactSource source={value.source} asOf={value.as_of} stale={value.stale} />
  </span>;
}

function Metric({label, item}) {
  const unavailable = item?.value == null;
  const subject = label === 'PCR · NIFTY' ? 'NIFTY PCR' : label;
  const reason = String(item?.reason || 'value not held');
  const insightUnavailable = /^(?:India VIX|(?:NIFTY )?PCR) not available from the Insight data service$/i.test(reason)
    || /^market-context unavailable:/i.test(reason);
  const valueText = unavailable
    ? insightUnavailable ? `Not available - the Insight data service has no ${subject} yet` : `Not available (${reason})`
    : item.value;
  return <div className={styles.metric}>
    <span>{label}</span>
    <strong>{valueText}</strong>
    {!unavailable && <FactSource source={item.source} asOf={item.as_of} stale={item.stale} />}
  </div>;
}

function SourcedRow({name, value, source, asOf, stale, suffix = ''}) {
  return <li><span>{name}</span><strong>{value}{suffix}</strong><FactSource source={source} asOf={asOf} stale={stale} /></li>;
}

export default function MorningBrief({plan, leaders, laggards, movers, source, asOf, stale, loading, error}) {
  const view = morningBriefView(plan, {leaders, laggards, movers, source, asOf, stale, loading, planError: error});
  const brief = view.brief;
  const leader = view.leaders[0], laggard = view.laggards[0];
  const gainers = view.movers?.rising || [], losers = view.movers?.falling || [];
  const dashboardUnavailable = view.loading ? 'Loading Dashboard company quotes…'
    : view.dashboardReason || (view.dashboardStale ? 'Dashboard company quotes are old' : 'Not available: no priced Dashboard companies');
  const stampFor = row => row?.quoteTimestamp || view.dashboardAsOf;
  return (
    <section className={styles.card} aria-labelledby="morning-brief-title" data-testid="morning-brief">
      <header className={styles.header}><div><p className={styles.eyebrow}>Market overview</p><h1 id="morning-brief-title">Morning brief</h1></div>
        <span className={styles.badge}>{view.planStale ? 'Plan being rebuilt' : 'Decision support'}</span></header>
      <div className={styles.lead}>
        <Bias bias={brief?.bias} />
        <div className={styles.levels}>
          <h2>Key levels · NIFTY</h2>
          {brief?.levels ? <>
            <p data-testid="brief-above">{brief.levels.above.text}</p><Level value={brief.levels.above.trigger} />{brief.levels.above.next.map((v, i) => <Level key={`a-${i}`} value={v} />)}
            <p data-testid="brief-below">{brief.levels.below.text}</p><Level value={brief.levels.below.trigger} />{brief.levels.below.next.map((v, i) => <Level key={`b-${i}`} value={v} />)}
            {brief.levels.option_interest?.length ? <><p data-testid="brief-option-interest">Option interest (context, not part of the ladder)</p>
              {brief.levels.option_interest.map((v, i) => <Level key={`o-${i}`} value={{...v, text: `${v.label} ${v.text}`}} />)}</> : null}
          </> : <p>{view.planError ? `Not available (${view.planError})` : 'Not available (premarket plan not loaded)'}</p>}
        </div>
      </div>
      {brief && <div className={`${styles.columns} fit-grid`}>
        <section><h2>Market signals</h2><Metric label="India VIX" item={brief.india_vix} /><Metric label="PCR · NIFTY" item={brief.pcr} /></section>
        <section><h2>Today’s calendar</h2><small className={styles.source} title={brief.events.as_of || undefined}>{factSourceText('Calendar', brief.events.as_of, view.planStale)}</small>
          {view.calendar.kind === 'listed' ? <ul>{brief.events.items.map((item, i) => <li key={`${item.kind}-${i}`}>{item.label}{item.symbols?.length ? ` · ${item.symbols.join(', ')}` : ''}</li>)}</ul>
            : <p>{view.calendar.text}</p>}
          <InfoNote id="brief-events" label="Calendar details" text={`Source: ${sourceWords(brief.events.source)} · as of ${stampText(brief.events.as_of)} · ${brief.events.reason || 'Calendar event details are not supplied.'}`} />
          <h3>F&amp;O ban list</h3><FactSource source={brief.fno_ban.source} asOf={brief.fno_ban.as_of} stale={view.planStale} />
          {brief.fno_ban.items == null ? <p>Not available ({brief.fno_ban.reason || 'ban list not loaded'})</p>
            : brief.fno_ban.items.length ? <p>{brief.fno_ban.items.join(', ')}</p> : <p>No symbols listed</p>}
        </section>
        <section><h2>Sectors · {leader ? 'Dashboard' : 'Not available'}</h2>
          {leader ? <ul><SourcedRow name="Leader" value={leader.name} source={view.dashboardSource} asOf={stampFor(leader)} stale={view.dashboardStale} suffix={` · ${leader.displayMove}`} />
            {laggard && <SourcedRow name="Laggard" value={laggard.name} source={view.dashboardSource} asOf={stampFor(laggard)} stale={view.dashboardStale} suffix={` · ${laggard.displayMove}`} />}</ul>
            : <p>{dashboardUnavailable}</p>}
        </section>
        <section><h2>Top movers · Dashboard</h2>
          {gainers.length || losers.length ? <ul>
            {gainers.map((row, i) => <SourcedRow key={`g-${row.symbol}`} name={i ? 'Gainer' : 'Top gainer'} value={row.symbol} source={view.dashboardSource} asOf={stampFor(row)} stale={view.dashboardStale} suffix={` · ${row.displayMove}`} />)}
            {losers.map((row, i) => <SourcedRow key={`l-${row.symbol}`} name={i ? 'Loser' : 'Top loser'} value={row.symbol} source={view.dashboardSource} asOf={stampFor(row)} stale={view.dashboardStale} suffix={` · ${row.displayMove}`} />)}
          </ul> : <p>{dashboardUnavailable}</p>}
        </section>
        <section><h2>Yesterday’s recap</h2><FactSource source={brief.yesterday.source} asOf={brief.yesterday.as_of} stale={view.planStale} />
          <p>{brief.yesterday.total_r == null ? `Not available (${brief.yesterday.reason || 'total R not held'})`
            : `${rFormat.rText(brief.yesterday.total_r)} · ${brief.yesterday.wins ?? 'Not available'} wins · ${brief.yesterday.losses ?? 'Not available'} losses`}</p>
          {brief.yesterday.total_r != null && brief.yesterday.wins == null && <p>Not available (outcome counts not held)</p>}
        </section>
      </div>}
    </section>
  );
}
