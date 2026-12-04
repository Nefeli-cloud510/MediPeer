const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const CHROME =
  'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';
const BASE_URL = 'http://127.0.0.1:5173';
const CASE_ID = process.argv[2];
const OUT = path.resolve(process.argv[3] || 'outputs/medipeer_ui_evidence');

if (!CASE_ID) {
  console.error('Usage: node capture_confirmed_views.cjs <caseId> <outDir>');
  process.exit(1);
}

async function scrollEditorTop(page) {
  await page.locator('.wb-editor').evaluate((element) => {
    element.scrollTop = 0;
  });
  await page.waitForTimeout(250);
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const context = await browser.newContext({
    viewport: { width: 1366, height: 768 },
    locale: 'zh-CN',
  });
  const page = await context.newPage();
  const errors = [];
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text());
  });
  page.on('pageerror', (error) => errors.push(String(error)));

  await page.goto(BASE_URL, { waitUntil: 'networkidle' });
  await page.fill('#login-username', 'demo');
  await page.fill('#login-password', 'demo1234');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForSelector('text=演示模板');

  await page.goto(`${BASE_URL}/#/case/${CASE_ID}`, { waitUntil: 'networkidle' });
  await page.locator('.wb-confirmed-banner').waitFor({ timeout: 30000 });
  await scrollEditorTop(page);
  await page.screenshot({ path: path.join(OUT, '13_confirmed_viewtop.png') });

  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.waitForTimeout(500);
  await scrollEditorTop(page);
  await page.screenshot({ path: path.join(OUT, '14_confirmed_1920_viewtop.png') });

  const result = {
    case_id: CASE_ID,
    confirmed_banner: true,
    console_errors: errors,
    files: ['13_confirmed_viewtop.png', '14_confirmed_1920_viewtop.png'],
  };
  fs.writeFileSync(
    path.join(OUT, 'confirmed_views_capture.json'),
    JSON.stringify(result, null, 2),
    'utf8',
  );
  console.log(JSON.stringify(result, null, 2));
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
