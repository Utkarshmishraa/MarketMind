// The label a research figure carries, said in plain words on screen: the services label every research read in capitals
// ("RESEARCH / UNCALIBRATED: ...", "DECISION SUPPORT / UNCALIBRATED ORDER: ..."); a screen shows the same sentence without the shouting
// and without a code (the plain-words guard, lib/plain-words.ts). The meaning is unchanged: counts on our own records, not yet checked
// against outcomes, never a forecast. Pure.

const WORDS = [
  [/\bRESEARCH \/ READ-ONLY\b/g, 'Research, read-only'],
  [/\bRESEARCH \/ UNCALIBRATED\b/g, 'Research, not yet calibrated'],
  [/\bDECISION SUPPORT \/ UNCALIBRATED ORDER\b/g, 'Decision support, an order not yet calibrated'],
  [/\bUNCALIBRATED\b/g, 'not yet calibrated'],
];

/** A served research label in plain words ('' for nothing). */
export function researchLabel(text) {
  return WORDS.reduce((t, [re, to]) => t.replace(re, to), String(text || '')).trim();
}
