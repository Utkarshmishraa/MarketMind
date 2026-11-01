'use client';
// T-1601: draws the Review views of desk-review.js (summaryView, outcomesView, flawsView, ...: one builder for both
// Desks; the old Desk draws the same blocks with renderBlocks). Server and config text goes through the ONE plain-words
// map (lib/ui-core/plain-words.js plainText, what the old Desk's kvList and table use); the raw text stays in the
// tooltip. A cell that acts: {select} opens that row's case file, {open} another Review section, {action} the
// caller's button. Presentation only: nothing here approves, orders or hides anything.
import EmptyState from '@/components/ui/EmptyState';
import FactRows from '@/components/ui/FactRows';
import GlanceRows from '@/components/ui/GlanceRows';
import {plainText} from '@/lib/ui-core/plain-words.js';
import styles from './Review.module.css';

const words = v => { const s = v == null ? '—' : String(v); const p = plainText(s); return {text: p, title: p !== s ? s : undefined}; };
const kvRows = rows => rows.map((r, i) => { const w = words(r.v); return {key: `${r.k}-${i}`, label: r.k, value: w.text, hint: w.title, tone: r.tone || 'calm'}; });

/** T-2532: {t: 'glance'} rows -> GlanceRows: a short label and value; the sentence (plain words) or the list opens in the drawer. */
const glanceRows = rows => rows.map(r => ({key: r.k, label: r.label, value: r.value, level: r.level, title: r.label,
  sentence: r.sentence ? plainText(r.sentence) : r.items?.length ? r.items.map(plainText).join('; ') : undefined,
  detail: r.items?.length ? <ul className={styles.list} data-kind="unavailable" data-testid={r.testid}>{r.items.map((x, j) => <li key={j}>{plainText(x)}</li>)}</ul> : undefined}));

function Cell({c, ctx, inSummary}) {
  if (c === null || c === undefined || typeof c !== 'object') {
    if (inSummary) return <span>{c == null ? '—' : String(c)}</span>;
    const w = words(c);
    return <span title={w.title}>{w.text}</span>;
  }
  if (c.tag !== undefined) return <span className="ui-chip" data-tone={c.tone || 'mute'}>{c.tag}</span>;
  if (c.href) return <a className={styles.link} href={c.href} onClick={e => e.stopPropagation()}>{c.text || 'Open details'}</a>;
  if (c.select !== undefined) return <button type="button" className={styles.link} data-key={c.select} title="Open its case file on the Desk" onClick={() => ctx.select?.(c.select)}>{c.text || 'Open details'}</button>;
  if (c.open !== undefined) return <button type="button" className={styles.link} data-open={c.open} onClick={() => ctx.open?.(c.open)}>{c.text || 'Open details'}</button>;
  if (c.action) return ctx.action ? ctx.action(c) : null;
  return c.strong ? <strong>{c.text}</strong> : <span className={c.num ? styles.num : undefined}>{c.text}</span>;
}

function Table({b, ctx}) {
  return (
    <table className={styles.table} data-testid={b.testid} data-kind={b.cls}>
      <thead><tr>{b.headers.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
      <tbody>{b.rows.map((r, i) => {
        const data = Object.fromEntries(Object.entries((b.rowData || [])[i] || {}).map(([k, v]) => [`data-${k}`, v]));
        return <tr key={i} {...data}>{r.map((c, j) => { const T = b.head && j === 0 ? 'th' : 'td'; return <T key={j}><Cell c={c} ctx={ctx} /></T>; })}</tr>;
      })}</tbody>
    </table>
  );
}

export default function ReviewBlocks({blocks, ctx = {}}) {
  return (blocks || []).map((b, i) => {
    if (b.t === 'h3') return <h3 key={i}>{b.text}</h3>;
    if (b.t === 'note') return <p key={i} className={styles.note}>{b.text}</p>;
    if (b.t === 'empty') return <EmptyState key={i} title={b.text || 'No recorded results'} reason="This view fills when the selected session has recorded results." />;
    if (b.t === 'banner') return <p key={i} className={styles.banner} data-kind={b.kind}>{b.text}</p>;
    if (b.t === 'kv') return <FactRows key={i} rows={kvRows(b.rows)} />;
    if (b.t === 'glance') return <GlanceRows key={i} scope={b.testid || `review-${i}`} testId={b.testid} rows={glanceRows(b.rows)} />;
    if (b.t === 'table') return <Table key={i} b={b} ctx={ctx} />;
    if (b.t === 'list') return <ul key={i} className={styles.list} data-kind={b.kind} data-testid={b.testid}>{b.items.map((x, j) => <li key={j}>{x}</li>)}</ul>;
    if (b.t === 'details') return <details key={i} className={styles.item}><summary>{b.summary.map((c, j) => <Cell key={j} c={c} ctx={ctx} inSummary />)}</summary><ReviewBlocks blocks={b.blocks} ctx={ctx} /></details>;
    if (b.t === 'fold') return <details key={i} className={styles.item} data-testid={b.testid}><summary>{b.summary}</summary><ReviewBlocks blocks={b.items} ctx={ctx} /></details>;
    if (b.t === 'rlist') return <div key={i} className={styles.cols}><ReviewBlocks blocks={b.items} ctx={ctx} /></div>;
    if (b.t === 'cols') return <div key={i} className={styles.cols}>{b.items.map((x, j) => <section key={j}><ReviewBlocks blocks={x.blocks} ctx={ctx} /></section>)}</div>;
    if (b.t === 'cards') return <div key={i} className={styles.cards} data-testid={b.testid}>{b.items.map((x, j) => (
      <section key={j} className={styles.card} data-testid={x.testid} data-kind={x.kind}>
        <h3>{x.title}{x.tag ? <span className="ui-chip" data-tone={x.tag[1] || 'mute'}>{x.tag[0]}</span> : null}</h3>
        <ReviewBlocks blocks={x.blocks} ctx={ctx} />
      </section>))}</div>;
    return null;
  });
}
