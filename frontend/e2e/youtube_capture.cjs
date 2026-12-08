// E2E: YouTube link analysis without a server (tab capture), with a local clip standing in for the
// YouTube player (window.__TACTIX_YT_MOCK__). Usage: build to DIR, copy a football clip to DIR/mock.webm,
// serve DIR on http://127.0.0.1:4175, then: node e2e/youtube_capture.cjs
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch({ args: ['--auto-accept-this-tab-capture', '--use-fake-ui-for-media-stream', '--auto-select-desktop-capture-source=TactiX'] });
  const ctx = await b.newContext({ viewport: { width: 1400, height: 900 } });
  await ctx.addInitScript(() => { window.__TACTIX_YT_MOCK__ = '/mock.webm'; });
  const p = await ctx.newPage(); const errs = [];
  p.on('pageerror', e => errs.push(String(e))); p.on('console', m => { if (m.type() === 'error' && !/ERR_CONNECTION_REFUSED/.test(m.text())) errs.push(m.text()); });
  await p.goto('http://127.0.0.1:4175/'); await p.waitForTimeout(3000);
  await p.fill('[aria-label="유튜브 링크"]', 'https://youtu.be/dQw4w9WgXcQ');
  await p.fill('[aria-label="시작 초"]', '2'); await p.fill('[aria-label="끝 초"]', '22');
  await p.click('text=이 구간 분석');
  await p.waitForSelector('[data-testid=yt-capture-start]:not([disabled])', { timeout: 15000 });
  await p.screenshot({ path: '/tmp/yt_modal.png' });
  await p.click('[data-testid=yt-capture-start]');
  await p.waitForTimeout(4000); await p.screenshot({ path: '/tmp/yt_running.png' });
  const t0 = Date.now();
  await p.waitForSelector('text=색상 1', { timeout: 120000 }).catch(() => {});
  console.log('finished after', Math.round((Date.now() - t0) / 1000), 's; modal still open:', await p.locator('[aria-label="유튜브 구간 분석"]').count());
  const err = await p.locator('[aria-label="유튜브 구간 분석"] .text-\\[\\#ff8a8e\\]').allTextContents().catch(() => []);
  console.log('modal errors', err);
  if (await p.locator('text=색상 1').count()) await p.click('text=색상 1');
  await p.waitForTimeout(1500);
  // play the recorded clip a bit
  await p.click('button[aria-label="재생"]').catch(() => {});
  await p.waitForTimeout(2500);
  const vs = await p.evaluate(() => { const v = document.querySelector('video'); return v ? { src: v.src.slice(0, 10), t: v.currentTime, d: v.duration, w: v.videoWidth, rate: v.playbackRate } : null; });
  console.log('video', JSON.stringify(vs));
  console.log('status:', (await p.locator('[role=status]').first().textContent().catch(() => '')).trim());
  await p.screenshot({ path: '/tmp/yt_done.png' });
  console.log('errors', errs);
  await b.close();
})();
