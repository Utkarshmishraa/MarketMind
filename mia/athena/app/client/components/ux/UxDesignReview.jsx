'use client';

// T-390: the "UX designs" page. Every UI/UX design is approved here (user, 7 Oct 2026). The register comes from git
// (docs/designs/ux-register.json); approvals, change requests, reopens and comments are saved on this PC only.
import { useCallback, useEffect, useState } from 'react';
import PageHeader from '../ui/PageHeader';
import SafeMarkdown from './SafeMarkdown';
import styles from './UxDesigns.module.css';
import { MAX_COMMENT, REOPENABLE, STATUS_INFO, isLocalHostname } from '@/lib/ux-designs';
import { istDateTime } from '@/lib/ist-format';

const ACTION_TEXT = {
  APPROVE: 'Approved',
  REQUEST_CHANGES: 'Requested changes',
  REOPEN: 'Reopened',
  COMMENT: 'Commented',
};

/** Which review buttons a design offers (pure; exported for tests). Phones on the Wi-Fi get none: review on the PC. */
export function actionsFor(status, local) {
  if (!local) return [];
  const list = [];
  if (status !== 'APPROVED') list.push('APPROVE');
  list.push('REQUEST_CHANGES');
  if (REOPENABLE.has(status)) list.push('REOPEN');
  list.push('COMMENT');
  return list;
}

export function historyLabel(entry) {
  if (entry.by === 'lead') {
    const status = String(entry.action || '').replace(/^LEAD_/, '');
    return `Claude set the status: ${STATUS_INFO[status]?.label || status}`;
  }
  return `You: ${ACTION_TEXT[entry.action] || entry.action}`;
}

function StatusChip({ status }) {
  const info = STATUS_INFO[status] || { label: status, shape: 'circle', help: '' };
  return (
    <span className={styles.chip} data-status={status} title={info.help}>
      <ShapeGlyph shape={info.shape} />
      <span>{info.label}</span>
    </span>
  );
}

function ShapeGlyph({ shape }) {
  const common = { width: 12, height: 12, viewBox: '0 0 12 12', 'aria-hidden': true, focusable: 'false', className: styles.glyph };
  switch (shape) {
    case 'check': return <svg {...common}><path d="M2 6.5 5 9.5 10 3" fill="none" stroke="currentColor" strokeWidth="2" /></svg>;
    case 'triangle': return <svg {...common}><path d="M6 1.5 11 10.5H1Z" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>;
    case 'diamond': return <svg {...common}><path d="M6 1 11 6 6 11 1 6Z" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>;
    case 'square': return <svg {...common}><rect x="2" y="2" width="8" height="8" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>;
    case 'filled-square': return <svg {...common}><rect x="2" y="2" width="8" height="8" fill="currentColor" /></svg>;
    case 'dashed': return <svg {...common}><circle cx="6" cy="6" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2 2" /></svg>;
    default: return <svg {...common}><circle cx="6" cy="6" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>;
  }
}

export function HowItWorks() {
  return (
    <details className={styles.teach}>
      <summary>How design review works</summary>
      <ol>
        <li>Claude&apos;s designer proposes a design on a canvas (a clickable picture of the page, with demo data).</li>
        <li>You review it here and on the canvas: open the canvas, and read the spec for the reasons behind it.</li>
        <li><strong>Approve</strong> it, or <strong>request changes</strong> with a comment that says what to change.</li>
        <li>Claude builds only approved designs. Nothing on a real page changes before you approve.</li>
        <li>You can <strong>reopen</strong> anything later, even after it is built, to have Claude revisit it.</li>
      </ol>
      <p>
        Comments you leave on the canvas itself reach Claude only when you press <strong>Send to Claude</strong> there.
        Comments, approvals and reopens on this page are saved on this PC, and Claude reads them before building.
      </p>
      <dl className={styles.legend}>
        {Object.entries(STATUS_INFO).map(([status, info]) => (
          <div key={status}><dt><StatusChip status={status} /></dt><dd>{info.help}</dd></div>
        ))}
      </dl>
    </details>
  );
}

function History({ entries }) {
  if (!entries?.length) return <p className={styles.muted}>No history yet.</p>;
  return (
    <ol className={styles.timeline} aria-label="History">
      {entries.map((entry, idx) => (
        <li key={`${entry.at}-${idx}`} data-by={entry.by}>
          <div className={styles.timelineHead}>
            <strong>{historyLabel(entry)}</strong>
            <span className={styles.muted}>{istDateTime(entry.at) || 'time unknown'} IST{entry.version ? ` · v${entry.version}` : ''}</span>
          </div>
          {entry.comment && <p className={styles.comment}>{entry.comment}</p>}
        </li>
      ))}
    </ol>
  );
}

