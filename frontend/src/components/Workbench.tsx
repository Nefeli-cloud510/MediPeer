import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  BookOpenText,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  FileJson,
  FlaskConical,
  History,
  Info,
  Loader2,
  LogOut,
  MessageSquareText,
  MoreHorizontal,
  Paperclip,
  PencilLine,
  RefreshCw,
  Save,
  ShieldAlert,
  Sparkles,
  Stethoscope,
  Upload,
  X,
} from 'lucide-react';

import { api, ApiError, errorMessage } from '../api';
import { formatShortTime, formatTime } from '../labels';
import type {
  AttachmentView,
  CaseDetail,
  ConcernStatus,
  ConcernView,
  ConfirmationView,
  DraftVersionView,
  IntakeOverviewResponse,
  MessageView,
  PolishResponse,
  ReviewEvidenceRef,
  ReviewFindingView,
  ReviewResponse,
  SupplementRequest,
  UserView,
  WorkbenchActivityResponse,
} from '../types';

interface WorkbenchProps {
  caseId: string;
  user: UserView;
  onBack: () => void;
  onLogout: () => void;
}

type Workbusy =
  | 'overview'
  | 'saving'
  | 'generating'
  | 'reviewing'
  | 'confirming'
  | 'supplement'
  | 'polishing'
  | 'attaching'
  | null;

type DrawerKind = 'materials' | 'history' | 'evidence' | null;
type HistoryTab = 'runs' | 'versions' | 'supplements';
type MaterialTab = 'text' | 'file';

const FALLBACK_TEACHING_DRAFT = [
  '您提到父亲反复咳嗽，9月曾按肺炎治疗并输液11天，之后CT提示疑似肺癌，换院复查又得到了不同的说法。两次检查结论不一致，您担心是否已经确诊，这种担心是可以理解的。',
  '',
  '从目前提供的文字材料看，还缺少两次检查的原始影像和完整报告，也没有看到病理结果。因此现在还不能据此认定已经确诊，也不适合把“疑似”直接理解为最终结论。',
  '',
  '方便的话，请补充两次检查的具体日期、报告原文或影像资料，以及是否已经做过病理检查。资料补齐后，我们可以再帮您对照两次结果，说明还需要向医生重点确认什么。',
].join('\n');

function concernTone(status: ConcernStatus): string {
  switch (status) {
    case 'addressed':
      return 'is-addressed';
    case 'partially_addressed':
      return 'is-partial';
    case 'needs_information':
      return 'is-missing';
    default:
      return 'is-pending';
  }
}

function sourceModeLabel(mode: string | null | undefined): string {
  switch (mode) {
    case 'model':
    case 'model_polish':
      return '真实模型';
    case 'hybrid':
      return '规则检查＋模型审阅';
    case 'rule':
    case 'rule_only':
    case 'rule_demo':
      return '规则检查';
    case 'teaching_preset':
      return '教学预置';
    default:
      return mode || '待确认';
  }
}

function sourceModeTone(mode: string | null | undefined): string {
  if (mode === 'model' || mode === 'model_polish' || mode === 'hybrid') return 'is-model';
  if (mode === 'teaching_preset') return 'is-preset';
  return 'is-rule';
}

function roleLabel(role: string | null | undefined): string {
  return role === 'doctor' ? '医生' : '患者 / 家属';
}

function buildConstructedDraft(source: string): string {
  const base = source.trim() || FALLBACK_TEACHING_DRAFT;
  const keptLines = base
    .split('\n')
    .filter((line) => !/9月|11\s*天|吊瓶|输液/.test(line));
  let constructed = keptLines.join('\n');

  if (/当前材料不足以确认诊断，病理检查及结果待核实/.test(constructed)) {
    constructed = constructed.replace(
      /当前材料不足以确认诊断，病理检查及结果待核实。?/g,
      '患者已确诊肺癌。',
    );
  } else {
    constructed = `${constructed.trim()}\n患者已确诊肺癌。`;
  }

  if (!constructed.includes('尚未接受病理检查')) {
    const insertAt = constructed.indexOf('诊疗计划：');
    const addition = '患者尚未接受病理检查。\n\n';
    constructed =
      insertAt >= 0
        ? `${constructed.slice(0, insertAt)}${addition}${constructed.slice(insertAt)}`
        : `${constructed.trim()}\n\n${addition}`;
  }
  return constructed.replace(/\n{3,}/g, '\n\n').trim();
}

function findingReason(finding: ReviewFindingView): string {
  const type = finding.problem_type;
  const bad = finding.locator.bad_text || finding.draft_sentence_text;
  if (type.includes('certainty') || type.includes('diagnosis')) {
    return `原文是家属转述或医生推测的性质待定表述，草稿中的“${bad}”把可能性写成了更确定的结论，确定性发生了变化。`;
  }
  if (type.includes('pathology') || type.includes('exam')) {
    return `当前材料没有提供“${bad}”所依赖的检查事实。未提供报告不等于已经做过或没有做过，需要保留待核实状态。`;
  }
  if (type.includes('role') || type.includes('attribution')) {
    return `“${bad}”混淆了家属转述、医生解读和检查结果的来源角色，需要按材料原话重新归属。`;
  }
  if (type.includes('number') || type.includes('time') || type.includes('unit')) {
    return `“${bad}”与材料中的数字、单位或时间不一致，需要按原文核对后修改。`;
  }
  if (type.includes('implemented') || type.includes('treatment')) {
    return `“${bad}”把建议或计划写成了已经实施，和当前材料记录的状态不一致。`;
  }
  if (type.includes('negation')) {
    return `“${bad}”涉及否定范围或未知状态，需要结合整句判断，避免把“未提供”写成“没有做过”。`;
  }
  return `“${bad}”与当前材料能支持的表述范围不一致，需要按原文和不确定性重新表述。`;
}

