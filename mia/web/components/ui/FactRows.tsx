// T-1512: the ONE fact-row view of the web (label | value, normal font, aligned columns, tone colours) on the shared
// card-detail formatter lib/ui-core/fact-format.js, the same model and class names the Desk renders (ui-kpi.js, desk-v2.js).
// Give it ready rows ({label, value, tone, hint}) or raw facts / key-value data: raw input goes through fact() / factsFrom()
// so codes read in words, numbers are grouped and status words are in sentence case. Presentation only.
import type React from 'react';
import {fact as toFact, factsFrom, factValue} from '@/lib/ui-core/fact-format.js';

export interface FactRow { key?: string; label: string; value: string; unit?: string; tone?: string; hint?: string }
type RawFact = {key?: string; label: unknown; value: unknown; unit?: string; tone?: string; hint?: string};

const asRow = (f: RawFact): FactRow => ({key: f.key, ...(toFact as (x: object) => FactRow)(f)});

export default function FactRows({rows: ready, facts, data, label, testId}: {rows?: FactRow[]; facts?: RawFact[]; data?: Record<string, unknown>; label?: string; testId?: string}) {
  const rows: FactRow[] = ready || (facts ? facts.map(asRow) : (factsFrom as (d: unknown) => FactRow[])(data || {}));
  if (!rows.length) return null;
  return (
    <dl className="ui-facts" aria-label={label} data-testid={testId}>
      {rows.map((r, i) => (
        <div key={r.key || `${r.label}-${i}`} className="ui-fact" data-fact={r.key || undefined}>
          <dt>{r.label}</dt>
          <dd className="ui-tone" data-tone={r.tone || 'calm'} title={r.hint || undefined}>{r.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** A card's plain-text body in a drawer: a '·'-joined line becomes one sentence per line, each in words (fact-format);
 *  any other node is returned as it is. */
export function drawerText(node: unknown) {
  if (typeof node !== 'string') return node as React.ReactNode;
  const parts = node.split(/\s+·\s+/).map((p) => p.trim()).filter(Boolean);
  if (parts.length < 2) return (factValue as (s: string) => string)(node);
  return <ul className="ui-factlist">{parts.map((p, i) => <li key={i}>{(factValue as (s: string) => string)(p)}</li>)}</ul>;
}

export {FactRows};
