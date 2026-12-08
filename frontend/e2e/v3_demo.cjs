/**
 * E2E on the sample match (no server): first screen, sequence playback, insights tab and exports.
 * Run: npx vite --port 5173 &  then  node e2e/v3_demo.cjs [url] [outDir]
 */
const { chromium } = require('playwright');
const fs = require('fs');

const url = process.argv[2] || 'http://127.0.0.1:5173/';
const outDir = process.argv[3] || '/tmp/e2e';
fs.mkdirSync(outDir, { recursive: true });
const ok = (cond, msg) => {
  if (!cond) throw new Error(`FAIL: ${msg}`);
  console.log(`ok - ${msg}`);
};

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1400 }, acceptDownloads: true });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  // a refused connection is the app looking for a local analysis server that is not running
  page.on('console', (m) => m.type() === 'error' && !/ERR_CONNECTION_REFUSED/.test(m.text()) && errors.push(m.text()));
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.evaluate(() => localStorage.clear());
  await page.reload({ waitUntil: 'networkidle' });

  // 1 first screen: settled formation on a portrait board
  ok(await page.getByText(/공격 구조 \d-\d/).first().isVisible(), 'board opens on the settled attacking formation');
  ok(await page.getByRole('button', { name: '기본 포메이션 보기' }).isVisible(), 'base formation button');
  await page.getByRole('button', { name: '수비 구조' }).click();
  ok(await page.getByText(/수비 구조 \d-\d/).first().isVisible(), 'defending structure toggle');
  await page.screenshot({ path: `${outDir}/01_base.png` });

  // 2 sequence tabs, labelled MM:SS-MM:SS_label
  const seqs = page.locator('nav button', { hasText: /^\d\d:\d\d-\d\d:\d\d_/ });
  const n = await seqs.count();
  ok(n >= 3, `${n} sequence tabs for our team`);
  const counter = page.locator('nav button', { hasText: '공격전환' }).first();
  await counter.click();
  const label = (await counter.textContent()).trim();
  const [a, b] = label.split('_')[0].split('-').map((s) => Number(s.slice(0, 2)) * 60 + Number(s.slice(3)));
  await page.waitForTimeout(1200);
  const loopText = await page.getByText(/초 반복/).first().textContent();
  ok(/반복/.test(loopText), `sequence loops (${loopText.trim()})`);
  const clock = async () => {
    const txt = (await page.locator('[aria-label="재생"] span.font-mono').first().textContent()).trim();
    const [m, s] = txt.split(':');
    return Number(m) * 60 + Number(s);
  };
  const t1 = await clock();
  await page.waitForTimeout(700);
  const t2 = await clock();
  ok(t2 !== t1 && t1 >= a - 0.2 && t1 <= b + 1.2, `playback runs inside ${label} (${t1.toFixed(1)}s -> ${t2.toFixed(1)}s)`);
  // frame rate of the board clock
  const fps = await page.evaluate(
    () =>
      new Promise((res) => {
        let n = 0;
        const t0 = performance.now();
        const f = () => {
          n++;
          if (performance.now() - t0 < 1000) requestAnimationFrame(f);
          else res(n);
        };
        requestAnimationFrame(f);
      }),
  );
  ok(fps >= 30, `animation frames per second while playing: ${fps}`);
  await page.screenshot({ path: `${outDir}/02_sequence.png` });

  // 3 opponent tabs
  await page.getByRole('group', { name: '분석할 팀' }).getByRole('button', { name: '상대팀' }).click();
  ok((await seqs.count()) >= 2, 'opponent sequences listed');
  await page.getByRole('group', { name: '분석할 팀' }).getByRole('button', { name: '우리팀' }).click();

  // 4 insights tab
  await page.getByRole('tab', { name: '분석 인사이트' }).click();
  const cards = page.locator('section[aria-label="분석 인사이트"] article');
  ok((await cards.count()) === 4, 'four briefing sections');
  for (const t of ['국면별 구조', '공격 패턴과 진입 경로', '빌드업 허브', '전환과 압박']) ok(await page.getByRole('heading', { name: t }).isVisible(), `section ${t}`);
  ok((await page.locator('section[aria-label="분석 인사이트"] canvas').count()) === 4, 'a canvas diagram per section');
  const text = await page.locator('section[aria-label="분석 인사이트"]').innerText();
  ok(/볼 탈취|빼앗/.test(text) && /3분의 1/.test(text), 'briefing texts are written');
  await page.locator('section[aria-label="분석 인사이트"]').screenshot({ path: `${outDir}/03_insights.png` });

  const [png] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'PNG로 내보내기' }).click()]);
  await png.saveAs(`${outDir}/insights.png`);
  const pngHead = fs.readFileSync(`${outDir}/insights.png`).subarray(1, 4).toString();
  ok(pngHead === 'PNG' && fs.statSync(`${outDir}/insights.png`).size > 20000, 'PNG export');
  const [pdf] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'PDF로 내보내기' }).click()]);
  await pdf.saveAs(`${outDir}/insights.pdf`);
  const head = fs.readFileSync(`${outDir}/insights.pdf`).subarray(0, 5).toString();
  ok(head === '%PDF-', 'PDF export');

  ok(errors.length === 0, `no console errors${errors.length ? ': ' + errors.join(' | ') : ''}`);
  await browser.close();
})().catch((e) => {
  console.error(e.message);
  process.exit(1);
});
