// T-3637 (owner 15 Nov 2026: Option chain 'What to check now' and Home 'Events' read as text walls in narrow columns): one
// rule for a section's face: a lead line, then at most LAYOUT.lists.leadBullets bullets, the rest behind 'more'. Pure.
import {LAYOUT} from './ui-layout.js';

/** {lead, bullets, rest} of a list (empty items dropped): the first item leads, the next few are bullets, the others wait. */
export function leadBullets<T>(items: readonly T[] | null | undefined | unknown, max: number = LAYOUT.lists.leadBullets): {lead: T | null; bullets: T[]; rest: T[]} {
  const list = (Array.isArray(items) ? (items as T[]) : []).filter(x => x != null && (x as unknown) !== '');
  return {lead: list.length ? list[0] : null, bullets: list.slice(1, 1 + max), rest: list.slice(1 + max)};
}

/** A sentence's first clause, for a bullet ("NIFTY leans up: direction strong; its inputs vote 3 of 4." -> "NIFTY leans up:
 *  direction strong"); the whole sentence stays behind 'more'. A text with no break is returned as it is (no full stop). */
export function firstClause(text: unknown): string {
  const s = String(text || '').trim();
  const cut = s.search(/;\s|\.\s/);
  return (cut > 0 ? s.slice(0, cut) : s).replace(/\.$/, '');
}
