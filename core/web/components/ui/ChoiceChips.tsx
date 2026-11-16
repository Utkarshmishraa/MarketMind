'use client';
// Owner 16 Nov 2026 (one look on every page): the ONE row of choice chips (a filter or a switch between views inside a
// page: the Ideas kinds and sides, a page's segment filter). Each choice is a pressed / not-pressed button with its
// word, an optional count, an optional muted note ("not yet") and its tooltip; the row wraps on a narrow screen so
// nothing is cut. Page tabs stay the header's (PageBar). Presentation only.
import type {ReactNode} from 'react';

export interface Choice { id: string; label: ReactNode; count?: number | null; note?: ReactNode; title?: string; data?: Record<string, string | undefined> }

export default function ChoiceChips({label, choices, value, onChoose, testId, extra = null}: {label: string; choices: Choice[]; value: string;
  onChoose: (id: string) => void; testId?: string; extra?: ReactNode}) {
  return (
    <div role="group" aria-label={label} className="ui-choices" data-testid={testId}>
      {choices.map((c) => (
        <button key={c.id} type="button" className="ui-btn" aria-pressed={value === c.id} title={c.title} onClick={() => onChoose(c.id)} {...(c.data || {})}>
          {c.label}{c.count !== undefined && c.count !== null ? <> <span className="num">{c.count}</span></> : null}
          {c.note ? <> <span className="ui-choice-note">{c.note}</span></> : null}
        </button>
      ))}
      {extra}
    </div>
  );
}

export {ChoiceChips};
