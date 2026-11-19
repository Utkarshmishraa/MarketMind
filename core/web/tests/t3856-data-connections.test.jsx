// T-3856 (found 17 Nov 2026 in session): System › Health "Data collection" showed the live stream and the raw capture
// with no Kite account, so the owner could not see which key runs the stream and each capture connection. The service
// now serves one row per connection with its account (core/ideas/data_collection.py connection_rows); the card draws
// them in the service's words. Fails on the old code: no connectionLines, no connection rows on the card.
// Fixture view; behaviour only (no pixels).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {connectionLines, dataCollectionCard} from '../components/system/data-collection.js';
import DataCollectionBody, {DataCollectionDetail} from '../components/system/DataCollection.jsx';

const ROWS = [
  {key: 'connection-0', label: 'Live stream', value: 'Account B (main) · connected', level: 'info',
    text: "Live stream (the collector engine's own Kite connection): on Account B (main), connected, 3,000 instruments subscribed."},
  {key: 'connection-3', label: 'Capture connection 3', value: 'Account A · stopped reconnecting', level: 'watch',
    text: 'Capture connection 3: on Account A, stopped reconnecting, 0 instruments subscribed.'}];
const VIEW = {schema: 'mm.data_collection.v1', computed_at: '2026-11-17T05:43:00+00:00', phase: 'session', phase_text: 'Market open: live counts',
  level: 'ok', headline: 'Every dataset holds the last 20 sessions and is collecting now', window: {sessions: 20, from: '2026-10-20', to: '2026-11-17'},
  datasets: [], ticks: null, backfill: null,
  raw_capture: {label: 'Raw market capture', word: 'Capturing', tone: 'ok', text: 'updates flowing', coverage_rows: [], connection_rows: ROWS}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

describe('T-3856 the Data collection card names the Kite account of each connection', () => {
  it('one line per connection, the service words kept, an unknown level is watch', () => {
    expect(connectionLines(VIEW.raw_capture).map(r => [r.key, r.label, r.value, r.level])).toEqual([
      ['connection-0', 'Live stream', 'Account B (main) · connected', 'info'],
      ['connection-3', 'Capture connection 3', 'Account A · stopped reconnecting', 'watch']]);
    expect(connectionLines({connection_rows: [{...ROWS[0], level: 'odd'}, {key: 'x'}]}).map(r => r.level)).toEqual(['watch']);
    expect(connectionLines(null)).toEqual([]);
  });

  it('in session the face and the drawer say which account each connection runs on', () => {
    const card = dataCollectionCard(VIEW);
    const face = renderToStaticMarkup(<DataCollectionBody card={card} offMarket={false} />);
    expect(face).toContain('data-testid="data-connection-0"');
    expect(text(face)).toContain('Live stream');
    expect(text(face)).toContain('Account B (main) · connected');
    expect(text(face)).toContain('Account A · stopped reconnecting');
    const drawer = text(renderToStaticMarkup(<DataCollectionDetail card={card} />));
    expect(drawer).toContain('Live stream (the collector engine\'s own Kite connection): on Account B (main), connected');
    expect(drawer).toContain('Capture connection 3: on Account A, stopped reconnecting');
  });

  it('off-market they fold into the live capture details with the other live rows', () => {
    const html = renderToStaticMarkup(<DataCollectionBody card={dataCollectionCard(VIEW)} offMarket />);
    expect(html).toContain('data-testid="data-collection-live"');
    expect(text(html)).toContain('Live capture details 2 lines');
  });
});
