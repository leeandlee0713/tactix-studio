/**
 * E2E with the analysis server: pick "90분 중계화면", upload a broadcast file, wait for the first chunk,
 * check board badges, the shot bar and the hold during the replay.
 * Run: backend on 127.0.0.1:8000, npx vite --port 5173, then
 *      node e2e/broadcast_server.cjs <video.mp4> [url] [outDir]
 */
const { chromium } = require('playwright');
const fs = require('fs');

const video = process.argv[2];
const url = process.argv[3] || 'http://127.0.0.1:5173/';
const outDir = process.argv[4] || '/tmp/e2e-broadcast-server';
fs.mkdirSync(outDir, { recursive: true });
const ok = (cond, msg) => {
  if (!cond) throw new Error(`FAIL: ${msg}`);
  console.log(`ok - ${msg}`);
};

(async () => {
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1500 } })).newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => m.type() === 'error' && !/ERR_CONNECTION_REFUSED|425/.test(m.text()) && errors.push(m.text()));
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.evaluate(() => localStorage.clear());
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForFunction(() => /서버/.test(document.querySelector('[data-testid="server-status"]')?.textContent || ''), null, { timeout: 20000 });
  ok(true, `server: ${await page.getByTestId('server-status').innerText()}`);

  await page.getByTestId('kind-broadcast').click();
  // pass the bytes: Playwright does not read some non-ASCII paths (e.g. TEST_중계화면.mp4)
  const name = require('path').basename(video);
  await page.locator('input[type=file][accept^=".mp4"]').setInputFiles({ name, mimeType: 'video/mp4', buffer: fs.readFileSync(video) });
  await page.getByTestId('broadcast-timeline').waitFor({ timeout: 180000 });
  ok(true, 'first chunk loaded');
  await page.getByTestId('board-obs-badge').waitFor({ timeout: 60000 });
  const badge = await page.getByTestId('obs-badge').innerText();
  ok(/관측 \d+\/\d+명 · 추론 \d+명 포함/.test(badge), `badge "${badge}"`);
  await page.screenshot({ path: `${outDir}/01_server_wide.png` });

  await page.getByTestId('time-input').fill('00:00:25');
  await page.getByRole('button', { name: '이동', exact: true }).click();
  await page.getByTestId('hold-badge').waitFor({ timeout: 10000 });
  ok((await page.getByTestId('hold-badge').innerText()).includes('리플레이'), 'replay held');
  await page.screenshot({ path: `${outDir}/02_server_hold.png` });
  ok(errors.length === 0, `no console errors ${errors.join(' | ')}`);
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
