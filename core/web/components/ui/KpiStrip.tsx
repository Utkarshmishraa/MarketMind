'use client';
// T-1398 (T-1394 section 3.2): the KPI strip and the KPI card on the shared core (lib/ui-core: ageOf, kpiState,
// changeTone). A page defines up to LAYOUT.kpiMax KPIs in priority order; the strip shows var(--kpis) of them (5 at
// 1366, 6 from 1600; generated from core/config/ui/layout.json) and the rest wrap into a clipped second row, so the
// count follows the screen with no layout shift. A KPI the screen hides is inert and stays one click away in the
// drawer of the last visible KPI. Click / Enter on a KPI opens the drawer with its basis, source field and rule.
// Presentation only: values arrive formatted (lib/ui-core/money for rupees), the page config owns the colour rules.
import {memo, useContext, useEffect, useRef, useState, type ReactNode, type RefObject} from 'react';
import {sameData} from '@/lib/ui-core/same-data.js';
import {LAYOUT} from '@/lib/ui-layout.js';
import {phoneMediaQuery} from '@/lib/ui-core/breakpoint.js';
import {ageOf as ageOfJs} from '@/lib/ui-core/age.js';
import {changeTone, kpiState as kpiStateJs} from '@/lib/ui-core/kpi-state.js';
import {useDrawer} from './Drawer';
import {useAgeNow} from './use-now';
import {ageChip as ageChipJs} from '@/lib/ui-core/age.js';
import {kpiBasisFacts} from '@/lib/ui-core/fact-format.js';
import FactRows, {type FactRow} from './FactRows';
import {offMarketMode} from '@/lib/ui-core/session-mode.js';
import {EmptySessionContext} from './EmptyState';
// T-1473 / T-1512: help, reason and source read in words (lib/ui-core/fact-format.js on plain-words); the raw source field
// stays in the tooltip

export type KpiStateName = 'ok' | 'act' | 'crit' | 'dec' | 'info';
export interface AgeView { state: string; seconds: number | null; text: string; tone: string }
// the shared core is plain JS (no types); these are its contracts (lib/ui-core/age.js, kpi-state.js)
export const ageOf = ageOfJs as (o: {asOf?: unknown; now: number; staleAfterS?: number; closed?: boolean; stale?: boolean}) => AgeView;
const ageChip = ageChipJs as (o: {asOf?: unknown; now: number; staleAfterS?: number; closed?: boolean; stale?: boolean}) => {chip: string; exact: string; state: string};
const kpiState = kpiStateJs as (o: {value?: number; age?: AgeView; rules?: KpiRule[]}) => {state: string; word: string; greyed: boolean};
export interface KpiRule { op: '>' | '>=' | '<' | '<=' | '==' | '!='; value: number; state: KpiStateName; word?: string }

export interface Kpi {
  id: string;
  /** plain words, 12 px */
  label: string;
  /** formatted value, <= LAYOUT.text.kpiValueMax characters (null = not available; `reason` says why) */
  value: string | null;
  unit?: string;
  /** formatted change with its sign, <= LAYOUT.text.kpiChangeMax characters */
  change?: string;
  /** a number for the change colour: price direction (blue / orange) or money (green / red) */
  changeValue?: number;
  changeKind?: 'price' | 'money';
  /** when the value was true (ISO / epoch ms); or ageS seconds old at render */
  asOf?: string | number | null;
  ageS?: number | null;
  staleAfterS?: number;
  /** market closed: the value is the last session's, the age says "close" */
  closed?: boolean;
  /** the source itself says the value is stale (T-2113): STALE whatever its age */
  stale?: boolean;
  /** numeric value for the colour rules, and the rules (first match wins); or a fixed state */
  numeric?: number | null;
  rules?: KpiRule[];
  state?: KpiStateName;
  /** why the value is not available ("Tracker not read since 12:01"): tooltip and drawer */
  reason?: string;
  /** the last good time when not available ("12:01"), shown where the age goes */
  lastGood?: string;
  /** the source has not answered yet: the value slot shows "…" in the value style (no size change when it arrives) */
  loading?: boolean;
  /** glossary: what it is */
  help?: string;
  /** which payload field it comes from */
  source?: string;
  /** drawer body (history today, basis); defaults to the source and rule */
  detail?: ReactNode;
}

