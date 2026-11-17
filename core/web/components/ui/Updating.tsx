// T-4056 (owner 17 Nov 2026: choosing an index, a filter or an account made cards show and hide, the page flickered):
// the ONE "Updating" mark of every page. While a new choice's answer is on its way the page keeps the last answer on
// screen (lib/held-choice.js, or React Query's keepPreviousData) and every card that still shows the old answer carries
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
