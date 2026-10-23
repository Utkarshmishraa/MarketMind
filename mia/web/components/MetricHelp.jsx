'use client';
import Popover from './ui/Popover';

// The page's "?" explanation on the shared popover (Esc, a click outside, focus back to the "?", above the cards).
export default function MetricHelp({ meaning, owner, action }) {
  return <span className="metric-help"><Popover label="Explain this information" trigger="?" panelClassName="metric-help-popover" align="end" width={380}>
    {close => <><strong>What it means for you</strong><span>{meaning}</span><strong>Where it comes from</strong><span>{owner}</span>{action ? <span>{action}</span> : null}<button type="button" onClick={close}>Close</button></>}
  </Popover></span>;
}
