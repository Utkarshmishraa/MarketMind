// T-3512 (P0 security, 13 Nov 2026): the web app's one server. It runs the production build exactly as `next start` did
// and adds one thing Next cannot: before Next (and middleware.js) sees a request, it stamps x-marketmind-peer from the
// TCP connection ('local' only for a connection that arrived on loopback or on the published-port network; any client
// copy removed). lib/host-guard.mjs accessRole makes no one the owner without that stamp, so a backend container sending
// `Host: localhost` to web:3000 is a viewer. Started by the Docker image (deploy/docker/compose.yaml) and the test builds
// (scripts/client-e2e.sh, scripts/collaboration-targeted-playwright.sh); never `next start`
// (tests/t3512-peer-owner.test.js). Usage: node server.mjs [-H <hostname>] [-p <port>]
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import next from 'next';
import { createPeerStamp } from './lib/peer-trust.mjs';
import { WEB_LOG_KEY, cleanPath, createWebLog } from './lib/server-log.mjs';

function option(names, fallback) {
  const args = process.argv.slice(2);
  for (let i = 0; i < args.length; i += 1) {
    if (names.includes(args[i]) && args[i + 1] !== undefined) return args[i + 1];
  }
  return fallback;
}

const hostname = option(['-H', '--hostname'], '127.0.0.1');
const port = Number(option(['-p', '--port'], '3000'));
// the name `next start` gives its process: the scratch reaper and the memory guard find a test build's server by it
process.title = 'next-server (marketmind web)';

const app = next({ dev: false, dir: path.dirname(fileURLToPath(import.meta.url)), hostname, port });
const handle = app.getRequestHandler();
const stamp = createPeerStamp({
  networkInterfaces: () => os.networkInterfaces(),
  readRoutes: () => fs.readFileSync('/proc/net/route', 'utf8'),
});

// T-3807 (owner 17 Nov 2026: "web is not showing any logs"): the web server's own lines in docker logs (lib/server-log.mjs):
// start-up, each failed or slow page / read / proxied call (route, status, time; never a query, body or cookie), one
// summary per 5 minutes. Next's server code (instrumentation.js) reaches the same instance through globalThis.
const log = createWebLog();
globalThis[WEB_LOG_KEY] = log;
setInterval(() => {
  try { log.sweep(); } catch { /* a log summary never stops the server */ }
}, 30000).unref();

await app.prepare();
const server = http.createServer((req, res) => {
  stamp(req);
  handle(req, res).catch((error) => {
    log.line('WARN', `A request could not be answered: ${cleanPath(req.url)} (${(error && error.name) || 'Error'}); it was answered 500`);
    // review 17 Nov (B1): the stack stays in docker logs, under the plain line
    process.stderr.write(`    ${String((error && error.stack) || error).split('\n').slice(0, 12).join('\n    ')}\n`);
    if (!res.headersSent) res.statusCode = 500;
    res.end();
  });
});
// T-3807: every request is timed from before Next sees it (prepended); only failed, slow or abandoned ones are said
server.prependListener('request', (req, res) => log.track(req, res));
const upgrade = typeof app.getUpgradeHandler === 'function' ? app.getUpgradeHandler() : null;
if (upgrade) {
  server.on('upgrade', (req, socket, head) => {
    stamp(req);
    upgrade(req, socket, head);
  });
}
server.listen(port, hostname, () => {
  log.started({ build: process.env.MARKETMIND_BUILD_SHA, hostname, port });
});
for (const signal of ['SIGTERM', 'SIGINT']) {
  process.once(signal, () => {
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(0), 5000).unref();
  });
}
