import { createContext, useContext } from 'react';
import s from './MarketInsight.module.css';
import { buildupLabel, chipTone, dataState, PROVIDER_NOTE } from './lib/labels';
import { readMark } from './lib/read-marks';

/**
 * T-392: the stale limit every DataStateBar below uses. The single Insight screen provides the ONE shared limit read
 * from config (market_context.yaml stale_after_seconds, the desk card's limit), so the band, every panel and the
 * Orchestrator context card agree. No default of its own: null = the limit is not loaded (age shown only, never LIVE).
 */
export const StaleAfterContext = createContext(null);
/**
 * T-4191 (live 19 Nov 2026: three different spot values on one page, 25,296.6 on the tiles, 25,298.1 in the matrix and
 * 25,302.0 in the signals, each read at its own minute): the page's ONE spot is the positions read's (the same read as the
 * ladder and the tiles). Cards that draw the index price take it from here when the page provides one; a card shown alone
 * (a test, another page) draws its own read's. null = none.
 */
export const PageSpotContext = createContext(null);
/** The page's spot for `symbol` (the context names its index), else the card's own figure: another index keeps its own. */
export const pageSpotOf = (page, symbol, own) => (typeof page?.spot === 'number' && (!page.symbol || page.symbol === symbol) ? page.spot : own);
import { DASH, istTime } from './lib/format';
import { plainCode } from '@/lib/plain-words';
import { oiChangeWords } from './page-words';

/** Toggle buttons; `options` = [[value, label, title?]]. */
export function BtnGroup({ options, value, onChange, label }) {
  return (
    <div className={s.btnGroup} role="group" aria-label={label}>
      {options.map(([v, text, title]) => (
        <button key={String(v)} type="button" className={s.btn} aria-pressed={v === value} title={title}
          onClick={() => onChange && onChange(v)}>{text}</button>
      ))}
    </div>
  );
}

export function Stat({ label, value, sub, tone, title }) {
  return (
    <div className={s.stat} title={title}>
      <span className={s.statLabel}>{label}</span>
      <span className={`${s.statValue} ${tone ? s[tone] || '' : ''}`}>{value ?? DASH}</span>
      {sub ? <span className={s.statSub}>{sub}</span> : null}
    </div>
  );
}

/** The build-up class exactly as the backend gave it (null -> Unclassified), coloured by the service's reading on that
 * leg (T-898: `side` CE / PE; PE short build-up reads bullish like the service, labels.js BUILDUP_READING). */
export function BuildupPill({ value, side, full = true }) {
  const b = buildupLabel(value, side);
  return <span className="ui-chip" data-tone={chipTone(b.tone)} title={value ? `${b.name} (backend class)` : 'No class: zero change or below the materiality threshold'}>{full ? b.name : b.short}</span>;
}


/** One line per panel saying whether its numbers can be read as live, and why not. */
export function DataStateBar({ data, error, loading, session, now, extra }) {
  const staleAfter = useContext(StaleAfterContext);
  const st = dataState({ data, error, loading, session, now, staleAfter });
  return (
    <div className={s.state} data-kind={st.kind} role="status" title={st.title}>
      <span className="ui-chip" data-tone={chipTone(st.tone)}>{st.label}</span>{st.title ? <span>0 s</span> : null}
      {st.detail ? <span className={s.muted}>{st.detail}</span> : null}
      {data?.snapshot_last && st.kind !== 'UNAVAILABLE' ? <span className={s.muted}>· last snapshot {istTime(data.snapshot_last)} IST</span> : null}
      {data ? <SourceBadge data={data} /> : null}
      {extra}
    </div>
  );
}

/** UI WP-2 (spec OC1): the OI change state in plain words (./page-words oiChangeWords); nothing when the change is ready. */
export function OiChangeState({ status, session }) {
  const w = oiChangeWords(status, session);
  return w ? <span className={w.tone === 'watch' ? s.watch : s.muted} data-testid="oi-change-state" data-tone={w.tone}>{w.text}</span> : null;
}

/** Radial 0-100 dial (the original's confluence / conviction ring), labelled by the caller. */
export function Dial({ value, label, tone }) {
  const v = typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : null;
  const colour = tone === 'bull' ? 'var(--buy-text)' : tone === 'bear' ? 'var(--sell-text)' : 'var(--watch-text)';
  return (
    <div className={s.dial}>
      <svg width="120" height="120" viewBox="0 0 140 140" aria-hidden="true">
        <circle cx="70" cy="70" r="54" fill="none" stroke="var(--border)" strokeWidth="12" />
        {v !== null && <circle cx="70" cy="70" r="54" fill="none" stroke={colour} strokeWidth="12" strokeDasharray="339"
          strokeDashoffset={339 - (339 * v) / 100} strokeLinecap="round" transform="rotate(-90 70 70)" />}
      </svg>
      <div className={s.dialCenter}>
        <span className={`${s.dialScore} ${s.mono}`}>{v === null ? DASH : Math.round(v)}</span>
        <span className={s.tiny}>{label}</span>
      </div>
    </div>
  );
}

/** Provider and source stamp: who produced the numbers and whether they are live. A provider other than Kite is named
 *  and marked (owner 20 Oct: the remote Insight server is decommissioned; Kite is the one provider). */
export function SourceBadge({ data }) {
  if (!data) return null;
  const provider = String(data.provider || 'KITE').toUpperCase();
  const other = provider !== 'KITE';
  const mark = readMark(data);
  const live = data.source === 'KITE_LIVE' && !mark;   // T-3980: never a Live chip beside a not-live or untraded read
  return (
    <span className="ui-chip" data-tone={chipTone(other ? 'remote' : live ? 'live' : 'neutral')} title={other ? `${provider}: not Kite` : PROVIDER_NOTE}>
      {other ? `NOT KITE · ${provider}` : `KITE · ${mark ? mark.label.toLowerCase() : data.source ? plainCode(data.source) : 'source not reported'}`}
    </span>
  );
}

export function Panel({ title, actions, children }) {
  return (
    <section className={s.panel}>
      {(title || actions) && (
        <div className={s.panelHead}>
          {title ? <h3 className={s.panelTitle}>{title}</h3> : <span />}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}
