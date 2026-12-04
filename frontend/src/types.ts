export type MessageRole = 'patient' | 'doctor';

export interface MessageView {
  id: string;
  role: MessageRole;
  speaker_id: string | null;
  speaker_name: string | null;
  speaker_title: string | null;
  hospital: string | null;
  text: string;
  created_at: string | null;
  order_basis: string;
  needs_review: boolean;
  review_reason: string | null;
  source_id: string | null;
  source_nature: string | null;
  source_note: string | null;
  uploader_name: string | null;
  original_author: string | null;
}

export interface CaseSummary {
  id: string;
  title: string;
  department: string | null;
  platform: string;
  validation_scope: string;
  version_no: number;
  template_key: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  source_case_id: string | null;
  patient_question: string | null;
  material_note: string | null;
  current_version_id: string | null;
}

export interface CaseExportView {
  export_id: string;
  case_id: string;
  run_id: string;
  format: 'json' | 'markdown';
  file_name: string;
  content: string;
  created_at: string;
}

export interface DraftView {
  id: string;
  case_id: string;
  current_text: string;
  current_hash: string;
  version_no: number;
  updated_at: string;
  reason: string | null;
  case_version_id: string | null;
}

export interface CaseDetail extends CaseSummary {
  messages: MessageView[];
  draft: DraftView | null;
}

export interface DemoTemplate {
  key: string;
  title: string;
  department: string;
  platform: string;
  validation_scope: string;
}

export interface DemoTemplateMessage {
  id: string | null;
  source_id: string | null;
  role: MessageRole;
  speaker_name: string | null;
  text: string;
  created_at: string | null;
  source_nature: string | null;
  original_author: string | null;
}

export interface DemoTemplateDetail extends DemoTemplate {
  patient_question: string;
  material_note: string;
  messages: DemoTemplateMessage[];
}

export interface CaseMaterialInput {
  role: MessageRole;
  source_id?: string | null;
  speaker_name?: string | null;
  content: string;
  source_time?: string | null;
  source_nature?: string | null;
  original_author?: string | null;
}

export interface CaseCreateRequest {
  title?: string | null;
  patient_question: string;
  department?: string | null;
  materials?: CaseMaterialInput[];
}

export interface UserView {
  id: string;
  username: string;
  display_name: string;
  role: string;
}

export interface LoginResponse {
  token: string;
  token_type: string;
  user: UserView;
}

export interface ReplayResponse {
  case_id: string;
  focus_message_id: string;
  cutoff_at: string | null;
  review_context: 'replay' | 'current';
  visible_messages: MessageView[];
  prior_answer_message_ids: string[];
  patient_message_ids: string[];
  excluded_message_ids: string[];
  exclusion_reasons: Record<string, string>;
  order_quality: 'ok' | 'partial' | 'unknown';
}

export type PatientFactStatus =
  | 'confirmed'
  | 'denied'
  | 'uncertain'
  | 'unknown'
  | 'asked_unanswered';

export interface PatientFactEvidenceRef {
  message_id: string;
  role: MessageRole;
  snippet: string;
  kind: 'patient_statement' | 'doctor_question_inference';
}

export interface PatientFactView {
  id: string;
  dimension: string;
  statement: string;
  status: PatientFactStatus;
  time_range: string | null;
  condition: string | null;
  evidence_refs: PatientFactEvidenceRef[];
  checked_message_ids: string[];
}

export interface PatientFactAnalysisResponse {
  run_id: string;
  case_id: string;
  focus_message_id: string;
  cutoff_at: string | null;
  review_context: 'replay' | 'current';
  order_quality: 'ok' | 'partial' | 'unknown';
  source_mode: string;
  model_name: string;
  rules_version: string;
  facts: PatientFactView[];
}

export type DoctorOpinionKind =
  | 'doctor_opinion'
  | 'doctor_question'
  | 'doctor_condition';

export interface DoctorOpinionEvidenceRef {
  message_id: string;
  role: 'doctor';
  snippet: string;
  kind: DoctorOpinionKind;
}