const asOfFor = (kpi: Kpi, now: number) => (kpi.asOf !== undefined && kpi.asOf !== null ? kpi.asOf
  : Number.isFinite(kpi.ageS) ? now - Number(kpi.ageS) * 1000 : null);

// UI refinement X12 (review of 16 Nov 2026: "+1" on Home Next event, System Backups, AI Errors; "+0 B" on memory): a
// bare signed delta ("+1", "-3", "+0 B") shows only beside a measured figure (a numeric changeValue and a value that is
// not a plain count or a text, and not a zero change); a context line ("today", "3 of 4", "for data") always shows.
const BARE_DELTA = /^[+\-\u2212]\s*[\d.,]+\s*[A-Za-z%]*$/;
const ZERO_DELTA = /^[+\-\u2212]?\s*0(?:[.,]0+)?\s*[A-Za-z%]*$/;
export function showChange(kpi: Pick<Kpi, 'value' | 'change' | 'changeValue' | 'unit'>): boolean {
  const change = String(kpi.change ?? '').trim();
  if (!change || !kpi.value) return false;
  if (!BARE_DELTA.test(change)) return true;
  const value = String(kpi.value).trim();
  const count = /^[\d,]+$/.test(value);
  return Number.isFinite(kpi.changeValue) && /\d/.test(value) && (!count || Boolean(kpi.unit)) && !ZERO_DELTA.test(change);
}

