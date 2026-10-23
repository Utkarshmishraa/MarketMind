// T-1141: the Kite stream (the signal engine's one WebSocket), from /api/shell/stream. Pure. T-1399: shown in the Market
// panel's status details (it folds into "Data 2 s"; "Data: stream down" when it is down).
export function wsView(stream) {
  if (stream === undefined) return {text: 'WS …', short: 'WS …', tone: 'info', title: 'Reading the Kite stream'};
  if (!stream || stream.state === 'unreadable') return {text: 'WS ?', short: 'WS ?', tone: 'action', title: `Kite stream unreadable${stream?.reason ? `: ${stream.reason}` : ''}`};
  if (stream.connected) {
    const age = Number.isFinite(stream.lastTickAgeS) ? ` · last tick ${stream.lastTickAgeS} s ago` : '';
    return {text: 'WS', short: 'WS', tone: 'ok', title: `Kite stream connected · ${stream.subscribed ?? '?'} symbols${age}`};
  }
  return {text: 'WS down', short: 'WS down', tone: 'critical', title: `Kite stream ${stream.state || 'not connected'}`};
}
