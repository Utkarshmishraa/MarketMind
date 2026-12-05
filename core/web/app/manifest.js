// T-480 (UD-6): add core to a phone's home screen. A manifest only: no service worker, nothing cached offline, so a
// home-screen launch always loads live data (or the login page) from this PC.
export default function manifest() {
  return {
    name: 'MarketMind',
    short_name: 'MarketMind',
    description: 'Decision support: market data, the ideas service desk and your trades. Never places orders.',
    start_url: '/',
    display: 'standalone',
    background_color: '#0b0f14',
    theme_color: '#0b0f14',
    // T-803 RECURRING (20 Oct): Chrome installs a web app only with 192px and 512px icons (web.dev install-criteria,
    // updated 2024-09-19), and an installed app may play sound without a click on every page load ("installed the PWA
    // on desktop", developer.chrome.com/blog/autoplay). So the desk's alert sounds need no 'Enable sound' per visit there.
    icons: [
      { src: '/icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/icon-512.png', sizes: '512x512', type: 'image/png' },
      { src: '/icon.svg', sizes: 'any', type: 'image/svg+xml' },
    ],
  };
}
