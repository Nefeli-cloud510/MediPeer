const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5173';
const OUT = path.resolve(
  'outputs/medipeer_ui_evidence',
  process.env.EVIDENCE_RUN || 'run_20261202_workbench_sizes',
);
const CHROME = 'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';
const CASE_ID = process.env.CASE_ID;

if (!CASE_ID) {
  console.error('CASE_ID is required');
  process.exit(1);
}

fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const context = await browser.newContext({
    viewport: { width: 1366, height: 768 },
    locale: 'zh-CN',
  });
  const page = await context.newPage();
  await page.goto(BASE, { waitUntil: 'networkidle' });
  await page.fill('#login-username', 'demo');
  await page.fill('#login-password', 'demo1234');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForSelector('text=演示模板');
  await page.evaluate((caseId) => {
    location.hash = `#/case/${caseId}`;
  }, CASE_ID);
  await page.waitForSelector('textarea.wb-draft-textarea');
  await page.waitForSelector('.wb-concern-row', { timeout: 180000 });

  for (const [width, height, name] of [
    [1366, 768, '11_current_workbench_1366.png'],
    [1920, 1080, '12_current_workbench_1920.png'],
  ]) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(OUT, name) });
  }

  const result = {
    case_id: CASE_ID,
    screenshots: ['11_current_workbench_1366.png', '12_current_workbench_1920.png'],
    finished_at: new Date().toISOString(),
  };
  fs.writeFileSync(path.join(OUT, 'size_capture_result.json'), JSON.stringify(result, null, 2), 'utf8');
  console.log(JSON.stringify(result, null, 2));
  await browser.close();
})().catch((error) => {
  fs.writeFileSync(path.join(OUT, 'error.txt'), String(error && error.stack || error), 'utf8');
  console.error(error);
  process.exit(1);
});
