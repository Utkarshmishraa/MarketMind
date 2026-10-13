const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');

const dashboard = path.join(__dirname, '..', 'orchestrator', 'dashboard');
const html = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
const ideasView = fs.readFileSync(path.join(dashboard, 'ideas-view.js'), 'utf8');
const api = fs.readFileSync(path.join(__dirname, '..', 'orchestrator', 'api.py'), 'utf8');
const proxy = fs.readFileSync(path.join(__dirname, '..', 'athena', 'app', 'client', 'lib', 'orchestrator-routes.cjs'), 'utf8');

test('T-348 alert panel is a separate module loaded before ideas-view and reduces the monolith', () => {
  const panel = html.indexOf('/alerts-panel.js');
  const view = html.indexOf('/ideas-view.js');
  assert.ok(panel >= 0 && view > panel, 'alerts panel must load before its factory is composed');
  assert.match(ideasView, /window\.MIA_ALERTS_PANEL\.create\(/);
  assert.ok(ideasView.split(/\r?\n/).length < 2300, 'panel extraction must shrink ideas-view.js below its pre-refactor size');
  assert.match(api, /'ideas-view',\s*'alerts-panel',/);
  assert.match(proxy, /'ideas-view\.js',\s*'alerts-panel\.js',/);
});
