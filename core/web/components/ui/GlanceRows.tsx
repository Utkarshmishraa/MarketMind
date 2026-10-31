'use client';
// T-2532 (owner 31 Oct, "rows of sentences": cards were lists of "label · full sentence"): the ONE glance row of a card
// face. Each row is an urgency dot (colour AND shape: circle fine, triangle watch, square act now), a short label and a
// 1-3 word answer; at most LAYOUT.glanceWords words in any one part (core/config/ui/layout.json, guard
// tests/t2532-glance-rows.test.jsx). The full sentence is one click away: a row with a `sentence` or a `detail` is a
// button that opens it in the one drawer (useDrawer), and the sentence is also the row's tooltip. An optional action
// (Log in, Restart, Fix) sits beside the row. LinkChips is the card foot's "tab ›" links. Presentation only: the page
// passes ready words; this file judges nothing.
import type {ReactNode} from 'react';
import {useDrawer} from './Drawer';
import styles from './ui.module.css';

export type GlanceLevel = 'act' | 'watch' | 'info' | 'unknown';

export interface GlanceRow {
  key: string;
  /** a short name (what this row is about) */
  label: ReactNode;
  /** the short answer, 1-3 words ("Log in", "Closed · 23 h", "30 of 30") */
  value?: ReactNode;
  /** the urgency dot; none = no dot */
  level?: GlanceLevel;
  /** the value's colour (ok / act / crit / info); defaults to the level's */
  tone?: string;
  /** the full sentence: the tooltip and, without `detail`, the drawer body */
  sentence?: string;
  /** the drawer body when it is more than one sentence (lines, a table, a fix) */
  detail?: ReactNode;
  /** the drawer title (default: the label when it is text) */
  title?: string;
  /** a control beside the row (a button or link); it never opens the drawer */
  action?: ReactNode;
  testId?: string;
  /** an anchor id (the morning start opens /system#kite) */
  anchor?: string;
}

const LEVEL_TONE: Record<GlanceLevel, string> = {act: 'crit', watch: 'act', info: 'ok', unknown: 'act'};

/** The urgency dot of a level (colour and shape), also used in drawers. */
export function GlanceDot({level}: {level?: GlanceLevel}) {
  if (!level) return null;
  return <span className={styles.glanceDot} data-tone={LEVEL_TONE[level]} aria-hidden="true" />;
}

function Row({r, scope}: {r: GlanceRow; scope: string}) {
  const drawer = useDrawer();
  const body = r.detail ?? (r.sentence ? <p className={styles.glanceSentence}>{r.sentence}</p> : null);
  const title = r.title || (typeof r.label === 'string' ? r.label : 'Details');
  const inner = <>
    <GlanceDot level={r.level} />
    <span className={styles.glanceLabel}>{r.label}</span>
    {r.value !== undefined && r.value !== null && r.value !== '' ? <b className={styles.glanceValue} data-tone={r.tone || (r.level ? LEVEL_TONE[r.level] : undefined)}>{r.value}</b> : null}
  </>;
  return <li className={styles.glanceRow} data-level={r.level} data-testid={r.testId} data-glance={r.key} id={r.anchor}>
    {body ? <button type="button" className={styles.glanceOpen} title={r.sentence || undefined} aria-haspopup="dialog"
      onClick={() => drawer.open({id: `glance:${scope}:${r.key}`, title, body})}>{inner}</button>
      : <span className={styles.glanceOpen} title={r.sentence || undefined}>{inner}</span>}
    {r.action ? <span className={styles.glanceAction}>{r.action}</span> : null}
  </li>;
}

/** The glance rows of one card face. `scope` keeps the drawer ids of two cards apart. */
export default function GlanceRows({rows, label, scope = 'card', testId}: {rows: GlanceRow[]; label?: string; scope?: string; testId?: string}) {
  if (!rows.length) return null;
  return <ul className={styles.glance} aria-label={label} data-testid={testId}>{rows.map(r => <Row key={r.key} r={r} scope={scope} />)}</ul>;
}

/** A card foot's links to the tab or page where the details live: "Kite and accounts ›". */
export function LinkChips({links, label = 'Details'}: {links: Array<[string, string]>; label?: string}) {
  if (!links.length) return null;
  return <nav className={styles.linkChips} aria-label={label}>
    {links.map(([href, text]) => <a key={href} className={styles.linkChip} href={href}>{text} ›</a>)}
  </nav>;
}
