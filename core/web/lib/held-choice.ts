'use client';
// T-4056 (owner 17 Nov 2026: "on home select each indices tab and check how ui flickers because cards show and hide.
// same issue across other pages"): the ONE rule of every page with a choice (an index, a symbol, an account, a filter)
// for what it draws while the new choice's answer is on its way. The page keeps drawing the last choice that answered,
// under that choice's own name and marked updating (components/ui/Updating), and draws the new choice the moment it
// answers (data or a failure). Never a blank or loading flash between two answers, never another choice's data under
// the new choice's name. Used by Home's company list (dashboard/useDashboardData), Option chain (market-insight/
// InsightScreen); a React Query read whose key is the choice uses `placeholderData: keepPreviousData` and its
// `isPlaceholderData` for the same rule (News, Trades).
import {useRef} from 'react';

export type Held<C, V> = {choice: C; value: V} | null;
export type HeldView<C, V> = {choice: C; value: V; updating: C | null; keep: Held<C, V>};

/**
 * Pure. `held`: the last {choice, value} drawn (null before the first answer); `choice`: the choice now picked; `value`:
 * its read so far; `answered`: whether that read has answered (data or a failure); `keep` (default `answered`): whether
 * this answer is worth holding for the next switch (Home holds only a list with companies in it).
 * -> {choice, value, updating, keep}: the choice and value to draw, the picked choice still loading (null when none),
 *    and what to hold for the next render.
 */
export function heldChoice<C, V>(held: Held<C, V>, choice: C, value: V, answered: boolean, keep: boolean = answered): HeldView<C, V> {
  if (answered) return {choice, value, updating: null, keep: keep ? {choice, value} : held};
  if (held && held.choice !== choice) return {choice: held.choice, value: held.value, updating: choice, keep: held};
  return {choice, value, updating: null, keep: held};
}

/** The hook form of heldChoice: one held answer per component. */
export function useHeldChoice<C, V>(choice: C, value: V, answered: boolean, keep: boolean = answered): HeldView<C, V> {
  const held = useRef<Held<C, V>>(null);
  const view = heldChoice(held.current, choice, value, answered, keep);
  held.current = view.keep;
  return view;
}
