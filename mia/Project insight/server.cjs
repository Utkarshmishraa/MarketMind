const http = require('node:http');
const net = require('node:net');
const fs = require('node:fs');
const path = require('node:path');

const root = __dirname;
const port = Number(process.env.PORT || 4173);
// T-143: market data comes from MIA's Kite-backed Insight data service, proxied same-origin.
// Only GET/HEAD are forwarded (no credential or write endpoints). Reference copy: mia/insight-reference.
const dataUrl = new URL(process.env.INSIGHT_DATA_URL || 'http://127.0.0.1:8004');

function proxy(request, response) {
  const upstream = http.request({
    host: dataUrl.hostname, port: dataUrl.port, method: request.method, path: request.url,
    headers: { accept: request.headers.accept || 'application/json' }, timeout: 60000,
  }, (res) => {
    response.writeHead(res.statusCode || 502, {
      'Content-Type': res.headers['content-type'] || 'application/json',
      'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
    });
    res.pipe(response);
  });
  upstream.on('timeout', () => upstream.destroy(new Error('timeout')));
  upstream.on('error', () => {
    if (!response.headersSent) response.writeHead(502, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({ detail: 'Insight data service (:8004) is not reachable', provider: 'KITE' }));
  });
  upstream.end();
}
const contentTypes = {
  '.css': 'text/css; charset=utf-8',
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
};

const server = http.createServer((request, response) => {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.writeHead(405, { Allow: 'GET, HEAD' }).end();
    return;
  }

  let pathname;
  try {
    pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
  } catch {
    response.writeHead(400).end('Invalid request path');
    return;
  }

  if (pathname.startsWith('/api/')) {
    proxy(request, response);
    return;
  }

  const relativePath = pathname === '/' ? 'index.html' : pathname.replace(/^\/+/, '');
  const filePath = path.resolve(root, relativePath);
  if (!filePath.startsWith(`${root}${path.sep}`) && filePath !== path.join(root, 'index.html')) {
    response.writeHead(403).end('Forbidden');
    return;
  }

  fs.stat(filePath, (error, stats) => {
    if (error || !stats.isFile()) {
      response.writeHead(404).end('Not found');
      return;
    }
    response.writeHead(200, {
      'Content-Length': stats.size,
      'Content-Type': contentTypes[path.extname(filePath).toLowerCase()] || 'application/octet-stream',
      'X-Content-Type-Options': 'nosniff',
    });
    if (request.method === 'HEAD') {
      response.end();
      return;
    }
    fs.createReadStream(filePath).pipe(response);
  });
});

// Live heartbeat WebSocket: tunnel the upgrade for /ws/live to the data service unchanged.
server.on('upgrade', (request, socket, head) => {
  if (!request.url.startsWith('/ws/')) {
    socket.destroy();
    return;
  }
  const upstream = net.connect(Number(dataUrl.port), dataUrl.hostname, () => {
    const headers = Object.entries(request.headers).map(([k, v]) => `${k}: ${v}`).join('\r\n');
    upstream.write(`GET ${request.url} HTTP/1.1\r\n${headers}\r\n\r\n`);
    if (head && head.length) upstream.write(head);
    upstream.pipe(socket);
    socket.pipe(upstream);
  });
  upstream.on('error', () => socket.destroy());
  socket.on('error', () => upstream.destroy());
});

server.listen(port, '127.0.0.1', () => {
  console.log(`Project Insight (Kite data via ${dataUrl.origin}) available at http://127.0.0.1:${port}`);
});
