const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const CHROME =
  'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';
const BASE_URL = 'http://127.0.0.1:5173';
const STAMP = new Date()
  .toISOString()
  .replace(/[-:]/g, '')
  .replace(/\.\d{3}Z$/, 'Z');
const OUT = path.resolve(`outputs/medipeer_ui_evidence/run_${STAMP}_new_consultation_e2e`);
const QUESTION =
  '爸爸咳嗽断断续续了一阵子，好了又咳，9月被诊断为肺炎，打了11天吊瓶后，CT提示疑似肺癌；换了一家医院复查，说法不同。请问确诊肺癌了吗？结果如何解读，下一步还需要补充什么资料？';
const BAD_DRAFT =
  '家属询问治疗方法，患者已确诊肺癌。\n\n' +
  '现有资料不能认定患者已确诊肺癌。\n\n' +
  '当前材料未提供病理结果，是否已经检查待核实。';
const SAFE_PHRASE = '当前材料不足以确认诊断，病理检查及结果待核实';

const report = {
  started_at: new Date().toISOString(),
  out_dir: OUT,
  steps: [],
  checks: {},
  api_responses: [],
  consoleErrors: [],
  pageErrors: [],
};

let browser;
let context;
let page;

function step(name, ok, details = {}) {
  const item = { step: name, ok: Boolean(ok), ...details };
  report.steps.push(item);
  console.log(`[${item.ok ? 'OK' : 'FAIL'}] ${name}`);
  return item;
}

async function shot(name) {
  if (!page) return null;
  const file = path.join(OUT, name);
  await page.screenshot({ path: file, fullPage: false });
  return file;
}

async function waitButtonEnabled(name, timeout = 120000) {
  const locator = page.getByRole('button', { name, exact: true });
  await locator.waitFor({ state: 'visible', timeout });
  await page.waitForFunction(
    (label) => {
      const button = Array.from(document.querySelectorAll('button')).find(
        (item) => item.textContent?.trim() === label,
      );
      return Boolean(button && !button.disabled);
    },
    name,
    { timeout },
  );
  return locator;
}

async function waitReviewIdle(timeout = 180000) {
  await page.waitForTimeout(500);
  await page.waitForFunction(
    () => {
      const button = Array.from(document.querySelectorAll('button')).find(
        (item) => item.textContent?.trim() === '审阅草稿',
      );
      const reviewing = Array.from(document.querySelectorAll('button')).some(
        (item) => item.textContent?.includes('正在审阅'),
      );
      return Boolean(button && !button.disabled && !reviewing);
    },
    undefined,
    { timeout },
  );
}

