// T-4056 (owner 17 Nov 2026: choosing an index, a filter or an account made cards show and hide, the page flickered):
// the ONE "Updating" mark of every page. While a new choice's answer is on its way the page keeps the last answer on
// screen (lib/held-choice.ts, or React Query's keepPreviousData) and every card that still shows the old answer carries
// this chip beside its title. Presentation only.
import type {ReactNode} from 'react';
import {Chip} from './StateLine';

export const UPDATING_WORD = 'Updating';

/** The chip: "Updating", its title naming what is being read ("Reading Bank NIFTY"). */
export function UpdatingChip({title}: {title?: string}) {
  return <Chip tone="info" data-updating="" title={title}>{UPDATING_WORD}</Chip>;
}

/** A card (any {chip?} shape: a GridCard) with the Updating chip before its own chip while `updating`; else unchanged. */
export function markUpdating<T extends {chip?: ReactNode}>(card: T, updating: boolean | string | null | undefined, title?: string): T {
  if (!updating) return card;
  return {...card, chip: <><UpdatingChip title={title} />{card.chip || null}</>};
}

/** T-3944 (one failed refresh blanked System › Health): the same rule after a failed read. The card keeps the last good
 *  answer and says on its face that the newest read failed and how old what it shows is ("Could not be read, as of
 *  11:41"); the reason is the tooltip. `held`: lib/system-view-part.ts heldRead (null = the newest read answered). */
export function markHeld<T extends {chip?: ReactNode}>(card: T, held: {clock?: string; reason?: string} | null | undefined): T {
  if (!held) return card;
  const words = `Could not be read${held.clock ? `, as of ${held.clock}` : ''}`;
  const why = `The newest read failed (${held.reason || 'no answer'}); this card shows the last good answer.`;
  return {...card, chip: <><Chip tone="act" data-held="" title={why}>{words}</Chip>{card.chip || null}</>};
}
