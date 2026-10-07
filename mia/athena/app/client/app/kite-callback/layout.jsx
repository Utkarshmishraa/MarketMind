// T-397 must-fix 2: until the callback page strips the request token from the address, the browser could send the
// full URL as the Referer of the page's own script and data requests. No referrer is sent from this page at all.
export const metadata = { title: 'Kite login', referrer: 'no-referrer', robots: { index: false, follow: false } };

export default function KiteCallbackLayout({ children }) {
  return children;
}
