// T-1141: the Kite stream (the signal engine's one WebSocket), from /api/shell/stream. Pure. T-1399: shown in the Market
// panel's status details (it folds into "Data 2 s"; "No feed" when it is down). T-2523: `rest` = why capture rests (the
// board's header.data capture RESTING, read by the shell already): the stream is then not read, it rests.
export function wsView(stream, rest = null) {
  if (rest) return {text: 'WS resting', short: 'WS resting', tone: 'info', title: `Kite stream resting: ${rest}`};
  if (stream === undefined) return {text: 'WS …', short: 'WS …', tone: 'info', title: 'Reading the Kite stream'};
  if (!stream || stream.state === 'unreadable') return {text: 'WS ?', short: 'WS ?', tone: 'action', title: `Kite stream unreadable${stream?.reason ? `: ${stream.reason}` : ''}`};
  if (stream.connected) {
    const age = Number.isFinite(stream.lastTickAgeS) ? ` · last tick ${stream.lastTickAgeS} s ago` : '';
    // T-2669: a connected stream whose engine is not READY says why (2 Nov: DEGRADED all afternoon, reason unseen)
    const why = stream.engineReason ? ` · engine ${String(stream.engine || '').toLowerCase()}: ${stream.engineReason}` : '';
    return {text: 'WS', short: 'WS', tone: 'ok', title: `Kite stream connected · ${stream.subscribed ?? '?'} symbols${age}${why}`};
  }
  return {text: 'WS down', short: 'WS down', tone: 'critical', title: `Kite stream ${stream.state || 'not connected'}`};
}
