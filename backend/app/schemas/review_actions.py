from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ReviewActionRequest(BaseModel):
    finding_id: str = Field(min_length=1, max_length=32)
    action: Literal["confirmed", "rejected", "supplement_adopted"]
    note: str | None = Field(default=None, max_length=2000)
    suggested_text: str | None = Field(default=None, max_length=4000)


class ReviewActionView(BaseModel):
    id: str
    finding_id: str
    run_id: str
    action: str
    note: str | None = None
    suggested_text: str | None = None
    supplement_id: str | None = None
    created_by: str
    created_at: str


class SupplementRequest(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    finding_id: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=2000)
    role: Literal["patient", "doctor"] = "patient"
    source_type: Literal[
        "manual_input", "family_dictation", "uploaded_document", "doctor_note"
    ] = "manual_input"
    speaker_name: str | None = Field(default=None, max_length=120)
    source_time: str | None = Field(default=None, max_length=80)
    source_nature: str | None = Field(default=None, max_length=80)
    uploader_name: str | None = Field(default=None, max_length=120)
    original_author: str | None = Field(default=None, max_length=120)


class SupplementView(BaseModel):
    id: str
    case_id: str
    case_version_id: str
    version_no: int
    message_id: str
    finding_id: str | None = None
    source_type: str
    role: str
    speaker_name: str
    source_time: str | None = None
    source_nature: str
    uploader_name: str
    original_author: str
    content: str
    created_by: str
    created_at: str


class DraftUpdateRequest(BaseModel):
    draft_text: str = Field(max_length=20000)
    reason: str | None = Field(default=None, max_length=2000)
    expected_draft_hash: str | None = Field(default=None, max_length=64)


class FindingDiffItem(BaseModel):
    signature: str
    draft_sentence_text: str
    change: Literal["added", "resolved", "unchanged"]
    old_status: str | None = None
    new_status: str = "pending"

