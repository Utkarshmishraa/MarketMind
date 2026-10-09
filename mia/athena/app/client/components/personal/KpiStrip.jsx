'use client';

import { DASH, aggregatePnlContract, chargesTitle, fmtInt, fmtRMultiple, fmtRate, fmtRupees, isNum, metricText, toneOf } from '@/lib/personal-trades';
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

export default function KpiStrip({ day, positions = [], trades = [], now = Date.now(), analytics, periodLabel = 'period' }) {
  const d = day || null;
  const legs = Array.isArray(positions) ? positions : [];
  const tradeRows = Array.isArray(trades) ? trades : [];
  const today = new Date(Number(now) + 330 * 60_000).toISOString().slice(0, 10);
  const closed = tradeRows.filter(leg => {
    const at = Date.parse(leg?.exit_at);
    return Number.isFinite(at) && new Date(at + 330 * 60_000).toISOString().slice(0, 10) === today;
  });
  const dayGross = aggregatePnlContract(closed, 'pnl_today');
  const dayCharges = aggregatePnlContract(closed, 'charges_today');
  const dayNet = aggregatePnlContract(closed, 'net_today');
  const openGross = aggregatePnlContract(legs.filter(leg => leg?.status === 'OPEN'), 'gross_since_entry');
  const o = analytics?.overview || null;
  const win = o?.win_rate;
  const winText = !win ? { value: DASH, note: 'no data' }
    : !win.n ? { value: DASH, note: 'n=0' }
      : { value: fmtRate(win.value), note: `n=${win.n}${win.ci95 ? ` · ${fmtRate(win.ci95[0])}–${fmtRate(win.ci95[1])}` : ''}${win.headline ? '' : ' · small sample'}` };
  const exp = metricText(o?.expectancy, v => fmtRupees(v));
  const expR = metricText(o?.expectancy_r, v => fmtRMultiple(v));
  const dd = o?.max_drawdown;
  const ddText = metricText(dd, v => fmtRupees(v));
  const grossClosed = dayGross.value ?? (closed.length === 0 && d?.trades === 0 ? 0 : null);
  const charges = dayCharges.value ?? (closed.length === 0 && d?.trades === 0 ? 0 : null);
  const net = dayNet.value ?? (closed.length === 0 && d?.trades === 0 ? 0 : null);
  const chargesBreakdown = d?.charges_breakdown ? {...d.charges_breakdown, total: charges} : (isNum(charges) ? {total: charges} : null);
  const contractTitle = field => {
    const value = field === 'net_today' ? dayNet : field === 'charges_today' ? dayCharges : dayGross;
    return value.value == null ? value.reason : value.basis || undefined;
  };
  // user 8 Oct 2026 (second risk opinion): give-back from today's peak + entries vs the advisory limit; facts (D-006)
  const disc = dayDiscipline(d);
  const entryLimit = isNum(disc.entries.limit) ? disc.entries.limit : (isNum(d?.entries_limit) ? d.entries_limit : null);
  const rangeTitle = periodLabel ? `${periodLabel[0].toUpperCase()}${periodLabel.slice(1)}` : 'This month';
  return <div className={styles.kpiGroups} role="group" aria-label="Key figures">
    <section className={styles.kpiGroup} aria-label="Today">
      <h3 className={styles.kpiGroupTitle}>Today</h3>
      <div className={styles.kpis}>
    <Kpi label="Net today" testid="kpi-net" value={fmtRupees(net)} tone={toneOf(net)}
      note={d ? `${fmtInt(d.trades)} completed legs (incl. carried)` : 'no data'} title={contractTitle('net_today')} />
    <Kpi label="Gross today" testid="kpi-gross" value={fmtRupees(grossClosed)} tone={toneOf(grossClosed)} note="Tracker pnl_today contract"
      title={contractTitle('pnl_today')} />
    <Kpi label="Charges" testid="kpi-charges" value={fmtRupees(charges, { signed: false })} note="Tracker charges_today contract"
      title={[contractTitle('charges_today'), chargesTitle(chargesBreakdown)].filter(Boolean).join('\n')} />
    <Kpi label="Open P&L" value={fmtRupees(openGross.value)} tone={toneOf(openGross.value)} note="open · gross since entry"
      title={openGross.value == null ? openGross.reason : openGross.basis || undefined} />
    <Kpi label="Day (gross)" value={fmtRupees(dayGross.value)} tone={toneOf(dayGross.value)} note="Tracker pnl_today contract"
      title={dayGross.value == null ? dayGross.reason : dayGross.basis || undefined} />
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
