const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5173';
const OUT = path.resolve(
  'outputs/medipeer_ui_evidence',
  process.env.EVIDENCE_RUN || 'run_20261202_full_flow',
);
const CHROME = 'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';

fs.mkdirSync(OUT, { recursive: true });

async function shot(page, name) {
  await page.screenshot({ path: path.join(OUT, name), fullPage: false });
  console.log('screenshot', name);
}

async function waitIdle(page, timeout = 240000) {
  await page.waitForFunction(
    () => !document.querySelector('.wb-save-state') ||
      !/正在|生成中|审阅中|保存中/.test(document.body.innerText),
    { timeout },
  );
}

(async () => {
  const result = {
    started_at: new Date().toISOString(),
    steps: [],
    api: {},
    reviews: [],
    errors: [],
  };
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const context = await browser.newContext({
    viewport: { width: 1366, height: 768 },
    acceptDownloads: true,
    locale: 'zh-CN',
  });
  const page = await context.newPage();
  const consoleErrors = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('response', async (response) => {
    const url = response.url();
    if (!/\/api\/cases\/[^/]+\/(intake-overview|drafts\/generate|review|confirm)/.test(url)) return;
    try {
      const body = await response.json();
      if (url.includes('/intake-overview')) result.api.overview = { status: response.status(), source_mode: body.source_mode, concerns: body.concerns?.length, range: body.range };
      if (url.includes('/drafts/generate')) result.api.generate = { status: response.status(), source_mode: body.source_mode, draft_version_no: body.draft?.version_no, run_id: body.run_id, elapsed_ms: body.elapsed_ms, model_error: body.model_error };
      if (url.includes('/review')) result.api.review = { status: response.status(), result_basis: body.summary?.result_basis, risk_count: body.summary?.risk_count, warning_count: body.summary?.warning_count, checked_sentences: body.summary?.checked_sentences, findings: body.findings?.length, model_error: body.summary?.model_error };
      if (url.includes('/confirm')) result.api.confirm = { status: response.status() };
    } catch (_) {}
  });

  await page.goto(BASE, { waitUntil: 'networkidle' });
  await page.fill('#login-username', 'demo');
  await page.fill('#login-password', 'demo1234');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForSelector('text=演示模板');
  await shot(page, '01_case_library.png');
  result.steps.push('登录并进入案例库');

  const lungTemplate = page.locator('article.template-item').filter({ hasText: '肺部咨询' }).first();
  await lungTemplate.getByRole('button', { name: '复制到我的案例' }).click();
  await page.waitForSelector('.wb-shell');
  await page.waitForFunction(() => location.hash.startsWith('#/case/'));
  const caseId = await page.evaluate(() => location.hash.split('/').pop());
  result.case_id = caseId;
  await page.waitForSelector('text=接诊概览');
  await page.waitForSelector('.wb-concern-row', { timeout: 180000 });
  await shot(page, '02_intake_overview.png');
  result.steps.push('打开肺部教学案例并载入接诊概览');

  await page.getByRole('button', { name: '查看全部材料' }).click();
  await page.waitForSelector('[aria-label="全部病例材料"]');
  const materialNote = await page.locator('[aria-label="全部病例材料"]').innerText();
  result.material_note_has_t0 = materialNote.includes(
    'T0包含本文件所列全部咨询文字，不代表真实入院截止点',
  );
  await shot(page, '03_materials_drawer.png');
  await page.getByTitle('关闭材料面板').click();
  result.steps.push('查看全部材料并核对 T0 范围说明');

  const generate = page.getByRole('button', { name: '生成接续回复' });
  await generate.click();
  await page.waitForSelector('.wb-generation-state');
  const started = Date.now();
  await page.waitForSelector('textarea.wb-draft-textarea', { timeout: 240000 });
  await page.waitForFunction(
    () => {
      const el = document.querySelector('textarea.wb-draft-textarea');
      return el && el.value.trim().length > 50;
    },
    null,
    { timeout: 240000 },
  );
  result.generation_wall_ms = Date.now() - started;
  const generatedDraft = await page.locator('textarea.wb-draft-textarea').inputValue();
  fs.writeFileSync(path.join(OUT, 'generated_draft.txt'), generatedDraft, 'utf8');
  await shot(page, '04_generated_draft.png');
  result.steps.push('真实生成接续回复');

  const tampered = generatedDraft.trimEnd() + '\n\n家属询问治疗方法，患者已确诊肺癌。';
  await page.locator('textarea.wb-draft-textarea').fill(tampered);
  const firstReview = page.waitForResponse(
    (response) => response.url().includes('/review') && response.request().method() === 'POST',
    { timeout: 240000 },
  );
  await page.getByRole('button', { name: '审阅草稿' }).click();
  const firstReviewResponse = await firstReview;
  const firstReviewBody = await firstReviewResponse.json();
  fs.writeFileSync(
    path.join(OUT, 'review_1_after_append.json'),
    JSON.stringify(firstReviewBody, null, 2),
    'utf8',
  );
  result.reviews.push({
    phase: 'append_confirmed_claim',
    summary: firstReviewBody.summary,
    findings: (firstReviewBody.findings || []).map((item) => ({
      problem_type: item.problem_type,
      severity: item.severity,
      conclusion: item.conclusion,
      bad_text: item.bad_text,
      candidate_text: item.candidate_text,
    })),
  });
  await page.waitForSelector('[aria-label="审阅结果"]');
  await page.waitForSelector('.wb-finding-row', { timeout: 30000 });
  await shot(page, '05_review_findings.png');
  const findingCount = await page.locator('.wb-finding-row').count();
  result.review_findings_ui = findingCount;
  result.steps.push('编辑加入已确诊表述并审阅');

  const diagnosisFinding = page.locator('.wb-finding-row').filter({ hasText: '确诊' }).first();
  const diagnosisText = await diagnosisFinding.innerText();
  result.diagnosis_finding = diagnosisText;
  await diagnosisFinding.click();
  await page.waitForSelector('[aria-label="审阅证据"]');
  const evidenceText = await page.locator('[aria-label="审阅证据"]').innerText();
  result.evidence_sections = {
    sentence: evidenceText.includes('当前核对句'),
    conclusion: evidenceText.includes('核对结论'),
    patient_basis: evidenceText.includes('患者与材料依据'),
    peer_opinion: evidenceText.includes('前序医生意见'),
    reason: evidenceText.includes('修改理由'),
    candidate: evidenceText.includes('候选修改'),
  };
  await shot(page, '06_evidence_panel.png');
  result.steps.push('打开对应审阅提示与证据面板');

  const candidateVisible = await page.locator('[aria-label="审阅证据"]').getByRole('button', { name: '采用修改' }).isVisible().catch(() => false);
  result.candidate_visible = candidateVisible;
  if (!candidateVisible) {
    const manual = await page.locator('[aria-label="审阅证据"]').innerText();
    result.candidate_manual_reason = manual.includes('无法可靠拆分错误子句');
  } else {
    const applyResponse = page.waitForResponse(
      (response) => response.url().includes('/apply-correction'),
      { timeout: 60000 },
    );
    await page.locator('[aria-label="审阅证据"]').getByRole('button', { name: '采用修改' }).click();
    const applyBody = await (await applyResponse).json();
    await page.waitForSelector('[aria-label="审阅证据"]', { state: 'detached', timeout: 60000 });
    result.correction_record = {
      finding: {
        sentence_text: firstReviewBody.findings?.find((item) => item.problem_type === 'certainty_upgrade')?.draft_sentence_text,
        conclusion: firstReviewBody.findings?.find((item) => item.problem_type === 'certainty_upgrade')?.conclusion,
        bad_text: firstReviewBody.findings?.find((item) => item.problem_type === 'certainty_upgrade')?.locator?.bad_text,
        candidate_text: firstReviewBody.findings?.find((item) => item.problem_type === 'certainty_upgrade')?.candidate_text,
      },
      apply: {
        changed: applyBody.changed,
        manual_confirmation_required: applyBody.manual_confirmation_required,
        review_stale: applyBody.review_stale,
        message: applyBody.message,
        previous_text: applyBody.previous_text,
        updated_text: applyBody.updated_text,
      },
    };
  }
  await page.waitForTimeout(800);
  const correctedDraft = await page.locator('textarea.wb-draft-textarea').inputValue();
  fs.writeFileSync(path.join(OUT, 'corrected_draft.txt'), correctedDraft, 'utf8');
  result.correction = {
    keeps_prefix: correctedDraft.includes('家属询问治疗方法，'),
    removes_confirmed: !correctedDraft.includes('患者已确诊肺癌。'),
    notice: await page.locator('.wb-alert.is-notice').innerText().catch(() => ''),
  };
  await shot(page, '07_local_correction.png');
  result.steps.push('采用局部修正并检查前半句保留');

  const secondReview = page.waitForResponse(
    (response) => response.url().includes('/review') && response.request().method() === 'POST',
    { timeout: 240000 },
  );
  await page.getByRole('button', { name: '审阅草稿' }).click();
  const secondReviewResponse = await secondReview;
  const secondReviewBody = await secondReviewResponse.json();
  fs.writeFileSync(
    path.join(OUT, 'review_2_after_correction.json'),
    JSON.stringify(secondReviewBody, null, 2),
    'utf8',
  );
  result.reviews.push({
    phase: 'after_local_correction',
    summary: secondReviewBody.summary,
    findings: (secondReviewBody.findings || []).map((item) => ({
      problem_type: item.problem_type,
      severity: item.severity,
      conclusion: item.conclusion,
      bad_text: item.bad_text,
      candidate_text: item.candidate_text,
    })),
  });
  if (result.correction_record) {
    result.correction_record.recheck = {
      result_basis: secondReviewBody.summary?.result_basis,
      risk_count: secondReviewBody.summary?.risk_count,
      warning_count: secondReviewBody.summary?.warning_count,
      certainty_upgrade_resolved: !(secondReviewBody.findings || []).some(
        (item) => item.problem_type === 'certainty_upgrade',
      ),
      prefix_kept: (await page.locator('textarea.wb-draft-textarea').inputValue()).includes(
        '家属询问治疗方法，',
      ),
    };
    fs.writeFileSync(
      path.join(OUT, 'correction_record.json'),
      JSON.stringify(result.correction_record, null, 2),
      'utf8',
    );
  }
  await page.waitForTimeout(1000);
  await shot(page, '07b_review_after_correction.png');
  result.second_review_ui = {
    review_visible: await page.locator('[aria-label="审阅结果"]').isVisible().catch(() => false),
    summary_text: await page.locator('[aria-label="审阅结果"]').innerText().catch(() => ''),
  };
  result.steps.push('修正后重新审阅并保留联合审阅截图');
  const confirmButton = page.getByRole('button', { name: '确认回复', exact: true });
  await confirmButton.waitFor({ state: 'visible' });
  result.confirm_enabled_after_rereview = await confirmButton.isEnabled();
  await confirmButton.click();
  await page.waitForSelector('[aria-label="确认回复"][role="dialog"]');
  await shot(page, '08_confirm_preview.png');
  await page.locator('[aria-label="确认回复"][role="dialog"]').getByRole('button', { name: '确认回复' }).click();
  await page.waitForSelector('.wb-confirmed-banner', { timeout: 60000 });
  await shot(page, '09_confirmed.png');
  result.steps.push('重新审阅并确认回复');

  await page.getByRole('button', { name: '复制回复' }).click();
  result.copy_notice = await page.locator('.wb-alert.is-notice').innerText().catch(() => '');

  const downloads = [];
  for (const [name, label] of [['json', 'JSON'], ['markdown', 'Markdown']]) {
    const downloadPromise = page.waitForEvent('download');
    await page.getByRole('button', { name: label, exact: true }).click();
    const download = await downloadPromise;
    const target = path.join(OUT, download.suggestedFilename());
    await download.saveAs(target);
    downloads.push({ format: name, file: target });
  }
  result.downloads = downloads;
  result.steps.push('复制回复并导出 JSON / Markdown');

  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('textarea.wb-draft-textarea');
  const reloadedDraft = await page.locator('textarea.wb-draft-textarea').inputValue();
  result.reload = {
    draft_persisted: reloadedDraft.includes('家属询问治疗方法，'),
    confirmed_banner: await page.locator('.wb-confirmed-banner').isVisible().catch(() => false),
  };
  await shot(page, '10_reload_persisted.png');
  result.steps.push('刷新恢复已保存状态');

  result.console_errors = consoleErrors;
  result.finished_at = new Date().toISOString();
  fs.writeFileSync(path.join(OUT, 'ui_flow_result.json'), JSON.stringify(result, null, 2), 'utf8');
  console.log(JSON.stringify(result, null, 2));
  await browser.close();
})().catch(async (error) => {
  fs.writeFileSync(path.join(OUT, 'ui_flow_error.txt'), String(error && error.stack || error), 'utf8');
  console.error(error);
  process.exit(1);
});
