// T-3268 (owner 8 Nov): the on-screen words of a page are label + numbers + one status word; an explanation sits behind a
// ? in one short line. These helpers find what breaks that rule in a page's source (every string and JSX text outside
// comments) so a guard can fail on it: sentences of SCREEN_LIMIT characters or more, and ticket numbers.
import {readFileSync, readdirSync, statSync} from 'node:fs';
import path from 'node:path';

export const SCREEN_LIMIT = 100;

/** The source without its comments (strings are kept whole, so a "//" inside a URL string stays). */
export function stripComments(src) {
  let out = '', i = 0;
  const n = src.length;
  while (i < n) {
    const c = src[i];
    if (c === '\'' || c === '"' || c === '`') {
      let j = i + 1;
      while (j < n && src[j] !== c) {
        if (src[j] === '\\') j += 1;
        else if (c !== '`' && src[j] === '\n') break;
        j += 1;
      }
      out += src.slice(i, j + 1); i = j + 1; continue;
    }
    if (src.startsWith('//', i) && src[i - 1] !== ':') { const j = src.indexOf('\n', i); i = j < 0 ? n : j; continue; }
    if (src.startsWith('/*', i)) { const j = src.indexOf('*/', i + 2); i = j < 0 ? n : j + 2; continue; }
    out += c; i += 1;
  }
  return out;
}

// a value worked out in a template string reads as a short number on screen
const shown = text => text.replace(/\$\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}/g, '9').replace(/\s+/g, ' ').trim();
const isCode = text => /var\(|styles\.|=>|;\s*(?:const|let|var|return|if)\b|\)\s*\{|\bimport\(|\.content-wrap/.test(text);
// a list of labels ("Needs a look · Keep an eye on · ...") is label + numbers, not a sentence: each part is judged
const isSentence = text => text.length >= SCREEN_LIMIT && (text.match(/ /g) || []).length >= 8 && /[a-z]{3}/.test(text);
const isProse = text => !isCode(text) && text.split(' · ').some(isSentence);

/** Every string or JSX text in `src` that reads as an on-screen sentence of SCREEN_LIMIT characters or more. */
export function longSentences(src) {
  const s = stripComments(src);
  const found = [];
  for (const m of s.matchAll(/'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`/g)) {
    const text = shown(m[1] ?? m[2] ?? m[3]);
    if (isProse(text)) found.push(text);
  }
  for (const m of s.matchAll(/>([^<>{}]+)</g)) {
    const text = shown(m[1]);
    if (isProse(text)) found.push(text);
  }
  return found;
}

/** Ticket numbers (T-1234) inside the strings of `src` (comments are not on screen). */
export function ticketNumbers(src) {
  const s = stripComments(src);
  const found = [];
  for (const m of s.matchAll(/'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`|>([^<>{}]+)</g)) {
    const text = m[1] ?? m[2] ?? m[3] ?? m[4];
    for (const t of text.matchAll(/\bT-\d{2,}\b/g)) found.push(t[0]);
  }
  return found;
}

/** The page source files under `root` for the given folders or files (tests and styles left out). */
export function sourceFiles(root, entries) {
  const out = [];
  const walk = p => {
    if (statSync(p).isDirectory()) { for (const f of readdirSync(p)) walk(path.join(p, f)); return; }
    if (/\.(jsx?|tsx?)$/.test(p) && !/\.test\./.test(p)) out.push(p);
  };
  for (const e of entries) walk(path.join(root, e));
  return out;
}

export const readSource = file => readFileSync(file, 'utf8');
