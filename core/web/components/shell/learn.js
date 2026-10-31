// The app's Learn mode switch (header ? menu): one stored preference read by the shell, the Desk, Trades and Backtest.
// T-2524: its own file, so the shell no longer loads the strip's teaching texts (./teaching.js, loaded with the details
// and the tour) on every page just for this switch.
import {createLearnPreference} from '../ui/learn-preference';

export const LEARN_KEY = 'mia.shell.learn';
export const {readLearn, writeLearn} = createLearnPreference(LEARN_KEY);
