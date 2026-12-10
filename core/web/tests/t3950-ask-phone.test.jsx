// T-3950 (phone: the floating "?" button covered row text on News, Research and AI): a button floating over a phone's
// page always covers something, so a phone draws none and Ask opens from the header's ? menu.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {renderWithQuery} from './support/render-query';
import HelpMenuBody from '../components/shell/HelpMenuBody';
import {restText} from '../components/desk/case/AiNote';

describe('T-3950 Ask on a phone', () => {
  it('the header menu offers Ask MarketMind', () => {
    const html = renderWithQuery(<HelpMenuBody pick={(fn) => fn} version="v1" />);
    expect(html).toContain('Ask MarketMind');
  });
  it('the phone query draws no floating button', () => {
    const css = fs.readFileSync(path.join(__dirname, '..', 'components', 'ask', 'AskMarketMind.module.css'), 'utf8');
    expect(css.slice(css.indexOf('@media (max-width: 599px)'))).toMatch(/\.fab\s*\{\s*display: none/);
  });
});

describe('T-4171 the expanded AI note', () => {
  it('does not print the face sentence again', () => {
    expect(restText('Why it fired: A breakdown fired.\nWhat to check: The stop.')).toBe('What to check: The stop.');
  });
});
