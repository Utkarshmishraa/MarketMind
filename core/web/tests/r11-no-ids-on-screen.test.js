// R11-12 (T-2707): no ticket, rule or decision id in any string the web can show. Every string and template literal
// and JSX text in components/, lib/ and app/ is scanned (comments are not visible; lib/ui-layout.js is the generated
// layout config); an id like T-364, R-083, D-011, AT-12 or KT-3 on screen means nothing to a trader: say the rule in
// words. The per-task tests of R11-07..11 keep pinning their own wording; this scan covers every file.
// ALLOWED is for data keys that never reach the screen, each with its reason; it only shrinks (an unused entry fails).
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {sourceFiles, visibleStrings} from './support/visible-strings.js';

const WEB = path.resolve(__dirname, '..');
const DIRS = ['components', 'lib', 'app'];
const SKIP = new Set(['lib/ui-layout.js']);
const ID = /\b(T|R|D|AT|KT)-\d{2,4}\b/;
const DEV_KEYS = ['T-391.3', 'T-391.BE1', 'T-391.BE2', 'T-391.BE3', 'T-391.BE4', 'T-391.BE5', 'T-391.BE6'];
const ALLOWED = {
  'components/personal/model.js': {strings: DEV_KEYS,
    why: "BACKEND_TICKETS ids are developer lookup keys of the missing backend fields; the screen shows each entry's field and owner words, never the id"},
  'components/personal/JournalView.jsx': {strings: ['T-391.BE2'],
    why: "ReconcileBlock looks its BACKEND_TICKETS entry up by this key and shows only the entry's words (the id goes to a data attribute)"},
};

function scan() {
  const hits = [], used = new Set();
  for (const file of DIRS.flatMap(d => sourceFiles(path.join(WEB, d)))) {
    const rel = path.relative(WEB, file).split(path.sep).join('/');
    if (SKIP.has(rel)) continue;
    for (const {line, text} of visibleStrings(file, readFileSync(file, 'utf8'))) {
      if (!ID.test(text)) continue;
      if (ALLOWED[rel]?.strings.includes(text)) { used.add(`${rel}|${text}`); continue; }
      hits.push(`${rel}:${line}: ${JSON.stringify(text.slice(0, 120))}`);
    }
  }
  return {hits, used};
}

describe('R11-12 no ticket or rule id on screen', () => {
  it('no visible web string carries a ticket, rule or decision id', () => {
    expect(scan().hits).toEqual([]);
  });

  it('every allowed entry is a data key still in use, with its reason', () => {
    const {used} = scan();
    for (const [rel, {strings, why}] of Object.entries(ALLOWED)) {
      expect(why.length).toBeGreaterThan(40);
      for (const s of strings) expect(used.has(`${rel}|${s}`), `${rel}: ${s}`).toBe(true);
    }
  });

  it('sees strings, templates and JSX text but not comments; an id has 2 to 4 digits', () => {
    const src = ['// T-364 comment', "const a = 'advisory (D-011)';", 'const b = `x ${1} see R-083 y`;', '/* KT-12 block */',
      'const el = <p>Rule AT-12 says</p>;', "const c = 'NSE/CMTR/73362 section 6.5';", "const d = 'T-1 day';"].join('\n');
    expect(visibleStrings('x.jsx', src).filter(s => ID.test(s.text)).map(s => s.line)).toEqual([2, 3, 5]);
  });
});
