from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import (
    Case,
    CaseVersion,
    Draft,
    DraftVersion,
    Finding,
    ReviewAction,
    Supplement,
    User,
)
from ..schemas import DraftView, ReviewActionView, SupplementView
from .case_service import draft_view


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _messages_hash(messages: list[dict[str, Any]]) -> str:
    raw = json.dumps(messages, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _load_finding(db: Session, case: Case, finding_id: str) -> Finding:
    finding = db.get(Finding, finding_id)
    if finding is None or finding.case_id != case.id:
        raise KeyError("finding not found in this case")
    return finding


def record_review_action(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> ReviewActionView:
    finding = _load_finding(db, case, body["finding_id"])
    action = body["action"]
    review_status = {
        "confirmed": "confirmed",
        "rejected": "rejected",
        "supplement_adopted": "question_adopted",
    }[action]
    finding.review_status = review_status
    record = ReviewAction(
        finding_id=finding.id,
        run_id=finding.run_id,
        action=action,
        note=body.get("note"),
        suggested_text=body.get("suggested_text"),
        created_by=user.username,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return ReviewActionView(
        id=record.id,
        finding_id=record.finding_id,
        run_id=record.run_id,
        action=record.action,
        note=record.note,
        suggested_text=record.suggested_text,
        supplement_id=record.supplement_id,
        created_by=record.created_by,
        created_at=record.created_at,
    )


def add_supplement(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> SupplementView:
    content = body["content"]
    finding_id = body.get("finding_id")
    if finding_id:
        _load_finding(db, case, finding_id)
    current = db.get(CaseVersion, case.current_version_id)
    if current is None:
        raise ValueError("case has no current version, supplement cannot be added")

    message_id = f"app-msg-{uuid.uuid4().hex[:12]}"
    now = _now()
    role = body.get("role", "patient")
    source_type = body.get("source_type", "manual_input")
    speaker_name = body.get("speaker_name") or (
        "患者（人工补录）" if role == "patient" else "医生（人工补录）"
    )
    source_time = body.get("source_time")
    source_nature = body.get("source_nature") or (
        "患者补充材料" if role == "patient" else "医生补充意见"
    )
    uploader_name = body.get("uploader_name") or user.display_name or user.username
    original_author = body.get("original_author") or speaker_name
    messages = [dict(item) for item in current.messages_json]
    messages.append(
        {
            "id": message_id,
            "role": role,
            "speaker_id": f"{role}-current",
            "speaker_name": speaker_name,
            "text": content,
            "created_at": source_time or None,
            "order_basis": "manual_supplement",
            "source_type": source_type,
            "source_nature": source_nature,
            "uploader_name": uploader_name,
            "original_author": original_author,
            "source_note": "系统录入时间与来源时间分开记录。",
            "needs_review": False,
        }
    )
    version_no = current.version_no + 1
    version = CaseVersion(
        case_id=case.id,
        version_no=version_no,
        reason="人工补录患者信息",
        created_by=user.username,
        messages_json=messages,
        messages_hash=_messages_hash(messages),
    )
    db.add(version)
    db.flush()
    case.current_version_id = version.id
    case.version_no = version_no

    supplement = Supplement(
        case_id=case.id,
        case_version_id=version.id,
        finding_id=finding_id,
        source_type=source_type,
        role=role,
        speaker_name=speaker_name,
        source_time=source_time,
        source_nature=source_nature,
        uploader_name=uploader_name,
        original_author=original_author,
        content=content,
        created_by=user.username,
    )
    db.add(supplement)
    db.commit()
    db.refresh(supplement)
    return SupplementView(
        id=supplement.id,
        case_id=case.id,
        case_version_id=version.id,
        version_no=version_no,
        message_id=message_id,
        finding_id=supplement.finding_id,
        source_type=supplement.source_type,
        role=supplement.role,
        speaker_name=supplement.speaker_name,
        source_time=supplement.source_time if hasattr(supplement, "source_time") else source_time,
        source_nature=supplement.source_nature,
        uploader_name=supplement.uploader_name,
        original_author=supplement.original_author,
        content=supplement.content,
        created_by=supplement.created_by,
        created_at=supplement.created_at,
    )


def update_draft(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> DraftView:
    draft_text = body["draft_text"]
    draft = db.scalar(select(Draft).where(Draft.case_id == case.id))
    expected_hash = body.get("expected_draft_hash")
    if draft is not None and expected_hash and draft.current_hash != expected_hash:
        raise ValueError("草稿已被其他操作更新，请刷新后再保存")
    if draft is None:
        draft = Draft(
            case_id=case.id,
            current_text=draft_text,
            current_hash=_text_hash(draft_text),
        )
        db.add(draft)
        db.flush()
        version_no = 1
    else:
        latest = db.scalar(
            select(DraftVersion)
            .where(DraftVersion.draft_id == draft.id)
            .order_by(DraftVersion.version_no.desc())
            .limit(1)
        )
        version_no = latest.version_no + 1 if latest else 1

    db.add(
        DraftVersion(
            draft_id=draft.id,
            version_no=version_no,
            text=draft_text,
            text_hash=_text_hash(draft_text),
            reason=body.get("reason") or "医生保存草稿",
            case_version_id=case.current_version_id,
        )
    )
    draft.current_text = draft_text
    draft.current_hash = _text_hash(draft_text)
    db.commit()
    db.refresh(draft)
    return draft_view(db, draft)
