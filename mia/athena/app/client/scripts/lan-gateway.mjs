// T-231 / R-075: the only way into MIA from the home Wi-Fi.
//
//   phone -> <LAN IP>:3000 (Windows port proxy, Private network only) -> 127.0.0.1:3001 (this gateway, WSL)
//         -> 127.0.0.1:3000 (Next, unchanged for the PC)
//
// The Windows port proxy hides the phone's address, so Next cannot tell a LAN request from the PC by its source.
// This gateway listens on loopback only and marks every request it forwards (x-mia-lan-gateway: 1, any value the
// client sent is overwritten); middleware.js then requires the login, an allowed Host and same-site writes for
// marked requests. WebSocket upgrades are refused. Server-Sent Events are forwarded uncompressed and unbuffered.
// Run by mia-lan-gateway.service (enabled only by web-access.sh enable). Logs never contain cookies or bodies.
import http from 'node:http';
import { pathToFileURL } from 'node:url';
import { GATEWAY_HEADER } from '../lib/web-access.mjs';

const HOP_BY_HOP = ['connection', 'keep-alive', 'proxy-connection', 'transfer-encoding', 'te', 'trailer', 'upgrade', 'proxy-authorization', 'proxy-authenticate'];

/** Headers for the upstream request: hop-by-hop removed, the gateway mark set, no compression for event streams. */
export function upstreamHeaders(incoming) {
  const headers = { ...incoming };
  for (const name of Object.keys(headers)) {
    const lower = name.toLowerCase();
    if (HOP_BY_HOP.includes(lower) || lower.startsWith('x-mia-') || lower === 'x-forwarded-for' || lower === 'forwarded') delete headers[name];
  }
  headers[GATEWAY_HEADER] = '1';
  headers['x-forwarded-proto'] = 'http';
  // Next compresses responses; gzip would hold Server-Sent Events back until a buffer fills.
  if (String(incoming.accept || '').includes('text/event-stream')) delete headers['accept-encoding'];
  return headers;
}

export function createGateway({ upstreamHost = '127.0.0.1', upstreamPort = 3000, log = () => {} } = {}) {
  const server = http.createServer((req, res) => {
    const upstream = http.request({
      host: upstreamHost, port: upstreamPort, method: req.method, path: req.url, headers: upstreamHeaders(req.headers),
    }, (answer) => {
      const headers = { ...answer.headers };
      for (const name of HOP_BY_HOP) delete headers[name];
      res.writeHead(answer.statusCode || 502, headers);
      if (String(answer.headers['content-type'] || '').includes('text/event-stream')) res.flushHeaders();
      answer.pipe(res);
    });
    upstream.on('error', (err) => {
      log(`upstream error for ${req.method} ${String(req.url).split('?')[0]}: ${err.code || err.message}`);
      if (!res.headersSent) res.writeHead(502, { 'content-type': 'text/plain; charset=utf-8' });
      res.end('MIA web client unavailable');
    });
    res.on('close', () => upstream.destroy());
    req.pipe(upstream);
  });
  server.on('upgrade', (req, socket) => {
    socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n');
  });
  server.on('clientError', (err, socket) => socket.end('HTTP/1.1 400 Bad Request\r\n\r\n'));
  // Long-lived event streams must not be cut by the default 5-minute request timeout.
  server.requestTimeout = 0;
  server.headersTimeout = 30000;
  return server;
}

if (import.meta.url === pathToFileURL(process.argv[1] || '').href) {
  const port = Number(process.env.MIA_LAN_GATEWAY_PORT || 3001);
  const upstreamPort = Number(process.env.MIA_CLIENT_PORT || 3000);
  const log = (message) => console.log(`[mia-lan-gateway] ${message}`);
  createGateway({ upstreamPort, log }).listen(port, '127.0.0.1', () => log(`listening on 127.0.0.1:${port} -> 127.0.0.1:${upstreamPort}`));
}
