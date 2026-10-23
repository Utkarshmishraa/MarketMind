// T-1575: the web app is the ONE front door to the services (front-door-routes.json is the one route table). CommonJS so
// next.config.js can require it; middleware.js, lib/service-write-routes.js and the route handlers import it too.
const ROUTES = require('./front-door-routes.json');

const SERVICES = ROUTES.services;
const PROXIES = ROUTES.proxies;
const HANDLERS = ROUTES.handlers;
const DESK_FRAME = ROUTES.desk_frame;
const REDIRECTS = ROUTES.redirects;
const SERVER_API = ROUTES.server_api;
const escape = (text) => String(text).replace(/[.*+?^${}()|[\]\\/]/g, '\\$&');

/** The internal origin of one service for server-side code (route handlers, rewrites): its URL setting, else loopback
 * on its port (the e2e builds set the port settings to a dead port). Refuses non-http URLs and URLs with credentials. */
function serverBackend(name, env = process.env) {
  const service = SERVICES[name];
  if (!service) throw new Error(`Unknown MarketMind backend: ${name}`);
  const configured = service.url_env.map((key) => env[key]).find((value) => String(value || '').trim());
  const raw = configured || `http://127.0.0.1:${env[service.port_env] || service.port}`;
  let parsed;
  try {
    parsed = new URL(String(raw).trim());
  } catch {
    throw new Error(`Invalid internal URL for ${name}`);
  }
  if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) {
    throw new Error(`Invalid internal URL for ${name}`);
  }
  return parsed.origin;
}

/** next.config.js rewrites of the three proxy prefixes (destinations resolved at build time). */
function proxyRewrites(env = process.env) {
  return PROXIES.map(({prefix, service}) => ({source: `${prefix}/:path*`, destination: `${serverBackend(service, env)}/:path*`}));
}

/** next.config.js redirects (old bookmarks). */
function pageRedirects() {
  return REDIRECTS.flatMap(({sources, destination}) => sources.map((source) => ({source, destination, permanent: false})));
}

/** The proxy prefix of one service: the browser's base URL for it. */
function proxyPrefix(name) {
  const proxy = PROXIES.find((p) => p.service === name);
  if (!proxy) throw new Error(`No proxy prefix for MarketMind backend: ${name}`);
  return proxy.prefix;
}

/** A browser /api/<domain>[/<rest>] call -> the server's /<domain, or its rename>[/<rest>] (server_api), else null. */
const SERVER_API_PATH = new RegExp(`^/api/(${[...SERVER_API.domains, ...Object.keys(SERVER_API.renamed)].map(escape).join('|')})(?=/|\\?|$)`);
function serverApiPath(input) {
  const match = SERVER_API_PATH.exec(String(input || ''));
  if (!match) return null;
  return `/${SERVER_API.renamed[match[1]] || match[1]}${String(input).slice(match[0].length)}`;
}

/** /mia-backend/<name>[/<rest>] -> [name, rest] for a proxy prefix, else null. */
const PROXY_PATH = new RegExp(`^(?:${PROXIES.map((p) => escape(p.prefix)).join('|')})(?:/|$)`);
function proxyTarget(pathname) {
  const path = String(pathname || '');
  for (const {prefix, service} of PROXIES) {
    if (path === prefix || path.startsWith(`${prefix}/`)) return [service, path.slice(prefix.length + 1)];
  }
  return null;
}

/** The framed Desk's paths (retire with T-1574): its page, its absolute API prefixes and its root files. */
const DESK_PAGE_PATH = new RegExp(`^${escape(DESK_FRAME.page)}(?:/|$)`);
const DESK_API_PATH = new RegExp(`^(?:${DESK_FRAME.api_prefixes.map(escape).join('|')})(?:/|$)`);
const DESK_ROOT_FILE = new RegExp(`^/(?:${DESK_FRAME.root_files.map(escape).join('|')})$`);

/** Every proxied path: middleware.js rewrites its Origin to the backend's loopback origin and drops a browser token. */
function isProxiedPath(pathname) {
  const path = String(pathname || '');
  return PROXY_PATH.test(path) || DESK_PAGE_PATH.test(path) || DESK_API_PATH.test(path) || DESK_ROOT_FILE.test(path);
}

module.exports = {
  ROUTES, SERVICES, PROXIES, HANDLERS, DESK_FRAME, REDIRECTS, SERVER_API,
  serverBackend, proxyPrefix, serverApiPath, proxyRewrites, pageRedirects, proxyTarget, isProxiedPath, DESK_PAGE_PATH, DESK_API_PATH,
};
