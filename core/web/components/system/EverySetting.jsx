'use client';
// T-2507 (design 3 and 8.1): Every setting, the ONE settings list (System › Storage and settings). It replaces four copies:
// the Services "Every setting" search, the Kite tab's key-rule table and "show every registry setting", the Checks
// Controls table and the Accounts status table. Each registry row carries its enforcement chip (never overridable,
// override with a written reason, advisory, not enforced); the controls (lib/session-controls.js buildControls) are the
// first group, and the one writable control, the alerts-per-day display cap, changes here (POST ui-prefs/alert-cap: it
// collapses extra new-idea alerts in the feed; nothing is approved, sent or ordered). Search finds a row by group, name,
// value, meaning or chip ("alerts per day" finds the cap). Secret values arrive as set / not set and are never shown.
// T-2509 W: beside the cap, your own daily-loss limit (POST ui-prefs/day-loss, rupees; empty clears it). It only colours
// the Desk's Room today; it never blocks, gates or sizes a trade.
// T-2430: beside it, the two live option-bar switches (POST ui-prefs/switches/<name>, owner only): where option prices
// come from, and whether the fast pass's contracts join the live stream. They apply within a minute, no deploy.
import {useDeferredValue, useMemo, useState} from 'react';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {ALERT_CAP_PATH, DAY_LOSS_PATH, SWITCHES_PATH, alertCapBody, buildControls, dayLossBody, switchBody} from '@/lib/session-controls';
import {useControlReads, useSettingsOverview} from '@/hooks/useSystem';
import {SourceLinks} from '@/components/ui/SourceLinks';
import {Chip} from '@/components/settings/parts';
import {glossaryItems} from '@/components/settings/teaching';
import {plainWords} from '@/components/settings/model';
import {settingsGroups} from './model';
import styles from './SystemScreens.module.css';

/** POST the alerts-per-day cap ('' = no cap); throws the server's words when refused. */
export async function saveAlertCap(selected, post = fetch) {
  const response = await post(`${orchestratorBaseUrl()}${ALERT_CAP_PATH}`, {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(alertCapBody(selected))});
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(`Alerts per day not changed: ${typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`}`);
  return body;
}

/** POST your daily-loss limit ('' = no limit); throws the server's words when refused. */
export async function saveDayLoss(text, post = fetch) {
  const response = await post(`${orchestratorBaseUrl()}${DAY_LOSS_PATH}`, {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(dayLossBody(text))});
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(`Daily loss limit not changed: ${typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`}`);
  return body;
}

/** Your daily-loss limit in rupees; Save sends it (empty = no limit). Warning only: it never blocks a trade. */
export function DayLossInput({control, label, onSaved}) {
  const [text, setText] = useState(control.selected);
  const [msg, setMsg] = useState('');
  const save = async e => {
    e.preventDefault();
    try { await saveDayLoss(text); setMsg('Saved. It only warns on the Desk (Room today); nothing is blocked.'); await onSaved(); }
    catch (err) { setMsg(err instanceof Error ? err.message : 'Not saved'); }
  };
  return <form className={styles.capControl} onSubmit={save} data-control="day-loss">
    <input aria-label={label} inputMode="numeric" placeholder="No limit" value={text} onChange={e => setText(e.target.value)}
      title="Rupees per day; empty = no limit. Warning only: it never blocks, gates or sizes a trade." />
    <button type="submit" className="ui-btn">Save</button>
    {msg ? <span role="status" className={styles.muted}>{msg}</span> : null}
  </form>;
}

