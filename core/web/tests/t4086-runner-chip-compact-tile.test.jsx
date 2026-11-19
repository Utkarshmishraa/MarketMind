// T-4086 (4): a strong runner kept on the watchlist shows as a chip on the compact Home pick tile too (it was only in the long
// form and the reasons), with the service's words (ideas/tomorrow_watchlist_read.plain_runner) as its tooltip. A pick that is
// not a runner draws no chip. Fails on the old code: the tile had no runner chip. Mocked pick bodies; behaviour, not pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import PickRow from '../components/dashboard/PickRow';
import {pickRow} from '../lib/tomorrow-watchlist';

const FLAG = "Strong runner: down 8.0% today, top 5% of the day's moves; kept although outside the top 12";
const pick = runner => ({symbol: 'RUNNER', close: 100, previous_close: 92, plain: {direction: 'Down', runner, why: 'Opened lower.', also: []}});

describe('T-4086 the strong-runner chip on the compact tile', () => {
  it('a runner carries its chip with the service words; any other pick none', () => {
    const rows = [pickRow(pick(FLAG)), pickRow(pick(''))];
    expect(rows.map(r => r.runner)).toEqual([FLAG, '']);
    const [withChip, without] = rows.map(row => render(<ul><PickRow row={row} /></ul>).replace(/&#x27;/g, "'"));
    expect(withChip).toContain('data-testid="pick-runner"');
    expect(withChip).toContain(`title="${FLAG}"`);
    expect(withChip).toContain('Strong runner</span>');
    expect(without).not.toContain('pick-runner');
  });
});
