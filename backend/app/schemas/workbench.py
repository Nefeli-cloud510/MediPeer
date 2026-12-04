from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .case import DraftView


class ConcernView(BaseModel):
    id: str
    title: str
    question: str
    prior_response: str
    status: Literal[
        "addressed", "partially_addressed", "needs_response", "needs_information"
    ]
    status_label: str
    evidence_message_ids: list[str] = Field(default_factory=list)


class OverviewContent(BaseModel):
    summary: str
    course: list[str]
    prior_opinions: list[str]
    missing_information: list[str]


class ConsultationRange(BaseModel):
    case_version_id: str
    version_no: int
    included_message_ids: list[str]
    starts_at: str | None = None
    ends_at: str | None = None
    cutoff_basis: str
    note: str


class IntakeOverviewResponse(BaseModel):
    snapshot_id: str
    case_id: str
    case_version_id: str
    status: str
    source_mode: str
    model_name: str
    elapsed_ms: int
    error: str | None = None
    overview: OverviewContent
    concerns: list[ConcernView]
    range: ConsultationRange


class DraftGenerateRequest(BaseModel):
    case_version_id: str = Field(min_length=1, max_length=32)
    selected_concern_ids: list[str] = Field(default_factory=list, max_length=12)
    expected_draft_hash: str | None = Field(default=None, max_length=64)
    replace_existing: bool = False
    current_concern_only: bool = True


class DraftGenerateResponse(BaseModel):
    run_id: str
    case_id: str
    case_version_id: str
    status: str
    source_mode: str
    model_name: str
    elapsed_ms: int
    selected_concern_ids: list[str]
    draft: DraftView


class DraftVersionView(BaseModel):
    id: str
    version_no: int
    text: str
    text_hash: str
    reason: str
    case_version_id: str | None = None
    source_run_id: str | None = None
    created_at: str
    is_current: bool


class ReviewRequest(BaseModel):
    case_version_id: str = Field(min_length=1, max_length=32)


class ReviewFindingView(BaseModel):
    id: str
    draft_sentence_id: str
    draft_sentence_text: str
    problem_type: str
    severity: Literal["info", "warning", "risk"]
    conclusion: str
    explanation: str
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list)
    peer_note: str | None = None
    suggested_action: str
    candidate_text: str | None = None
    candidate_edit_type: str = "manual"
    candidate_status: str = "none"
    auto_apply_allowed: bool = False
    manual_reason: str | None = None
    locator: dict[str, Any] = Field(default_factory=dict)
    review_status: str = "pending"


class ReviewResponse(BaseModel):
    review_id: str
    case_id: str
    case_version_id: str
    draft_version_id: str
    status: str
    source_mode: str
    model_name: str
    summary: dict[str, Any]
    findings: list[ReviewFindingView]
    reviewed_at: str


class ApplyCorrectionRequest(BaseModel):
    finding_id: str = Field(min_length=1, max_length=32)
    expected_draft_hash: str = Field(min_length=1, max_length=64)
    expected_sentence: str = Field(min_length=1, max_length=4000)
    candidate_text: str | None = Field(default=None, max_length=20000)
    note: str | None = Field(default=None, max_length=2000)


class CorrectionApplyResponse(BaseModel):
    finding_id: str
    changed: bool
    previous_text: str
    updated_text: str
    replaced_text: str = ""
    draft: DraftView
    review_stale: bool = True
    manual_confirmation_required: bool = False
    message: str | None = None


class ConfirmRequest(BaseModel):
    case_version_id: str = Field(min_length=1, max_length=32)
    expected_text_hash: str = Field(min_length=1, max_length=64)


class ConfirmationView(BaseModel):
    id: str
    case_id: str
    case_version_id: str
    draft_version_id: str
    text_hash: str
    confirmed_text: str
    confirmed_by: str
    created_at: str


class WorkbenchActivityResponse(BaseModel):
    case_id: str
    case_version_id: str
    draft_version_id: str | None = None
    generation_runs: list[dict[str, Any]] = Field(default_factory=list)
    reviews: list[dict[str, Any]] = Field(default_factory=list)
    draft_versions: list[DraftVersionView] = Field(default_factory=list)
    confirmations: list[ConfirmationView] = Field(default_factory=list)
    supplements: list[dict[str, Any]] = Field(default_factory=list)


class PolishRequest(BaseModel):
    case_version_id: str = Field(min_length=1, max_length=32)
    expected_draft_hash: str = Field(min_length=1, max_length=64)
    selected_concern_ids: list[str] = Field(default_factory=list, max_length=12)


class PolishResponse(BaseModel):
    run_id: str
    status: str
    source_mode: str
    model_name: str
    elapsed_ms: int
    original_text: str
    polished_text: str | None = None
    original_hash: str
    message: str | None = None
    constraint_changes: list[str] = Field(default_factory=list)
    check_status: Literal["passed", "changed", "uncertain"] | None = None
    check_details: list[dict[str, Any]] = Field(default_factory=list)


class ApplyPolishRequest(BaseModel):
    case_version_id: str = Field(min_length=1, max_length=32)
    expected_draft_hash: str = Field(min_length=1, max_length=64)
    original_text: str = Field(min_length=1, max_length=20000)
    polished_text: str = Field(min_length=1, max_length=20000)


class ApplyPolishResponse(BaseModel):
    changed: bool
    draft: DraftView
    review_stale: bool = True
    confirmation_cleared: bool = False
    message: str | None = None


class AttachmentView(BaseModel):
    id: str
    case_id: str
    case_version_id: str | None = None
    version_no: int | None = None
    message_id: str | None = None
    file_name: str
    mime_type: str
    file_size: int
    file_hash: str
    parse_status: str
    derived_text: str
    attachment_status: str
    role: str
    speaker_name: str
    source_time: str | None = None
    source_nature: str
    uploader_name: str
    original_author: str
    created_at: str
    preview_url: str
    duplicate: bool = False
    parse_note: str | None = None


class AttachmentTextUpdate(BaseModel):
    derived_text: str = Field(max_length=20000)


class AttachmentConfirmRequest(BaseModel):
    expected_case_version_id: str = Field(min_length=1, max_length=32)
    content: str = Field(min_length=1, max_length=20000)
    role: Literal["patient", "doctor"] = "patient"
    speaker_name: str | None = Field(default=None, max_length=120)
    source_time: str | None = Field(default=None, max_length=80)
    source_nature: str | None = Field(default=None, max_length=80)
    original_author: str | None = Field(default=None, max_length=120)
