/** @vitest-environment node */
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {afterEach, describe, expect, it, vi} from 'vitest';
import Popover from '../components/ui/Popover';

describe('shared Popover server rendering', () => {
  afterEach(() => vi.restoreAllMocks());

  it('renders its closed trigger without the useLayoutEffect SSR warning', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const html = renderToStaticMarkup(createElement(Popover, {label: 'Why this figure?', trigger: 'ⓘ'}, 'Explanation'));
    expect(html).toContain('Why this figure?');
    expect(error.mock.calls.flat().join(' ')).not.toMatch(/useLayoutEffect does nothing on the server/);
  });
});