export type OpinionClaimType =
  | 'clarifying_question'
  | 'recommendation'
  | 'general_knowledge'
  | 'patient_fact_statement'
  | 'possible_explanation';

export type OpinionCertainty = 'asserted' | 'conditional' | 'hedged';
export type OpinionPolarity = 'positive' | 'negative';

export type OpinionDraftRelation =
  | 'answered_by_draft'
  | 'unanswered_question'
  | 'diverging'
  | 'conditional_only'
  | 'complementing'
  | 'reinforcing';

export interface DoctorOpinionView {
  id: string;
  source_message_id: string;
  speaker_name: string | null;
  speaker_title: string | null;
  hospital: string | null;
  topic: string;
  claim_type: OpinionClaimType;
  statement: string;
  polarity: OpinionPolarity;
  certainty: OpinionCertainty;
  condition: string | null;
  time_range: string | null;
  draft_relation: OpinionDraftRelation;
  draft_explanation: string;
  evidence_refs: DoctorOpinionEvidenceRef[];
  checked_message_ids: string[];
}

export type PeerRelationType =
  | 'repeat'
  | 'supplement'
  | 'divergence'
  | 'conditional_diff'
  | 'unresolved';

export interface PeerOpinionRelationView {
  id: string;
  source_claim_id: string;
  target_claim_id: string;
  source_message_id: string;
  target_message_id: string;
  relation_type: PeerRelationType;
  divergence_kind: string | null;
  explanation: string;
  applicability_conditions: string | null;
  evidence_refs: DoctorOpinionEvidenceRef[];
}

export interface DoctorOpinionAnalysisResponse {
  run_id: string;
  case_id: string;
  focus_message_id: string;
  cutoff_at: string | null;
  review_context: 'replay' | 'current';
  order_quality: 'ok' | 'partial' | 'unknown';
  source_mode: string;
  model_name: string;
  rules_version: string;
  opinions: DoctorOpinionView[];
  peer_relations: PeerOpinionRelationView[];
}

export type JointContribution =
  | 'new_claim'
  | 'repeats_prior'
  | 'reinforces_prior'
  | 'answers_prior_question'
  | 'unanswered_question'
  | 'diverges_from_prior'
  | 'mixed_prior_views'
  | 'condition_only';

export type JointPatientGrounding =
  | 'patient_stated'
  | 'patient_denied'
  | 'patient_uncertain'
  | 'unmentioned'
  | 'detail_unverified'
  | 'doctor_question_only'
  | 'mixed_temporal'
  | 'professional_recommendation'
  | 'needs_review';

export type JointSuggestedAction =
  | 'keep_and_confirm'
  | 'defer'
  | 'revise_fact_statement'
  | 'clarify_or_revise'
  | 'clarify_condition'
  | 'view_both_sources';

export interface JointDraftSentenceView {
  id: string;
  text: string;
}

export interface JointReviewEvidenceRef {
  message_id: string;
  role: MessageRole;
  snippet: string;
  kind: string;
}

export interface JointFindingView {
  id: string;
  draft_sentence_id: string;
  draft_sentence_text: string;
  contribution: JointContribution;
  patient_grounding: JointPatientGrounding;
  explanation: string;
  evidence_refs: JointReviewEvidenceRef[];
  related_fact_ids: string[];
  related_claim_ids: string[];
  checked_message_ids: string[];
  suggested_action: JointSuggestedAction;
  review_status: string;
  signature: string;
}

export interface JointReviewAnalysisResponse {
  run_id: string;
  case_id: string;
  focus_message_id: string;
  cutoff_at: string | null;
  review_context: 'replay' | 'current';
  order_quality: 'ok' | 'partial' | 'unknown';
  source_mode: string;
  model_name: string;
  rules_version: string;
  draft_text: string;
  draft_sentences: JointDraftSentenceView[];
  findings: JointFindingView[];
  previous_run_id: string | null;
  diff_reason: string | null;
  diff: FindingDiffItem[];
}

