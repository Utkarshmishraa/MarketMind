// T-129 same-origin routing: the browser calls these prefixes on :3000 and Next proxies them to the
// internal services, so no browser REST call goes to :8000/:8001 directly. Streams (SSE/WebSocket)
// stay direct. Prefixes must match lib/backend-transport.js. Destinations are resolved at build time.
const {execFileSync} = require('node:child_process');
const { orchestratorRewrites } = require('./lib/orchestrator-routes.cjs');
const CALVER = /^\d{4}\.\d{2}\.\d{2}-\d+$/;
function marketMindVersion() {
  if (process.env.NEXT_PUBLIC_MARKETMIND_VERSION) return process.env.NEXT_PUBLIC_MARKETMIND_VERSION;
  try {
    const tag = execFileSync('git', ['describe', '--exact-match', '--tags', 'HEAD'], {cwd: __dirname, encoding: 'utf8'}).trim();
    if (CALVER.test(tag)) return tag;
  } catch { /* an untagged checkout is a development build */ }
  return 'development';
}
const trimSlash = (url) => String(url).replace(/\/$/, '');
const ATHENA_INTERNAL_URL = trimSlash(process.env.ATHENA_INTERNAL_URL || process.env.AI_BASE_URL
  || `http://127.0.0.1:${process.env.AI_PORT || '8000'}`);
const ORCHESTRATOR_INTERNAL_URL = trimSlash(process.env.ORCHESTRATOR_INTERNAL_URL || process.env.ORCHESTRATOR_URL
  || `http://127.0.0.1:${process.env.ORCHESTRATOR_PORT || '8001'}`);
const TRACKER_INTERNAL_URL = trimSlash(process.env.TRACKER_INTERNAL_URL || process.env.TRACKER_URL
  || `http://127.0.0.1:${process.env.TRACKER_PORT || '8002'}`);

/** @type {import('next').NextConfig} */
const nextConfig = {
  env: {NEXT_PUBLIC_MARKETMIND_VERSION: marketMindVersion()},
  images: { remotePatterns: [] },   // the image optimizer never fetches remote URLs (T-231 review)
  reactStrictMode: true,
  distDir: process.env.NEXT_DIST_DIR || '.next',
  experimental: {
    // Next's default proxy timeout is 30 s; some Athena reads (news refresh, scans) take longer.
    proxyTimeout: Number(process.env.MIA_PROXY_TIMEOUT_MS || 120000),
  },
  // T-290 / FT-36: no other site may frame MIA (the Athena embed of the dashboard is same-origin).
  async headers() {
    return [{ source: '/:path*', headers: [
      { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
      { key: 'Content-Security-Policy', value: "frame-ancestors 'self'" },
    ] }];
  },
  // User, 8 Oct: /fno, /signals and /analysis never had a page; old bookmarks land on the Dashboard.
  async redirects() {
    return ['/fno', '/fno/:path*', '/signals', '/analysis'].map(source => ({ source, destination: '/dashboard', permanent: false }));
  },
  async rewrites() {
    return [
      {source: '/mia-backend/athena/:path*', destination: `${ATHENA_INTERNAL_URL}/:path*`},
      {source: '/mia-backend/orchestrator/:path*', destination: `${ORCHESTRATOR_INTERNAL_URL}/:path*`},
      {source: '/mia-backend/tracker/:path*', destination: `${TRACKER_INTERNAL_URL}/:path*`},
      // T-231: Orchestrator dashboard through this origin (/orchestrator-ui) for home Wi-Fi access.
      ...orchestratorRewrites(ORCHESTRATOR_INTERNAL_URL),
    ];
  },
  webpack: (config, { dev }) => {
    if (dev) {
      config.watchOptions = {
        ...config.watchOptions,
        poll: 1000,
        aggregateTimeout: 300,
      };
    }
    return config;
  },
};

module.exports = nextConfig;
