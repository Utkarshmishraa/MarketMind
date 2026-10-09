// T-480 (UD-6): add MIA to a phone's home screen. A manifest only: no service worker, nothing cached offline, so a
// home-screen launch always loads live data (or the login page) from this PC.
export default function manifest() {
  return {
    name: 'MarketMind',
    short_name: 'MarketMind',
    description: 'Decision support: market data, the Orchestrator desk and your trades. Never places orders.',
    start_url: '/',
    display: 'standalone',
    background_color: '#0b0f14',
    theme_color: '#0b0f14',
    icons: [{ src: '/icon.svg', sizes: 'any', type: 'image/svg+xml' }],
  };
}
