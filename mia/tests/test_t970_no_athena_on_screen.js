// T-970 (owner, 17 Oct 2026: "there is no athena now ... please correct that as well"): "Athena" is a retired
// product name. It survives only in folder names, import paths, internal keys and code comments; nothing the desk
// shows may carry it. This scans every desk file (mia/orchestrator/dashboard/*.js, *.html, *.json) with comments
// removed and fails on any remaining "Athena" in a string, template, HTML text or attribute.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');

const DIR = path.join(__dirname, '../orchestrator/dashboard');
const WORD = /\bAthena\b/;

// Removes // and /* */ comments from JavaScript (or CSS) while keeping string, template and regex literal contents.
function stripJsComments(src) {
  let out = '';
  let i = 0;
  let last = '';   // previous significant code character (decides whether "/" starts a regex)
  while (i < src.length) {
    const c = src[i];
    const n = src[i + 1];
    if (c === '/' && n === '/') { while (i < src.length && src[i] !== '\n') i += 1; continue; }
    if (c === '/' && n === '*') { const end = src.indexOf('*/', i + 2); i = end < 0 ? src.length : end + 2; continue; }
    if (c === '"' || c === "'" || c === '`') {
      let j = i + 1;
      while (j < src.length && src[j] !== c) { if (src[j] === '\\') j += 1; if (c !== '`' && src[j] === '\n') break; j += 1; }
      out += src.slice(i, j + 1); i = j + 1; last = c; continue;
    }
    if (c === '/' && (last === '' || '(,=:[!&|?{};+-*%<>~^'.includes(last))) {
      let j = i + 1;
      let inClass = false;
      while (j < src.length && src[j] !== '\n') {
        if (src[j] === '\\') j += 1;
        else if (src[j] === '[') inClass = true;
        else if (src[j] === ']') inClass = false;
        else if (src[j] === '/' && !inClass) break;
        j += 1;
      }
      out += src.slice(i, j + 1); i = j + 1; last = '/'; continue;
    }
    out += c;
    if (!/\s/.test(c)) last = c;
    i += 1;
  }
  return out;
}

// HTML: drop <!-- --> comments; script and style bodies lose their JS/CSS comments; markup is kept as is.
function stripHtmlComments(src) {
  return src.replace(/<!--[\s\S]*?-->/g, '')
    .replace(/(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi, (_, a, body, b) => a + stripJsComments(body) + b)
    .replace(/(<style\b[^>]*>)([\s\S]*?)(<\/style>)/gi, (_, a, body, b) => a + body.replace(/\/\*[\s\S]*?\*\//g, '') + b);
}

function visibleText(file, src) {
  if (file.endsWith('.html')) return stripHtmlComments(src);
  if (file.endsWith('.js')) return stripJsComments(src);
  return src;   // .json has no comments: every value can reach the screen
}

function offenders(file, src) {
  return visibleText(file, src).split('\n').filter((line) => WORD.test(line)).map((line) => `${file}: ${line.trim().slice(0, 160)}`);
}

test('the scanner itself: comments are ignored, strings, templates, HTML text and JSON values are caught', () => {
  assert.deepEqual(offenders('a.js', '// Athena comment\n/* Athena\n block */ const ok = 1;'), []);
  assert.deepEqual(offenders('a.js', "const x = /'/; // Athena\nconst y = 'it';"), []);
  assert.equal(offenders('a.js', "label('Athena is down');").length, 1);
  assert.equal(offenders('a.js', 'const t = `on ${x} Athena`;').length, 1);
  assert.equal(offenders('a.html', '<!-- Athena --><div class="svc-name">Athena</div>').length, 1);
  assert.equal(offenders('a.html', '<script>// inside the Athena page\nrun();</script>').length, 0);
  assert.equal(offenders('a.json', '{"title": "Athena help"}').length, 1);
  assert.deepEqual(offenders('a.js', 'requestAthena(); const ATHENA = 1;'), []);
});

test('no desk file shows the retired name "Athena"', () => {
  const files = fs.readdirSync(DIR).filter((f) => /\.(js|html|json)$/.test(f));
  assert.ok(files.length > 10, 'desk files found');
  const found = files.flatMap((f) => offenders(f, fs.readFileSync(path.join(DIR, f), 'utf8')));
  assert.deepEqual(found, []);
});
