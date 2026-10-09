const {chromium} = require(process.env.PLAYWRIGHT_MODULE);
(async () => {
  const out = process.env.OUT, tag = process.env.TAG || 'before';
  const b = await chromium.launch();
  const p = await b.newPage({viewport: {width: 1366, height: 768}});
  const pages = [['personal-v2', 'http://127.0.0.1:3000/personal-trades?pt=v2'], ['personal-v1', 'http://127.0.0.1:3000/personal-trades'], ['desk', process.env.DESK || 'http://127.0.0.1:8090/?desk=v2']];
  for (const [n, u] of pages) {
    try { await p.goto(u, {waitUntil: 'networkidle', timeout: 30000}); } catch (e) { console.log(n, e.message.slice(0, 80)); }
    await p.waitForTimeout(1500);
    const fs = await p.evaluate(() => { const c = {}; document.querySelectorAll('body *').forEach(e => { if (!e.offsetParent || !e.childNodes.length || ![...e.childNodes].some(t => t.nodeType === 3 && t.textContent.trim())) return; const f = getComputedStyle(e).fontSize; c[f] = (c[f] || 0) + 1; }); return {body: getComputedStyle(document.body).fontSize, hist: c}; });
    console.log(n, JSON.stringify(fs));
    await p.screenshot({path: `${out}/${tag}-${n}-1366.png`});
  }
  await b.close();
})();
