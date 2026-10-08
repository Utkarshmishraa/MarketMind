'use client';
import PageHeader from './ui/PageHeader';
import IconButton from './ui/IconButton';
import {INSIGHT_LAN_PATH, insightUrl, useOnThisPc} from '@/lib/lan-links';

// The original Insight UI runs on this PC only (:4173 is not open on home Wi-Fi and the LAN gateway does not proxy
// it). On a phone a frame pointing at 127.0.0.1 would load the phone's own loopback and stay blank, so it is replaced
// by a link to MIA's native Market insights page, which reads the same Insight data through this origin.
// local: null before mount (nothing PC-only is rendered), true on this PC, false elsewhere.
export function InsightView({local, url}) {
  const frame = local ? url : null;
  return (
    <main className="insight-embed-page">
      <PageHeader
        title="Market insights"
        purpose="See where traders are positioned in index options (open interest, put/call). Open interest (OI) is contracts still open; put/call ratio (PCR) compares puts with calls. Start with the index and expiry selectors."
        meta="Option chain and OI workspace · market data from Kite via MIA (original remote Insight: System links → Insight original)"
        actions={frame ? <IconButton icon="external" label="Open Insight standalone" href={frame} /> : null}
      />
      {frame && (
        <iframe
          className="insight-embed-frame"
          src={frame}
          title="Project Insight market dashboard"
          loading="lazy"
        />
      )}
      {local === false && (
        <p role="status">
          The original Insight screen opens only on the PC that runs MarketMind. On this device, use{' '}
          <a href={INSIGHT_LAN_PATH}>Market insights</a>: the same option-chain data, read through MIA.
        </p>
      )}
    </main>
  );
}

export default function InsightEmbed() {
  const local = useOnThisPc();
  return <InsightView local={local} url={local ? insightUrl(window.location) : null} />;
}
