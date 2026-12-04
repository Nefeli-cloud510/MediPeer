const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const CHROME =
  'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';
const OUT = path.resolve('outputs/medipeer_ui_evidence/run_20261202_round2');
const CASE_ID = '9b5913ea3f9f492ca1b3170a88da46e4';

async function openCase(browser, width, height, label) {
  const context = await browser.newContext({
    viewport: { width, height },
    locale: 'zh-CN',
  });
  const page = await context.newPage();
  const errors = [];
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text());
  });
  page.on('pageerror', (error) => errors.push(String(error)));

  await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' });
  await page.fill('#login-username', 'demo');
  await page.fill('#login-password', 'demo1234');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForSelector('text=演示模板');
  await page.evaluate((caseId) => {
    location.hash = `#/case/${caseId}`;
  }, CASE_ID);
  await page.waitForSelector('textarea.wb-draft-textarea', { timeout: 20000 });
  await page.waitForTimeout(1200);
  return { context, page, errors, label };
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const report = { steps: [], errors: [] };

  const desktop = await openCase(browser, 1366, 768, 'desktop');
  const { page } = desktop;

  const question = await page.locator('.wb-question-text').innerText();
  report.steps.push({ step: 'patient question visible', ok: question.length > 30, chars: question.length });
  await page.screenshot({ path: path.join(OUT, '01_overview_1366.png') });

  await page.getByRole('button', { name: '展开全文', exact: true }).click();
  await page.waitForTimeout(300);
  const expandedClass = await page.locator('.wb-question-text').getAttribute('class');
  report.steps.push({ step: 'question expand', ok: expandedClass.includes('is-expanded') });
  await page.screenshot({ path: path.join(OUT, '02_question_expanded_1366.png') });
  await page.getByRole('button', { name: '收起', exact: true }).click();

  await page.getByRole('button', { name: '添加材料', exact: true }).click();
  await page.waitForSelector('.wb-supplement-modal');
  await page.screenshot({ path: path.join(OUT, '03_add_material_text.png') });
  await page.getByRole('button', { name: '上传文件', exact: true }).click();
  await page.waitForTimeout(200);
  const fileInputVisible = await page.locator('.wb-upload-zone input[type="file"]').isVisible();
  report.steps.push({ step: 'attachment file tab', ok: fileInputVisible });
  await page.screenshot({ path: path.join(OUT, '04_add_material_file.png') });
  await page.getByTitle('关闭').click();
  await page.waitForTimeout(300);

  let polishStatus = 'not-run';
  try {
    await page.getByRole('button', { name: '润色表达', exact: true }).click();
    await Promise.race([
      page.waitForSelector('.wb-polish-modal', { timeout: 180000 }),
      page.waitForSelector('.wb-alert.is-error', { timeout: 180000 }),
    ]);
    if (await page.locator('.wb-polish-modal').count()) {
      polishStatus = await page.locator('.wb-polish-meta span').last().innerText();
      await page.screenshot({ path: path.join(OUT, '05_polish_preview.png') });
    } else {
      polishStatus = await page.locator('.wb-alert.is-error').first().innerText();
      await page.screenshot({ path: path.join(OUT, '05_polish_error.png') });
    }
  } catch (error) {
    polishStatus = `timeout/error: ${error}`;
  }
  report.steps.push({ step: 'polish preview', ok: !/not-run|timeout\/error/.test(polishStatus), status: polishStatus });
  if (await page.locator('.wb-polish-modal').count()) {
    await page.locator('.wb-polish-modal').getByRole('button', { name: '取消', exact: true }).click();
  }

  await page.getByRole('button', { name: '审阅草稿', exact: true }).click();
  await page.waitForSelector('.wb-review-section', { timeout: 180000 });
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(OUT, '06_review_1366.png') });
  const findingCount = await page.locator('.wb-finding-row').count();
  report.steps.push({ step: 'review finished', ok: true, findings: findingCount });
  if (findingCount > 0) {
    await page.locator('.wb-finding-row').first().click();
    await page.waitForSelector('.wb-evidence-drawer');
    const labels = await page.locator('.wb-evidence-label').allInnerTexts();
    report.steps.push({ step: 'evidence labels', labels });
    await page.screenshot({ path: path.join(OUT, '07_evidence_1366.png') });
    await page.getByTitle('关闭证据面板').click();
  }

  const editorVisible = await page.locator('textarea.wb-draft-textarea').isVisible();
  const primaryVisible = await page.getByRole('button', { name: '审阅草稿', exact: true }).isVisible();
  report.steps.push({ step: '1366 first screen editor+action', ok: editorVisible && primaryVisible });

  const metrics = await page.evaluate(() => ({
    scrollHeight: document.documentElement.scrollHeight,
    innerHeight: window.innerHeight,
    bodyWidth: document.body.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  report.desktopMetrics = metrics;
  await desktop.context.close();

  const wide = await openCase(browser, 1920, 1080, 'wide');
  await wide.page.screenshot({ path: path.join(OUT, '08_overview_1920.png') });
  report.wideMetrics = await wide.page.evaluate(() => ({
    scrollHeight: document.documentElement.scrollHeight,
    innerHeight: window.innerHeight,
  }));
  await wide.context.close();

  const mobile = await openCase(browser, 390, 844, 'mobile');
  await mobile.page.screenshot({ path: path.join(OUT, '09_mobile.png') });
  report.mobileMetrics = await mobile.page.evaluate(() => ({
    scrollHeight: document.documentElement.scrollHeight,
    innerHeight: window.innerHeight,
    bodyWidth: document.body.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  report.errors.push(...desktop.errors, ...wide.errors, ...mobile.errors);
  await mobile.context.close();

  fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
