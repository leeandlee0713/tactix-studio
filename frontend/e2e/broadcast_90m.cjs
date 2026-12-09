/**
 * E2E on the 90-minute broadcast sample (no server): chunks, field of view, observed vs inferred markers,
 * shot timeline, skip toggle, HH:MM:SS jump, hold badge in a replay and the observation badge.
 * Run: npx vite --port 5173 &  then  node e2e/broadcast_90m.cjs [url] [outDir]
 */
const { chromium } = require('playwright');
const fs = require('fs');

const url = process.argv[2] || 'http://127.0.0.1:5173/';
const outDir = process.argv[3] || '/tmp/e2e-broadcast';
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
  page.on('console', (m) => m.type() === 'error' && !/ERR_CONNECTION_REFUSED/.test(m.text()) && errors.push(m.text()));
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.evaluate(() => localStorage.clear());
  await page.reload({ waitUntil: 'networkidle' });

  await page.getByLabel('샘플 불러오기').selectOption('broadcast');
  await page.getByTestId('broadcast-timeline').waitFor();
  ok(await page.getByTestId('segment-bar').isVisible(), 'shot segment bar');
  ok((await page.getByTestId('broadcast-clock').innerText()).includes('01:35:00'), 'duration 01:35:00');

  // jump to 00:20:00 by typing
  await page.getByTestId('time-input').fill('00:20:00');
  await page.getByRole('button', { name: '이동', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('[data-testid="broadcast-clock"]')?.textContent?.startsWith('00:20:00'));
  await page.getByTestId('board-obs-badge').waitFor({ timeout: 15000 });
  const badge = await page.getByTestId('obs-badge').innerText();
  ok(/관측 \d+\/22명 · 추론 \d+명 포함/.test(badge), `metrics badge "${badge}"`);
  const inferredN = Number(/추론 (\d+)명/.exec(badge)[1]);
  ok(inferredN > 0, 'some players are inferred off screen');
  await page.screenshot({ path: `${outDir}/01_wide.png` });

  // inferred toggle off -> the board badge still counts them but markers hide (check the toggle state)
  await page.getByTestId('toggle-inferred').click();
  ok((await page.getByTestId('toggle-inferred').innerText()).includes('OFF'), 'inferred toggle OFF');
  await page.screenshot({ path: `${outDir}/02_inferred_off.png` });
  await page.getByTestId('toggle-inferred').click();

  // goal at 23:05 -> close-up then replay: the board holds
  await page.getByTestId('time-input').fill('00:23:20');
  await page.getByRole('button', { name: '이동', exact: true }).click();
  await page.getByTestId('hold-badge').waitFor({ timeout: 15000 });
  ok((await page.getByTestId('hold-badge').innerText()).includes('직전 전술 위치 유지'), 'hold badge in close-up / replay');
  await page.screenshot({ path: `${outDir}/03_hold.png` });

  // skip toggle: play from inside the replay, playback jumps to the next wide shot
  await page.getByTestId('toggle-skip').click();
  await page.getByRole('button', { name: '재생' }).first().click();
  await page.waitForTimeout(1500);
  ok(!(await page.getByTestId('hold-badge').isVisible().catch(() => false)), 'skip jumps over the replay');
  await page.getByRole('button', { name: '일시정지' }).first().click();

  // quick jump: second half -> next chunk loads
  await page.getByRole('button', { name: '후반', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('[data-testid="broadcast-clock"]')?.textContent?.startsWith('00:47'));
  await page.getByTestId('board-obs-badge').waitFor({ timeout: 15000 });
  await page.screenshot({ path: `${outDir}/04_second_half.png` });

  // distance estimates are off by default and carry the reference-only label
  ok((await page.getByTestId('broadcast-load').innerText()).includes('중계화면 추정치(참고용)'), 'estimate label');

  ok(errors.length === 0, `no console errors ${errors.join(' | ')}`);
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
