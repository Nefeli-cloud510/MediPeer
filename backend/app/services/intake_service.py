from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.models import Case, CaseVersion, IntakeOverviewSnapshot, User
from ..demo.templates import get_demo_template
from ..schemas.workbench import (
    ConcernView,
    ConsultationRange,
    IntakeOverviewResponse,
    OverviewContent,
)
from .llm_client import complete_json


_STATUS_LABELS = {
    "addressed": "已回应",
    "partially_addressed": "部分回应",
    "needs_response": "尚待回应",
    "needs_information": "需要补充信息",
}


def _template_for_case(case: Case) -> dict[str, Any]:
    if not case.template_key:
        return {}
    try:
        return get_demo_template(case.template_key)
    except KeyError:
        return {}


def _message_block(version: CaseVersion) -> str:
    lines: list[str] = []
    for message in version.messages_json:
        role = "患者/家属" if message.get("role") == "patient" else "医生"
        created_at = message.get("created_at") or "时间未提供"
        nature = message.get("source_nature") or ""
        speaker = message.get("speaker_name") or role
        lines.append(
            f"[{message['id']}] {role}｜{speaker}｜{created_at}｜{nature}\n"
            f"{message['text']}"
        )
    return "\n\n".join(lines)


def _fallback_overview(case: Case, version: CaseVersion) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    template = _template_for_case(case)
    if template.get("overview_seed") and template.get("concerns_seed"):
        overview = {
            key: (list(value) if isinstance(value, list) else value)
            for key, value in dict(template["overview_seed"]).items()
        }
        concerns = [dict(item) for item in template["concerns_seed"]]
        _append_supplement_context(version, overview, concerns)
        return overview, concerns

    patient_messages = [
        item for item in version.messages_json if item.get("role") == "patient"
    ]
    doctor_messages = [
        item for item in version.messages_json if item.get("role") == "doctor"
    ]
    course_text = patient_messages[0]["text"] if patient_messages else "当前材料未提供患者陈述。"
    overview = {
        "summary": course_text[:180],
        "course": [course_text[:260]],
        "prior_opinions": [
            f"{item.get('speaker_name') or '匿名医生'}：{item['text'][:180]}"
            for item in doctor_messages[:4]
        ],
        "missing_information": [
            "当前材料未提供原始报告时，不能把医生转述升级为已核实检查事实。",
            "材料范围和提问时间需按原始记录核对。",
        ],
    }
    concerns = [
        {
            "id": "concern-general",
            "title": "患者本次主要关切",
            "question": "结合患者原文整理其希望得到的答复。",
            "prior_response": "需对照既往医生回复逐项说明已回应和仍待补充的内容。",
            "status": "needs_information",
            "status_label": _STATUS_LABELS["needs_information"],
            "evidence_message_ids": [
                item["id"] for item in patient_messages[:1]
            ],
        }
    ]
    _append_supplement_context(version, overview, concerns)
    return overview, concerns


def _append_supplement_context(
    version: CaseVersion,
    overview: dict[str, Any],
    concerns: list[dict[str, Any]],
) -> None:
    supplements = [
        item
        for item in version.messages_json
        if item.get("order_basis") == "manual_supplement"
    ]
    if not supplements:
        return
    overview["summary"] = (
        str(overview.get("summary") or "").rstrip("。")
        + "。当前材料版本已包含人工补录，需结合补录内容重新判断。"
    )
    for item in supplements:
        speaker = item.get("speaker_name") or "患者（人工补录）"
        nature = item.get("source_nature") or "补充材料"
        overview.setdefault("course", []).append(
            f"人工补录｜{speaker}｜来源性质：{nature}：{item.get('text', '')[:220]}"
        )
    concerns.append(
        {
            "id": "concern-supplement",
            "title": "新增补录材料是否改变原判断",
            "question": (
                "人工补录进入当前材料版本后，需要重新核对原草稿中的"
                "检查、病理及治疗相关表述。"
            ),
            "prior_response": (
                "补录内容已纳入当前版本，但来源时间缺失或内容不足时仍应保留待核。"
            ),
            "status": "needs_information",
            "status_label": _STATUS_LABELS["needs_information"],
            "evidence_message_ids": [item["id"] for item in supplements[-3:]],
        }
    )


