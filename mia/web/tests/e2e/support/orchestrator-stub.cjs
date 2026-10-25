#!/usr/bin/env node
// T-1208: the e2e runners' Orchestrator for SERVER-rendered pages. Dashboard, Charts, Trades and System read MIA's config
// from GET /api/orchestrator/config-context while they render on the server, where Playwright's routes cannot reach. This
// stub answers that one read with the generated fixture (tests/fixtures/config-context.json, the same body the browser
// safety net serves) and drops every other connection unanswered, like the dead backend port it replaces (no market
// data, no write). Usage: node orchestrator-stub.cjs <port-file>; it listens on a free loopback port and writes it there.
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');

const PATH = '/api/orchestrator/config-context';
const body = fs.readFileSync(path.resolve(__dirname, '../../fixtures/config-context.json'));
const portFile = process.argv[2];
if (!portFile) { console.error('usage: orchestrator-stub.cjs <port-file>'); process.exit(2); }

const server = http.createServer((req, res) => {
  if (req.method === 'GET' && new URL(req.url, 'http://stub').pathname === PATH) {
    res.writeHead(200, {'content-type': 'application/json', 'cache-control': 'no-store'});
    res.end(body);
    return;
  }
  req.socket.destroy();
});
// T-1921: ORCHESTRATOR_STUB_PORT fixes the port (the build-once e2e runs the stub beside the web image on decisions' 8001)
server.listen(Number(process.env.ORCHESTRATOR_STUB_PORT || 0), '127.0.0.1', () => fs.writeFileSync(portFile, String(server.address().port)));
for (const signal of ['SIGTERM', 'SIGINT']) process.on(signal, () => server.close(() => process.exit(0)));
