// T-129 same-origin routing: the browser calls this app's own origin and Next proxies the paths of the one route table
// (lib/front-door-routes.json, T-1575) to the internal services, so no browser call goes to a service port directly.
// Destinations are resolved at build time (lib/front-door.cjs serverBackend).
const { orchestratorRewrites } = require('./lib/orchestrator-routes.cjs');
const { pageRedirects, proxyRewrites, serverBackend } = require('./lib/front-door.cjs');
const {marketMindVersion} = require('./lib/version-source.cjs');

/** @type {import('next').NextConfig} */
const nextConfig = {
  env: {NEXT_PUBLIC_MARKETMIND_VERSION: marketMindVersion()},
  images: { remotePatterns: [] },   // the image optimizer never fetches remote URLs (T-231 review)
  productionBrowserSourceMaps: false,
  reactStrictMode: true,
  distDir: process.env.NEXT_DIST_DIR || '.next',
  experimental: {
    // Next's default proxy timeout is 30 s; some the server reads (news refresh, scans) take longer.
    proxyTimeout: Number(process.env.MIA_PROXY_TIMEOUT_MS || 120000),
  },
  // T-290 / FT-36: no other site may frame MIA (the MIA embed of the dashboard is same-origin).
  async headers() {
    return [{ source: '/:path*', headers: [
      { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
      { key: 'Content-Security-Policy', value: "frame-ancestors 'self'" },
    ] }];
  },
  // Old bookmarks land on their current page (lib/front-door-routes.json redirects).
  async redirects() {
    return pageRedirects();
  },
  async rewrites() {
    return [
      ...proxyRewrites(),
      // the same-origin API prefixes (T-1645: the framed Desk's page and files are gone)
      ...orchestratorRewrites(serverBackend('orchestrator')),
    ];
  },
  webpack: (config, { dev }) => {
    // T-1607: a named import the module does not export fails the build. Without it webpack only warns and the
    // import is undefined at run time (T-586 moved getJson out of hooks/query-core; four Desk files kept importing
    // it from there, so the TEST switch, alert cap, chart, Market context and Review reads threw silently).
    config.module = {...config.module, strictExportPresence: true};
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
