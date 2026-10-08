// User 8 Oct 2026: AI-written text on the Orchestrator desk carries a chip that says just "AI" (tooltip "AI-written — please
// verify."); computed values never do. Fake document, SIMULATED text only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const FMT = require(path.join(dashboard, 'desk-format.js'));

function fakeDocument() {
  return {createElement: tag => ({tag, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }})};
}

test('the chip says just AI with the short tooltip and is focusable', () => {
  const chip = FMT.aiChip(fakeDocument());
  assert.equal(chip.tag, 'span');
  assert.equal(chip.className, 'ai-chip');
  assert.equal(chip.textContent, 'AI');
  assert.equal(chip.title, 'AI-written — please verify.');
  assert.equal(chip.tabIndex, 0);
  assert.equal(chip.attrs['aria-label'], 'AI: AI-written — please verify.');
  assert.deepEqual(FMT.AI_CHIP, {text: 'AI', title: 'AI-written — please verify.'});
});

test('the idea narrative (AIAD) carries the chip and no longer prints the model name', () => {
  const src = fs.readFileSync(path.join(dashboard, 'ideas-view.js'), 'utf8');
  const line = src.split('\n').find(l => l.includes('if (r.narrative)'));
  assert.match(line, /aiChip\(document\)/);
  assert.doesNotMatch(src, /r\.narrative_model/);
});

test('deterministic review lines and the narrative error do not carry the chip', () => {
  const src = fs.readFileSync(path.join(dashboard, 'ideas-view.js'), 'utf8');
  assert.equal((src.match(/aiChip\(/g) || []).length, 1);          // only the narrative
  const err = src.split('\n').find(l => l.includes('if (r.narrative_error)'));
  assert.doesNotMatch(err, /aiChip/);
  for (const file of ['desk-v2.js', 'desk-model.js', 'dashboard.js', 'picks-panel.js', 'plan-panel.js']) {
    assert.doesNotMatch(fs.readFileSync(path.join(dashboard, file), 'utf8'), /aiChip|ai-chip/, file);
  }
});
