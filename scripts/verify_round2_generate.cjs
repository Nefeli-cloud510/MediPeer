const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const CHROME =
  'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';
const OUT = path.resolve('outputs/medipeer_ui_evidence/run_20261202_round2_e2e');
const FORBIDDEN = ['病例特点', '拟诊讨论', '诊疗计划'];

async function shot(page, name) {
  await page.screenshot({ path: path.join(OUT, name) });
  console.log('screenshot', name);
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

  await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' });
  await page.fill('#login-username', 'demo');
  await page.fill('#login-password', 'demo1234');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForSelector('text=演示模板');

  const started = Date.now();
  await page
    .locator('.template-item', { hasText: '肺部咨询' })
    .getByRole('button', { name: '复制到我的案例' })
    .click();
  await page.waitForSelector('textarea.wb-draft-textarea', { timeout: 30000 });
  await page.waitForTimeout(1500);
  const caseUrl = page.url();
  const cleanDraft = await page.locator('textarea.wb-draft-textarea').inputValue();
  await shot(page, '01_new_case_clean.png');

  await page.waitForSelector('.wb-concern-row', { timeout: 180000 });
  const concernBoxes = page.locator('.wb-concern-row input[type="checkbox"]');
  const concernCount = await concernBoxes.count();
  for (let index = 0; index < concernCount; index += 1) {
    if (!(await concernBoxes.nth(index).isChecked())) {
      await concernBoxes.nth(index).check();
    }
  }
  await page.waitForTimeout(500);
  await page.waitForFunction(
    () => {
      const button = document.querySelector('button.wb-main-action');
      return button && !button.disabled;
    },
    null,
    { timeout: 30000 },
  );
  await page.getByRole('button', { name: '生成接续回复', exact: true }).first().click();
  await page.waitForFunction(
    () => {
      const textarea = document.querySelector('textarea.wb-draft-textarea');
      return textarea && textarea.value.trim().length > 120;
    },
    null,
    { timeout: 240000 },
  );
  await page.waitForTimeout(800);
  const generated = await page.locator('textarea.wb-draft-textarea').inputValue();
  const forbiddenHits = FORBIDDEN.filter((item) => generated.includes(item));
  await shot(page, '02_generated_patient_reply.png');
  fs.writeFileSync(path.join(OUT, 'generated_reply.txt'), generated, 'utf8');

  let polish = { status: 'not-run' };
  try {
    await page.getByRole('button', { name: '润色表达', exact: true }).click();
    await Promise.race([
      page.waitForSelector('.wb-polish-modal', { timeout: 240000 }),
      page.waitForSelector('.wb-alert.is-error', { timeout: 240000 }),
    ]);
    if (await page.locator('.wb-polish-modal').count()) {
      const mode = await page.locator('.wb-polish-meta span').last().innerText();
      const blocked = await page.locator('.wb-polish-modal').getByText('不能直接采用').count();
      polish = { status: 'preview', mode, blocked: blocked > 0 };
      await shot(page, '03_polish_preview.png');
      await page.locator('.wb-polish-modal').getByRole('button', { name: '取消', exact: true }).click();
    } else {
      polish = { status: 'error', message: await page.locator('.wb-alert.is-error').first().innerText() };
      await shot(page, '03_polish_error.png');
    }
  } catch (error) {
    polish = { status: 'timeout', message: String(error) };
  }

  await page.getByRole('button', { name: '审阅草稿', exact: true }).click();
  await page.waitForSelector('.wb-review-section', { timeout: 240000 });
  await page.waitForTimeout(500);
  const findingCount = await page.locator('.wb-finding-row').count();
  await shot(page, '04_review_findings.png');

  if (findingCount > 0) {
    await page.locator('.wb-finding-row').first().click();
    await page.waitForSelector('.wb-evidence-drawer');
    await shot(page, '05_evidence_panel.png');
    await page.getByTitle('关闭证据面板').click();
  }

  await page.getByRole('button', { name: '确认回复', exact: true }).click();
  await page.waitForSelector('.wb-confirm-modal');
  await page.waitForTimeout(300);
  await shot(page, '06_confirm_preview.png');
  await page
    .locator('.wb-confirm-modal')
    .getByRole('button', { name: '确认回复', exact: true })
    .click();
  await page.waitForTimeout(800);
  const confirmed = await page.getByText('已确认', { exact: true }).count();
  await shot(page, '07_confirmed.png');

  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.waitForTimeout(500);
  await shot(page, '08_confirmed_1920.png');

  const report = {
    case_url: caseUrl,
    elapsed_seconds: Math.round((Date.now() - started) / 1000),
    clean_draft_empty: cleanDraft.trim().length === 0,
    generated_chars: generated.length,
    forbidden_heading_hits: forbiddenHits,
    patient_reply_ok: forbiddenHits.length === 0,
    polish,
    finding_count: findingCount,
    confirmed: confirmed > 0,
    console_errors: errors,
  };
  fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));

  await context.close();
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
