const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5173';
const OUT = path.resolve(
  'outputs/medipeer_ui_evidence',
  process.env.EVIDENCE_RUN || 'run_20261202_supplement_guards',
);
const CHROME = 'C:\\Users\\admin\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1248\\chrome-headless-shell-win64\\chrome-headless-shell.exe';
const CASE_A = '2a21932eb20a446daad9ceecb3409e8c';
const CASE_B = '51aec7cb4261485282a24eb949e33647';

fs.mkdirSync(OUT, { recursive: true });

async function openCase(page, caseId) {
  await page.evaluate((id) => {
    location.hash = `#/case/${id}`;
  }, caseId);
  await page.waitForSelector('textarea.wb-draft-textarea');
  await page.waitForTimeout(600);
}

(async () => {
  const result = { started_at: new Date().toISOString(), steps: [] };
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const context = await browser.newContext({
    viewport: { width: 1366, height: 768 },
    locale: 'zh-CN',
    permissions: ['clipboard-read', 'clipboard-write'],
  });
  const page = await context.newPage();
  await page.goto(BASE, { waitUntil: 'networkidle' });
  await page.fill('#login-username', 'demo');
  await page.fill('#login-password', 'demo1234');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForSelector('text=演示模板');

  await openCase(page, CASE_A);
  const draftA = await page.locator('textarea.wb-draft-textarea').inputValue();
  result.case_a = {
    id: CASE_A,
    draft_chars: draftA.length,
    confirmed: await page.locator('.wb-confirmed-banner').isVisible(),
  };
  await page.evaluate(() => {
    const clipboard = navigator.clipboard;
    if (!clipboard?.writeText) return;
    const original = clipboard.writeText.bind(clipboard);
    clipboard.writeText = async (text) => {
      window.__medipeerCopiedText = text;
      return original(text);
    };
  });
  await page.getByRole('button', { name: '复制回复' }).click();
  await page.waitForFunction(
    () => document.querySelector('.wb-alert.is-notice')?.innerText.includes('已复制'),
    null,
    { timeout: 10000 },
  );
  result.copy_notice = await page.locator('.wb-alert.is-notice').innerText();
  const clipboard = await page.evaluate(() => navigator.clipboard.readText());
  const copiedText = await page.evaluate(() => window.__medipeerCopiedText || '');
  result.clipboard_matches_draft = copiedText.trim() === draftA.trim();
  result.captured_clipboard_chars = copiedText.length;
  result.os_clipboard_matches_draft = clipboard.trim() === draftA.trim();
  result.steps.push('复制回复并读取剪贴板');

  await openCase(page, CASE_B);
  const draftB = await page.locator('textarea.wb-draft-textarea').inputValue();
  result.case_b = {
    id: CASE_B,
    draft_chars: draftB.length,
    confirmed: await page.locator('.wb-confirmed-banner').isVisible().catch(() => false),
    differs_from_a: draftB !== draftA,
    contains_a_only_text: draftB.includes('多家匿名医生认为右下肺占位'),
  };
  result.steps.push('打开第二个病例检查草稿隔离');

  await openCase(page, CASE_A);
  result.return_to_a = {
    confirmed: await page.locator('.wb-confirmed-banner').isVisible(),
    draft_matches: (await page.locator('textarea.wb-draft-textarea').inputValue()) === draftA,
  };
  result.steps.push('切回第一个病例检查状态恢复');

  await openCase(page, CASE_B);
  const draftBeforeFailure = await page.locator('textarea.wb-draft-textarea').inputValue();
  await page.waitForFunction(
    () => {
      const button = [...document.querySelectorAll('button')].find((item) =>
        item.textContent?.includes('重新生成'),
      );
      return Boolean(button && !button.disabled);
    },
    null,
    { timeout: 180000 },
  );
  await page.route('**/api/cases/*/drafts/generate', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.fulfill({
      status: 504,
      contentType: 'application/json',
      body: JSON.stringify({ detail: '上游模型超时' }),
    });
  });
  await page.getByRole('button', { name: '重新生成' }).click();
  await page.waitForSelector('[aria-label="生成候选回复"]');
  await page.locator('[aria-label="生成候选回复"]').getByRole('button', { name: '保留现有版本并生成' }).click();
  await page.waitForSelector('.wb-alert.is-error', { timeout: 30000 });
  await page.waitForFunction(
    () => !document.querySelector('.wb-generation-state'),
    null,
    { timeout: 10000 },
  );
  result.failure_state = {
    error: await page.locator('.wb-alert.is-error').innerText(),
    waiting_ended: !(await page.locator('.wb-generation-state').isVisible().catch(() => false)),
    draft_unchanged: (await page.locator('textarea.wb-draft-textarea').inputValue()) === draftBeforeFailure,
  };
  await page.screenshot({ path: path.join(OUT, '01_generation_failure.png') });
  await page.unroute('**/api/cases/*/drafts/generate');
  result.steps.push('模拟上游超时检查等待态收尾');

  await page.getByTitle('更多操作').click();
  await page.locator('.wb-menu').getByRole('button', { name: '补充材料', exact: true }).click();
  await page.waitForSelector('[aria-label="补充材料"]');
  const supplementText = '家属补充：第二次CT报告原件仍未提供，已预约胸外科门诊；病理检查是否完成待核实。';
  await page.locator('[aria-label="补充材料"] textarea').fill(supplementText);
  const supplementResponsePromise = page.waitForResponse(
    (r) => r.url().includes('/supplements') && r.request().method() === 'POST',
    { timeout: 60000 },
  );
  await page.locator('[aria-label="补充材料"]').getByRole('button', { name: '保存为新版本' }).click();
  const supplementResponse = await supplementResponsePromise;
  const supplement = await supplementResponse.json();
  await page.waitForSelector('[aria-label="补充材料"]', { state: 'detached', timeout: 240000 });
  await page.waitForFunction(
    () => document.querySelector('.wb-alert.is-notice')?.innerText.includes('补充材料已保存'),
    null,
    { timeout: 240000 },
  );
  await page.waitForTimeout(1000);
  const versionChip = await page.locator('.wb-topbar .wb-version-chip').innerText();
  result.supplement = {
    response_status: supplementResponse.status(),
    message_id: supplement.message_id,
    case_version_id: supplement.case_version_id,
    version_chip: versionChip,
    draft_unchanged: (await page.locator('textarea.wb-draft-textarea').inputValue()) === draftBeforeFailure,
    confirmation_cleared: !(await page.locator('.wb-confirmed-banner').isVisible().catch(() => false)),
  };

  await page.getByRole('button', { name: '查看全部材料' }).click();
  await page.waitForSelector('[aria-label="全部病例材料"]');
  const materialsText = await page.locator('[aria-label="全部病例材料"]').innerText();
  result.supplement.visible_in_materials = materialsText.includes(supplementText);
  result.supplement.source_time_unknown = materialsText.includes('时间未提供');
  result.supplement.uploader_visible = materialsText.includes('上传者：');
  await page.screenshot({ path: path.join(OUT, '02_supplement_saved.png') });
  await page.getByTitle('关闭材料面板').click();

  const token = await page.evaluate(() => localStorage.getItem('medipeer.auth.token'));
  const replay = await page.evaluate(async ({ caseId, token, focusMessageId }) => {
    const response = await fetch(`/api/cases/${caseId}/replay`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ focus_message_id: focusMessageId, review_context: 'replay' }),
    });
    return { status: response.status, body: await response.json() };
  }, { caseId: CASE_B, token, focusMessageId: supplement.message_id });
  const visibleIds = (replay.body.visible_messages || []).map((item) => item.id);
  result.strict_replay = {
    status: replay.status,
    supplement_visible: visibleIds.includes(supplement.message_id),
    visible_count: visibleIds.length,
    order_quality: replay.body.order_quality,
    focus_has_source_time: Boolean(supplement.source_time),
  };
  result.steps.push('保存无来源时间的补充材料并验证严格历史前序不回填');

  const knownTime = await page.evaluate(async ({ caseId, token }) => {
    const response = await fetch(`/api/cases/${caseId}/supplements`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        content: '家属补充：第二次CT报告原件仍未提供，已预约胸外科门诊；病理检查是否完成待核实。',
        role: 'patient',
        source_type: 'family_dictation',
        speaker_name: '患者家属',
        source_time: '2026-12-02T13:10:00+08:00',
        source_nature: '家属口述补充材料',
        uploader_name: '演示医生',
        original_author: '患者家属',
      }),
    });
    return { status: response.status, body: await response.json() };
  }, { caseId: CASE_B, token });
  const lastDoctorId = 'wy_msg_93464392783396864_17_ebUXB105504610';
  const scopedReplay = await page.evaluate(async ({ caseId, token, focusMessageId }) => {
    const request = async (reviewContext) => {
      const response = await fetch(`/api/cases/${caseId}/replay`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          focus_message_id: focusMessageId,
          review_context: reviewContext,
        }),
      });
      return { status: response.status, body: await response.json() };
    };
    return {
      replay: await request('replay'),
      current: await request('current'),
    };
  }, { caseId: CASE_B, token, focusMessageId: lastDoctorId });
  const replayIds = (scopedReplay.replay.body.visible_messages || []).map((item) => item.id);
  const currentIds = (scopedReplay.current.body.visible_messages || []).map((item) => item.id);
  result.known_time_supplement = {
    status: knownTime.status,
    message_id: knownTime.body.message_id,
    case_version_id: knownTime.body.case_version_id,
  };
  result.scoped_replay = {
    strict_status: scopedReplay.replay.status,
    strict_supplement_visible: replayIds.includes(knownTime.body.message_id),
    strict_visible_count: replayIds.length,
    current_status: scopedReplay.current.status,
    current_supplement_visible: currentIds.includes(knownTime.body.message_id),
    current_visible_count: currentIds.length,
  };
  result.steps.push('补充已知来源时间材料并验证当前版本可见、严格前序不可见');

  const activity = await page.evaluate(async ({ caseId, token }) => {
    const response = await fetch(`/api/cases/${caseId}/activity`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    return await response.json();
  }, { caseId: CASE_B, token });
  result.supplement.activity_has_uploader = (activity.supplements || []).some(
    (item) => Boolean(item.uploader_name),
  );

  fs.writeFileSync(path.join(OUT, 'supplement_guard_result.json'), JSON.stringify(result, null, 2), 'utf8');
  console.log(JSON.stringify(result, null, 2));
  await browser.close();
})().catch((error) => {
  fs.writeFileSync(path.join(OUT, 'error.txt'), String(error && error.stack || error), 'utf8');
  console.error(error);
  process.exit(1);
});
