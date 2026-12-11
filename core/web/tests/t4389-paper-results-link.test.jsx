import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {PaperResultsLink} from '../components/desk/DeskRows.jsx';

describe('Ideas links to the session paper outcomes', () => {
  it('names the option outcomes and reasons and opens the Paper page', () => {
    const html = renderToStaticMarkup(<PaperResultsLink />);
    expect(html).toContain('Paper results for ideas held to paper');
    expect(html).toContain('the day’s option outcomes and reasons');
    expect(html).toContain('href="/research?tab=paper&amp;view=day-review"');
  });
});
