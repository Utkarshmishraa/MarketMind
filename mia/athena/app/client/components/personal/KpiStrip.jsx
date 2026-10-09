'use client';

import { DASH, chargesTitle, fmtInt, fmtRMultiple, fmtRate, fmtRupees, isNum, metricText, toneOf } from '@/lib/personal-trades';
import { dayDiscipline } from '../personal-v2/model';
import styles from './PersonalTrades.module.css';

// 6 Oct: ONE compact KPI strip instead of the big Open/Closed/Realised cards. Today's money figures come from the
// Tracker's day block (fills basis, charges per executed order); the rate metrics come from the analytics API for the
// selected period, each with its n, and "needs n ≥ k" instead of a number below the minimum sample.
function Kpi({ label, value, note, tone, title, testid }) {
  return <div className={styles.kpi} title={[title, note].filter(Boolean).join(' ')} data-testid={testid}>
    <span className={styles.kpiLabel}>{label}</span>
    <b data-tone={tone}>{value}</b>
    {note ? <small title={note}>{note}</small> : null}
  </div>;
}

export default function KpiStrip({ day, analytics, periodLabel = 'period' }) {
  const d = day || null;
  const o = analytics?.overview || null;
  const breakdown = d?.charges_breakdown ? { ...d.charges_breakdown, total: d.costs } : (isNum(d?.costs) ? { total: d.costs } : null);
  const win = o?.win_rate;
  const winText = !win ? { value: DASH, note: 'no data' }
    : !win.n ? { value: DASH, note: 'n=0' }
      : { value: fmtRate(win.value), note: `n=${win.n}${win.ci95 ? ` · ${fmtRate(win.ci95[0])}–${fmtRate(win.ci95[1])}` : ''}${win.headline ? '' : ' · small sample'}` };
  const exp = metricText(o?.expectancy, v => fmtRupees(v));
  const expR = metricText(o?.expectancy_r, v => fmtRMultiple(v));
  const dd = o?.max_drawdown;
  const ddText = metricText(dd, v => fmtRupees(v));
  const grossClosed = d?.closed_gross;
  // user 8 Oct 2026 (second risk opinion): give-back from today's peak + entries vs the advisory limit; facts (D-006)
  const disc = dayDiscipline(d);
  const entryLimit = isNum(disc.entries.limit) ? disc.entries.limit : (isNum(d?.entries_limit) ? d.entries_limit : null);
  const rangeTitle = periodLabel ? `${periodLabel[0].toUpperCase()}${periodLabel.slice(1)}` : 'This month';
  return <div className={styles.kpiGroups} role="group" aria-label="Key figures">
    <section className={styles.kpiGroup} aria-label="Today">
      <h3 className={styles.kpiGroupTitle}>Today</h3>
      <div className={styles.kpis}>
    <Kpi label="Net today" testid="kpi-net" value={fmtRupees(d?.closed_net)} tone={toneOf(d?.closed_net)}
      note={d ? `${fmtInt(d.trades)} completed legs (incl. carried)` : 'no data'}
      title={(isNum(d?.closed_net) ? `Closed legs today: gross ${fmtRupees(grossClosed)} − charges ${fmtRupees(d.costs, { signed: false })}. ` : 'Net unknown: a closed leg has no fills or no charges model. ')
        + 'Counting basis (T-417): a trade is a COMPLETED leg, carried legs included, FIFO from fills.'} />
    <Kpi label="Gross today" testid="kpi-gross" value={fmtRupees(grossClosed)} tone={toneOf(grossClosed)} note="closed, FIFO fills"
      title="Gross realised of today's closed legs (FIFO from fills), before charges" />
    <Kpi label="Charges" testid="kpi-charges" value={fmtRupees(d?.costs, { signed: false })} note="hover: breakdown" title={chargesTitle(breakdown)} />
    <Kpi label="Open P&L" value={fmtRupees(d?.unrealised)} tone={toneOf(d?.unrealised)} note={d ? `${fmtInt(d.open_legs)} open` : undefined}
      title="Open legs at the last price, gross" />
    <Kpi label="Day (gross)" value={fmtRupees(d?.total)} tone={toneOf(d?.total)} note="realised + open"
      title="Realised (all legs, incl. partial exits) + open P&L, before charges" />
    <Kpi label="Given back from peak" testid="kpi-giveback" value={disc.giveBack.text} note={disc.giveBack.sub}
      title={`Given back from today's peak: a fact, no threshold, nothing blocked (D-006). Basis: ${disc.giveBack.basis}.`} />
    <Kpi label="Entries today" testid="kpi-entries" value={fmtInt(d?.entries_today)}
      note={`opened today, carried excluded${entryLimit !== null ? ` · limit ${fmtInt(entryLimit)} (info)` : ''}${disc.entries.reached ? ' · reached (advisory)' : ''}`}
      title={[disc.entries.flag, 'Counting basis (T-417): an entry is a leg opened today; carried legs are not entries.', `Counting basis: ${disc.entries.basis}.`,
        disc.entries.source ? `Advisory limit: ${disc.entries.source}; information only, nothing is blocked (D-006).` : null,
        disc.entries.history ? `History: ${disc.entries.history}.` : null].filter(Boolean).join(' ')} />
    {disc.entries.flag ? <p className={styles.kpiFlag} data-testid="kpi-entries-flag" role="note">{disc.entries.flag}</p> : null}
      </div>
    </section>
    <section className={styles.kpiGroup} aria-label={rangeTitle}>
      <h3 className={styles.kpiGroupTitle}>{rangeTitle}</h3>
      <div className={styles.kpis}>
    <Kpi label="Win rate" testid="kpi-win" value={winText.value} note={winText.note}
      title="Winners / (winners + losers) on net P&L; Wilson 95% interval. Headline needs n ≥ 20." />
    <Kpi label="Expectancy" value={exp.value} tone={exp.low ? undefined : toneOf(o?.expectancy?.value)} note={exp.note}
      title="Mean net P&L per trade with a bootstrap 95% interval (needs n ≥ 20)" />
    <Kpi label="Avg R-multiple" value={expR.value} note={o?.expectancy_r ? `${expR.note}${isNum(o.expectancy_r.r_unknown) ? ` · ${o.expectancy_r.r_unknown} no stop` : ''}` : expR.note}
      title="Mean R-multiple (of each trade's own risk, not 1R) over trades with a recorded stop only; never imputed (needs n ≥ 20)" />
    <Kpi label="Max drawdown" value={ddText.value} tone={isNum(dd?.value) && dd.value < 0 ? 'down' : undefined} note={ddText.note}
      title="Largest fall of realised net equity from a running peak (exit order)" />
      </div>
    </section>
  </div>;
}
