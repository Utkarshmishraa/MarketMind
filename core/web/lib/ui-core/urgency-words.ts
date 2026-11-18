// T-1474 / T-2875: the ONE urgency scale's levels and their words, the same on every page (act now first, then watch,
// then information, which says nothing). Pure, in the shared core so the card grid (a primitive) can say them;
// lib/urgency.ts orders sections by these levels. Colours: the [data-urgency] tokens of app/globals.css.
export const URGENCY = Object.freeze(['act', 'watch', 'info']);
export const URGENCY_WORDS: Readonly<Record<string, string>> = Object.freeze({act: 'Act now', watch: 'Watch', info: ''});