/** POST one live switch (owner only); throws the server's words when refused (a viewer: "View only from this device"). */
export async function saveSwitch(name, selected, post = fetch) {
  const response = await post(`${orchestratorBaseUrl()}${SWITCHES_PATH}/${name}`, {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(switchBody(name, selected))});
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(`Not changed: ${typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`}`);
  return body;
}

/** A live switch: the choice words from the control; a change applies on the next pass (within a minute), no deploy. */
function SwitchSelect({control, label, onSaved}) {
  const [msg, setMsg] = useState('');
  return <span className={styles.capControl} data-control={control.id}>
    <select aria-label={label} value={control.selected} title="Applies within a minute, no deploy. You only; viewers cannot change it."
      onChange={async e => {
        try { await saveSwitch(control.switchName, e.target.value); setMsg('Saved. It applies within a minute, no deploy.'); await onSaved(); }
        catch (err) { setMsg(err instanceof Error ? err.message : 'Not saved'); }
      }}>
      {control.choices.map(v => <option key={v} value={v}>{control.labels[v]}</option>)}
    </select>
    {msg ? <span role="status" className={styles.muted}>{msg}</span> : null}
  </span>;
}

function CapSelect({control, label, onSaved}) {
  const [msg, setMsg] = useState('');
  return <span className={styles.capControl}>
    <select aria-label={label} value={control.selected} title="Display only: nothing is approved, sent or ordered."
      onChange={async e => {
        try { await saveAlertCap(e.target.value); setMsg('Saved (display only: nothing approved, sent or ordered)'); await onSaved(); }
        catch (err) { setMsg(err instanceof Error ? err.message : 'Not saved'); }
      }}>
      {control.choices.map(v => <option key={v || 'none'} value={v}>{v ? `${v}/day` : 'No cap'}</option>)}
    </select>
    {msg ? <span role="status" className={styles.muted}>{msg}</span> : null}
  </span>;
}

/** The searchable list. `overview` = the settings-overview read; `controls` = buildControls rows. */
export function SettingsList({overview, controls = [], onCapSaved = async () => {}, onDayLossSaved = async () => {},
  onSwitchSaved = async () => {}}) {
  const [query, setQuery] = useState('');
  const rows = Array.isArray(overview.data?.settings) ? overview.data.settings : [];
  // T-1405 (e): typing stays instant; the filtered list follows at lower priority (React useDeferredValue)
  const shown = useDeferredValue(query);
  const groups = useMemo(() => settingsGroups(rows, shown, controls), [rows, shown, controls]);
  return <div data-testid="system-settings">
    <label className="ui-sr" htmlFor="system-settings-search">Search settings</label>
    <input id="system-settings-search" className={styles.search} type="search" aria-label="Search settings" placeholder="Name, group, value or rule"
      onChange={e => setQuery(e.target.value)} />
    {overview.isError ? <p role="alert" className="ui-state">The settings registry did not answer; the controls below still work.</p> : null}
    {overview.isPending && !controls.length ? <p role="status" className="ui-state">Loading settings…</p>
      : groups.length ? <div className={styles.groups}>{groups.map(({group, title, rows: list}) => <details className={styles.group} key={group} aria-label={title} open={Boolean(shown.trim())} data-group={group}>
        <summary><span>{title}</span><span>{list.length}</span></summary>
        <dl>{list.map(row => <div key={row.key} data-setting={row.key}><dt title={row.meaning}>{row.label}</dt>
          <dd title={row.hover}>{row.control?.input === 'rupees' ? <DayLossInput control={row.control} label={row.label} onSaved={onDayLossSaved} />
            : row.control?.switchName ? <><SwitchSelect control={row.control} label={row.label} onSaved={onSwitchSaved} /> <span className={styles.muted}>{row.text}</span></>
            : row.control ? <CapSelect control={row.control} label={row.label} onSaved={onCapSaved} />
            : row.lines ? <ul className={styles.valueLines}>{row.lines.map(([k, v]) => <li key={k}><span>{k}</span><b>{v}</b></li>)}</ul> : row.text}
            {row.chip ? <> <Chip chip={row.chip} /></> : null}<SourceLinks evidence={row.evidence} /></dd></div>)}</dl>
      </details>)}</div>
      : <p role="status" className="ui-state">{rows.length || controls.length ? 'No settings match this search.' : 'No settings were returned.'}</p>}
  </div>;
}

/** What the chips mean and the release rule (the card's drawer). */
export function SettingsWords({rows}) {
  // T-2588: the source names its decision record for developers (hover); the visible words carry no ticket id
  return <dl className={styles.rows} data-testid="settings-words">{glossaryItems(rows).map(([term, plain, product, source]) => {
    const cite = plainWords(source);
    return <div key={term} className={styles.row}>
      <dt>{term}</dt><dd>{plain} {product} <span className={styles.muted} title={cite.refs.join(', ') || undefined}>Source: {cite.text}</span></dd></div>;
  })}</dl>;
}

/** The card on Storage and settings: the reads, the controls, the list. */
export default function EverySetting() {
  const overview = useSettingsOverview();
  const reads = useControlReads();
  const controls = buildControls({overview: overview.isError ? null : overview.data, today: reads.today.data, testMode: reads.testMode.data,
    engine: reads.engine.data, batch: reads.batch.data, alertCap: reads.cap.error ? null : reads.cap.data ?? undefined,
    dayLoss: reads.dayLoss.error ? null : reads.dayLoss.data ?? undefined,
    switches: reads.switches.error ? null : reads.switches.data?.switches});
  return <SettingsList overview={overview} controls={controls} onCapSaved={() => reads.cap.reload()} onDayLossSaved={() => reads.dayLoss.reload()}
    onSwitchSaved={() => reads.switches.reload()} />;
}
