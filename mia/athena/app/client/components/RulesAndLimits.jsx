'use client';

// R-091: "Rules & limits" at the top of Settings. READ-ONLY: it explains every setting that matters (meaning, value,
// validation status, who decides, how to change) and nothing here edits a setting. Data: GET /api/orchestrator/settings-overview
// through the same-origin proxy. Nothing is kept in browser storage; all text is rendered through JSX (no HTML injection).
import { useEffect, useMemo, useState } from 'react';
import { ENFORCEMENT_LABEL, READ_ONLY_BANNER, decidedByLabel, filterRows, groupRows, loadSettingsOverview, readByCode, rowChips } from '@/lib/settings-overview';
import KeyValueRows from './ui/KeyValueRows';
import styles from './RulesAndLimits.module.css';

const UNIT_SUFFIX = ['rupees', 'minutes', 'seconds', 'percent', 'days', 'trades', 'GB', 'MB', 'sessions'];
function valueText(r) {
  return `${r.display}${r.unit && UNIT_SUFFIX.includes(r.unit) && r.value !== null && typeof r.value !== 'object' ? ` ${r.unit}` : ''}`;
}

function Chips({ row }) {
  return rowChips(row).map((chip) => (
    <span key={chip.key} className={`${styles.chip} ${chip.tone === 'warn' ? styles.warn : chip.tone === 'ok' ? styles.ok : ''}`} title={chip.title}>{chip.label}</span>
  ));
}

export function Glance({ items }) {
  if (!items?.length) return null;
  return (
    <section aria-label="Your limits at a glance">
      <h3 className={styles.groupTitle}>Your limits at a glance</h3>
      <div className={styles.glance}>
        {items.map((g) => (
          <div key={g.tag} className={styles.cell} title={`${g.meaning} Decided by ${decidedByLabel(g)}. ${g.how_to_change}`}>
            <div className={styles.cellLabel}>{g.label}</div>
            <div className={styles.cellValue}>{g.value}{g.unit && !['mode', 'yes/no', 'IST HH:MM', 'block'].includes(g.unit) ? ` ${g.unit}` : ''}</div>
            <div className={styles.cellMeaning}>{g.meaning}</div>
            <div className={styles.small}>{ENFORCEMENT_LABEL[g.enforcement] || 'enforcement unknown'}</div>
          </div>
        ))}
      </div>
    </section>
  );
}

export function ChangedList({ rows }) {
  return (
    <section aria-label="Changed since last release">
      <h3 className={styles.groupTitle}>Changed since last release</h3>
      {rows?.length ? (
        <ul className={styles.changed}>
          {rows.map((r) => (
            <li key={r.id}>{r.label}: {r.previous_value !== null && r.previous_value !== undefined ? `${r.previous_value} → ` : ''}{r.display}</li>
          ))}
        </ul>
      ) : <p className={styles.empty}>No setting has changed since the last release.</p>}
    </section>
  );
}

/** Presentational part (testable without fetching). */
export function RulesAndLimitsView({ data, query = '', group = 'all', onQuery = () => {}, onGroup = () => {} }) {
  const rows = useMemo(() => filterRows(data?.settings, { query, group }), [data, query, group]);
  const groups = useMemo(() => groupRows(rows, data?.groups), [rows, data]);
  const pending = data?.changed_since_start || [];
  return (
    <section className={styles.wrap} aria-label="Rules and limits">
      <h2 className={styles.title}>Rules &amp; limits</h2>
      <p className={styles.sub}>Every setting that matters, in plain words, with who decides it, how it is changed and whether any code actually uses it. Every registered setting is listed; the Enforcement column says whether code reads it. A setting marked NOT enforced is not a protection.</p>
      <div className={styles.banner} role="note">{data?.notice || READ_ONLY_BANNER}</div>
      <Glance items={data?.glance} />
      <ChangedList rows={data?.changed_since_last_release} />
      {pending.length ? <p className={styles.small} role="status">Edited since the services started (a restart outside market hours applies it): {pending.map((r) => r.label).join(', ')}.</p> : null}
      <div className={styles.toolbar}>
        <input type="search" aria-label="Search settings" placeholder="Search settings (for example loss, trailing, forwarding)" value={query} onChange={(e) => onQuery(e.target.value)} />
        <div className={styles.tabs} role="group" aria-label="Filter by group">
          <button type="button" className={styles.tab} aria-pressed={group === 'all'} onClick={() => onGroup('all')}>All</button>
          {(data?.groups || []).map((g) => (
            <button key={g.id} type="button" className={styles.tab} aria-pressed={group === g.id} onClick={() => onGroup(g.id)}>{g.title} ({g.count})</button>
          ))}
        </div>
      </div>
      {groups.length === 0 ? <p className={styles.empty}>No setting matches.</p> : null}
      {groups.map((g) => (
        <div key={g.id}>
          <h3 className={styles.groupTitle}>{g.title}</h3>
          <p className={styles.groupBlurb}>{g.blurb}</p>
          {/* T-385 (user 7 Oct): one card per setting with label / value rows that wrap, instead of a 3-column table
              whose packed third column (chips, evidence, how to change, file path) overflowed on narrow screens. */}
          <ul className={styles.rows}>
            {g.rows.map((r) => (
              <li key={r.id} className={styles.row} data-setting={r.id}>
                <div className={styles.rowHead}>
                  <strong className={styles.name}>{r.label}</strong>
                  <span className={styles.chips}><Chips row={r} /></span>
                </div>
                <div className={styles.meaning}>{r.meaning}</div>
                {r.note ? <div className={styles.small}>{r.note}</div> : null}
                <KeyValueRows label={`${r.label}: details`} rows={[
                  { key: 'value', label: 'Value now', value: <><b className={styles.value}>{valueText(r)}</b> <span className={styles.small}>{r.origin}; usual range {r.range}</span></> },
                  { key: 'decided', label: 'Decided by', value: `${decidedByLabel(r)} · ${String(r.risk_class || '').toLowerCase().replace('_', ' ')}` },
                  { key: 'read', label: 'Read by code', value: readByCode(r) || 'unknown' },
                  { key: 'evidence', label: 'Evidence', value: r.enforcement_evidence || null },
                  { key: 'how', label: 'How to change', value: r.how_to_change },
                  { key: 'where', label: 'Where', value: r.where, mono: true },
                ]} />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

export default function RulesAndLimits({ load = loadSettingsOverview }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [group, setGroup] = useState('all');
  useEffect(() => {
    let alive = true;
    load().then((body) => { if (alive) setData(body); }).catch((e) => { if (alive) setError(e?.message || 'The settings could not be loaded'); });
    return () => { alive = false; };
  }, [load]);
  if (error) return <section className={styles.wrap} aria-label="Rules and limits"><h2 className={styles.title}>Rules &amp; limits</h2><p role="alert" className={styles.error}>{error}</p></section>;
  if (!data) return <section className={styles.wrap} aria-label="Rules and limits"><h2 className={styles.title}>Rules &amp; limits</h2><p className={styles.empty}>Loading the settings&hellip;</p></section>;
  return <RulesAndLimitsView data={data} query={query} group={group} onQuery={setQuery} onGroup={setGroup} />;
}
