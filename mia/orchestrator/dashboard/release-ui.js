(() => {
  const panel = document.createElement('section');
  panel.className = 'card';
  panel.id = 'release-readiness';
  panel.style.cssText = 'margin:12px;padding:16px;font-size:16px;line-height:1.6';
  const heading = document.createElement('h2'); heading.textContent = 'Session testing & alert release';
  const status = document.createElement('div'); status.textContent = 'Checking release gates…';
  const observation = document.createElement('p');
  const gates = document.createElement('ul');
  const note = document.createElement('p');
  panel.append(heading, observation, status, gates, note);
  document.getElementById('app').prepend(panel);
  async function refresh() {
    try {
      // the shared conditional GET (desk-poll.js; in the web shell's frame one read per browser per minute)
      const data = await window.MIA_DESK_POLL.getJson('/api/orchestrator/release', {maxAgeMs: 48000});
      observation.textContent = `${data.mode} observation: ${data.observation?.status || 'UNVERIFIED'} · ${data.observation?.detail || 'Check market data before session testing.'}`;
      status.textContent = `Alert release: ${data.status} · ${data.sample.market_session}`;
      gates.replaceChildren(...data.gates.map(gate => {
        const item = document.createElement('li');
        item.textContent = `${gate.passed ? '✓' : 'Blocked:'} ${gate.code.replaceAll('_', ' ')} — ${gate.detail}`;
        return item;
      }));
      note.textContent = `${data.warning} Simulated UI samples are disabled.`;
    } catch {
      observation.textContent = 'Observation status: UNVERIFIED — readiness could not be refreshed.';
      gates.replaceChildren();
      status.textContent = 'Release status unavailable';
    }
  }
  // T-438 (03 V12): readiness changes slowly; every 60 s and never while the tab is hidden.
  refresh(); setInterval(() => { if (!document.hidden) refresh(); }, 60000);
})();
