// T-466 (T-404 MF4 + should-fixes): AIAD web wording, dev port and chat streaming accessibility.
// Reads the source files with fs; no browser, no network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');

const web = path.join(__dirname, '../../aiad/apps/web');
const read = rel => fs.readFileSync(path.join(web, rel), 'utf8');

test('dev and start scripts use port 3100 (3000 is the MIA dashboard)', () => {
  const pkg = JSON.parse(read('package.json'));
  assert.match(pkg.scripts.dev, /-p 3100\b/);
  assert.match(pkg.scripts.start, /-p 3100\b/);
  assert.doesNotMatch(pkg.scripts.dev + pkg.scripts.start, /-p 3000\b/);
});

test('History says format-checked runs, not validated runs', () => {
  const src = read('components/History.tsx');
  assert.match(src, /format-checked runs/);
  assert.doesNotMatch(src, /\bvalidated runs/);
});

test('the conversation log is not one big live region', () => {
  const src = read('components/Chat.tsx');
  const log = src.split('\n').find(l => l.includes('className="messages"'));
  assert.ok(log, 'messages container found');
  assert.doesNotMatch(log, /aria-live/);
  // role="log" carries an implicit aria-live="polite", so it must go too.
  assert.doesNotMatch(log, /role="log"/);
});

test('the streaming message carries aria-busy', () => {
  const src = read('components/Chat.tsx');
  const bubble = src.split('\n').find(l => l.includes('className={`bubble'));
  assert.ok(bubble, 'bubble element found');
  assert.match(bubble, /aria-busy=\{/);
});

test('exactly one polite status region announces completion', () => {
  const src = read('components/Chat.tsx');
  assert.equal((src.match(/aria-live=/g) || []).length, 1);
  assert.match(src, /role="status" aria-live="polite"/);
  assert.match(src, /setAnnouncement\(/);
  assert.match(src, /Reply complete/);
});

test('Esc and the Stop button both end the stream', () => {
  const src = read('components/Chat.tsx');
  assert.match(src, /e\.key === "Escape"/);
  assert.match(src, /onClick=\{stop\}/);
  assert.match(src, /function stop\(\)[\s\S]{0,80}abort\.current\?\.abort\(\)/);
});
