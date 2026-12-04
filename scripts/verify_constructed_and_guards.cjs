const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5173';
const OUT = path.resolve(
  'outputs/medipeer_ui_evidence',
  process.env.EVIDENCE_RUN || 'run_20261202_constructed_guards',
);
const CHROME = 'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';

fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const result = { started_at: new Date().toISOString(), steps: [] };
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const context = await browser.newContext({ viewport: { width: 1366, height: 768 }, locale: 'zh-CN' });
  const page = await context.newPage();
  await page.goto(BASE, { waitUntil: 'networkidle' });
  await page.fill('#login-username', 'demo');
  await page.fill('#login-password', 'demo1234');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForSelector('text=演示模板');
  await page.locator('article.template-item').filter({ hasText: '肺部咨询' }).first()
    .getByRole('button', { name: '复制到我的案例' }).click();
  await page.waitForSelector('.wb-shell');
  await page.waitForSelector('.wb-concern-row', { timeout: 180000 });
  result.case_id = await page.evaluate(() => location.hash.split('/').pop());

  await page.getByTitle('更多操作').click();
  await page.getByRole('button', { name: '载入构造错误草稿' }).click();
  await page.waitForSelector('[aria-label="载入构造错误草稿"]');
  const constructed = await page.locator('.wb-construct-textarea').inputValue();
  result.constructed_has = {
    confirmed: constructed.includes('患者已确诊肺癌'),
    no_pathology: constructed.includes('患者尚未接受病理检查'),
    removed_september: !constructed.includes('9月'),
  };
  await page.locator('[aria-label="载入构造错误草稿"]').getByRole('button', { name: '载入并保存构造稿' }).click();
  await page.waitForSelector('[aria-label="载入构造错误草稿"]', { state: 'detached', timeout: 60000 });
  await page.waitForTimeout(500);
  result.loaded_notice = await page.locator('.wb-alert.is-notice').innerText().catch(() => '');
  await page.screenshot({ path: path.join(OUT, '01_constructed_loaded.png') });
  result.steps.push('载入人工构造错误草稿');

  const reviewResponse = page.waitForResponse(
    (r) => r.url().includes('/review') && r.request().method() === 'POST',
    { timeout: 240000 },
  );
  await page.getByRole('button', { name: '审阅草稿' }).click();
  await reviewResponse;
  await page.waitForSelector('.wb-finding-row', { timeout: 30000 });
  await page.screenshot({ path: path.join(OUT, '02_constructed_review.png') });
  result.steps.push('构造稿审阅');

  const diagnosisFinding = page.locator('.wb-finding-row').filter({ hasText: '确诊' }).first();
  result.finding_text = await diagnosisFinding.innerText();
  await diagnosisFinding.click();
  await page.waitForSelector('[aria-label="审阅证据"]');
  await page.locator('[aria-label="审阅证据"]').getByRole('button', { name: '采用修改' }).click();
  await page.waitForSelector('[aria-label="审阅证据"]', { state: 'detached', timeout: 60000 });
  await page.waitForTimeout(1500);

  result.after_apply = {
    warning_visible: await page.locator('.wb-alert.is-warning').isVisible().catch(() => false),
    warning_text: await page.locator('.wb-alert.is-warning').innerText().catch(() => ''),
    notice_text: await page.locator('.wb-alert.is-notice').innerText().catch(() => ''),
    confirm_disabled: await page.getByRole('button', { name: '确认回复', exact: true }).isDisabled().catch(() => null),
    draft_version: await page.locator('.wb-version-chip').filter({ hasText: '草稿' }).innerText().catch(() => ''),
  };
  await page.screenshot({ path: path.join(OUT, '03_after_apply_guard.png') });
  result.steps.push('采用修正后检查旧审阅与确认保护');

  fs.writeFileSync(path.join(OUT, 'constructed_guard_result.json'), JSON.stringify(result, null, 2), 'utf8');
  console.log(JSON.stringify(result, null, 2));
  await browser.close();
})().catch((error) => {
  fs.writeFileSync(path.join(OUT, 'error.txt'), String(error && error.stack || error), 'utf8');
  console.error(error);
  process.exit(1);
});