const FORM_TEXT = {
  APPROVE: { title: 'Approve this design?', help: 'Claude may then build this version. You can still reopen it later.', button: 'Yes, approve', optional: true },
  REQUEST_CHANGES: { title: 'Request changes', help: 'Say what to change and why. Claude revises the design and asks you again.', button: 'Send change request' },
  REOPEN: { title: 'Reopen this design', help: 'Say what should be revisited. Claude looks at it again before more building.', button: 'Reopen' },
  COMMENT: { title: 'Add a comment', help: 'A note for Claude. It does not change the status.', button: 'Add comment' },
};

function ReviewForm({ design, action, busy, onCancel, onSubmit }) {
  const [comment, setComment] = useState('');
  const text = FORM_TEXT[action];
  const needsComment = !text.optional;
  const tooLong = comment.length > MAX_COMMENT;
  const id = `ux-${design.id}-${action}`;
  return (
    <form className={styles.form} onSubmit={(e) => { e.preventDefault(); onSubmit(comment); }} aria-labelledby={`${id}-title`}>
      <strong id={`${id}-title`}>{text.title}</strong>
      <p className={styles.muted}>{text.help}</p>
      <label htmlFor={id}>{needsComment ? 'Comment (required)' : 'Comment (optional)'}</label>
      <textarea id={id} rows={4} value={comment} maxLength={MAX_COMMENT + 200} onChange={(e) => setComment(e.target.value)}
        placeholder={needsComment ? 'What should Claude change?' : 'Anything Claude should keep in mind?'} />
      <span className={styles.muted} aria-live="polite">{comment.length} / {MAX_COMMENT}</span>
      <div className={styles.buttons}>
        <button type="submit" className={styles.primary} disabled={busy || tooLong || (needsComment && !comment.trim())}>{busy ? 'Saving…' : text.button}</button>
        <button type="button" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </form>
  );
}

function SpecPanel({ state }) {
  if (!state || state.loading) return <p className={styles.muted} role="status">Loading the spec…</p>;
  if (state.error) return <p className={styles.notice} role="status">{state.error}</p>;
  return (
    <section className={styles.spec} aria-label="Design spec" tabIndex={0}>
      <p className={styles.muted}>From <code>{state.spec_path}</code> (read-only)</p>
      <SafeMarkdown text={state.markdown} />
    </section>
  );
}

export function DesignCard({ design, local, openForm, busy, error, spec, showHistory, onOpenForm, onSubmit, onToggleSpec, onToggleHistory }) {
  const status = design.effective?.status || design.lead_status;
  const actions = actionsFor(status, local);
  const wide = Boolean(spec);
  return (
    <article className={styles.card} data-wide={wide || undefined} aria-labelledby={`ux-title-${design.id}`}>
      <header className={styles.cardHead}>
        <div>
          <span className={styles.kicker}>{design.page} · {design.ticket} · version {design.version}</span>
          <h2 id={`ux-title-${design.id}`}>{design.title || design.page}</h2>
        </div>
        <StatusChip status={status} />
      </header>
      {design.notes && <p className={styles.notes}>{design.notes}</p>}
      <p className={styles.muted}>
        {design.effective?.source === 'user' ? 'Your last decision' : 'Claude’s last status change'}: {istDateTime(design.effective?.since) || 'unknown'} IST
      </p>
      <div className={styles.buttons}>
        {design.canvas_url
          ? <a className={styles.linkButton} href={design.canvas_url} target="_blank" rel="noopener noreferrer">Open design canvas ↗</a>
          : <span className={styles.muted}>No canvas yet</span>}
        <button type="button" onClick={onToggleSpec} aria-expanded={Boolean(spec)}>{spec ? 'Hide the spec' : 'Read the spec'}</button>
        <button type="button" onClick={onToggleHistory} aria-expanded={showHistory}>{showHistory ? 'Hide history' : `History (${design.history?.length || 0})`}</button>
      </div>
      {local === false && <p className={styles.muted}>Reviewing works on the PC only. On this device you can read the design and its history.</p>}
      {actions.length > 0 && !openForm && (
        <div className={styles.buttons} role="group" aria-label={`Review ${design.page}`}>
          {actions.map((action) => (
            <button key={action} type="button" className={action === 'APPROVE' ? styles.primary : undefined} onClick={() => onOpenForm(action)}>
              {{ APPROVE: 'Approve', REQUEST_CHANGES: 'Request changes', REOPEN: 'Reopen', COMMENT: 'Add comment' }[action]}
            </button>
          ))}
        </div>
      )}
      {openForm && <ReviewForm key={openForm} design={design} action={openForm} busy={busy} onCancel={() => onOpenForm(null)} onSubmit={onSubmit} />}
      {error && <p className={styles.error} role="alert">{error}</p>}
      {showHistory && <History entries={design.history} />}
      {spec && <SpecPanel state={spec} />}
    </article>
  );
}

