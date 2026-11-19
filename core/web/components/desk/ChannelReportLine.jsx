'use client';
// T-4238: Research's one line about the studied channel's day (counts, the day's hit counts, how many ideas were still takeable at the
// post), from the watch's report row (written after the close). Owner only: draws nothing when there is no row, when the watch is off,
// or when this viewer may not read it. Information only.
import {useChannelReport} from '@/hooks/useChannelIdeas';
import {reportLine} from './channel-ideas-model';

export default function ChannelReportLine({day = null}) {
  const read = useChannelReport(day);
  const line = reportLine(read.data?.report);
  return line ? <p className="ui-state" data-testid="channel-report-line">{line}</p> : null;
}
