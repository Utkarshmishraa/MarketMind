// T-1398: the generated layout tokens (mia/config/ui) and the shared layout components' one stylesheet, before the
// legacy globals (which keep their own names until each page moves to the template)
import './ui-tokens.css';
import '@/lib/ui-core/ui.css';
import './globals.css';
import Shell from '@/components/shell/Shell';
import QueryProvider from '@/components/QueryProvider';
import {MARKETMIND_VERSION} from '@/lib/version';

// T-1507: the build stamp is always in the page head (meta marketmind-build). The header shows it only inside the ?
// menu, which is drawn when opened, so the post-deploy smoke could not find it and rolled back a good deploy (23 Oct).
export const metadata = {
  title: 'MarketMind',
  description: 'Interview-grade market dashboard with clear explainability.',
  other: {'marketmind-build': MARKETMIND_VERSION},
};

// T-803 RECURRING: a click or key made before React hydrates reached no listener (they are added in effects), so the
// shell never unlocked its audio or told the framed Desk. This inline head script runs before any bundle and keeps the
// first pointer/key gesture (capture phase, once) as window.__mmGesture = {type, target}; the effects read it on mount.
// navigator.userActivation is not used: the test browser reports it true from the start. CSP allows it (next.config.js
// sends only frame-ancestors).
const EARLY_GESTURE_SCRIPT = "(function(){var t=['pointerdown','keydown'];function f(e){if(!window.__mmGesture)"
  + "window.__mmGesture={type:e.type,target:e.target};t.forEach(function(x){document.removeEventListener(x,f,true);});}"
  + "t.forEach(function(x){document.addEventListener(x,f,true);});})();";

export default function RootLayout({ children }) {
  return (
    <html lang="en" data-density="comfort">
      <head>
        <script dangerouslySetInnerHTML={{ __html: EARLY_GESTURE_SCRIPT }} />
      </head>
      <body>
        <QueryProvider>
          <Shell>{children}</Shell>
        </QueryProvider>
      </body>
    </html>
  );
}