export default function UxDesignReview({ initialDesigns = null, initialLocal = null }) {
  const [designs, setDesigns] = useState(initialDesigns);
  const [problems, setProblems] = useState([]);
  const [loadError, setLoadError] = useState('');
  const [local, setLocal] = useState(initialLocal);
  const [forms, setForms] = useState({});
  const [busy, setBusy] = useState({});
  const [errors, setErrors] = useState({});
  const [specs, setSpecs] = useState({});
  const [histories, setHistories] = useState({});

  const load = useCallback(async () => {
    try {
      const res = await fetch('/api/ux-designs', { cache: 'no-store' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setDesigns(data.designs || []);
      setProblems(data.problems || []);
      setLoadError('');
    } catch (error) {
      setLoadError(`The design list could not be loaded (${error.message}).`);
      setDesigns((current) => current || []);
    }
  }, []);

  useEffect(() => { if (initialLocal === null) setLocal(isLocalHostname(window.location.hostname)); }, [initialLocal]);
  useEffect(() => { if (initialDesigns === null) load(); }, [initialDesigns, load]);

  const toggleSpec = async (design) => {
    if (specs[design.id]) { setSpecs((s) => ({ ...s, [design.id]: null })); return; }
    setSpecs((s) => ({ ...s, [design.id]: { loading: true } }));
    try {
      const res = await fetch(`/api/ux-designs/spec?${new URLSearchParams({ id: design.id })}`, { cache: 'no-store' });
      const data = await res.json().catch(() => ({}));
      setSpecs((s) => ({ ...s, [design.id]: res.ok ? { markdown: data.markdown, spec_path: data.spec_path } : { error: data.detail || `The spec could not be loaded (HTTP ${res.status}).` } }));
    } catch {
      setSpecs((s) => ({ ...s, [design.id]: { error: 'The spec could not be loaded.' } }));
    }
  };

  const submit = async (design, action, comment) => {
    setBusy((b) => ({ ...b, [design.id]: true }));
    setErrors((e) => ({ ...e, [design.id]: '' }));
    try {
      const res = await fetch('/api/ux-designs/reviews', {
        method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ design_id: design.id, version: design.version, action, comment }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setDesigns((list) => list.map((d) => (d.id === design.id ? data.design : d)));
      setForms((f) => ({ ...f, [design.id]: null }));
      setHistories((h) => ({ ...h, [design.id]: true }));
    } catch (error) {
      setErrors((e) => ({ ...e, [design.id]: `Not saved: ${error.message}` }));
    } finally {
      setBusy((b) => ({ ...b, [design.id]: false }));
    }
  };

  return (
    <div className={styles.page} data-ux-designs>
      <PageHeader title="UX designs" meta={designs ? `${designs.length} design${designs.length === 1 ? '' : 's'} · main pages first` : 'Loading…'}
        purpose="Every UI/UX design is approved on this page before Claude builds it. Approvals and comments are saved on this PC." />
      <HowItWorks />
      {loadError && <p className={styles.error} role="alert">{loadError} <button type="button" onClick={load}>Try again</button></p>}
      {problems.length > 0 && <p className={styles.notice}>Register notes: {problems.join('; ')}</p>}
      {designs && designs.length === 0 && !loadError && <p className={styles.muted}>No designs are waiting.</p>}
      <div className={styles.grid}>
        {(designs || []).map((design) => (
          <DesignCard key={design.id} design={design} local={local}
            openForm={forms[design.id] || null} busy={Boolean(busy[design.id])} error={errors[design.id]}
            spec={specs[design.id] || null} showHistory={Boolean(histories[design.id])}
            onOpenForm={(action) => { setForms((f) => ({ ...f, [design.id]: action })); setErrors((e) => ({ ...e, [design.id]: '' })); }}
            onSubmit={(comment) => submit(design, forms[design.id], comment)}
            onToggleSpec={() => toggleSpec(design)}
            onToggleHistory={() => setHistories((h) => ({ ...h, [design.id]: !h[design.id] }))} />
        ))}
      </div>
    </div>
  );
}
