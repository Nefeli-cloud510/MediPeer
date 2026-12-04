from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class MessageView(BaseModel):
    id: str
    role: Literal["patient", "doctor"]
    speaker_id: str | None = None
    speaker_name: str | None = None
    speaker_title: str | None = None
    hospital: str | None = None
    text: str
    created_at: str | None = None
    order_basis: str = "unknown"
    needs_review: bool = False
    review_reason: str | None = None
    source_id: str | None = None
    source_nature: str | None = None
    source_note: str | None = None
    uploader_name: str | None = None
    original_author: str | None = None


class CaseMaterialInput(BaseModel):
    role: Literal["patient", "doctor"] = "patient"
    source_id: str | None = Field(default=None, max_length=200)
    speaker_name: str | None = Field(default=None, max_length=120)
    content: str = Field(min_length=1, max_length=20000)
    source_time: str | None = Field(default=None, max_length=80)
    source_nature: str | None = Field(default=None, max_length=120)
    original_author: str | None = Field(default=None, max_length=120)


class CaseCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    patient_question: str = Field(min_length=1, max_length=20000)
    department: str | None = Field(default=None, max_length=120)
    materials: list[CaseMaterialInput] = Field(default_factory=list, max_length=50)


class CaseSummary(BaseModel):
    id: str
    title: str
    department: str | None = None
    platform: str
    validation_scope: str
    version_no: int
    template_key: str | None = None
    status: str
    created_at: str
    updated_at: str
    source_case_id: str | None = None
    patient_question: str | None = None
    material_note: str | None = None
    current_version_id: str | None = None


class DraftView(BaseModel):
    id: str
    case_id: str
    current_text: str
    current_hash: str
    version_no: int
    updated_at: str
    reason: str | None = None
    case_version_id: str | None = None


class CaseDetail(CaseSummary):
    messages: list[MessageView]
    draft: DraftView | None = None


class ReplayRequest(BaseModel):
    focus_message_id: str = Field(min_length=1, max_length=200)
    review_context: Literal["replay", "current"] = "replay"


class ReplayResponse(BaseModel):
    case_id: str
    focus_message_id: str
    cutoff_at: str | None = None
    review_context: Literal["replay", "current"] = "replay"
    visible_messages: list[MessageView]
    prior_answer_message_ids: list[str]
    patient_message_ids: list[str]
    excluded_message_ids: list[str]
    exclusion_reasons: dict[str, str]
    order_quality: Literal["ok", "partial", "unknown"]
