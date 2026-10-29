// T-1506: the words a trader reads for a missing figure (inside a sentence; a line or a value starts with a capital).
// Status codes a page compares (a rule check's 'UNAVAILABLE', an exit source's 'UNKNOWN') stay codes and are never shown.
// T-1697: its own file (it lived in components/personal/model.js), so the Dashboard reads these words without
// downloading the whole Trades model (~20 KB gzip source) on its first view.
export const UNAVAILABLE = 'not available';
export const UNKNOWN = 'not known';
/** The same words as a whole value or the start of a line. */
export const UNAVAILABLE_VALUE = 'Not available';
export const UNKNOWN_VALUE = 'Not known';
export const unavailableText = reason => `${UNAVAILABLE_VALUE}: ${reason}`;