export type FindingDiffChange = 'added' | 'resolved' | 'unchanged';

export interface FindingDiffItem {
  signature: string;
  draft_sentence_text: string;
  change: FindingDiffChange;
  old_status: string | null;
  new_status: string;
}

export type ReviewActionKind = 'confirmed' | 'rejected' | 'supplement_adopted';

export interface ReviewActionRequest {
  finding_id: string;
  action: ReviewActionKind;
  note?: string;
  suggested_text?: string;
}

export interface ReviewActionView {
  id: string;
  finding_id: string;
  run_id: string;
  action: string;
  note: string | null;
  suggested_text: string | null;
  supplement_id: string | null;
  created_by: string;
  created_at: string;
}

export interface SupplementRequest {
  content: string;
  finding_id?: string;
  note?: string;
  role?: 'patient' | 'doctor';
  source_type?: 'manual_input' | 'family_dictation' | 'uploaded_document' | 'doctor_note';
  speaker_name?: string;
  source_time?: string | null;
  source_nature?: string;
  uploader_name?: string;
  original_author?: string;
}

export interface SupplementView {
  id: string;
  case_id: string;
  case_version_id: string;
  version_no: number;
  message_id: string;
  finding_id: string | null;
  source_type: string;
  role: string;
  speaker_name: string;
  source_time: string | null;
  source_nature: string;
  uploader_name: string;
  original_author: string;
  content: string;
  created_by: string;
  created_at: string;
}

export interface DraftUpdateRequest {
  draft_text: string;
  reason?: string;
  expected_draft_hash?: string;
}

export type ConcernStatus =
  | 'addressed'
  | 'partially_addressed'
  | 'needs_response'
  | 'needs_information';

export interface ConcernView {
  id: string;
  title: string;
  question: string;
  prior_response: string;
  status: ConcernStatus;
  status_label: string;
  evidence_message_ids: string[];
}

export interface IntakeOverviewResponse {
  snapshot_id: string;
  case_id: string;
  case_version_id: string;
  status: string;
  source_mode: string;
  model_name: string;
  elapsed_ms: number;
  error: string | null;
  overview: {
    summary: string;
    course: string[];
    prior_opinions: string[];
    missing_information: string[];
  };
  concerns: ConcernView[];
  range: {
    case_version_id: string;
    version_no: number;
    included_message_ids: string[];
    starts_at: string | null;
    ends_at: string | null;
    cutoff_basis: string;
    note: string;
  };
}

export interface DraftGenerateRequest {
  case_version_id: string;
  selected_concern_ids: string[];
  expected_draft_hash?: string;
  replace_existing?: boolean;
  current_concern_only?: boolean;
}

export interface DraftGenerateResponse {
  run_id: string;
  case_id: string;
  case_version_id: string;
  status: string;
  source_mode: string;
  model_name: string;
  elapsed_ms: number;
  selected_concern_ids: string[];
  draft: DraftView;
}

export interface PolishResponse {
  run_id: string;
  status: 'succeeded' | 'failed' | 'rejected' | 'unavailable' | string;
  source_mode: string;
  model_name: string;
  elapsed_ms: number;
  original_text: string;
  polished_text: string | null;
  original_hash: string;
  message: string | null;
  constraint_changes: string[];
  check_status: 'passed' | 'changed' | 'uncertain' | null;
  check_details: Array<Record<string, unknown>>;
}

export interface ApplyPolishResponse {
  changed: boolean;
  draft: DraftView;
  review_stale: boolean;
  confirmation_cleared: boolean;
  message: string | null;
}

export interface AttachmentView {
  id: string;
  case_id: string;
  case_version_id: string | null;
  version_no: number | null;
  message_id: string | null;
  file_name: string;
  mime_type: string;
  file_size: number;
  file_hash: string;
  parse_status: string;
  derived_text: string;
  attachment_status: 'pending' | 'confirmed' | 'cancelled' | string;
  role: MessageRole | string;
  speaker_name: string;
  source_time: string | null;
  source_nature: string;
  uploader_name: string;
  original_author: string;
  created_at: string;
  preview_url: string;
  duplicate: boolean;
  parse_note: string | null;
}

