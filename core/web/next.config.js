// T-129 same-origin routing: the browser calls this app's own origin and Next proxies the paths of the one route table
// (lib/front-door-routes.json, T-1575) to the internal services, so no browser call goes to a service port directly.
// Destinations are resolved at build time (lib/front-door.cjs serverBackend).
const { pageRedirects, proxyRewrites } = require('./lib/front-door.cjs');
// T-1627: a proxied read whose service is restarting answers 503 + Retry-After, not Next's hard-coded proxy 500
// (this file is loaded by the server process that runs the rewrite proxy)
require('./lib/server/backend-unavailable.cjs').installProxyUnavailable();

/** @type {import('next').NextConfig} */
const nextConfig = {
  // T-1810: no build stamp is inlined (the web image stays identical across commits that do not change it); the
  // version is the container's MARKETMIND_BUILD_SHA, read at run time by /api/shell/machine (lib/version-source.cjs)
  // T-231 review: never a remote image. T-2498: the optimizer endpoint (/_next/image) is off altogether: no page uses
  // next/image, and Next 14's optimizer carries the unauthenticated RCE / DoS advisories of npm audit 31 Oct
  // (unoptimized: Next answers /_next/image with 404).
  images: { remotePatterns: [], unoptimized: true },
  productionBrowserSourceMaps: false,
  reactStrictMode: true,
  distDir: process.env.NEXT_DIST_DIR || '.next',
  experimental: {
    // Next's default proxy timeout is 30 s; some the server reads (news refresh, scans) take longer.
    proxyTimeout: Number(process.env.MIA_PROXY_TIMEOUT_MS || 120000),
  },
  // T-290 / FT-36: no other site may frame MIA (the MIA embed of the dashboard is same-origin).
  // T-2498: no plugins, no <base> or form posts to another origin, no MIME sniffing, the tailnet address never leaves in
  // a Referer to a news site, and no camera / microphone / location (nothing uses them; the clipboard stays allowed).
  async headers() {
    return [{ source: '/:path*', headers: [
      { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
      { key: 'Content-Security-Policy', value: "frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'self'" },
      { key: 'X-Content-Type-Options', value: 'nosniff' },
      { key: 'Referrer-Policy', value: 'same-origin' },
      { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=(), payment=(), usb=()' },
    ] }];
  },
  // Old bookmarks land on their current page (lib/front-door-routes.json redirects).
  async redirects() {
    return pageRedirects();
  },
  async rewrites() {
    return proxyRewrites();   // T-1757: only the /mia-backend/<name> prefixes; no bare same-origin API rewrite
  },
  webpack: (config, { dev }) => {
    // T-1607: a named import the module does not export fails the build. Without it webpack only warns and the
    // import is undefined at run time (T-586 moved getJson out of hooks/query-core; four Desk files kept importing
    // it from there, so the TEST switch, alert cap, chart, Market context and Review reads threw silently).
    config.module = {...config.module, strictExportPresence: true};
    // T-1697: Next 14's CSS chunking (next/dist/build/webpack/plugins/css-chunking-plugin.js, production client build
    // only, no switch to turn it off) merges the CSS modules of DIFFERENT pages into one file until it is 30 KB, so every
    // page downloaded the Development board's, System's, Options' and Backtest's styles (16.5 KB gzip, live 24 Oct).
    // Without it each page loads its own CSS modules only, the same split `next dev` always uses.
    if (!dev) config.plugins = config.plugins.filter(plugin => plugin?.constructor?.name !== 'CssChunkingPlugin');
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