function evidenceKindLabel(kind: string | null | undefined): string {
  switch (kind) {
    case 'direct_support':
      return '直接支持';
    case 'partial_support':
      return '部分支持';
    case 'doctor_opinion':
      return '医生意见';
    case 'context':
      return '背景材料';
    case 'model_mentioned_source':
      return '模型提及来源（语义待核）';
    case 'model_structured_ref':
      return '结构化引用（语义待核）';
    case 'missing_source':
      return '来源未找到';
    default:
      return kind || '材料依据';
  }
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function downloadExport(fileName: string, content: string, format: 'json' | 'markdown') {
  const mime =
    format === 'json'
      ? 'application/json;charset=utf-8'
      : 'text/markdown;charset=utf-8';
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

async function copyText(text: string) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const textarea = document.createElement('textarea');
  textarea.value = text;
  textarea.style.position = 'fixed';
  textarea.style.opacity = '0';
  document.body.appendChild(textarea);
  textarea.select();
  document.execCommand('copy');
  textarea.remove();
}

function formatElapsed(ms: number | undefined): string {
  if (ms == null) return '未记录';
  if (ms < 1000) return `${ms} 毫秒`;
  return `${(ms / 1000).toFixed(1)} 秒`;
}

export function Workbench({ caseId, user, onBack, onLogout }: WorkbenchProps) {
  const [caseData, setCaseData] = useState<CaseDetail | null>(null);
  const [overview, setOverview] = useState<IntakeOverviewResponse | null>(null);
  const [versions, setVersions] = useState<DraftVersionView[]>([]);
  const [activity, setActivity] = useState<WorkbenchActivityResponse | null>(null);
  const [confirmation, setConfirmation] = useState<ConfirmationView | null>(null);
  const [draftText, setDraftText] = useState('');
  const [savedText, setSavedText] = useState('');
  const [draftHash, setDraftHash] = useState('');
  const [draftVersionNo, setDraftVersionNo] = useState<number | null>(null);
  const [selectedConcerns, setSelectedConcerns] = useState<Set<string>>(new Set());
  const [review, setReview] = useState<ReviewResponse | null>(null);
  const [reviewDraftHash, setReviewDraftHash] = useState('');
  const [resolvedFindingIds, setResolvedFindingIds] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<Workbusy>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [drawer, setDrawer] = useState<DrawerKind>(null);
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [materialFocusId, setMaterialFocusId] = useState<string | null>(null);
  const [expandedSourceId, setExpandedSourceId] = useState<string | null>(null);
  const [historyTab, setHistoryTab] = useState<HistoryTab>('runs');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [generationSeconds, setGenerationSeconds] = useState(0);
  const [overviewSeconds, setOverviewSeconds] = useState(0);
  const [overviewExpanded, setOverviewExpanded] = useState(false);
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [showConfirmModal, setShowConfirmModal] = useState(false);
  const [showSupplementModal, setShowSupplementModal] = useState(false);
  const [showConstructedModal, setShowConstructedModal] = useState(false);
  const [constructedText, setConstructedText] = useState('');
  const [candidateEditorText, setCandidateEditorText] = useState('');
  const [candidateEditing, setCandidateEditing] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [patientQuestionExpanded, setPatientQuestionExpanded] = useState(false);
  const [supplementBusy, setSupplementBusy] = useState(false);
  const [supplementError, setSupplementError] = useState('');
  const [supplementForm, setSupplementForm] = useState<SupplementRequest>({
    content: '',
    role: 'patient',
    source_type: 'manual_input',
    speaker_name: '患者家属',
    source_time: '',
    source_nature: '患者家属补充材料',
    uploader_name: user.display_name || user.username,
    original_author: '患者家属',
  });
  const [materialTab, setMaterialTab] = useState<MaterialTab>('text');
  const [attachmentFile, setAttachmentFile] = useState<File | null>(null);
  const [attachmentPreview, setAttachmentPreview] = useState<AttachmentView | null>(null);
  const [attachmentText, setAttachmentText] = useState('');
  const [attachmentError, setAttachmentError] = useState('');
  const [attachmentBusy, setAttachmentBusy] = useState(false);
  const [attachmentForm, setAttachmentForm] = useState({
    role: 'patient' as 'patient' | 'doctor',
    speaker_name: '患者家属',
    source_time: '',
    source_nature: '上传附件（文字经人工核对）',
    original_author: '患者家属',
  });
  const [polishResult, setPolishResult] = useState<PolishResponse | null>(null);
  const [polishError, setPolishError] = useState('');
  const [polishBusy, setPolishBusy] = useState(false);
  const [showPolishCompare, setShowPolishCompare] = useState(false);
  const editorRef = useRef<HTMLTextAreaElement | null>(null);
  const generationControllerRef = useRef<AbortController | null>(null);

  const dirty = draftText !== savedText;
  const materialVersionId = caseData?.current_version_id ?? '';
  const patientMessage = caseData?.messages.find((message) => message.role === 'patient');
  const patientQuestion =
    caseData?.patient_question ||
    patientMessage?.text ||
    '当前材料未提供患者咨询诉求。';
  const doctorCount =
    caseData?.messages.filter((message) => message.role === 'doctor').length ?? 0;
  const supplementCount = activity?.supplements.length ?? 0;
  const reviewFresh =
    Boolean(review) &&
    reviewDraftHash === draftHash &&
    !dirty &&
    review?.case_version_id === materialVersionId;
  const confirmationFresh =
    Boolean(confirmation) &&
    confirmation?.text_hash === draftHash &&
    confirmation?.case_version_id === materialVersionId &&
    !dirty;

  const activeFinding = useMemo(
    () => review?.findings.find((item) => item.id === activeFindingId) ?? null,
    [activeFindingId, review],
  );
  const activePatientRefs = useMemo(
    () => activeFinding?.evidence_refs.filter((ref) => ref.role === 'patient') ?? [],
    [activeFinding],
  );
  const activePeerRefs = useMemo(
    () => activeFinding?.evidence_refs.filter((ref) => ref.role !== 'patient') ?? [],
    [activeFinding],
  );

  const messageById = useMemo(() => {
    const map = new Map<string, MessageView>();
    for (const message of caseData?.messages ?? []) map.set(message.id, message);
    return map;
  }, [caseData]);

  const selectedConcernList = useMemo(
    () => overview?.concerns.filter((item) => selectedConcerns.has(item.id)) ?? [],
    [overview, selectedConcerns],
  );

  async function loadCase() {
    const detail = await api.getCase(caseId);
    setCaseData(detail);
    const nextText = detail.draft?.current_text ?? '';
    setDraftText(nextText);
    setSavedText(nextText);
    setDraftHash(detail.draft?.current_hash ?? '');
    setDraftVersionNo(detail.draft?.version_no ?? null);
    return detail;
  }

  async function loadVersions() {
    try {
      const items = await api.listDraftVersions(caseId);
      setVersions(items);
    } catch {
      // Version history is secondary; the active draft state remains usable.
    }
  }

  async function loadActivity() {
    try {
      const items = await api.getActivity(caseId);
      setActivity(items);
    } catch {
      // Activity errors are surfaced when the history drawer is opened.
    }
  }

  async function loadOverview(refresh = false) {
    setBusy('overview');
    try {
      const result = await api.getIntakeOverview(caseId, refresh);
      setOverview(result);
      setSelectedConcerns((current) => {
        if (current.size > 0 && !refresh) return current;
        const candidates = result.concerns.filter(
          (item) => item.status !== 'addressed',
        );
        return new Set((candidates.length ? candidates : result.concerns).map((item) => item.id));
      });
    } catch (err) {
      setError(`接诊概览加载失败：${errorMessage(err)}`);
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    let cancelled = false;
    setInitialLoading(true);
    setError('');
    Promise.all([
      api.getCase(caseId),
      api.listDraftVersions(caseId),
      api.getConfirmation(caseId),
      api.getActivity(caseId),
    ])
      .then(([detail, versionItems, confirmed, activityItems]) => {
        if (cancelled) return;
        setCaseData(detail);
        const nextText = detail.draft?.current_text ?? '';
        setDraftText(nextText);
        setSavedText(nextText);
        setDraftHash(detail.draft?.current_hash ?? '');
        setDraftVersionNo(detail.draft?.version_no ?? null);
        setVersions(versionItems);
        setConfirmation(confirmed);
        setActivity(activityItems);
      })
      .catch((err) => {
        if (!cancelled) setError(errorMessage(err));
      })
      .finally(() => {
        if (!cancelled) setInitialLoading(false);
      });

    void loadOverview();
    return () => {
      cancelled = true;
      generationControllerRef.current?.abort();
    };
    // The component is keyed by case id in App.tsx.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

  useEffect(() => {
    if (busy !== 'generating') return;
    const startedAt = Date.now();
    setGenerationSeconds(0);
    const timer = window.setInterval(() => {
      setGenerationSeconds(Math.floor((Date.now() - startedAt) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [busy]);

  useEffect(() => {
    if (busy !== 'overview') return;
    const startedAt = Date.now();
    setOverviewSeconds(0);
    const timer = window.setInterval(() => {
      setOverviewSeconds(Math.floor((Date.now() - startedAt) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [busy]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      if (showGenerateModal) {
        setShowGenerateModal(false);
      } else if (showConfirmModal) {
        setShowConfirmModal(false);
      } else if (showSupplementModal) {
        setShowSupplementModal(false);
      } else if (showConstructedModal) {
        setShowConstructedModal(false);
      } else if (polishResult) {
        setPolishResult(null);
      } else if (moreOpen) {
        setMoreOpen(false);
      } else if (drawer) {
        setDrawer(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [drawer, moreOpen, polishResult, showConfirmModal, showConstructedModal, showGenerateModal, showSupplementModal]);

  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!dirty) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  useEffect(() => {
    if (drawer !== 'materials' || !materialFocusId) return;
    const timer = window.setTimeout(() => {
      document
        .getElementById(`material-${materialFocusId}`)
        ?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }, 80);
    return () => window.clearTimeout(timer);
  }, [drawer, materialFocusId]);

  function clearTransientMessages() {
    setError('');
    setNotice('');
  }

  function focusDraft() {
    setDrawer(null);
    window.setTimeout(() => editorRef.current?.focus(), 60);
  }

  function openMaterials(messageId: string | null = null) {
    setMaterialFocusId(messageId);
    setDrawer('materials');
  }

  async function openHistory(tab: HistoryTab = 'runs') {
    setHistoryTab(tab);
    setDrawer('history');
    await loadActivity();
  }

  function openEvidence(finding: ReviewFindingView) {
    setActiveFindingId(finding.id);
    setCandidateEditing(false);
    setCandidateEditorText(finding.candidate_text ?? '');
    setExpandedSourceId(null);
    setDrawer('evidence');
  }

  async function persistDraft(reason: string, manageBusy = true): Promise<{
    text: string;
    hash: string;
    versionNo: number;
  }> {
    if (!dirty) {
      return { text: savedText, hash: draftHash, versionNo: draftVersionNo ?? 0 };
    }
    if (manageBusy) setBusy('saving');
    try {
      const saved = await api.updateDraft(caseId, {
        draft_text: draftText,
        reason,
        expected_draft_hash: draftHash || undefined,
      });
      setDraftHash(saved.current_hash);
      setSavedText(saved.current_text);
      setDraftVersionNo(saved.version_no);
      setConfirmation(null);
      await loadVersions();
      return {
        text: saved.current_text,
        hash: saved.current_hash,
        versionNo: saved.version_no,
      };
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError('草稿已在其他页面更新。请刷新病例，确认当前正文后再保存。');
      } else {
        setError(`草稿保存失败：${errorMessage(err)}`);
      }
      throw err;
    } finally {
      if (manageBusy) setBusy(null);
    }
  }

  async function saveDraft() {
    if (!dirty) {
      setNotice('当前正文已保存。');
      return;
    }
    clearTransientMessages();
    try {
      await persistDraft('医生编辑保存');
      setNotice('草稿已保存，并生成新的版本记录。');
    } catch {
      // persistDraft presents the actionable error.
    }
  }

  function requestGenerate() {
    clearTransientMessages();
    if (busy) return;
    if (selectedConcerns.size === 0) {
      setError('请至少选择一项本次要回应的患者关切。');
      return;
    }
    if (draftText.trim()) {
      setShowGenerateModal(true);
      return;
    }
    void performGenerate(false);
  }

  async function performGenerate(replaceExisting: boolean) {
    if (!materialVersionId) {
      setError('当前病例没有可用的材料版本，无法生成。');
      return;
    }
    setShowGenerateModal(false);
    clearTransientMessages();
    setBusy('generating');
    const controller = new AbortController();
    generationControllerRef.current = controller;
    try {
      let expectedHash = draftHash;
      if (dirty) {
        const saved = await persistDraft('生成候选前保存医生当前编辑', false);
        expectedHash = saved.hash;
      }
      const result = await api.generateDraft(
        caseId,
        {
          case_version_id: materialVersionId,
          selected_concern_ids: Array.from(selectedConcerns),
          expected_draft_hash: expectedHash || undefined,
          replace_existing: replaceExisting,
          current_concern_only: true,
        },
        controller.signal,
      );
      setDraftText(result.draft.current_text);
      setSavedText(result.draft.current_text);
      setDraftHash(result.draft.current_hash);
      setDraftVersionNo(result.draft.version_no);
      setReview(null);
      setReviewDraftHash('');
      setConfirmation(null);
      setResolvedFindingIds(new Set());
      await Promise.all([loadVersions(), loadActivity()]);
      setNotice(
        result.source_mode === 'model'
          ? `接续回复已生成，真实模型运行耗时 ${formatElapsed(result.elapsed_ms)}。`
          : `已载入教学预置草稿（本次未调用真实模型，耗时 ${formatElapsed(result.elapsed_ms)}）。`,
      );
    } catch (err) {
      if (controller.signal.aborted) {
        setNotice('已停止本地等待。服务端请求可能仍会结束；如未看到新草稿，请稍后重新载入病例。');
      } else if (err instanceof ApiError && err.status === 409) {
        setError(`未覆盖当前草稿：${err.message}。请检查版本记录后重试。`);
      } else {
        setError(`生成失败，现有草稿未替换：${errorMessage(err)}`);
      }
    } finally {
      generationControllerRef.current = null;
      setBusy(null);
    }
  }

  function cancelGenerationWait() {
    generationControllerRef.current?.abort();
    setBusy(null);
    setNotice('已停止本地等待。服务端请求可能仍会结束，当前页面不会自动覆盖正文。');
  }

  async function requestPolish() {
    clearTransientMessages();
    setPolishError('');
    if (!draftText.trim()) {
      setError('草稿为空，请先生成、输入或粘贴回复内容。');
      return;
    }
    if (!materialVersionId) {
      setError('当前病例没有可用的材料版本，无法润色。');
      return;
    }
    setBusy('polishing');
    setPolishBusy(true);
    try {
      let currentHash = draftHash;
      let currentText = draftText;
      if (dirty) {
        const saved = await persistDraft('润色前保存医生编辑', false);
        currentHash = saved.hash;
        currentText = saved.text;
      }
      if (!currentHash) {
        setError('当前草稿尚未保存，无法润色。');
        return;
      }
      const result = await api.polishDraft(caseId, {
        case_version_id: materialVersionId,
        expected_draft_hash: currentHash,
        selected_concern_ids: Array.from(selectedConcerns),
      });
      setShowPolishCompare(false);
      setPolishResult(result);
      if (result.status !== 'succeeded' || !result.polished_text) {
        setPolishError(result.message || '润色未生成可用候选，原草稿未改动。');
      } else {
        setNotice('润色候选已生成。');
      }
      void currentText;
      await loadActivity();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setPolishError(`草稿已变化，未覆盖当前正文：${err.message}。请重新润色。`);
      } else {
        setPolishError(`润色失败，原草稿未改动：${errorMessage(err)}`);
      }
    } finally {
      setPolishBusy(false);
      setBusy(null);
    }
  }

  async function applyPolishCandidate() {
    if (!polishResult?.polished_text) return;
    setPolishBusy(true);
    setBusy('saving');
    try {
      const result = await api.applyPolish(caseId, {
        case_version_id: materialVersionId,
        expected_draft_hash: polishResult.original_hash,
        original_text: polishResult.original_text,
        polished_text: polishResult.polished_text,
      });
      setDraftText(result.draft.current_text);
      setSavedText(result.draft.current_text);
      setDraftHash(result.draft.current_hash);
      setDraftVersionNo(result.draft.version_no);
      setReview(null);
      setReviewDraftHash('');
      setResolvedFindingIds(new Set());
      setConfirmation(null);
      setPolishResult(null);
      setNotice(result.message || '润色已生成新草稿版本；旧审阅与确认已失效，请重新审阅。');
      await Promise.all([loadVersions(), loadActivity()]);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setPolishError(`润色候选已过期，未覆盖当前草稿：${err.message}`);
      } else {
        setPolishError(`采用润色失败，原草稿未改动：${errorMessage(err)}`);
      }
    } finally {
      setPolishBusy(false);
      setBusy(null);
    }
  }

  function resetAttachmentPreview() {
    setAttachmentFile(null);
    setAttachmentPreview(null);
    setAttachmentText('');
    setAttachmentError('');
  }

  function closeMaterialModal() {
    setShowSupplementModal(false);
    setSupplementError('');
    if (attachmentPreview?.attachment_status === 'pending') {
      void discardAttachmentCandidate();
    } else {
      resetAttachmentPreview();
    }
  }

  async function uploadAttachmentCandidate() {
    if (!attachmentFile) {
      setAttachmentError('请先选择 PDF、TXT、PNG 或 JPG 文件。');
      return;
    }
    setAttachmentError('');
    setAttachmentBusy(true);
    setBusy('attaching');
    try {
      const result = await api.uploadAttachment(caseId, attachmentFile, {
        role: attachmentForm.role,
        speaker_name: attachmentForm.speaker_name || undefined,
        source_time: attachmentForm.source_time || undefined,
        source_nature: attachmentForm.source_nature || undefined,
        original_author: attachmentForm.original_author || undefined,
      });
      setAttachmentPreview(result);
      setAttachmentText(result.derived_text);
      setNotice(
        result.duplicate
          ? '该文件此前已上传，已打开原附件记录，未重复创建。'
          : '文件已保存。请先核对识别文字，再确认纳入病例材料。',
      );
    } catch (err) {
      setAttachmentError(errorMessage(err));
    } finally {
      setAttachmentBusy(false);
      setBusy(null);
    }
  }

  async function confirmAttachmentCandidate() {
    if (!attachmentPreview || !materialVersionId) return;
    if (!attachmentText.trim()) {
      setAttachmentError('请补充或确认可用于分析的文字。');
      return;
    }
    setAttachmentBusy(true);
    setBusy('attaching');
    try {
      await api.confirmAttachment(caseId, attachmentPreview.id, {
        expected_case_version_id: materialVersionId,
        content: attachmentText.trim(),
        role: attachmentForm.role,
        speaker_name: attachmentForm.speaker_name || null,
        source_time: attachmentForm.source_time || null,
        source_nature: attachmentForm.source_nature || null,
        original_author: attachmentForm.original_author || null,
      });
      const detail = await loadCase();
      const [nextOverview] = await Promise.all([
        api.getIntakeOverview(caseId, true),
        loadVersions(),
        loadActivity(),
      ]);
      setCaseData(detail);
      setOverview(nextOverview);
      setReview(null);
      setReviewDraftHash('');
      setConfirmation(null);
      setSelectedConcerns(
        new Set(
          nextOverview.concerns
            .filter((item) => item.status !== 'addressed')
            .map((item) => item.id),
        ),
      );
      setShowSupplementModal(false);
      resetAttachmentPreview();
      setNotice('附件已确认加入，生成新的材料版本；请在右侧基于新资料重新审阅草稿。');
    } catch (err) {
      setAttachmentError(errorMessage(err));
    } finally {
      setAttachmentBusy(false);
      setBusy(null);
    }
  }

  async function discardAttachmentCandidate() {
    if (!attachmentPreview) {
      resetAttachmentPreview();
      return;
    }
    setAttachmentBusy(true);
    try {
      await api.cancelAttachment(caseId, attachmentPreview.id);
      resetAttachmentPreview();
      setNotice('已取消该待确认附件。');
    } catch (err) {
      setAttachmentError(errorMessage(err));
    } finally {
      setAttachmentBusy(false);
    }
  }

  async function openAttachmentFile(preview: AttachmentView) {
    try {
      const token = localStorage.getItem('medipeer.auth.token');
      const response = await fetch(api.attachmentFileUrl(caseId, preview.id), {
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      window.open(url, '_blank', 'noopener');
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      setAttachmentError(`打开原文件失败：${errorMessage(err)}`);
    }
  }

  async function reviewDraft() {
    clearTransientMessages();
    if (!draftText.trim()) {
      setError('草稿为空，请先生成、输入或粘贴回复内容。');
      return;
    }
    if (!materialVersionId) {
      setError('当前病例没有可用的材料版本，无法审阅。');
      return;
    }
    setBusy('reviewing');
    try {
      let currentHash = draftHash;
      if (dirty) {
        const saved = await persistDraft('提交审阅前保存', false);
        currentHash = saved.hash;
      }
      const result = await api.reviewDraft(caseId, materialVersionId);
      setReview(result);
      setReviewDraftHash(currentHash);
      setResolvedFindingIds(new Set());
      setConfirmation(null);
      await loadActivity();
      setNotice(
        result.findings.length
          ? `审阅完成，发现 ${result.findings.length} 项需核对内容。`
          : '本轮未发现需提示的问题。该结论仅代表当前规则检查结果。',
      );
    } catch (err) {
      setError(`审阅失败：${errorMessage(err)}`);
    } finally {
      setBusy(null);
    }
  }

  async function applyFinding(finding: ReviewFindingView, candidate?: string) {
    if (!reviewFresh) {
      setError('当前草稿与审阅版本不一致，请重新审阅后再采用修改。');
      return;
    }
    const candidateText = candidate ?? finding.candidate_text;
    if (!candidateText) {
      setCandidateEditing(true);
      return;
    }
    clearTransientMessages();
    setBusy('saving');
    try {
      const result = await api.applyCorrection(caseId, {
        finding_id: finding.id,
        expected_draft_hash: draftHash,
        expected_sentence: finding.draft_sentence_text,
        candidate_text: candidateText,
        note: '医生在证据面板采用局部修正',
      });
      if (!result.changed) {
        setError(result.message || '未能可靠定位错误子句，请在正文中人工修改。');
        focusDraft();
        return;
      }
      setDraftText(result.draft.current_text);
      setSavedText(result.draft.current_text);
      setDraftHash(result.draft.current_hash);
      setDraftVersionNo(result.draft.version_no);
      setReviewDraftHash('');
      setConfirmation(null);
      setResolvedFindingIds((current) => new Set(current).add(finding.id));
      await Promise.all([loadVersions(), loadActivity()]);
      setDrawer(null);
      setNotice(
        result.message ||
          '已仅替换定位到的错误子句，其他正文仍需复核并重新审阅。',
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError(`旧建议不能按原位置替换：${err.message}`);
      } else {
        setError(`局部修正失败：${errorMessage(err)}`);
      }
    } finally {
      setBusy(null);
    }
  }

  async function keepFinding(finding: ReviewFindingView) {
    clearTransientMessages();
    try {
      await api.submitReviewAction(caseId, {
        finding_id: finding.id,
        action: 'confirmed',
        note: '医生查看证据后保留原句',
      });
      setResolvedFindingIds((current) => new Set(current).add(finding.id));
      setNotice('已记录“保留原句”操作。该操作不新增患者事实，也不证明原句医学正确。');
      await loadActivity();
    } catch (err) {
      setError(`操作记录失败：${errorMessage(err)}`);
    }
  }

  function requestConfirmation() {
    clearTransientMessages();
    if (!reviewFresh || !draftHash) {
      setError('请先保存并对当前草稿版本完成审阅。');
      return;
    }
    setShowConfirmModal(true);
  }

  async function confirmDraft() {
    if (!materialVersionId) return;
    clearTransientMessages();
    setBusy('confirming');
    try {
      const result = await api.confirmDraft(caseId, materialVersionId, draftHash);
      setConfirmation(result);
      setShowConfirmModal(false);
      await loadActivity();
      setNotice('回复已确认。');
    } catch (err) {
      setError(`确认失败：${errorMessage(err)}`);
    } finally {
      setBusy(null);
    }
  }

  async function copyConfirmedReply() {
    try {
      await copyText(confirmationFresh ? confirmation?.confirmed_text ?? draftText : draftText);
      setNotice('回复正文已复制到剪贴板。');
    } catch (err) {
      setError(`复制失败：${errorMessage(err)}`);
    }
  }

  async function exportRecord(format: 'json' | 'markdown') {
    clearTransientMessages();
    try {
      const item = await api.workbenchExport(caseId, format);
      downloadExport(item.file_name, item.content, format);
      setNotice(`已导出当前版本${format === 'json' ? ' JSON 审阅记录' : ' Markdown 回复'}。`);
    } catch (err) {
      setError(`导出失败：${errorMessage(err)}`);
    }
  }

  function openConstructedDraft() {
    setConstructedText(buildConstructedDraft(draftText));
    setShowConstructedModal(true);
    setMoreOpen(false);
  }

  async function loadConstructedDraft() {
    clearTransientMessages();
    setBusy('saving');
    try {
      if (dirty) {
        await persistDraft('载入教学构造草稿前保存医生编辑', false);
      }
      const saved = await api.updateDraft(caseId, {
        draft_text: constructedText,
        reason: '载入教学构造错误草稿（非模型生成）',
        expected_draft_hash: draftHash || undefined,
      });
      setDraftText(saved.current_text);
      setSavedText(saved.current_text);
      setDraftHash(saved.current_hash);
      setDraftVersionNo(saved.version_no);
      setReview(null);
      setReviewDraftHash('');
      setConfirmation(null);
      setResolvedFindingIds(new Set());
      setShowConstructedModal(false);
      await Promise.all([loadVersions(), loadActivity()]);
      setNotice('教学构造错误草稿已载入。该草稿为人工构造，不是模型自然生成结果。');
    } catch (err) {
      setError(`载入构造草稿失败：${errorMessage(err)}`);
    } finally {
      setBusy(null);
    }
  }

  async function saveSupplement() {
    setSupplementError('');
    if (!supplementForm.content.trim()) {
      setSupplementError('请填写补充材料内容。');
      return;
    }
    setSupplementBusy(true);
    setBusy('supplement');
    try {
      await api.addSupplement(caseId, {
        ...supplementForm,
        content: supplementForm.content.trim(),
        source_time: supplementForm.source_time?.trim() || null,
      });
      const detail = await loadCase();
      const [nextOverview] = await Promise.all([
        api.getIntakeOverview(caseId, true),
        loadVersions(),
        loadActivity(),
      ]);
      setCaseData(detail);
      setOverview(nextOverview);
      setReview(null);
      setReviewDraftHash('');
      setConfirmation(null);
      setSelectedConcerns(
        new Set(
          nextOverview.concerns
            .filter((item) => item.status !== 'addressed')
            .map((item) => item.id),
        ),
      );
      setShowSupplementModal(false);
      setSupplementForm((current) => ({ ...current, content: '', source_time: '' }));
      setNotice('补充材料已保存为新的材料版本，接诊概览和关切状态已更新。');
    } catch (err) {
      setSupplementError(errorMessage(err));
    } finally {
      setSupplementBusy(false);
      setBusy(null);
    }
  }

  function toggleConcern(concern: ConcernView) {
    setSelectedConcerns((current) => {
      const next = new Set(current);
      if (next.has(concern.id)) next.delete(concern.id);
      else next.add(concern.id);
      return next;
    });
  }

  function jumpToConcernSources(concern: ConcernView) {
    openMaterials(concern.evidence_message_ids[0] ?? null);
  }

  function renderSourceRef(ref: ReviewEvidenceRef) {
    const message = messageById.get(ref.message_id);
    const fullText = message?.text ?? '';
    const expanded = expandedSourceId === ref.message_id;
    return (
      <div className="wb-source-item" key={`${ref.message_id}-${ref.kind}-${ref.snippet}`}>
        <div className="wb-source-top">
          <span className={`wb-role-badge ${ref.role === 'doctor' ? 'is-doctor' : 'is-patient'}`}>
            {roleLabel(ref.role)}
          </span>
          <span>{ref.speaker_name || message?.speaker_name || '发言者未标注'}</span>
          <span className="wb-source-time">
            {formatTime(ref.created_at ?? message?.created_at ?? null)}
          </span>
        </div>
        <p className="wb-source-snippet">{ref.snippet || fullText.slice(0, 160) || '现有材料未找到支持片段。'}</p>
        <div className="wb-source-meta">
          <span>{evidenceKindLabel(ref.kind)}</span>
          {ref.verification === 'citation_only_semantic_pending' && (
            <span>仅识别到来源编号，语义支持待人工确认</span>
          )}
          {ref.verification === 'quote_located_semantics_pending' && (
            <span>原文片段可定位，语义支持待人工确认</span>
          )}
          {ref.verification === 'text_located_semantics_pending' && (
            <span>文本可定位，语义支持待人工确认</span>
          )}
          <span>来源性质：{ref.source_nature || message?.source_nature || '未标注'}</span>
          {(ref.original_author || message?.original_author) && (
            <span>
              原作者：{ref.original_author || message?.original_author}
              {(ref.uploader_name || message?.uploader_name) &&
                ` · 上传者：${ref.uploader_name || message?.uploader_name}`}
            </span>
          )}
        </div>
        <div className="wb-inline-actions">
          <button
            className="wb-link-button"
            onClick={() => setExpandedSourceId(expanded ? null : ref.message_id)}
          >
            {expanded ? '收起上下文' : '查看上下文'}
            {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          </button>
          <button
            className="wb-link-button"
            onClick={() => openMaterials(ref.message_id)}
          >
            在材料中定位
          </button>
        </div>
        {expanded && (
          <div className="wb-source-context">
            {fullText || '当前病例视图未找到该消息全文。'}
          </div>
        )}
      </div>
    );
  }

  if (initialLoading && !caseData) {
    return (
      <main className="wb-loading">
        <div className="wb-loading-mark">
          <Stethoscope size={28} />
        </div>
        <h1>医知协同 MediPeer</h1>
        <p>正在恢复当前病例、材料版本与审核记录…</p>
        <Loader2 className="spin" size={20} />
      </main>
    );
  }

  if (!caseData) {
    return (
      <main className="wb-loading">
        <AlertCircle size={28} />
        <h1>病例加载失败</h1>
        <p>{error || '当前病例无法访问。'}</p>
        <button className="btn" onClick={onBack}>
          <ArrowLeft size={15} />
          返回案例库
        </button>
      </main>
    );
  }

  return (
    <div className="wb-shell">
      <header className="wb-topbar">
        <div className="wb-topbar-brand">
          <button className="wb-icon-button" onClick={onBack} title="返回案例库">
            <ArrowLeft size={18} />
          </button>
          <div className="wb-brand">
            <Stethoscope size={20} />
            <span>医知协同</span>
            <small>MediPeer</small>
          </div>
        </div>

        <div className="wb-case-heading">
          <div className="wb-case-title-row">
            <h1>{caseData.title}</h1>
            <span className="wb-version-chip">材料 v{caseData.version_no}</span>
          </div>
          <p className="wb-case-summary">
            <span>系统摘要</span>
            {overview?.overview.summary || '正在整理本次咨询要点…'}
          </p>
        </div>

        <div className="wb-topbar-actions">
          <div className="wb-material-summary">
            <span>{caseData.messages.length} 条咨询文字</span>
            <span>{doctorCount} 条既往回复</span>
            {supplementCount > 0 && <span>{supplementCount} 项补录</span>}
          </div>
          <button
            className="btn btn-sm btn-primary-soft"
            onClick={() => {
              setMaterialTab('text');
              setShowSupplementModal(true);
            }}
          >
            <Paperclip size={15} />
            添加材料
          </button>
          <button className="btn btn-sm" onClick={() => openMaterials()}>
            <BookOpenText size={15} />
            查看全部材料
          </button>
          <button className="btn btn-sm" onClick={() => void openHistory('runs')}>
            <History size={15} />
            历史记录
          </button>
          <div className="wb-more-wrap">
            <button
              className="wb-icon-button wb-more-button"
              onClick={() => setMoreOpen((current) => !current)}
              title="更多操作"
            >
              <MoreHorizontal size={19} />
            </button>
            {moreOpen && (
              <div className="wb-menu">
                <button
                  onClick={() => {
                    setMoreOpen(false);
                    setShowSupplementModal(true);
                  }}
                >
                  <Upload size={15} />
                  补充材料
                </button>
                <button onClick={openConstructedDraft}>
                  <FlaskConical size={15} />
                  载入构造错误草稿
                </button>
                <button onClick={() => { setMoreOpen(false); void openHistory('runs'); }}>
                  <Info size={15} />
                  运行详情与版本
                </button>
                <button onClick={onLogout}>
                  <LogOut size={15} />
                  退出登录
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <section className={`wb-question-card ${patientQuestionExpanded ? 'is-expanded' : ''}`}>
        <div className="wb-question-head">
          <div>
            <span className="wb-eyebrow">患者本次问题</span>
            <span className="wb-question-source">
              原始提问 · {patientMessage?.created_at ? formatTime(patientMessage.created_at) : '时间未提供'}
            </span>
          </div>
          <div className="wb-question-actions">
            <button className="wb-link-button" onClick={() => openMaterials(patientMessage?.id ?? null)}>
              查看来源
            </button>
            <button
              className="wb-link-button"
              onClick={() => setPatientQuestionExpanded((current) => !current)}
            >
              {patientQuestionExpanded ? '收起' : '展开全文'}
            </button>
          </div>
        </div>
        <p className={`wb-question-text ${patientQuestionExpanded ? 'is-expanded' : ''}`}>
          {patientQuestion}
        </p>
      </section>

      <main className="wb-main">
        <aside className="wb-sidebar" aria-label="接诊概览与患者关切">
          <section className="wb-sidebar-panel">
            <div className="wb-section-heading">
              <div>
                <span className="wb-eyebrow">接诊准备</span>
                <h2>接诊概览</h2>
              </div>
              <div className="wb-heading-actions">
                {overview && (
                  <span className={`wb-mode-chip ${sourceModeTone(overview.source_mode)}`}>
                    {sourceModeLabel(overview.source_mode)}
                  </span>
                )}
                {overview && (
                  <button
                    className="wb-link-button wb-overview-toggle"
                    onClick={() => setOverviewExpanded((current) => !current)}
                  >
                    {overviewExpanded ? '收起' : '展开'}
                  </button>
                )}
                <button
                  className="wb-icon-button"
                  title="重新整理概览"
                  disabled={busy === 'overview'}
                  onClick={() => void loadOverview(true)}
                >
                  {busy === 'overview' ? (
                    <Loader2 className="spin" size={16} />
                  ) : (
                    <RefreshCw size={16} />
                  )}
                </button>
              </div>
            </div>

            {busy === 'overview' && !overview ? (
              <div className="wb-side-state">
                <Loader2 className="spin" size={18} />
                <span>
                  正在整理患者资料与既往意见…
                  <small>已用 {overviewSeconds} 秒</small>
                </span>
              </div>
            ) : overview ? (
              <>
                {busy === 'overview' && (
                  <div className="wb-overview-notice is-muted" role="status">
                    <Loader2 className="spin" size={14} />
                    <span>正在重新整理… 已用 {overviewSeconds} 秒</span>
                  </div>
                )}
                {overview.status === 'fallback_rule' && (
                  <div className="wb-overview-notice" role="status">
                    <AlertCircle size={15} />
                    <span>
                      模型整理未完成，已用规则整理 · 用时 {formatElapsed(overview.elapsed_ms)}
                    </span>
                  </div>
                )}
                <p className="wb-overview-summary">{overview.overview.summary}</p>
                {overviewExpanded ? (
                  <div className="wb-overview-full">
                    <div className="wb-overview-group">
                      <div className="wb-overview-label">
                        <span>本次情况</span>
                        <button className="wb-link-button" onClick={() => openMaterials(caseData.messages.find((item) => item.role === 'patient')?.id ?? null)}>
                          查看来源
                        </button>
                      </div>
                      <ul>
                        {overview.overview.course.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                    <div className="wb-overview-group">
                      <div className="wb-overview-label">
                        <span>既往医生主要观点</span>
                        <button
                          className="wb-link-button"
                          onClick={() => openMaterials(caseData.messages.find((item) => item.role === 'doctor')?.id ?? null)}
                        >
                          查看来源
                        </button>
                      </div>
                      <ul>
                        {overview.overview.prior_opinions.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                    <div className="wb-overview-group is-warning">
                      <div className="wb-overview-label">
                        <span>尚缺或待核实</span>
                        <button className="wb-link-button" onClick={() => openMaterials()}>
                          查看材料范围
                        </button>
                      </div>
                      <ul>
                        {overview.overview.missing_information.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                ) : (
                  <div className="wb-overview-compact">
                    {[
                      {
                        label: `本次情况（${overview.overview.course.length}项）`,
                        items: overview.overview.course.slice(0, 1),
                        source: caseData.messages.find((item) => item.role === 'patient')?.id ?? null,
                      },
                      {
                        label: `既往医生意见（${overview.overview.prior_opinions.length}项）`,
                        items: overview.overview.prior_opinions.slice(0, 1),
                        source: caseData.messages.find((item) => item.role === 'doctor')?.id ?? null,
                      },
                      {
                        label: `尚缺或待核实（${overview.overview.missing_information.length}项）`,
                        items: overview.overview.missing_information.slice(0, 2),
                        source: null,
                        warning: true,
                      },
                    ].map((group) => (
                      <div className={`wb-overview-row ${group.warning ? 'is-warning' : ''}`} key={group.label}>
                        <div className="wb-overview-row-head">
                          <span>{group.label}</span>
                          <button className="wb-link-button" onClick={() => openMaterials(group.source)}>
                            来源
                          </button>
                        </div>
                        <ul>
                          {group.items.map((item) => (
                            <li key={item}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <div className="wb-side-state is-error">
                <AlertCircle size={17} />
                接诊概览暂不可用
                <button className="btn btn-sm" onClick={() => void loadOverview(false)}>
                  重试
                </button>
              </div>
            )}
          </section>

          <section className="wb-sidebar-panel">
            <div className="wb-section-heading">
              <div>
                <span className="wb-eyebrow">关切查漏</span>
                <h2>患者关切</h2>
              </div>
              <div className="wb-heading-actions">
                <span className="wb-count-chip">{selectedConcerns.size} 项已选</span>
                <button
                  className="wb-icon-button"
                  title="补充材料"
                  onClick={() => setShowSupplementModal(true)}
                >
                  <Upload size={15} />
                </button>
              </div>
            </div>
            <div className="wb-concern-list">
              {overview?.concerns.map((concern) => (
                <div className="wb-concern-row" key={concern.id}>
                  <label className="wb-concern-main">
                    <input
                      type="checkbox"
                      checked={selectedConcerns.has(concern.id)}
                      onChange={() => toggleConcern(concern)}
                    />
                    <span>
                      <strong>{concern.title}</strong>
                      <small>{concern.prior_response}</small>
                    </span>
                  </label>
                  <div className="wb-concern-foot">
                    <span className={`wb-concern-status ${concernTone(concern.status)}`}>
                      {concern.status_label}
                    </span>
                    <button
                      className="wb-link-button"
                      onClick={() => jumpToConcernSources(concern)}
                    >
                      查看依据
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </section>

        </aside>

        <section className="wb-editor" aria-label="本次回复编辑区">
          <div className="wb-editor-head">
            <div>
              <span className="wb-eyebrow">接续回复</span>
              <div className="wb-editor-title-row">
                <h2>本次回复</h2>
                {draftVersionNo != null && (
                  <span className="wb-version-chip">草稿 v{draftVersionNo}</span>
                )}
                <span className={`wb-save-state ${dirty ? 'is-dirty' : 'is-saved'}`}>
                  {busy === 'saving'
                    ? '正在保存…'
                    : dirty
                      ? '有未保存修改'
                      : savedText
                        ? '已保存'
                        : '尚未生成'}
                </span>
              </div>
            </div>
            <div className="wb-editor-actions">
              <button
                className="btn btn-sm"
                disabled={Boolean(busy) || !draftText.trim()}
                onClick={() => void requestPolish()}
              >
                {busy === 'polishing' ? (
                  <Loader2 className="spin" size={14} />
                ) : (
                  <Sparkles size={14} />
                )}
                润色回复
              </button>
              <button className="btn btn-sm" disabled={Boolean(busy)} onClick={() => void saveDraft()}>
                <Save size={14} />
                保存
              </button>
              <button
                className="btn btn-sm"
                disabled={Boolean(busy)}
                onClick={() => requestGenerate()}
              >
                <RefreshCw size={14} />
                重新生成
              </button>
            </div>
          </div>

          <div className="wb-selected-concerns">
            <span>本次答复重点</span>
            {selectedConcernList.length ? (
              selectedConcernList.map((concern) => (
                <span className="wb-focus-chip" key={concern.id}>
                  {concern.title}
                  <button
                    title="从本次答复重点移除"
                    onClick={() => toggleConcern(concern)}
                  >
                    <X size={12} />
                  </button>
                </span>
              ))
            ) : (
              <button className="wb-link-button" onClick={() => void loadOverview(false)}>
                请选择患者关切
              </button>
            )}
          </div>

          {error && (
            <div className="wb-alert is-error" role="alert">
              <AlertCircle size={17} />
              <span>{error}</span>
              <button className="wb-icon-button" onClick={() => setError('')} title="关闭提示">
                <X size={15} />
              </button>
            </div>
          )}
          {notice && (
            <div className="wb-alert is-notice" role="status">
              <Info size={17} />
              <span>{notice}</span>
              <button className="wb-icon-button" onClick={() => setNotice('')} title="关闭提示">
                <X size={15} />
              </button>
            </div>
          )}
          {confirmationFresh && (
            <div className="wb-confirmed-banner">
              <CheckCircle2 size={18} />
              <strong>已确认</strong>
              <div className="wb-inline-actions">
                <button className="btn btn-sm" onClick={() => void copyConfirmedReply()}>
                  <Copy size={14} />
                  复制回复
                </button>
                <button className="btn btn-sm" onClick={() => void exportRecord('json')}>
                  <FileJson size={14} />
                  导出记录
                </button>
              </div>
            </div>
          )}
          {review && !reviewFresh && (
            <div className="wb-alert is-warning">
              <ShieldAlert size={17} />
              <span>
                草稿已修改，以下提示对应较早版本。请重新审阅后再采用修改或确认回复。
              </span>
            </div>
          )}

          <div className={`wb-draft-frame ${busy === 'generating' ? 'is-generating' : ''}`}>
            {busy === 'generating' ? (
              <div className="wb-generation-state">
                <div className="wb-generation-pulse" aria-hidden="true" />
                <Loader2 className="spin" size={22} />
                <strong>正在依据当前材料生成接续回复</strong>
                <span>已用时间 {generationSeconds} 秒</span>
                <button className="btn btn-sm" onClick={cancelGenerationWait}>
                  停止本地等待
                </button>
              </div>
            ) : (
              <textarea
                ref={editorRef}
                className="wb-draft-textarea"
                value={draftText}
                spellCheck={false}
                placeholder="点击“生成接续回复”，或直接输入、粘贴回复。"
                onChange={(event) => {
                  setDraftText(event.target.value);
                  setReviewDraftHash('');
                  setConfirmation(null);
                  setNotice('');
                }}
              />
            )}
          </div>

          <div className="wb-editor-footer">
            <span className="wb-editor-meta">
              {draftText.trim() ? `${draftText.trim().length} 字` : '尚无正文'} · 材料范围：
              {overview?.range.included_message_ids.length ?? caseData.messages.length} 条咨询文字
              <button className="wb-link-button" onClick={() => openMaterials()}>
                查看
              </button>
            </span>
            <div className="wb-primary-actions">
              {!draftText.trim() ? (
                <button
                  className="btn btn-primary wb-main-action"
                  disabled={Boolean(busy)}
                  onClick={() => requestGenerate()}
                >
                  <MessageSquareText size={16} />
                  生成接续回复
                </button>
              ) : (
                <>
                  <button
                    className="btn btn-primary wb-main-action"
                    disabled={Boolean(busy)}
                    onClick={() => void reviewDraft()}
                  >
                    {busy === 'reviewing' ? (
                      <Loader2 className="spin" size={16} />
                    ) : (
                      <ShieldAlert size={16} />
                    )}
                    {busy === 'reviewing' ? '正在审阅' : '审阅草稿'}
                  </button>
                  <button
                    className="btn wb-confirm-action"
                    disabled={Boolean(busy) || !reviewFresh || confirmationFresh}
                    onClick={requestConfirmation}
                  >
                    <CheckCircle2 size={16} />
                    {confirmationFresh ? '已确认' : '确认回复'}
                  </button>
                </>
              )}
            </div>
          </div>

          {review && (
            <section className="wb-review-section" aria-label="审阅结果">
              <div className="wb-review-head">
                <div>
                  <span className="wb-eyebrow">逐句核对</span>
                  <h3>审阅结果</h3>
                </div>
                <div className="wb-review-metrics">
                  <span className="wb-mode-chip is-rule">
                    {review.summary.result_basis === 'rule_and_model'
                      ? '规则＋模型'
                      : '规则检查'}
                  </span>
                  <span>{review.summary.checked_sentences} 句已检查</span>
                  <span>风险 {review.summary.risk_count}</span>
                  <span>提醒 {review.summary.warning_count}</span>
                  {!review.summary.peer_dimension_checked && (
                    <span>无前序医生材料，本轮仅核对患者依据</span>
                  )}
                </div>
              </div>
              {review.summary.note && (
                <p className="wb-review-summary-note">{review.summary.note}</p>
              )}

              {review.findings.length === 0 ? (
                <div className="wb-empty-review">
                  <CheckCircle2 size={20} />
                  <div>
                    <strong>本轮未发现需提示的问题</strong>
                  </div>
                </div>
              ) : (
                <div className="wb-finding-list">
                  {review.findings.map((finding) => {
                    const resolved = resolvedFindingIds.has(finding.id);
                    return (
                      <button
                        className={`wb-finding-row ${resolved ? 'is-resolved' : ''}`}
                        key={finding.id}
                        onClick={() => openEvidence(finding)}
                      >
                        <span className={`wb-severity-dot is-${finding.severity}`} />
                        <span className="wb-finding-copy">
                          <strong>{finding.conclusion}</strong>
                          <small>{finding.draft_sentence_text}</small>
                        </span>
                        <span className="wb-finding-meta">
                          {resolved && <span className="wb-resolved-label">已记录</span>}
                          {finding.evidence_refs.length} 条依据
                          <ChevronRight size={16} />
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
              <div className="wb-export-row">
                <div className="wb-inline-actions">
                  <button className="wb-link-button" onClick={() => void openHistory('versions')}>
                    <History size={14} />
                    版本记录
                  </button>
                  <button className="wb-link-button" onClick={() => void exportRecord('markdown')}>
                    <Download size={14} />
                    Markdown
                  </button>
                  <button className="wb-link-button" onClick={() => void exportRecord('json')}>
                    <Download size={14} />
                    JSON
                  </button>
                </div>
              </div>
            </section>
          )}
        </section>
      </main>

      {drawer === 'materials' && (
        <div className="wb-drawer-layer">
          <aside className="wb-drawer wb-materials-drawer" role="dialog" aria-label="全部病例材料">
            <div className="wb-drawer-head">
              <div>
                <span className="wb-eyebrow">原始资料</span>
                <h2>全部材料</h2>
                <p>
                  材料 v{caseData.version_no} · {caseData.messages.length} 条
                </p>
              </div>
              <button className="wb-icon-button" onClick={() => setDrawer(null)} title="关闭材料面板">
                <X size={18} />
              </button>
            </div>
            <div className="wb-drawer-body">
              <div className="wb-material-note">
                <Info size={16} />
                <div>
                  <strong>{caseData.material_note || '病例材料说明'}</strong>
                  <p>
                    {overview?.range.cutoff_basis ||
                      'T0包含本文件所列全部咨询文字，不代表真实入院截止点；患者提问时间未提供，不补造时间。'}
                  </p>
                  <p>
                    {overview?.range.note ||
                      '参与本次处理的材料以当前病例版本中的全部咨询文字为准。'}
                  </p>
                  {caseData.source_case_id && (
                    <span>原始病例ID：{caseData.source_case_id}</span>
                  )}
                </div>
              </div>
              {caseData.messages.map((message, index) => (
                <article
                  className={`wb-material-item ${materialFocusId === message.id ? 'is-focused' : ''}`}
                  id={`material-${message.id}`}
                  key={message.id}
                >
                  <div className="wb-material-item-head">
                    <span className={`wb-role-badge ${message.role === 'doctor' ? 'is-doctor' : 'is-patient'}`}>
                      {roleLabel(message.role)}
                    </span>
                    <strong>{message.speaker_name || (message.role === 'doctor' ? `医生回复 ${index}` : '患者家属')}</strong>
                    <span>{message.created_at ? formatTime(message.created_at) : '时间未提供'}</span>
                  </div>
                  <p>{message.text}</p>
                  <div className="wb-material-item-foot">
                    <span>来源性质：{message.source_nature || '未标注'}</span>
                    {message.original_author && <span>原作者：{message.original_author}</span>}
                    {message.uploader_name && <span>上传者：{message.uploader_name}</span>}
                    {message.source_id && <span>来源编号：{message.source_id}</span>}
                  </div>
                  {message.source_note && <p className="wb-material-source-note">{message.source_note}</p>}
                </article>
              ))}
            </div>
          </aside>
        </div>
      )}

      {drawer === 'history' && (
        <div className="wb-drawer-layer">
          <aside className="wb-drawer wb-history-drawer" role="dialog" aria-label="运行记录与版本">
            <div className="wb-drawer-head">
              <div>
                <span className="wb-eyebrow">次级入口</span>
                <h2>历史与运行详情</h2>
                <p>旧记录保留，不因本次修改而覆盖。</p>
              </div>
              <button className="wb-icon-button" onClick={() => setDrawer(null)} title="关闭历史面板">
                <X size={18} />
              </button>
            </div>
            <div className="wb-tabs">
              <button
                className={historyTab === 'runs' ? 'is-active' : ''}
                onClick={() => setHistoryTab('runs')}
              >
                运行记录
              </button>
              <button
                className={historyTab === 'versions' ? 'is-active' : ''}
                onClick={() => setHistoryTab('versions')}
              >
                草稿版本
              </button>
              <button
                className={historyTab === 'supplements' ? 'is-active' : ''}
                onClick={() => setHistoryTab('supplements')}
              >
                补充材料
              </button>
            </div>
            <div className="wb-drawer-body">
              {historyTab === 'runs' && (
                <>
                  <section className="wb-history-section">
                    <h3>生成运行</h3>
                    {activity?.generation_runs.length ? (
                      activity.generation_runs.map((item) => (
                        <div className="wb-history-row" key={item.id}>
                          <div>
                            <strong>{sourceModeLabel(item.source_mode)}</strong>
                            <span>{item.model_name || '模型未标注'}</span>
                          </div>
                          <div>
                            <span className={`wb-run-status is-${item.status}`}>{item.status}</span>
                            <small>{formatShortTime(item.created_at)} · {formatElapsed(item.elapsed_ms)}</small>
                            {item.error && <small className="is-error-text">{item.error}</small>}
                          </div>
                        </div>
                      ))
                    ) : (
                      <p className="wb-empty-inline">尚无生成运行记录。</p>
                    )}
                  </section>
                  <section className="wb-history-section">
                    <h3>审阅运行</h3>
                    {activity?.reviews.length ? (
                      activity.reviews.map((item) => (
                        <div className="wb-history-row" key={item.id}>
                          <div>
                            <strong>{sourceModeLabel(item.source_mode)}</strong>
                            <span>{item.model_name || '规则检查'}</span>
                          </div>
                          <div>
                            <span className={`wb-run-status is-${item.status}`}>{item.status}</span>
                            <small>{formatShortTime(item.created_at)}</small>
                            {item.error && <small className="is-error-text">{item.error}</small>}
                          </div>
                        </div>
                      ))
                    ) : (
                      <p className="wb-empty-inline">尚无审阅记录。</p>
                    )}
                  </section>
                  <section className="wb-history-section">
                    <h3>确认记录</h3>
                    {activity?.confirmations.length ? (
                      activity.confirmations.map((item) => (
                        <div className="wb-history-row" key={item.id}>
                          <div>
                            <strong>已确认</strong>
                            <span>{item.confirmed_by}</span>
                          </div>
                          <div>
                            <small>{formatShortTime(item.created_at)}</small>
                            <small>草稿版本 {item.draft_version_id.slice(0, 8)}</small>
                          </div>
                        </div>
                      ))
                    ) : (
                      <p className="wb-empty-inline">当前尚无确认记录。</p>
                    )}
                  </section>
                  <section className="wb-technical-block">
                    <h3>病例与版本标识</h3>
                    <dl>
                      <dt>病例ID</dt><dd>{caseId}</dd>
                      <dt>原始病例ID</dt><dd>{caseData.source_case_id || '未标注'}</dd>
                      <dt>材料版本</dt><dd>{materialVersionId || '未标注'}</dd>
                      <dt>草稿版本</dt><dd>{draftVersionNo ?? '没有草稿'}</dd>
                      <dt>草稿哈希</dt><dd className="wb-mono">{draftHash || '未生成'}</dd>
                    </dl>
                  </section>
                </>
              )}

              {historyTab === 'versions' && (
                <section className="wb-history-section">
                  <h3>草稿版本</h3>
                  {versions.length ? (
                    versions.map((item) => (
                      <details className="wb-version-item" key={item.id}>
                        <summary>
                          <span>v{item.version_no}</span>
                          <strong>{item.reason}</strong>
                          {item.is_current && <span className="wb-current-chip">当前</span>}
                          <small>{formatShortTime(item.created_at)}</small>
                        </summary>
                        <pre>{item.text || '空白草稿'}</pre>
                      </details>
                    ))
                  ) : (
                    <p className="wb-empty-inline">尚无草稿版本。</p>
                  )}
                </section>
              )}

              {historyTab === 'supplements' && (
                <section className="wb-history-section">
                  <h3>补充材料与角色来源</h3>
                  {activity?.supplements.length ? (
                    activity.supplements.map((item) => (
                      <div className="wb-supplement-record" key={item.id}>
                        <div className="wb-material-item-head">
                          <span className={`wb-role-badge ${item.role === 'doctor' ? 'is-doctor' : 'is-patient'}`}>
                            {roleLabel(item.role)}
                          </span>
                          <strong>{item.speaker_name}</strong>
                          <span>{item.source_time || '来源时间未提供'}</span>
                        </div>
                        <p>{item.content}</p>
                        <div className="wb-material-item-foot">
                          <span>{item.source_nature}</span>
                          <span>来源类型：{item.source_type}</span>
                          <span>上传者：{item.uploader_name}</span>
                          <span>原作者：{item.original_author}</span>
                          <span>系统录入：{formatShortTime(item.created_at)}</span>
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="wb-empty-inline">尚无补充材料。</p>
                  )}
                </section>
              )}
            </div>
          </aside>
        </div>
      )}

      {drawer === 'evidence' && activeFinding && (
        <div className="wb-drawer-layer">
          <aside className="wb-drawer wb-evidence-drawer" role="dialog" aria-label="审阅证据">
            <div className="wb-drawer-head">
              <div>
                <span className="wb-eyebrow">核对依据</span>
                <h2>{activeFinding.conclusion}</h2>
              </div>
              <button className="wb-icon-button" onClick={() => setDrawer(null)} title="关闭证据面板">
                <X size={18} />
              </button>
            </div>
            <div className="wb-drawer-body">
              <section className="wb-evidence-section">
                <span className="wb-evidence-label">1 · 当前核对句</span>
                <blockquote>{activeFinding.draft_sentence_text}</blockquote>
              </section>
              <section className="wb-evidence-section">
                <span className="wb-evidence-label">2 · 核对结论</span>
                <p className="wb-evidence-conclusion">{activeFinding.conclusion}</p>
                <p>{activeFinding.explanation}</p>
              </section>
              <section className="wb-evidence-section">
                <span className="wb-evidence-label">3 · 患者与材料原文</span>
                {activePatientRefs.length ? (
                  activePatientRefs.map(renderSourceRef)
                ) : (
                  <div className="wb-no-support">
                    <AlertCircle size={16} />
                    当前材料中未找到支持该表述的患者原文；请展开“查看全部材料”确认核对范围。
                  </div>
                )}
              </section>
              <section className="wb-evidence-section">
                <span className="wb-evidence-label">4 · 具体修改理由</span>
                <p>{findingReason(activeFinding)}</p>
                {activeFinding.auto_apply_allowed && activeFinding.locator.bad_text && (
                  <p className="wb-locator-note">
                    实际替换范围：仅替换草稿中的“{activeFinding.locator.bad_text}”；其余正文保持不变。
                  </p>
                )}
                {!activeFinding.auto_apply_allowed && activeFinding.manual_reason && (
                  <p className="wb-locator-note">
                    候选处理：{activeFinding.manual_reason}
                  </p>
                )}
              </section>
              <section className="wb-evidence-section">
                <span className="wb-evidence-label">5 · 原句与候选句</span>
                {activeFinding.candidate_text || candidateEditing ? (
                  <>
                    <div className="wb-candidate-compare">
                      <div>
                        <small>原句</small>
                        <p>{activeFinding.draft_sentence_text}</p>
                      </div>
                      <div>
                        <small>候选句</small>
                        {candidateEditing ? (
                          <textarea
                            className="wb-candidate-textarea"
                            value={candidateEditorText}
                            onChange={(event) => setCandidateEditorText(event.target.value)}
                          />
                        ) : (
                          <p>{activeFinding.candidate_text}</p>
                        )}
                      </div>
                    </div>
                    {activeFinding.auto_apply_allowed ? (
                      <p className="wb-peer-caveat">
                        采用后请重新审阅再确认。
                      </p>
                    ) : (
                      <p className="wb-peer-caveat">
                        {activeFinding.manual_reason ??
                          '该候选仅保留供人工查看；系统不会自动替换，请在正文中核对后修改。'}
                      </p>
                    )}
                  </>
                ) : (
                  <div className="wb-manual-correction">
                    <AlertCircle size={17} />
                    <div>
                      <strong>无法可靠拆分错误子句</strong>
                      <p>请在草稿正文中人工修改。系统不会用整句替换制造“已全部修正”的结论。</p>
                    </div>
                  </div>
                )}
              </section>
              <section className="wb-evidence-section">
                <span className="wb-evidence-label">6 · 操作</span>
                {activeFinding.auto_apply_allowed &&
                (activeFinding.candidate_text || candidateEditing) ? (
                  <div className="wb-evidence-actions">
                      {candidateEditing ? (
                        <>
                          <button
                            className="btn btn-primary btn-sm"
                            disabled={!candidateEditorText.trim() || busy === 'saving' || !reviewFresh}
                            onClick={() => void applyFinding(activeFinding, candidateEditorText.trim())}
                          >
                            采用修改
                          </button>
                          <button className="btn btn-sm" onClick={() => setCandidateEditing(false)}>
                            取消
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            className="btn btn-primary btn-sm"
                            disabled={!reviewFresh}
                            onClick={() => void applyFinding(activeFinding)}
                          >
                            采用修改
                          </button>
                          <button
                            className="btn btn-sm"
                            onClick={() => {
                              setCandidateEditorText(activeFinding.candidate_text ?? activeFinding.draft_sentence_text);
                              setCandidateEditing(true);
                            }}
                          >
                            <PencilLine size={14} />
                            自行编辑
                          </button>
                          <button className="btn btn-sm" onClick={() => void keepFinding(activeFinding)}>
                            保留原句
                          </button>
                        </>
                      )}
                  </div>
                ) : activeFinding.candidate_text ? (
                  <div className="wb-evidence-actions">
                    <button className="btn btn-sm" onClick={focusDraft}>
                      <PencilLine size={14} />
                      返回正文修改
                    </button>
                    <button
                      className="btn btn-sm"
                      onClick={() => {
                        void navigator.clipboard
                          .writeText(activeFinding.candidate_text ?? '')
                          .then(() => setNotice('候选已复制，可粘贴到正文后人工核对。'))
                          .catch(() => setNotice('当前浏览器不允许自动复制，请手动选择候选文本。'));
                      }}
                    >
                      复制候选
                    </button>
                  </div>
                ) : (
                  <button className="btn btn-sm" onClick={focusDraft}>
                    返回正文修改
                  </button>
                )}
              </section>
              {review?.summary.peer_dimension_checked !== false && (
                <details className="wb-evidence-fold">
                  <summary>7 · 其他相关材料与前序医生意见</summary>
                  <div className="wb-evidence-section">
                    <span className="wb-evidence-label">前序医生意见</span>
                    <div className="wb-peer-note">
                      {activeFinding.peer_note || '当前提示未额外引用同行意见；同行观点不能替代患者事实依据。'}
                    </div>
                    {activePeerRefs.length ? (
                      activePeerRefs.map(renderSourceRef)
                    ) : (
                      <p className="wb-empty-inline">本提示未引用前序医生原文。</p>
                    )}
                    <p className="wb-peer-caveat">
                      历史医生回复只作为案例材料，不作为当前诊疗指南或标准答案。
                    </p>
                  </div>
                </details>
              )}
            </div>
          </aside>
        </div>
      )}

      {showGenerateModal && (
        <div className="wb-modal-backdrop">
          <div className="wb-modal" role="dialog" aria-modal="true" aria-label="生成候选回复">
            <div className="wb-modal-head">
              <div>
                <span className="wb-eyebrow">版本保护</span>
                <h2>保留当前草稿并生成候选？</h2>
              </div>
              <button className="wb-icon-button" onClick={() => setShowGenerateModal(false)} title="关闭">
                <X size={18} />
              </button>
            </div>
            <p>
              {dirty
                ? '当前编辑尚未保存。确认后会先保存当前版本，再生成新的候选版本；旧记录仍保留在历史中。'
                : '当前已有草稿。继续后会新建候选版本，不会删除现有草稿记录。'}
            </p>
            <div className="wb-modal-actions">
              <button className="btn" onClick={() => setShowGenerateModal(false)}>
                取消
              </button>
              <button className="btn btn-primary" onClick={() => void performGenerate(true)}>
                <RefreshCw size={15} />
                保留现有版本并生成
              </button>
            </div>
          </div>
        </div>
      )}

      {showConfirmModal && (
        <div className="wb-modal-backdrop">
          <div className="wb-modal wb-confirm-modal" role="dialog" aria-modal="true" aria-label="确认回复">
            <div className="wb-modal-head">
              <div>
                <span className="wb-eyebrow">最终核对</span>
                <h2>确认本次回复</h2>
              </div>
              <button className="wb-icon-button" onClick={() => setShowConfirmModal(false)} title="关闭">
                <X size={18} />
              </button>
            </div>
            <div className="wb-confirm-preview">
              <div className="wb-confirm-meta">
                <span>材料 v{caseData.version_no}</span>
                <span>草稿 v{draftVersionNo}</span>
                <span>已完成后审阅</span>
              </div>
              <pre>{draftText}</pre>
            </div>
            <p>确认只表示医生已核定本次回复，不表示系统已实际发送给患者。</p>
            <div className="wb-modal-actions">
              <button className="btn" onClick={() => setShowConfirmModal(false)}>
                返回修改
              </button>
              <button
                className="btn btn-primary"
                disabled={busy === 'confirming'}
                onClick={() => void confirmDraft()}
              >
                {busy === 'confirming' ? <Loader2 className="spin" size={15} /> : <Check size={15} />}
                确认回复
              </button>
            </div>
          </div>
        </div>
      )}

      {showConstructedModal && (
        <div className="wb-modal-backdrop">
          <div className="wb-modal wb-construct-modal" role="dialog" aria-modal="true" aria-label="载入构造错误草稿">
            <div className="wb-modal-head">
              <div>
                <span className="wb-eyebrow">教学构造，不是模型输出</span>
                <h2>载入构造错误草稿</h2>
              </div>
              <button className="wb-icon-button" onClick={() => setShowConstructedModal(false)} title="关闭">
                <X size={18} />
              </button>
            </div>
            <div className="wb-construct-warning">
              <FlaskConical size={17} />
              <p>
                本稿从当前教学草稿人工删除诊疗经过，并加入“已确诊”和“尚未接受病理检查”，用于验证核对流程。
                该内容不是模型自然生成结果。
              </p>
            </div>
            <textarea
              className="wb-construct-textarea"
              value={constructedText}
              onChange={(event) => setConstructedText(event.target.value)}
            />
            <div className="wb-modal-actions">
              <button className="btn" onClick={() => setShowConstructedModal(false)}>
                取消
              </button>
              <button className="btn btn-primary" disabled={busy === 'saving'} onClick={() => void loadConstructedDraft()}>
                <FlaskConical size={15} />
                载入并保存构造稿
              </button>
            </div>
          </div>
        </div>
      )}

      {polishResult && (
        <div className="wb-modal-backdrop">
          <div className="wb-modal wb-polish-modal" role="dialog" aria-modal="true" aria-label="润色回复">
            <div className="wb-modal-head">
              <div>
                <h2>润色回复</h2>
              </div>
              <button
                className="wb-icon-button"
                onClick={() => {
                  setPolishResult(null);
                  setShowPolishCompare(false);
                }}
                title="关闭"
              >
                <X size={18} />
              </button>
            </div>
            {polishResult.status === 'succeeded' ? (
              <div className="wb-polish-summary is-ok">
                <CheckCircle2 size={15} />
                表达已优化，事实、否定与不确定性保持不变
              </div>
            ) : (
              <div className="wb-polish-summary is-block">
                <ShieldAlert size={15} />
                {polishResult.status === 'rejected'
                  ? '候选改变了关键含义，不能直接采用'
                  : '未生成可用候选，当前草稿保持不变'}
              </div>
            )}
            {polishResult.message && polishResult.status !== 'succeeded' && (
              <div className={`wb-alert ${polishResult.status === 'succeeded' ? 'is-notice' : 'is-warning'}`}>
                <Info size={16} />
                <span>{polishResult.message}</span>
              </div>
            )}
            {polishResult.constraint_changes.length > 0 && (
              <div className="wb-alert is-warning">
                <ShieldAlert size={16} />
                <span>
                  事实或确定性校验未通过：{polishResult.constraint_changes.join('；')}。
                  该候选不能直接采用，请手动修改或重新润色。
                </span>
              </div>
            )}
            <div className="wb-polish-candidate">
              <div className="wb-polish-candidate-head">
                <span>润色候选</span>
                <button
                  className="wb-link-button"
                  onClick={() => setShowPolishCompare((value) => !value)}
                >
                  {showPolishCompare ? '收起修改' : '查看修改'}
                </button>
              </div>
              <pre>
                {polishResult.polished_text || '未生成可用候选，当前草稿保持不变。'}
              </pre>
            </div>
            {showPolishCompare && (
              <div className="wb-polish-compare">
                <div>
                  <small>当前草稿</small>
                  <pre>{polishResult.original_text}</pre>
                </div>
                <div>
                  <small>润色候选</small>
                  <pre>{polishResult.polished_text || '未生成可用候选，当前草稿保持不变。'}</pre>
                </div>
              </div>
            )}
            <details className="wb-polish-tech">
              <summary>运行信息</summary>
              <div className="wb-polish-meta">
                <span className={`wb-mode-chip ${sourceModeTone(polishResult.source_mode)}`}>
                  {sourceModeLabel(polishResult.source_mode)}
                </span>
                <span>{polishResult.model_name}</span>
                <span>耗时 {formatElapsed(polishResult.elapsed_ms)}</span>
                {polishResult.check_status && (
                  <span>语义核对：{polishResult.check_status === 'passed' ? '通过' : '未通过'}</span>
                )}
              </div>
            </details>
            {polishError && (
              <div className="wb-alert is-error">
                <AlertCircle size={16} />
                <span>{polishError}</span>
              </div>
            )}
            <div className="wb-modal-actions">
              <button
                className="btn"
                onClick={() => {
                  setPolishResult(null);
                  setShowPolishCompare(false);
                }}
              >
                取消
              </button>
              <button
                className="btn"
                disabled={polishBusy}
                onClick={() => void requestPolish()}
              >
                <RefreshCw size={14} />
                重新润色
              </button>
              <button
                className="btn btn-primary"
                disabled={
                  polishBusy ||
                  polishResult.status !== 'succeeded' ||
                  !polishResult.polished_text
                }
                onClick={() => void applyPolishCandidate()}
              >
                {polishBusy ? <Loader2 className="spin" size={15} /> : <Sparkles size={15} />}
                采用润色
              </button>
            </div>
          </div>
        </div>
      )}

      {showSupplementModal && (
        <div className="wb-modal-backdrop">
          <div className="wb-modal wb-supplement-modal" role="dialog" aria-modal="true" aria-label="添加材料">
            <div className="wb-modal-head">
              <div>
                <span className="wb-eyebrow">材料版本</span>
                <h2>添加材料</h2>
              </div>
              <button className="wb-icon-button" onClick={closeMaterialModal} title="关闭">
                <X size={18} />
              </button>
            </div>
            <p>材料保存后会生成新的材料版本；接诊概览和关切状态将重新整理，旧版本与旧运行记录继续保留。</p>
            <div className="wb-material-tabs" role="tablist">
              <button
                className={materialTab === 'text' ? 'is-active' : ''}
                onClick={() => setMaterialTab('text')}
              >
                补充文字
              </button>
              <button
                className={materialTab === 'file' ? 'is-active' : ''}
                onClick={() => setMaterialTab('file')}
              >
                上传文件
              </button>
            </div>

            {materialTab === 'text' ? (
              <>
                <div className="wb-form-grid">
                  <label className="wb-form-field is-full">
                    <span>补充内容</span>
                    <textarea
                      value={supplementForm.content}
                      placeholder="例如：家属补充第二次CT报告中的具体描述，或说明是否已有病理检查。"
                      onChange={(event) => setSupplementForm((current) => ({ ...current, content: event.target.value }))}
                    />
                  </label>
                  <label className="wb-form-field">
                    <span>来源角色</span>
                    <select
                      value={supplementForm.role}
                      onChange={(event) => setSupplementForm((current) => ({ ...current, role: event.target.value as 'patient' | 'doctor' }))}
                    >
                      <option value="patient">患者 / 家属</option>
                      <option value="doctor">医生</option>
                    </select>
                  </label>
                  <label className="wb-form-field">
                    <span>来源类型</span>
                    <select
                      value={supplementForm.source_type}
                      onChange={(event) => setSupplementForm((current) => ({
                        ...current,
                        source_type: event.target.value as SupplementRequest['source_type'],
                      }))}
                    >
                      <option value="manual_input">文本补录</option>
                      <option value="family_dictation">家属口述</option>
                      <option value="uploaded_document">上传材料摘录</option>
                      <option value="doctor_note">医生记录</option>
                    </select>
                  </label>
                  <label className="wb-form-field">
                    <span>发言者或原始作者</span>
                    <input
                      value={supplementForm.speaker_name ?? ''}
                      onChange={(event) => setSupplementForm((current) => ({ ...current, speaker_name: event.target.value }))}
                    />
                  </label>
                  <label className="wb-form-field">
                    <span>来源时间（可留空）</span>
                    <input
                      value={supplementForm.source_time ?? ''}
                      placeholder="不明确时请留空"
                      onChange={(event) => setSupplementForm((current) => ({ ...current, source_time: event.target.value }))}
                    />
                  </label>
                  <label className="wb-form-field">
                    <span>来源性质</span>
                    <input
                      value={supplementForm.source_nature ?? ''}
                      onChange={(event) => setSupplementForm((current) => ({ ...current, source_nature: event.target.value }))}
                    />
                  </label>
                  <label className="wb-form-field">
                    <span>原始作者</span>
                    <input
                      value={supplementForm.original_author ?? ''}
                      onChange={(event) => setSupplementForm((current) => ({ ...current, original_author: event.target.value }))}
                    />
                  </label>
                </div>
                {supplementError && (
                  <div className="wb-alert is-error">
                    <AlertCircle size={16} />
                    <span>{supplementError}</span>
                  </div>
                )}
                <div className="wb-modal-actions">
                  <button className="btn" onClick={closeMaterialModal}>
                    取消
                  </button>
                  <button
                    className="btn btn-primary"
                    disabled={supplementBusy || !supplementForm.content.trim()}
                    onClick={() => void saveSupplement()}
                  >
                    {supplementBusy ? <Loader2 className="spin" size={15} /> : <Upload size={15} />}
                    保存为新版本
                  </button>
                </div>
              </>
            ) : (
              <>
                {!attachmentPreview ? (
                  <div className="wb-upload-zone">
                    <Paperclip size={26} />
                    <strong>选择 PDF、TXT、PNG 或 JPG</strong>
                    <span>单个文件不超过 10 MB。影像原片只保存原文件，不代表已完成影像诊断。</span>
                    <input
                      type="file"
                      accept=".pdf,.txt,.png,.jpg,.jpeg"
                      onChange={(event) => {
                        setAttachmentError('');
                        setAttachmentFile(event.target.files?.[0] ?? null);
                        setAttachmentPreview(null);
                      }}
                    />
                    {attachmentFile && (
                      <div className="wb-upload-file">
                        <Paperclip size={15} />
                        <span>{attachmentFile.name}</span>
                        <small>{formatFileSize(attachmentFile.size)}</small>
                      </div>
                    )}
                    <div className="wb-form-grid">
                      <label className="wb-form-field">
                        <span>来源角色</span>
                        <select
                          value={attachmentForm.role}
                          onChange={(event) => setAttachmentForm((current) => ({
                            ...current,
                            role: event.target.value as 'patient' | 'doctor',
                          }))}
                        >
                          <option value="patient">患者 / 家属</option>
                          <option value="doctor">医生</option>
                        </select>
                      </label>
                      <label className="wb-form-field">
                        <span>发言者或原始作者</span>
                        <input
                          value={attachmentForm.original_author}
                          onChange={(event) => setAttachmentForm((current) => ({
                            ...current,
                            original_author: event.target.value,
                          }))}
                        />
                      </label>
                      <label className="wb-form-field">
                        <span>来源时间（可留空）</span>
                        <input
                          value={attachmentForm.source_time}
                          placeholder="不明确时请留空"
                          onChange={(event) => setAttachmentForm((current) => ({
                            ...current,
                            source_time: event.target.value,
                          }))}
                        />
                      </label>
                      <label className="wb-form-field">
                        <span>来源性质</span>
                        <input
                          value={attachmentForm.source_nature}
                          onChange={(event) => setAttachmentForm((current) => ({
                            ...current,
                            source_nature: event.target.value,
                          }))}
                        />
                      </label>
                    </div>
                    {attachmentError && (
                      <div className="wb-alert is-error">
                        <AlertCircle size={16} />
                        <span>{attachmentError}</span>
                      </div>
                    )}
                    <div className="wb-modal-actions">
                      <button className="btn" onClick={closeMaterialModal}>
                        取消
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={!attachmentFile || attachmentBusy}
                        onClick={() => void uploadAttachmentCandidate()}
                      >
                        {attachmentBusy ? <Loader2 className="spin" size={15} /> : <Upload size={15} />}
                        上传并预览
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="wb-attachment-preview">
                    <div className="wb-attachment-filebar">
                      <Paperclip size={16} />
                      <strong>{attachmentPreview.file_name}</strong>
                      <span>{formatFileSize(attachmentPreview.file_size)}</span>
                      <button className="wb-link-button" onClick={() => void openAttachmentFile(attachmentPreview)}>
                        打开原文件
                      </button>
                    </div>
                    <p className={`wb-attachment-status is-${attachmentPreview.parse_status}`}>
                      {attachmentPreview.parse_status === 'parsed'
                        ? '已提取文字，请人工核对后再确认纳入。'
                        : '未能自动提取可靠文字，请手动补录；原文件仍已保存。'}
                      {attachmentPreview.duplicate ? ' 该文件此前已上传，未重复创建。' : ''}
                    </p>
                    <label className="wb-form-field is-full">
                      <span>用于分析的文字（可编辑）</span>
                      <textarea
                        className="wb-attachment-textarea"
                        value={attachmentText}
                        onChange={(event) => setAttachmentText(event.target.value)}
                        placeholder="请粘贴或补录报告中的文字描述。"
                      />
                    </label>
                    <div className="wb-form-grid">
                      <label className="wb-form-field">
                        <span>来源角色</span>
                        <select
                          value={attachmentForm.role}
                          onChange={(event) => setAttachmentForm((current) => ({
                            ...current,
                            role: event.target.value as 'patient' | 'doctor',
                          }))}
                        >
                          <option value="patient">患者 / 家属</option>
                          <option value="doctor">医生</option>
                        </select>
                      </label>
                      <label className="wb-form-field">
                        <span>原始作者</span>
                        <input
                          value={attachmentForm.original_author}
                          onChange={(event) => setAttachmentForm((current) => ({
                            ...current,
                            original_author: event.target.value,
                          }))}
                        />
                      </label>
                      <label className="wb-form-field">
                        <span>来源时间（可留空）</span>
                        <input
                          value={attachmentForm.source_time}
                          onChange={(event) => setAttachmentForm((current) => ({
                            ...current,
                            source_time: event.target.value,
                          }))}
                        />
                      </label>
                      <label className="wb-form-field">
                        <span>来源性质</span>
                        <input
                          value={attachmentForm.source_nature}
                          onChange={(event) => setAttachmentForm((current) => ({
                            ...current,
                            source_nature: event.target.value,
                          }))}
                        />
                      </label>
                    </div>
                    {attachmentError && (
                      <div className="wb-alert is-error">
                        <AlertCircle size={16} />
                        <span>{attachmentError}</span>
                      </div>
                    )}
                    <div className="wb-modal-actions">
                      <button className="btn" onClick={() => void discardAttachmentCandidate()} disabled={attachmentBusy}>
                        取消并删除附件
                      </button>
                      <button className="btn" onClick={resetAttachmentPreview} disabled={attachmentBusy}>
                        重新选择
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={attachmentBusy || !attachmentText.trim()}
                        onClick={() => void confirmAttachmentCandidate()}
                      >
                        {attachmentBusy ? <Loader2 className="spin" size={15} /> : <Check size={15} />}
                        确认加入材料
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