// UI refinement X13 (review of 16 Nov 2026: "Positions P&L from entry, less today's c...", "Today's M2M (before charges"
// cut at 1366): a tile label is at most layout.json text.kpiLabelMax characters; a longer label keeps its head (before
// " (", ", " or " · ") on the tile and the whole label is the tooltip and the drawer title. Pages write short labels;
// this is the floor so nothing is cut.
export function kpiLabel(label: string): string {
  const s = String(label || '');
  const max = (LAYOUT.text as {kpiLabelMax?: number}).kpiLabelMax || Infinity;
  if (s.length <= max) return s;
  const head = s.split(/ \(| \u00b7 |, /)[0];
  return head.length <= max ? head : s;
}

/** The view of one KPI at `now` (pure, unit-tested): age text, colour state, change tone, what the value slot says.
 *  `offMarket` (UI refinement X5): the shell's session says closed, so a KPI that does not say otherwise holds the last
 *  session's value (never STALE against the clock). */
export function kpiView(kpi: Kpi, now: number | null, offMarket = false) {
  const closed = kpi.closed ?? offMarket;
  const age = now === null ? {state: 'pending', seconds: null, text: '', tone: 'info'}
    : ageOf({asOf: asOfFor(kpi, now), now, staleAfterS: kpi.staleAfterS, closed, stale: kpi.stale});
  if (kpi.loading) return {age, ageState: 'pending', state: 'info' as KpiStateName, word: 'Loading', value: '…', ageText: '', exact: '', tone: 'info'};
  const missing = kpi.value === null || kpi.value === undefined || kpi.value === '';
  const ageState = missing ? 'unavailable' : age.state;
  const chip = now === null ? {chip: '', exact: ''} : ageChip({asOf: asOfFor(kpi, now), now, staleAfterS: kpi.staleAfterS, closed, stale: kpi.stale});
  const st = missing ? {state: 'info', word: 'Not available', greyed: true}
    : kpi.state && age.state !== 'stale' ? {state: kpi.state, word: '', greyed: false}
      : kpiState({value: kpi.numeric ?? undefined, age: age.state === 'pending' ? undefined : age, rules: kpi.rules || []});
  return {
    age, ageState,
    state: st.state as KpiStateName, word: st.word,
    value: missing ? 'Not available' : kpi.value as string,
    // a value with no stamp (e.g. "No trades") shows no age, not "Not available" beside a real value (t607 T-1012)
    // T-1445: a fresh figure shows no age (the exact time is in the tooltip and the drawer); stale / closed show a coarse chip
    ageText: missing ? (kpi.lastGood ? `last ${kpi.lastGood}` : '') : age.state === 'unavailable' ? '' : chip.chip,
    exact: chip.exact,
    tone: Number.isFinite(kpi.changeValue) ? changeTone(kpi.changeValue, kpi.changeKind || 'price') : 'info',
  };
}

function basis(kpi: Kpi, v: ReturnType<typeof kpiView>) {
  return (
    <div data-kpi-basis={kpi.id}>
      <div className="ui-kpi-value">{v.value}{kpi.unit && kpi.value ? <>{' '}<span className="ui-kpi-unit">{kpi.unit}</span></> : null}</div>
      {/* T-1512: change, why, what it is, source and time as fact rows (lib/ui-core/fact-format.js), not one '·' line */}
      <FactRows rows={(kpiBasisFacts as (k: Kpi, view: object) => FactRow[])(kpi, v)} label={`${kpi.label}: basis`} />
      {kpi.detail || null}
    </div>
  );
}

const NO_EXTRA: Kpi[] = [];
/** Owner 10 Nov 2026: the tile carries no "?" mark; its accessible label says that it opens the figure's source and rule. */
export const KPI_OPENS = 'opens its source and rule';
type KpiCardProps = {kpi: Kpi; now: number | null; hidden?: boolean; extra?: Kpi[]; latest?: RefObject<Map<string, Kpi>>; offMarket?: boolean};
const sameKpis = (a: Kpi[], b: Kpi[]) => a.length === b.length && a.every((k, i) => sameData(k, b[i], ['detail']));

function KpiCardView({kpi, now, hidden = false, extra = NO_EXTRA, latest, offMarket = false}: KpiCardProps) {
  const drawer = useDrawer();
  // T-1405 c: the card is memoised on its data, not on `detail` (an element rebuilt on every render); the drawer opens
  // with the strip's latest KPIs, so a skipped render never shows an older detail
  const fresh = (k: Kpi) => latest?.current?.get(k.id) || k;
  const v = kpiView(kpi, now, offMarket);
  const title = [kpi.label, v.value, kpi.change, v.word, kpi.reason, v.exact, kpi.source ? `source: ${kpi.source}` : '',
    extra.length ? `${extra.length} more: ${extra.map((k) => k.label).join(', ')}` : '', KPI_OPENS].filter(Boolean).join(' · ');
  const open = () => {
    const k0 = fresh(kpi);
    drawer.open({id: `kpi:${kpi.id}`, title: kpi.label, state: v.ageText ? <span className="ui-age" data-state={v.ageState}>{v.ageText}</span> : null,
      body: <>{basis(k0, v)}{extra.map(fresh).map((k) => <section key={k.id} data-kpi-extra={k.id}><h3>{k.label}</h3>{basis(k, kpiView(k, now, offMarket))}</section>)}</>});
  };
  return (
    <button type="button" className="ui-kpi" data-kpi={kpi.id} data-state={v.state} data-age={v.ageState} data-age-tone={v.age.tone}
      data-kpi-hidden={hidden ? 'true' : undefined} tabIndex={hidden ? -1 : undefined} aria-hidden={hidden || undefined}
      title={title} aria-label={title} onClick={open}>
      <span className="ui-kpi-l1">
        {/* owner 10 Nov 2026 (too many ?): no "?" mark on the tile; the whole tile opens its source and rule (KPI_OPENS) */}
        <span className="ui-kpi-label">{kpiLabel(kpi.label)}</span>
        <span className="ui-kpi-age">{v.ageText}</span>
        {/* T-1533: the strip folded KPIs into this tile's drawer: say how many, so none is hidden without a hint */}
        {extra.length ? <span className="ui-kpi-more" data-kpi-more={extra.length} title={`${extra.length} more in this drawer: ${extra.map((k) => k.label).join(', ')}`}>+{extra.length}</span> : null}
      </span>
      <span className="ui-kpi-l2">
        <span className="ui-kpi-value">{v.value}{kpi.unit && kpi.value ? <>{' '}<span className="ui-kpi-unit">{kpi.unit}</span></> : null}</span>
        <span className="ui-kpi-change ui-tone" data-tone={v.tone}>{showChange(kpi) ? kpi.change : ''}</span>
      </span>
    </button>
  );
}

/** T-1405 c: one KPI card; re-renders only when its own data, the minute clock, its hidden state or its folded KPIs change. */
export const KpiCard = memo(KpiCardView, (a, b) => a.now === b.now && a.hidden === b.hidden && a.latest === b.latest && a.offMarket === b.offMarket
  && sameData(a.kpi, b.kpi, ['detail']) && sameKpis(a.extra || NO_EXTRA, b.extra || NO_EXTRA));

/**
 * The strip. `data-kpi-ready` is set once every visible KPI has a value or a reason (the perf budget measures it).
 * Which KPIs the screen hides is read from the layout (the strip's own column count), after mount, for a11y only.
 */
export default function KpiStrip({kpis, label = 'Key figures'}: {kpis: Kpi[]; label?: string}) {
  const now = useAgeNow();
  const offMarket = offMarketMode(useContext(EmptySessionContext));   // X5: the shell's one session answer
  const ref = useRef<HTMLDivElement>(null);
  const list = (kpis || []).slice(0, LAYOUT.kpiMax);
  const latest = useRef(new Map<string, Kpi>());
  latest.current = new Map(list.map((k) => [k.id, k]));   // read by a card's drawer at click time (fresh `detail`)
  const ready = now !== null && list.every((k) => !k.loading && ((k.value !== null && k.value !== undefined && k.value !== '') || Boolean(k.reason)));
  // visible count = the strip's grid columns at this width (var(--kpis)); the rest are clipped and made inert
  const visible = useVisibleCount(ref, list.length);
  const last = Math.min(visible, list.length) - 1;
  return (
    <div ref={ref} className="ui-kpis" role="group" aria-label={label} data-kpi-count={list.length} data-kpi-visible={visible}
      data-kpi-ready={ready ? 'true' : undefined} style={kpiFillStyle(list.length)}>
      {list.map((kpi, i) => <KpiCard key={kpi.id} kpi={kpi} now={now} hidden={i >= visible} extra={i === last ? list.slice(visible) : NO_EXTRA} latest={latest} offMarket={offMarket} />)}
    </div>
  );
}

/** T-3663 (owner 16 Nov 2026: the KPI row never leaves an empty slot): a page with fewer KPIs than the fewest columns any
 *  breakpoint gives (layout.json bp.*.kpis) draws exactly that many columns, so its tiles fill the row on every width;
 *  with more, the breakpoint's --kpis columns and the rest folded behind the last tile, as before. */
const FEWEST_KPI_COLS = Math.min(...Object.values(LAYOUT.bp as Record<string, {kpis?: number}>).map((b) => b.kpis ?? Infinity));
export const kpiFillStyle = (n: number) => (n > 0 && n <= FEWEST_KPI_COLS ? {'--kpi-cols': String(n)} as React.CSSProperties : undefined);

/** How many KPI tiles are shown: on the phone (portrait or held sideways: the one phone query) layout.json
 *  bp.phone.kpiTiles (UI refinement TO13 / H12: the rest fold behind the last tile, "+N", so the page starts on the first
 *  screen); otherwise the strip's grid columns at this width, the rest folded behind the last tile. */
const PHONE_KPIS = Number((LAYOUT.bp.phone as {kpiTiles?: number}).kpiTiles) || Infinity;
export const kpisShown = (phone: boolean, cols: number, n: number) => (phone ? Math.min(PHONE_KPIS, n)
  : Number.isFinite(cols) && cols > 0 ? Math.min(cols, n) : n);

function useVisibleCount(ref: RefObject<HTMLDivElement | null>, n: number) {
  const [count, setCount] = useState(n);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const read = () => {
      const cols = parseInt(getComputedStyle(el).getPropertyValue('--kpis'), 10);
      setCount(kpisShown(window.matchMedia(phoneMediaQuery(LAYOUT)).matches, cols, n));
    };
    read();
    window.addEventListener('resize', read);
    return () => window.removeEventListener('resize', read);
  }, [ref, n]);
  return count;
}

export {KpiStrip};
