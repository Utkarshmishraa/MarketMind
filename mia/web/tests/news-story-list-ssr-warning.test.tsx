// @vitest-environment node
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToString} from 'react-dom/server';
import {DrawerProvider} from '../components/ui/Drawer';
import {StoryList} from '../components/ai/news/NewsBoard';

describe('News story list server rendering', () => {
  afterEach(() => vi.restoreAllMocks());

  it('does not emit React layout-effect warnings', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const story = {key: 'one', title: 'Fixture headline', url: '', published: '11:41 IST', publishedTitle: 'Thu 8 Oct 2026, 11:41 IST',
      publishedAt: '2026-10-08T11:41:00+05:30', attribution: 'Fixture source', region: 'IN', outlet: 'Fixture', symbols: [], summary: 'Fixture summary', context: []};
    renderToString(<DrawerProvider><StoryList id="stories" title="Stories" stories={[{story, pinned: false}]} detail={<p>Full story</p>} /></DrawerProvider>);
    expect(error.mock.calls.flat().join(' ')).not.toContain('useLayoutEffect does nothing on the server');
  });
});
