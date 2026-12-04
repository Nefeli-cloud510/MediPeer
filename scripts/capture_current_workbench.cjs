const path = require('path');
const { chromium } = require('playwright');

const CHROME = 'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';
const OUT = path.resolve('outputs/medipeer_ui_evidence/run_20261202_full_flow');
const CASE_ID = '2a21932eb20a446daad9ceecb3409e8c';

(async () => {
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  for (const [width, height, name] of [
    [1366, 768, '11_current_workbench_1366.png'],
    [1920, 1080, '12_current_workbench_1920.png'],
  ]) {
    const context = await browser.newContext({ viewport: { width, height }, locale: 'zh-CN' });
    const page = await context.newPage();
    await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' });
    await page.fill('#login-username', 'demo');
    await page.fill('#login-password', 'demo1234');
    await page.getByRole('button', { name: '登录', exact: true }).click();
    await page.waitForSelector('text=演示模板');
    await page.evaluate((caseId) => {
      location.hash = `#/case/${caseId}`;
    }, CASE_ID);
    await page.waitForSelector('textarea.wb-draft-textarea');
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(OUT, name) });
    console.log('captured', name);
    await context.close();
  }
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