export interface AttachmentConfirmRequest {
  expected_case_version_id: string;
  content: string;
  role: MessageRole;
  speaker_name?: string | null;
  source_time?: string | null;
  source_nature?: string | null;
  original_author?: string | null;
}

export interface DraftVersionView {
  id: string;
  version_no: number;
  text: string;
  text_hash: string;
  reason: string;
  case_version_id: string | null;
  source_run_id: string | null;
  created_at: string;
  is_current: boolean;
}

export type ReviewSeverity = 'info' | 'warning' | 'risk';

export interface ReviewEvidenceRef {
  message_id: string;
  role: MessageRole;
  snippet: string;
  kind: string;
  verification?: string | null;
  citation_origin?: string | null;
  speaker_name?: string | null;
  created_at?: string | null;
  source_nature?: string | null;
  source_note?: string | null;
  uploader_name?: string | null;
  original_author?: string | null;
  order_basis?: string | null;
}

export interface ReviewFindingView {
  id: string;
  draft_sentence_id: string;
  draft_sentence_text: string;
  problem_type: string;
  severity: ReviewSeverity;
  conclusion: string;
  explanation: string;
  evidence_refs: ReviewEvidenceRef[];
  peer_note: string | null;
  suggested_action: string;
  candidate_text: string | null;
  candidate_edit_type: 'replace_clause' | 'manual' | string;
  candidate_status?: string;
  auto_apply_allowed?: boolean;
  manual_reason?: string | null;
  locator: {
    strategy?: string;
    bad_text?: string;
    sentence_text?: string;
    manual_reason?: string | null;
    candidate_status?: string;
    auto_apply_allowed?: boolean;
    unresolved_citations?: string[];
    reference_problems?: Array<Record<string, unknown>>;
  };
  review_status: string;
}

export interface ReviewResponse {
  review_id: string;
  case_id: string;
  case_version_id: string;
  draft_version_id: string;
  status: string;
  source_mode: string;
  model_name: string;
  summary: {
    finding_count: number;
    risk_count: number;
    warning_count: number;
    info_count: number;
    checked_sentences: number;
    peer_dimension_checked: boolean;
    model_error: string | null;
    note: string;
    result_basis: 'rule_only' | 'rule_and_model';
  };
  findings: ReviewFindingView[];
  reviewed_at: string;
}

export interface ApplyCorrectionRequest {
  finding_id: string;
  expected_draft_hash: string;
  expected_sentence: string;
  candidate_text?: string;
  note?: string;
}

export interface CorrectionApplyResponse {
  finding_id: string;
  changed: boolean;
  previous_text: string;
  updated_text: string;
  draft: DraftView;
  review_stale: boolean;
  manual_confirmation_required: boolean;
  message: string | null;
}

export interface ConfirmationView {
  id: string;
  case_id: string;
  case_version_id: string;
  draft_version_id: string;
  text_hash: string;
  confirmed_text: string;
  confirmed_by: string;
  created_at: string;
}

export interface ActivityRun {
  id: string;
  status: string;
  source_mode: string;
  model_name: string;
  elapsed_ms?: number;
  error?: string | null;
  draft_version_id?: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface ActivitySupplement {
  id: string;
  role: string;
  speaker_name: string;
  source_type: string;
  source_time: string | null;
  source_nature: string;
  uploader_name: string;
  original_author: string;
  content: string;
  case_version_id: string;
  created_at: string;
}

export interface WorkbenchActivityResponse {
  case_id: string;
  case_version_id: string;
  draft_version_id: string | null;
  generation_runs: ActivityRun[];
  reviews: ActivityRun[];
  draft_versions: DraftVersionView[];
  confirmations: ConfirmationView[];
  supplements: ActivitySupplement[];
}

export interface Session {
  token: string;
  user: UserView;
}
