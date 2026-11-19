// The label a research figure carries, said in plain words on screen: the services label every research read in capitals
// ("RESEARCH / UNCALIBRATED: ...", "DECISION SUPPORT / UNCALIBRATED ORDER: ..."); a screen shows the same sentence without the shouting
// and without a code (the plain-words guard, lib/plain-words.ts). The meaning is unchanged: counts on our own records, not yet checked
// against outcomes, never a forecast. Pure.

const REPLACEMENTS = [
  ['RESEARCH / READ-ONLY', 'Research, read-only'],
  ['RESEARCH / UNCALIBRATED', 'Research, not yet calibrated'],
  ['DECISION SUPPORT / UNCALIBRATED ORDER', 'Decision support, an order not yet calibrated'],
  ['UNCALIBRATED', 'not yet calibrated'],
];

/** A served research label in plain words ('' for nothing). */
export function researchLabel(text) {
  let out = String(text || '');
  for (const [from, to] of REPLACEMENTS) out = out.split(from).join(to);
  return out.trim();
}