def _normalize_overview(
    content: dict[str, Any],
    version: CaseVersion,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    raw_overview = content.get("overview")
    if not isinstance(raw_overview, dict):
        raise ValueError("模型输出缺少 overview")
    required_lists = ("course", "prior_opinions", "missing_information")
    overview = {
        "summary": str(raw_overview.get("summary") or "").strip(),
        "course": [str(item).strip() for item in raw_overview.get("course") or [] if str(item).strip()],
        "prior_opinions": [
            str(item).strip()
            for item in raw_overview.get("prior_opinions") or []
            if str(item).strip()
        ],
        "missing_information": [
            str(item).strip()
            for item in raw_overview.get("missing_information") or []
            if str(item).strip()
        ],
    }
    if not overview["summary"] or any(not overview[key] for key in required_lists):
        raise ValueError("模型输出 overview 字段不完整")

    message_ids = {item["id"] for item in version.messages_json}
    concerns: list[dict[str, Any]] = []
    for raw in content.get("concerns") or []:
        if not isinstance(raw, dict):
            continue
        status = str(raw.get("status") or "")
        if status not in _STATUS_LABELS:
            continue
        evidence_ids = [
            str(item) for item in raw.get("evidence_message_ids") or [] if str(item) in message_ids
        ]
        title = str(raw.get("title") or "").strip()
        question = str(raw.get("question") or "").strip()
        prior_response = str(raw.get("prior_response") or "").strip()
        if not title or not question or not prior_response:
            continue
        concerns.append(
            {
                "id": str(raw.get("id") or f"concern-{len(concerns) + 1}"),
                "title": title,
                "question": question,
                "prior_response": prior_response,
                "status": status,
                "status_label": _STATUS_LABELS[status],
                "evidence_message_ids": evidence_ids,
            }
        )
    if len(concerns) < 2:
        raise ValueError("模型输出患者关切不足两条")
    return overview, concerns


def _range(version: CaseVersion) -> ConsultationRange:
    times = sorted(
        item["created_at"]
        for item in version.messages_json
        if item.get("created_at")
    )
    return ConsultationRange(
        case_version_id=version.id,
        version_no=version.version_no,
        included_message_ids=[item["id"] for item in version.messages_json],
        starts_at=times[0] if times else None,
        ends_at=times[-1] if times else None,
        cutoff_basis=(
            "T0包含本文件所列全部咨询文字，不代表真实入院截止点；"
            "患者提问时间未提供，不补造时间。"
        ),
        note=(
            "参与本次处理的材料以当前病例版本中的全部咨询文字为准。"
            "历史医生回复只作为案例材料，不作为当前诊疗指南。"
        ),
    )


def _view(snapshot: IntakeOverviewSnapshot, version: CaseVersion) -> IntakeOverviewResponse:
    return IntakeOverviewResponse(
        snapshot_id=snapshot.id,
        case_id=snapshot.case_id,
        case_version_id=snapshot.case_version_id,
        status=snapshot.status,
        source_mode=snapshot.source_mode,
        model_name=snapshot.model_name,
        elapsed_ms=snapshot.elapsed_ms,
        error=snapshot.error,
        overview=OverviewContent.model_validate(snapshot.overview_json),
        concerns=[ConcernView.model_validate(item) for item in snapshot.concerns_json],
        range=_range(version),
    )


def get_or_create_overview(
    db: Session,
    case: Case,
    user: User,
    *,
    refresh: bool = False,
) -> IntakeOverviewResponse:
    version = db.get(CaseVersion, case.current_version_id)
    if version is None:
        raise ValueError("case has no current version")
    if not refresh:
        existing = db.scalar(
            select(IntakeOverviewSnapshot)
            .where(
                IntakeOverviewSnapshot.case_id == case.id,
                IntakeOverviewSnapshot.case_version_id == version.id,
            )
            .order_by(IntakeOverviewSnapshot.created_at.desc())
            .limit(1)
        )
        if existing is not None:
            return _view(existing, version)

    settings = get_settings()
    source_mode = "rule_demo"
    status = "succeeded"
    error: str | None = None
    elapsed_ms = 0
    model_name = settings.resolved_llm_model
    overview, concerns = _fallback_overview(case, version)

    if settings.resolved_llm_provider == "openai_compatible":
        system = (
            "你是 MediPeer 接诊整理助手。只依据给定咨询原文整理，"
            "严格区分患者/家属陈述、医生意见和材料未提供内容。"
            "医生推测不能升级为已核实检查事实，多名医生意见相同也不等于确诊。"
            "输出 JSON。"
        )
        user_prompt = (
            "请输出接诊概览和患者关切。只输出一个JSON对象，不要解释。"
            "患者关切状态必须按内容判断，不能用回答数量代替质量。"
            "证据 message_id 只能使用材料中存在的ID。\n"
            "长度要求：summary不超过60字；overview每类1-3条，每条一句话且不超过45字；"
            "concerns输出3-4条，question和prior_response各不超过50字。"
            "不要复制整段原文，不要展开分析过程。\n"
            '格式：{"overview":{"summary":"一句话主要情况",'
            '"course":["就诊及咨询经过"],"prior_opinions":["既往医生主要观点"],'
            '"missing_information":["尚缺或需核实信息"]},'
            '"concerns":[{"id":"concern-1","title":"患者具体关切",'
            '"question":"为何值得回应","prior_response":"已有回应概括",'
            '"status":"addressed|partially_addressed|needs_response|needs_information",'
            '"evidence_message_ids":["消息ID"]}]}\n'
            f"【当前咨询材料｜版本v{version.version_no}】\n{_message_block(version)}"
        )
        result = complete_json(system, user_prompt, settings, max_tokens=2200)
        elapsed_ms = int(result.get("latency_ms") or 0)
        if result["status"] == "ok":
            try:
                overview, concerns = _normalize_overview(result["content"], version)
                source_mode = "model"
            except ValueError as exc:
                status = "fallback_rule"
                error = f"模型输出校验失败：{exc}"
        else:
            status = "fallback_rule"
            error = f"{result.get('error_class')}: {result.get('error')}"

    snapshot = IntakeOverviewSnapshot(
        case_id=case.id,
        case_version_id=version.id,
        status=status,
        source_mode=source_mode,
        model_name=model_name if source_mode == "model" else "规则整理",
        overview_json=overview,
        concerns_json=concerns,
        error=error,
        elapsed_ms=elapsed_ms,
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return _view(snapshot, version)
