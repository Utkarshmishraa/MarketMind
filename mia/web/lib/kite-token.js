// Kite Connect: "The access token ... expires at 6 AM on the next day" (https://kite.trade/docs/connect/v3/user/, read
// 8 Oct 2026). A broker fact, not an exchange timing, so it is not in session_schedule.yaml. T-1655: its own module, so the
// shell (status strip, tour) reads it without shipping the System checks model (components/session/model.js) on every page.
export const KITE_TOKEN = Object.freeze({expiresAt: '06:00', source: 'kite.trade/docs/connect/v3/user/ (read 8 Oct 2026)'});
