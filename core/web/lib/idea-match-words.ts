// T-3460 follow-up: the one wording of how a trade is tied to an idea, for the Trades file and the Day review.
// The data says it: trades/idea_match.py and ideas personal_match put `nearby_label` ("from the RADICO 4650 CE idea,
// other strike (4750)") on a trade matched on a nearby strike; an exact match carries none. Pure, under 100 characters.
const MAX = 99;

const cut = (t: string): string => (t.length > MAX ? `${t.slice(0, MAX - 1)}…` : t);

/** A match / idea link as the services send it (only the fields read here). */
export type IdeaLink = {idea_id?: unknown; nearby_label?: unknown};
export type IdeaMatchLine = {kind: 'nearby' | 'exact'; text: string};

/** The nearby-strike words of a match / idea link, or '' when it is not a nearby-strike match. */
export function nearbyText(m: IdeaLink | null | undefined): string {
  const label = typeof m?.nearby_label === 'string' ? m.nearby_label.trim() : '';
  return label ? cut(`Nearby strike: ${label}`) : '';
}

/** {kind: 'nearby' | 'exact', text} of a trade's idea link, or null when the trade has no idea. */
export function ideaMatchLine(link: IdeaLink | null | undefined): IdeaMatchLine | null {
  if (!link || !link.idea_id) return null;
  const near = nearbyText(link);
  return near ? {kind: 'nearby', text: near} : {kind: 'exact', text: 'From an idea, same contract'};
}