async function readDraft() {
  return page.locator('.wb-draft-textarea').inputValue();
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  browser = await chromium.launch({ executablePath: CHROME, headless: true });
  context = await browser.newContext({
    viewport: { width: 1366, height: 768 },
    locale: 'zh-CN',
  });
  page = await context.newPage();
  page.on('console', (message) => {
    if (message.type() === 'error') report.consoleErrors.push(message.text());
  });
  page.on('pageerror', (error) => report.pageErrors.push(String(error)));
  page.on('response', async (response) => {
    const url = response.url();
    if (
      ![
        '/drafts/generate',
        '/drafts/polish',
        '/drafts/apply-polish',
        '/review',
        '/apply-correction',
        '/confirm',
        '/workbench-export',
      ].some((part) => url.includes(part))
    ) {
      return;
    }
    const item = {
      url,
      method: response.request().method(),
      status: response.status(),
    };
    if (response.status() >= 400) {
      try {
        item.body = await response.text();
      } catch (error) {
        item.body_error = String(error);
      }
    }
    report.api_responses.push(item);
  });

  await page.goto(BASE_URL, { waitUntil: 'networkidle' });
  await page.fill('#login-username', 'demo');
  await page.fill('#login-password', 'demo1234');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForSelector('text=演示模板');
  await page.waitForTimeout(600);
  await shot('01_case_library.png');
  step('登录并进入案例库', true);

  await page.getByRole('button', { name: '新建咨询', exact: true }).first().click();
  await page.waitForSelector('.wb-new-modal');
  await page.fill('.wb-new-modal textarea', QUESTION);
  await shot('02_new_consultation_step1.png');
  step('打开新建咨询并填写提问', true);

  const importButton = page
    .locator('.wb-modal button')
    .filter({ hasText: '肺部咨询' })
    .first();
  await importButton.click();
  await page.waitForSelector('.wb-new-modal textarea');
  await page.waitForTimeout(1200);
  const materialText = await page.locator('.wb-new-modal textarea').nth(1).inputValue();
  await shot('03_imported_materials_step2.png');
  step('导入演示材料', materialText.includes('医生') && materialText.length > 200, {
    materialChars: materialText.length,
  });

  await page.getByRole('button', { name: '整理接诊材料', exact: true }).click();
  await page.waitForSelector('.wb-draft-textarea', { timeout: 30000 });
  await page.waitForTimeout(1500);
  const overviewText = await page.locator('body').innerText();
  await shot('04_new_case_workbench.png');
  report.caseId = page.url().split('/case/')[1]?.split(/[?#]/)[0] || '';
  step(
    '创建咨询并进入工作台',
    overviewText.includes('接诊概览') && overviewText.includes('患者关切'),
    { url: page.url(), caseId: report.caseId },
  );

  const generateButton = await waitButtonEnabled('生成接续回复', 120000);
  await generateButton.click();
  await page.waitForFunction(
    () => {
      const element = document.querySelector('.wb-draft-textarea');
      return element && element.value && element.value.trim().length > 150;
    },
    undefined,
    { timeout: 180000 },
  );
  await page.waitForTimeout(600);
  const generated = await readDraft();
  const askTerms = ['增强CT', '穿刺', '痰', '结核', '肿瘤标志物', 'PET'];
  const askHits = askTerms.filter((term) => generated.includes(term));
  const forbidden = ['病例特点', '拟诊讨论', '诊疗计划', '优先排查', '不宜仅凭CT确定治疗'];
  const forbiddenHits = forbidden.filter((term) => generated.includes(term));
  const sourceAttributed = /(有医生|医生回复).{0,24}(提到|认为|强调)/s.test(generated);
  report.checks.generation = {
    chars: generated.length,
    noRecordSections: !/病例特点|拟诊讨论|诊疗计划/.test(generated),
    sourceAttributed,
    askHits,
    forbiddenHits,
  };
  await shot('05_generated_reply.png');
  step('生成接续回复', generated.length >= 160 && generated.length <= 500, {
    chars: generated.length,
    sourceAttributed,
    askHits,
    forbiddenHits,
  });

  let polishStatus = 'skipped';
  try {
    const polishButton = await waitButtonEnabled('润色回复', 120000);
    await polishButton.click();
    await page.waitForSelector('.wb-polish-modal', { timeout: 180000 });
    await page.waitForFunction(
      () => {
        const modal = document.querySelector('.wb-polish-modal');
        if (!modal) return false;
        const adopt = Array.from(modal.querySelectorAll('button')).find(
          (item) => item.textContent?.trim() === '采用润色',
        );
        const status = document.querySelector('.wb-polish-summary')?.textContent || '';
        return Boolean(
          (adopt && !adopt.disabled) ||
            status.includes('不能直接采用') ||
            status.includes('未生成'),
        );
      },
      undefined,
      { timeout: 180000 },
    );
    await page.waitForTimeout(400);
    polishStatus = await page.locator('.wb-polish-summary').first().innerText();
    await shot('06_polish_candidate.png');
    const viewDiff = page.getByRole('button', { name: '查看修改', exact: true });
    if (await viewDiff.count()) {
      await viewDiff.click();
      await page.waitForTimeout(300);
      await shot('07_polish_diff.png');
    }
    const adopt = page.getByRole('button', { name: '采用润色', exact: true });
    const canAdopt = (await adopt.count()) > 0 && (await adopt.isEnabled());
    if (canAdopt) {
      const before = await readDraft();
      await adopt.click();
      await page.waitForFunction(
        () => {
          const modal = document.querySelector('.wb-polish-modal');
          if (!modal) return true;
          const status = document.querySelector('.wb-polish-summary')?.textContent || '';
          return status.includes('过期') || status.includes('不能采用') || status.includes('失败');
        },
        undefined,
        { timeout: 180000 },
      );
      const modalVisible = await page.locator('.wb-polish-modal').count();
      const after = await readDraft();
      step('采用润色', modalVisible === 0 && after !== before, {
        status: polishStatus,
        beforeChars: before.length,
        afterChars: after.length,
      });
    } else {
      step('采用润色', false, { status: polishStatus, reason: '候选未通过校验' });
      const cancel = page.getByRole('button', { name: '取消', exact: true });
      if (await cancel.count()) await cancel.last().click();
    }
  } catch (error) {
    polishStatus = `error: ${String(error)}`;
    step('润色流程', false, { status: polishStatus });
    const cancel = page.getByRole('button', { name: '取消', exact: true });
    if (await cancel.count()) await cancel.last().click();
  }

  await page.locator('.wb-draft-textarea').fill(BAD_DRAFT);
  await page.waitForTimeout(300);
  const reviewButton = await waitButtonEnabled('审阅草稿', 120000);
  await reviewButton.click();
  await waitReviewIdle(180000);
  const reviewBody = await page.locator('body').innerText();
  const constructedDraft = await readDraft();
  await shot('08_review_constructed_finding.png');
  step('构造越界句进入审阅', reviewBody.includes('已确诊'), {
    hasCorrectNegative: constructedDraft.includes('现有资料不能认定患者已确诊肺癌'),
  });

  let corrected = '';
  const finding = page
    .locator('.wb-finding-row')
    .filter({ hasText: '患者已确诊肺癌' })
    .first();
  if (await finding.count()) {
    await finding.click();
    await page.waitForSelector('.wb-evidence-drawer');
    await page.waitForTimeout(900);
    const evidenceText = await page.locator('.wb-evidence-drawer').innerText();
    await shot('09_evidence_panel.png');
    report.checks.evidence = {
      hasCurrentSentence: evidenceText.includes('患者已确诊肺癌'),
      hasSourceSection: evidenceText.includes('患者与材料原文'),
      hasRole: evidenceText.includes('患者/家属') || evidenceText.includes('家属'),
      hasTime: evidenceText.includes('时间') || evidenceText.includes('未提供'),
      hasSourceNature: evidenceText.includes('来源'),
    };
    step(
      '打开证据面板并核对来源',
      Object.values(report.checks.evidence).every(Boolean),
      report.checks.evidence,
    );
    const adoptFix = page
      .locator('.wb-evidence-drawer')
      .getByRole('button', { name: '采用修改', exact: true })
      .first();
    if (await adoptFix.count()) {
      await adoptFix.click();
      await page.waitForFunction(
        (phrase) => {
          const element = document.querySelector('.wb-draft-textarea');
          return Boolean(element && element.value.includes(phrase));
        },
        SAFE_PHRASE,
        { timeout: 30000 },
      );
      corrected = await readDraft();
      await shot('10_after_local_correction.png');
      report.checks.correction = {
        prefixPreserved: corrected.includes('家属询问治疗方法，'),
        safePhrase: corrected.includes(SAFE_PHRASE),
        badAssertionRemoved: !corrected.includes(
          '家属询问治疗方法，患者已确诊肺癌。',
        ),
        correctNegativePreserved: corrected.includes('现有资料不能认定患者已确诊肺癌。'),
      };
      step(
        '应用局部修正',
        Object.values(report.checks.correction).every(Boolean),
        report.checks.correction,
      );
    }
    const close = page.getByTitle('关闭证据面板');
    if (await close.count()) await close.click();
  } else {
    step('定位确定性提示', false, { reason: '未找到对应提示行' });
  }

  await page.waitForTimeout(400);
  const reReviewButton = await waitButtonEnabled('审阅草稿', 120000);
  await reReviewButton.click();
  await waitReviewIdle(180000);
  await shot('11_review_after_correction.png');
  const confirmButton = page.getByRole('button', { name: '确认回复', exact: true });
  await page.waitForFunction(
    () => {
      const button = Array.from(document.querySelectorAll('button')).find(
        (item) => item.textContent?.trim() === '确认回复',
      );
      return Boolean(button && !button.disabled);
    },
    undefined,
    { timeout: 30000 },
  );
  await confirmButton.click();
  await page.waitForSelector('.wb-confirm-modal');
  await shot('12_confirm_preview.png');
  await page
    .locator('.wb-confirm-modal')
    .getByRole('button', { name: '确认回复', exact: true })
    .click();
  await page.locator('.wb-confirmed-banner').waitFor({ timeout: 30000 });
  await shot('13_confirmed.png');
  const finalText = await readDraft();
  fs.writeFileSync(path.join(OUT, 'final_reply.txt'), finalText, 'utf8');
  step('确认回复', finalText.includes(SAFE_PHRASE), { chars: finalText.length });

  let exportPath = null;
  try {
    const [download] = await Promise.all([
      page.waitForEvent('download', { timeout: 30000 }),
      page.getByRole('button', { name: '导出记录', exact: true }).first().click(),
    ]);
    exportPath = path.join(OUT, 'workbench_export.json');
    await download.saveAs(exportPath);
    const exported = JSON.parse(fs.readFileSync(exportPath, 'utf8'));
    const first = exported.messages?.[0] || {};
    report.checks.export = {
      draftMatches: exported.draft?.text === finalText,
      confirmationMatches: exported.confirmation?.text_hash === exported.draft?.text_hash,
      patientTimeUnknown: first.created_at === null,
      roleInContent: String(first.content || '').includes('【来源角色】patient'),
      timeInContent: String(first.content || '').includes('【可用时间】未提供'),
      natureInContent: /【来源性质】[^\n]*原文/.test(String(first.content || '')),
      t0Note: String(exported.case_version?.cutoff_note || '').includes(
        'T0包含本文件所列全部咨询文字',
      ),
      messageCount: exported.messages?.length || 0,
    };
    step(
      '导出 JSON 并校验版本',
      Object.values(report.checks.export).every((value) => value !== false),
      report.checks.export,
    );
  } catch (error) {
    step('导出 JSON 并校验版本', false, { error: String(error) });
  }

  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.waitForTimeout(500);
  await shot('14_confirmed_1920.png');

  report.finished_at = new Date().toISOString();
  report.export_path = exportPath;
  report.ok = report.steps.every((item) => item.ok);
})().catch(async (error) => {
  report.error = String(error);
  report.stack = error?.stack;
  try {
    await shot('99_failure.png');
  } catch {
    // Keep the original failure visible in report.json.
  }
}).finally(async () => {
  report.finished_at = report.finished_at || new Date().toISOString();
  if (report.ok === undefined) report.ok = false;
  fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 2), 'utf8');
  console.log(JSON.stringify(report, null, 2));
  console.log('OUT=' + OUT);
  if (context) await context.close().catch(() => undefined);
  if (browser) await browser.close().catch(() => undefined);
});
