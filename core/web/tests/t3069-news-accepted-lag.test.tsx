// @vitest-environment node
// T-3069 (owner decision 6 Nov 2026 on T-2776: accept the 45-70 min capture lag, and label it): a story opened in full
// says how late stories usually reach the screen, next to when this one was captured. Fixture story (SIMULATED).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {DrawerProvider} from '../components/ui/Drawer';
import {ACCEPTED_LAG, mapStory} from '../components/ai/news/model';
import {StoryFull} from '../components/ai/news/NewsBoard';

const NOW = Date.parse('2026-11-06T11:20:00Z');

describe('T-3069 the accepted news lag stays visible', () => {
  it('names the measured median delay in plain words', () => {
    expect(ACCEPTED_LAG).toMatch(/45-70 min after they are published/);
    expect(ACCEPTED_LAG).toMatch(/accepted/);
  });
  it('a story opened in full shows the lag beside its own capture time', () => {
    const story = mapStory({id: 'a', title: 'Story a', url: 'https://x.test/a', publishedAt: '2026-11-06T08:00:00Z',
      ingestedAt: '2026-11-06T08:50:00Z', tickers: [], region: 'IN'} as any, NOW);
    const html = renderToStaticMarkup(<DrawerProvider><StoryFull story={story} /></DrawerProvider>);
    expect(html).toContain('50 min after it was published.');
    expect(html).toContain('data-testid="news-lag-note"');
    expect(html).toContain('45-70 min');
  });
});
