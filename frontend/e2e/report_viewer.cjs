/**
 * E2E for the report viewer (no server): sample report, Layer 1, shape morphing, pattern playback, file drop.
 * Run: npx vite --port 5173 &  then  node e2e/report_viewer.cjs [url] [outDir]
 * (CHROME_PATH=/path/to/chrome when only playwright-core is installed)
 */
let pw;
try {
  pw = require('playwright');
} catch {
  pw = require('playwright-core');
}
const fs = require('fs');
const path = require('path');

const url = process.argv[2] || 'http://127.0.0.1:5173/';
const outDir = process.argv[3] || '/tmp/e2e-report';
fs.mkdirSync(outDir, { recursive: true });
const ok = (cond, msg) => {
  if (!cond) throw new Error(`FAIL: ${msg}`);
  console.log(`ok - ${msg}`);
};

(async () => {
  const browser = await pw.chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {});
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1500 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => m.type() === 'error' && !/ERR_CONNECTION_REFUSED|Failed to load resource/.test(m.text()) && errors.push(m.text()));
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.evaluate(() => localStorage.clear());
  await page.reload({ waitUntil: 'networkidle' });

  // 1 switch to the viewer, empty state, sample
  await page.getByTestId('mode-report').click();
  ok(page.url().endsWith('#report'), 'viewer has its own address (#report)');
  ok(await page.getByTestId('report-loader').isVisible(), 'drop zone is shown');
  await page.getByTestId('report-sample').click();
  await page.getByTestId('report-viewer').waitFor();
  ok(await page.getByText('TactiX FC').first().isVisible(), 'sample report opens');

  // 2 Layer 1
  const summary = await page.getByTestId('exec-summary').innerText();
  ok(summary.split('\n').filter((l) => l.trim()).length >= 4, 'three-line opening summary');
  ok(await page.getByText('통제형 · 중상단 블록').isVisible(), 'tactical plane label');
  await page.screenshot({ path: path.join(outDir, '1_layer1.png'), fullPage: false });

  // 3 Layer 2: formation badge changes with the filter, and the board morphs
  const badge = page.getByTestId('formation-badge');
  ok((await badge.innerText()).includes('3-2-5'), 'in possession shape = 3-2-5');
  await page.getByTestId('shape-out_of_possession_all').click();
  await page.waitForTimeout(150);
  await page.screenshot({ path: path.join(outDir, '2_morph_midway.png') });
  await page.waitForTimeout(800);
  ok((await badge.innerText()).includes('4-1-4-1'), 'out of possession shape = 4-1-4-1');
  await page.getByRole('tab', { name: '국면×위치' }).click();
  await page.getByTestId('shape-out_poss_final_third_high').click();
  await page.waitForTimeout(800);
  ok((await page.getByTestId('board-title').innerText()).includes('높은 압박'), 'mixed 6-cell grid picks a shape');
  await page.getByTestId('layer2').screenshot({ path: path.join(outDir, '3_layer2.png') });
  await page.locator('.lg\\:col-span-5').filter({ has: page.getByTestId('report-board') }).screenshot({ path: path.join(outDir, '3_board_shape.png') });

  // 4 Layer 3: click a pattern -> animation plays
  await page.getByTestId('pattern-bu1').click();
  await page.getByTestId('player-controls').waitFor();
  const t0 = await page.getByTestId('play-time').innerText();
  await page.waitForTimeout(1500);
  const t1 = await page.getByTestId('play-time').innerText();
  ok(t0 !== t1, `animation plays (${t0} -> ${t1})`);
  await page.getByRole('button', { name: '2x' }).click();
  await page.waitForTimeout(1200);
  await page.locator('.lg\\:col-span-5').filter({ has: page.getByTestId('report-board') }).screenshot({ path: path.join(outDir, '4_pattern_play.png') });
  await page.getByTestId('play-toggle').click();
  const p0 = await page.getByTestId('play-time').innerText();
  await page.waitForTimeout(600);
  ok(p0 === (await page.getByTestId('play-time').innerText()), 'pause stops the clock');

  // transitions use a numbered 4-step description
  await page.getByRole('tab', { name: /공→수 전환/ }).click();
  await page.getByTestId('pattern-ad1').click();
  await page.waitForTimeout(1800);
  await page.locator('.lg\\:col-span-5').filter({ has: page.getByTestId('report-board') }).screenshot({ path: path.join(outDir, '5_transition.png') });
  ok(await page.getByText('4) 5초 안에 못 뺏으면').isVisible(), 'transition description has 4 steps');

  // 5 a broken file shows a readable error, the report stays
  const bad = path.join(outDir, 'bad.json');
  fs.writeFileSync(bad, JSON.stringify({ schema: 'tactix.report/1', meta: {} }));
  await page.getByTestId('report-file').setInputFiles(bad);
  ok(await page.getByText('이 파일은 리포트 형식이 아니에요').isVisible(), 'invalid file explains what is wrong');

  // 6 the last report reopens after a reload
  await page.reload({ waitUntil: 'networkidle' });
  ok(await page.getByTestId('report-viewer').isVisible(), 'last report reopens on reload');
  await page.screenshot({ path: path.join(outDir, '6_full.png'), fullPage: true });

  // 7 phone width
  await page.setViewportSize({ width: 390, height: 900 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(outDir, '7_mobile.png'), fullPage: false });

  ok(errors.length === 0, `no page errors ${errors.join(' | ')}`);
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
