from __future__ import annotations

import hashlib
import io
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.models import (
    AnalysisRun,
    Case,
    CaseVersion,
    Draft,
    DraftConfirmation,
    DraftGenerationRun,
    DraftVersion,
    Finding,
    ReviewAction,
    Supplement,
    User,
)
from ..demo.templates import get_demo_template
from ..schemas.case import DraftView
from ..schemas.exports import CaseExportView
from ..schemas.workbench import (
    AttachmentConfirmRequest,
    AttachmentView,
    ApplyPolishRequest,
    ApplyPolishResponse,
    ApplyCorrectionRequest,
    ConcernView,
    ConfirmationView,
    ConsultationRange,
    CorrectionApplyResponse,
    DraftGenerateRequest,
    DraftGenerateResponse,
    DraftVersionView,
    PolishRequest,
    PolishResponse,
    ReviewFindingView,
    ReviewResponse,
    WorkbenchActivityResponse,
)
from .case_service import draft_view
from .intake_service import get_or_create_overview
from .llm_client import complete_json
from .sentence_utils import split_review_sentences


PROMPT_VERSION_PATIENT_REPLY = "medipeer_patient_reply_v4"
PROMPT_VERSION_POLISH = "medipeer_polish_v4"
PROMPT_VERSION_POLISH_CHECK = "medipeer_polish_alignment_v2"

# 构造的表达示例，仅用于学习语气与结构，不作为当前病例事实。
_STYLE_EXAMPLES = (
    "【表达示例｜只学语气，不提供病例事实】\n"
    "1. 承接具体担忧：两次检查说法不一样，您担心是不是已经确诊，这个顾虑很具体。"
    "我们可以先把两次报告和就诊经过对齐，再看哪些已经明确、哪些还需要补充。\n"
    "2. 解释已知与未知：从现有文字看，家里人说9月按肺炎治疗过、后来复查过CT，"
    "但这些是家属转述，原始报告还没有看到。\n"
    "3. 提出针对性补问：如果方便，请补充两次CT的报告原文或检查日期，"
    "以及是否做过病理检查、结果如何；这些信息能帮助我们判断下一步。\n"
)


class WorkbenchConflict(ValueError):
    """The request no longer matches the current draft or case version."""


class WorkbenchModelError(RuntimeError):
    """A configured model call failed; no preset result may replace it."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _json_hash(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _template_for_case(case: Case) -> dict[str, Any]:
    if not case.template_key:
        return {}
    try:
        return get_demo_template(case.template_key)
    except KeyError:
        return {}


def _current_version(db: Session, case: Case, case_version_id: str) -> CaseVersion:
    version = db.get(CaseVersion, case_version_id)
    if version is None or version.case_id != case.id:
        raise WorkbenchConflict("病例材料版本不存在或不属于当前病例")
    if case.current_version_id != version.id:
        raise WorkbenchConflict("病例材料已更新，请刷新后重新处理")
    return version


def _latest_draft_version(db: Session, draft: Draft) -> DraftVersion | None:
    return db.scalar(
        select(DraftVersion)
        .where(DraftVersion.draft_id == draft.id)
        .order_by(DraftVersion.version_no.desc())
        .limit(1)
    )


def _ensure_draft(db: Session, case: Case) -> Draft:
    draft = db.scalar(select(Draft).where(Draft.case_id == case.id))
    if draft is None:
        draft = Draft(case_id=case.id, current_text="", current_hash=_text_hash(""))
        db.add(draft)
        db.flush()
        db.add(
            DraftVersion(
                draft_id=draft.id,
                version_no=1,
                text="",
                text_hash=_text_hash(""),
                reason="空白初始稿",
                case_version_id=case.current_version_id,
            )
        )
        db.commit()
        db.refresh(draft)
    return draft


def _next_draft_version_no(db: Session, draft: Draft) -> int:
    latest = _latest_draft_version(db, draft)
    return (latest.version_no + 1) if latest else 1


def _message_block(version: CaseVersion) -> str:
    lines: list[str] = []
    for message in version.messages_json:
        role = "患者/家属" if message.get("role") == "patient" else "医生"
        speaker = message.get("speaker_name") or role
        created_at = message.get("created_at") or "时间未提供"
        nature = message.get("source_nature") or "来源性质未标注"
        lines.append(
            f"[{message['id']}] {role}｜{speaker}｜{created_at}｜{nature}\n"
            f"{message['text']}"
        )
    return "\n\n".join(lines)


def _concern_views(db: Session, case: Case, user: User) -> list[ConcernView]:
    overview = get_or_create_overview(db, case, user, refresh=False)
    return overview.concerns


def get_overview(
    db: Session,
    case: Case,
    user: User,
    *,
    refresh: bool = False,
):
    return get_or_create_overview(db, case, user, refresh=refresh)


def _selected_concerns(
    concerns: list[ConcernView],
    selected_ids: list[str],
) -> list[ConcernView]:
    if not selected_ids:
        return concerns
    by_id = {concern.id: concern for concern in concerns}
    unknown = [concern_id for concern_id in selected_ids if concern_id not in by_id]
    if unknown:
        raise WorkbenchConflict(f"存在无效的关切编号：{', '.join(unknown)}")
    return [by_id[concern_id] for concern_id in selected_ids]


def _preset_draft(case: Case, version: CaseVersion, concerns: list[ConcernView]) -> str:
    template = _template_for_case(case)
    preset = str(template.get("demo_draft_text") or "").strip()
    if preset:
        return preset
    concern_text = "；".join(concern.title for concern in concerns) or "患者本次主要关切"
    return (
        f"您这次主要关心的是：{concern_text}。这些顾虑很具体，我们可以先把已经知道的情况"
        "和还需要核实的部分分开来看。\n\n"
        "目前能看到的只是咨询文字，原始影像、完整检查报告和病理结果都还没有提供。"
        "所以现有材料只能提示需要进一步确认，还不能据此认定已经确诊。\n\n"
        "如果方便，请补充相关检查的日期和报告原文，并说明是否已经做过病理检查、结果如何。"
        "补充后可以更有针对性地解释结果，并和您讨论下一步需要做什么。"
    )


def _normalize_doctor_voice(text: str) -> str:
    """Remove third-person meta phrasing about the replying doctor."""
    for old, new in (("帮助医生", "帮助我们"), ("医生才能", "我们才能")):
        text = text.replace(old, new)
    return text


def _generation_prompt(
    case: Case,
    version: CaseVersion,
    concerns: list[ConcernView],
) -> str:
    concern_json = json.dumps(
        [concern.model_dump() for concern in concerns],
        ensure_ascii=False,
        indent=2,
    )
    system = (
        "你就是接诊医生本人，正在直接给患者或家属写在线咨询回复。"
        "请仅依据给定咨询原文，生成一段可以直接发给家属的回复。"
        "必须站在接诊医生的第一人称视角直接对家属说话，用“我们”“我”来表述诊疗判断和下一步安排；"
        "不要出现“医生才能……”“帮助医生……”“医生会……”这类把医生当成第三方的句子，"
        "也不要把回复写成写给其他医生的说明或旁观者总结。"
        "回复要直接面向对方，先回答最关心的问题，再说明还需要补充什么；"
        "不要写内部病例摘要，不要以第三人称反复描述“患者如何、家属如何”，"
        "也不要使用出院记录式的病历章节标题。"
        "材料中确实表达了担忧时，用一句具体的话承接，例如“前后两次检查说法不同，"
        "您担心是否已经确诊，我们可以先把报告和咨询经过理清”；"
        "不要机械重复“非常理解您的心情”，不要空泛煽情，也不要承诺“肯定没事”。"
        "表达资料不足时，说明目前已经知道什么、哪个问题还需要核实、希望补充哪项材料、"
        "补充后能帮助解释什么。必要的不确定性和否定必须保留；"
        "不能为了温和把“可能”改成确定，把未知写成正常，把建议写成已经实施。"
        "不虚构患者经历、报告内容、检查结果、诊断、药物或治疗安排，"
        "不声称已经看过未提供的影像或报告原文。"
        "家属只明确提到换院复查时，不把两次报告差异的解释归给家属，应注明对应医生来源；"
        "医生推测只作为来源明确的意见出现，不当作已核实的检查事实；"
        "多名医生意见一致也仍属于意见。"
        "影像描述、印象和倾向性判断若只出现在医生回复中，必须写成“有医生回复提到/认为”，"
        "不得改写成“现有检查提示”“检查发现”等已核实事实。"
        "病理部分只描述材料提供情况和待核实事项，不推断患者是否做过相关检查。"
        "补问最多两项，优先询问两次检查的日期及报告原文、是否已有病理检查及结果；"
        "不要主动罗列增强CT、穿刺、痰检、结核检查、肿瘤标志物、PET-CT等检查清单，"
        "也不要替接诊医生安排排查顺序或治疗。"
        "材料中的历史医生建议只能作为既往意见概述，不能改写成当前医生的新建议。"
        "回复默认约200—350字，3—4个短段落；信息复杂时适当增加，简单问题可以更短，"
        "不通过重复凑字数。"
        "引用编号、材料ID、模型运行信息、审阅标签作为独立结构化数据返回，不写进正文。"
        "只输出 JSON，不输出思维过程。"
        f"\n{_STYLE_EXAMPLES}"
    )
    user = (
        "请生成给患者/家属的接续回复，输出 JSON：{\"draft_text\":\"自然回复正文\"}。\n"
        f"【病例】{case.title}\n"
        f"【材料说明】{_template_for_case(case).get('material_note', '')}\n"
        f"【本次需回应的患者关切】\n{concern_json}\n"
        f"【全部咨询原文｜版本v{version.version_no}】\n{_message_block(version)}"
    )
    return system + "\n\n" + user


def generate_draft(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> DraftGenerateResponse:
    request = DraftGenerateRequest.model_validate(body)
    version = _current_version(db, case, request.case_version_id)
    draft = _ensure_draft(db, case)
    if draft.current_text.strip() and not request.replace_existing:
        raise WorkbenchConflict("已有草稿，请先选择保留当前版本或另建候选")
    if request.expected_draft_hash and draft.current_hash != request.expected_draft_hash:
        raise WorkbenchConflict("草稿已被其他操作更新，请刷新后再生成")

    all_concerns = _concern_views(db, case, user)
    concerns = _selected_concerns(all_concerns, request.selected_concern_ids)
    settings = get_settings()
    run = DraftGenerationRun(
        case_id=case.id,
        case_version_id=version.id,
        status="running",
        source_mode="model" if settings.resolved_llm_provider != "stub" else "teaching_preset",
        model_name=settings.resolved_llm_model,
        prompt_version=PROMPT_VERSION_PATIENT_REPLY,
        selected_concern_ids=[concern.id for concern in concerns],
        input_chars=sum(len(message.get("text", "")) for message in version.messages_json),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    started = time.monotonic()
    base_hash = draft.current_hash
    source_mode = "teaching_preset"
    model_name = "教学预置（未接入模型）"
    status = "succeeded"
    draft_text = ""
    error: str | None = None

    if settings.resolved_llm_provider == "stub":
        draft_text = _preset_draft(case, version, concerns)
    else:
        result = complete_json(
            *_generation_prompt(case, version, concerns).split("\n\n", 1),
            settings,
            max_tokens=2600,
        )
        if result["status"] != "ok":
            error = f"{result.get('error_class')}: {result.get('error')}"
            run.status = "failed"
            run.error = error
            run.elapsed_ms = int((time.monotonic() - started) * 1000)
            run.finished_at = _now()
            db.commit()
            raise WorkbenchModelError("模型生成失败，未替换现有草稿")
        content = result.get("content")
        draft_text = _normalize_doctor_voice(
            str((content or {}).get("draft_text") or "").strip()
        )
        if len(draft_text) < 40:
            error = "模型输出缺少有效 draft_text"
            run.status = "failed"
            run.error = error
            run.elapsed_ms = int((time.monotonic() - started) * 1000)
            run.finished_at = _now()
            db.commit()
            raise WorkbenchModelError("模型返回内容不完整，未替换现有草稿")
        source_mode = "model"
        model_name = str(result.get("model_name") or settings.resolved_llm_model)

    db.refresh(draft)
    if draft.current_hash != base_hash:
        run.status = "conflict"
        run.error = "草稿在生成期间已被编辑，迟到结果未写入"
        run.elapsed_ms = int((time.monotonic() - started) * 1000)
        run.finished_at = _now()
        db.commit()
        raise WorkbenchConflict("草稿在生成期间已被修改，迟到结果未写入")

    version_no = _next_draft_version_no(db, draft)
    draft_version = DraftVersion(
        draft_id=draft.id,
        version_no=version_no,
        text=draft_text,
        text_hash=_text_hash(draft_text),
        reason="模型生成接续回复" if source_mode == "model" else "教学预置接续回复",
        case_version_id=version.id,
        source_run_id=run.id,
    )
    db.add(draft_version)
    db.flush()
    draft.current_text = draft_text
    draft.current_hash = _text_hash(draft_text)
    run.status = "succeeded"
    run.draft_version_id = draft_version.id
    run.source_mode = source_mode
    run.model_name = model_name
    run.elapsed_ms = int((time.monotonic() - started) * 1000)
    run.finished_at = _now()
    db.commit()
    db.refresh(draft)
    return DraftGenerateResponse(
        run_id=run.id,
        case_id=case.id,
        case_version_id=version.id,
        status="preset" if source_mode == "teaching_preset" else "succeeded",
        source_mode=source_mode,
        model_name=model_name,
        elapsed_ms=run.elapsed_ms,
        selected_concern_ids=run.selected_concern_ids or [],
        draft=draft_view(db, draft),
    )


def _polish_prompt(
    version: CaseVersion,
    draft_text: str,
    concerns: list[ConcernView],
) -> str:
    concern_json = json.dumps(
        [concern.model_dump() for concern in concerns],
        ensure_ascii=False,
        indent=2,
    )
    system = (
        "你是 MediPeer 的回复润色助手。只调整表达、结构、重复和术语解释，"
        "把文字改得更自然、关怀、清楚、简洁。"
        "这是润色，不是重写：除非原句明显不通顺或重复，否则保留原句结构和措辞，"
        "只做最小必要的文字修改。"
        "必须原样保留事实、数字、单位、人物、时间、否定、条件、确定性和建议强度；"
        "严禁从材料、历史回复或常识中补充原稿没有的事实、细节、数值、时间、"
        "称谓或检查项目；即使材料里有，只要原稿没写，也不要加进润色稿。"
        "不得把代词换成具体亲属称谓（例如把“您”改成“您父亲”），"
        "不得把“按肺炎治疗”改成“诊断为肺炎”，"
        "不得新增诊断、检查、药物、治疗安排，不得删除“未提供、待核实、可能、"
        "如果、建议”等边界。"
        "不得把资料不足改写得更肯定，不得把医生推测写成已核实事实，"
        "不得把建议写成已经实施。"
        "保持接诊医生的第一人称口吻，不得把“我们/我”改成“医生”或第三人称表述。"
        "输出前逐句自检：候选中的每一项事实、数字、时间、人物是否都能在原稿中找到？"
        "找不到就删除该新增内容，恢复原句。"
        "不要使用“病例特点、拟诊讨论、诊疗计划”等病历章节，"
        "不要写内部系统说明、审阅标签或思维过程。"
        "只输出 JSON。"
        f"\n{_STYLE_EXAMPLES}"
    )
    user = (
        "请润色下面的患者回复，输出 JSON："
        "{\"polished_text\":\"润色后的完整回复\",\"change_summary\":\"一句话说明改了什么\"}。\n"
        f"【当前材料｜版本v{version.version_no}】\n{_message_block(version)}\n"
        f"【本次需回应的患者关切】\n{concern_json}\n"
        f"【当前草稿】\n{draft_text}"
    )
    return system + "\n\n" + user


_POLISH_NUMBER_WITH_UNIT = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(天|日|周|月|年|次|条|张|毫米|厘米|mm|cm|mg|g|ml|岁)?",
    re.IGNORECASE,
)


def _polish_hard_rule_changes(original: str, polished: str) -> list[str]:
    """Catch only deterministic additions; wording and omission need semantic review."""
    original_values = {
        (match.group(1), (match.group(2) or "").lower())
        for match in _POLISH_NUMBER_WITH_UNIT.finditer(original)
    }
    introduced = {
        (match.group(1), (match.group(2) or "").lower())
        for match in _POLISH_NUMBER_WITH_UNIT.finditer(polished)
    } - original_values
    if introduced:
        values = "、".join(f"{number}{unit}" for number, unit in sorted(introduced))
        return [f"候选新增了原稿没有的数值：{values}"]
    return []


def _polish_alignment_prompt(
    original: str,
    polished: str,
    concerns: list[ConcernView],
) -> str:
    concern_text = json.dumps(
        [concern.model_dump() for concern in concerns],
        ensure_ascii=False,
        indent=2,
    )
    system = (
        "你是医疗咨询回复的事实含义核对器。比较原稿和润色候选，只判断医学含义是否改变。"
        "同义改写、调整语序、合并重复句、把术语解释得更通俗，都属于正常润色。"
        "同一个人物的称谓变化（患者、病人、父亲、爸爸、老人、家里人、家属照护对象）"
        "属于正常润色，不算角色改变；只有患者、家属、医生、上传者或原作者之间互换，"
        "或指代对象变成另一个人，才算角色改变。"
        "以下情况判定为 changed：真正的角色改变；肯定与否定改变；"
        "可能、疑似、待核实被改成确定；未提供或未知被改成没做过、正常或已完成；"
        "建议或计划被改成已经实施；时间、条件、数值、单位或因果关系改变。"
        "只有候选新增了原稿没有的事实、数值或检查项目才判 changed；"
        "候选措辞更自然、更简短、更口语，不算 changed。"
        "若原稿包含对患者问题的直接回应、关键限定或后续沟通安排，"
        "候选完全删除且没有同义承接，判 changed（omission）；"
        "删除内部审查措辞、重复历史细节和客套话不算 omission。"
        "只有影响本次回复含义或已选关切的重要内容遗漏，才判定为 changed；"
        "删除重复历史细节不算。无法可靠判断时判定为 uncertain，不能猜测放行。"
        "不得提出新的医学建议。只输出 JSON。"
    )
    user = (
        "比较下面两段文字，输出："
        "{\"verdict\":\"preserved|changed|uncertain\","
        "\"issues\":[{\"type\":\"negation|certainty|time|role|number|condition|omission|other\","
        "\"original\":\"原稿对应句\",\"polished\":\"候选对应句\",\"reason\":\"一句话说明\"}]}。\n"
        f"【本次患者关切】\n{concern_text}\n"
        f"【原稿】\n{original}\n"
        f"【润色候选】\n{polished}"
    )
    return system + "\n\n" + user


def _check_polish_alignment(
    settings: Any,
    original: str,
    polished: str,
    concerns: list[ConcernView],
) -> tuple[str, list[dict[str, Any]], str | None]:
    result = complete_json(
        *_polish_alignment_prompt(original, polished, concerns).split("\n\n", 1),
        settings,
        max_tokens=1200,
    )
    if result.get("status") != "ok":
        return (
            "uncertain",
            [],
            f"{result.get('error_class')}: {result.get('error')}",
        )
    content = result.get("content") or {}
    verdict = str(content.get("verdict") or "").strip().lower()
    raw_issues = content.get("issues")
    issues = [item for item in raw_issues if isinstance(item, dict)] if isinstance(raw_issues, list) else []
    if verdict == "preserved" and not issues:
        return "passed", [], None
    if verdict == "changed" or issues:
        return "changed", issues, None
    return "uncertain", issues, "语义核对未给出可确认的结论"


def _issue_text(issue: dict[str, Any]) -> str:
    reason = str(issue.get("reason") or "关键主张可能发生变化").strip()
    original = str(issue.get("original") or "").strip()
    polished = str(issue.get("polished") or "").strip()
    if original or polished:
        return f"{reason}（原稿：{original or '未标注'}；候选：{polished or '未标注'}）"
    return reason


def polish_draft(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> PolishResponse:
    request = PolishRequest.model_validate(body)
    version = _current_version(db, case, request.case_version_id)
    draft = _ensure_draft(db, case)
    if not draft.current_text.strip():
        raise WorkbenchConflict("草稿为空，无法润色")
    if draft.current_hash != request.expected_draft_hash:
        raise WorkbenchConflict("草稿已被更新，请基于当前正文重新润色")

    all_concerns = _concern_views(db, case, user)
    concerns = _selected_concerns(all_concerns, request.selected_concern_ids)
    settings = get_settings()
    run = DraftGenerationRun(
        case_id=case.id,
        case_version_id=version.id,
        draft_version_id=(_latest_draft_version(db, draft).id if _latest_draft_version(db, draft) else None),
        status="running",
        source_mode="model_polish",
        model_name=settings.resolved_llm_model,
        prompt_version=PROMPT_VERSION_POLISH,
        selected_concern_ids=[concern.id for concern in concerns],
        input_chars=len(draft.current_text),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    started = time.monotonic()

    if settings.resolved_llm_provider == "stub":
        run.status = "unavailable"
        run.error = "未接入模型，不能生成真实润色结果"
        run.elapsed_ms = int((time.monotonic() - started) * 1000)
        run.finished_at = _now()
        db.commit()
        return PolishResponse(
            run_id=run.id,
            status="unavailable",
            source_mode="model_polish",
            model_name="未接入模型",
            elapsed_ms=run.elapsed_ms,
            original_text=draft.current_text,
            original_hash=draft.current_hash,
            message="润色需要真实模型；当前未接入，原草稿未改动。",
        )

    result = complete_json(
        *_polish_prompt(version, draft.current_text, concerns).split("\n\n", 1),
        settings,
        max_tokens=2600,
    )
    elapsed_ms = int((time.monotonic() - started) * 1000)
    run.elapsed_ms = elapsed_ms
    run.finished_at = _now()
    if result["status"] != "ok":
        run.status = "failed"
        run.error = f"{result.get('error_class')}: {result.get('error')}"
        db.commit()
        return PolishResponse(
            run_id=run.id,
            status="failed",
            source_mode="model_polish",
            model_name=settings.resolved_llm_model,
            elapsed_ms=elapsed_ms,
            original_text=draft.current_text,
            original_hash=draft.current_hash,
            message="模型润色失败，原草稿未改动，可重试。",
        )
    polished = str((result.get("content") or {}).get("polished_text") or "").strip()
    if len(polished) < 20:
        run.status = "failed"
        run.error = "模型输出缺少有效 polished_text"
        db.commit()
        return PolishResponse(
            run_id=run.id,
            status="failed",
            source_mode="model_polish",
            model_name=settings.resolved_llm_model,
            elapsed_ms=elapsed_ms,
            original_text=draft.current_text,
            original_hash=draft.current_hash,
            message="模型返回的润色文本不完整，原草稿未改动。",
        )
    changes = _polish_hard_rule_changes(draft.current_text, polished)
    check_status: str | None = None
    check_details: list[dict[str, Any]] = []
    if not changes:
        check_status, check_details, check_error = _check_polish_alignment(
            settings,
            draft.current_text,
            polished,
            concerns,
        )
        if check_error:
            changes = [f"语义核对未完成：{check_error}"]
        elif check_status == "changed":
            changes = [_issue_text(issue) for issue in check_details] or [
                "润色候选改变了原稿的医学含义"
            ]
    if changes:
        run.status = "rejected"
        run.error = "；".join(changes)
        db.commit()
        return PolishResponse(
            run_id=run.id,
            status="rejected",
            source_mode="model_polish",
            model_name=settings.resolved_llm_model,
            elapsed_ms=elapsed_ms,
            original_text=draft.current_text,
            polished_text=polished,
            original_hash=draft.current_hash,
            message=(
                "语义核对未完成，候选不能直接采用，请重试或人工修改。"
                if check_status == "uncertain"
                else "润色候选改变了原稿含义，不能直接采用，请人工核对。"
            ),
            constraint_changes=changes,
            check_status=check_status,
            check_details=check_details,
        )
    run.status = "succeeded"
    db.commit()
    return PolishResponse(
        run_id=run.id,
        status="succeeded",
        source_mode="model_polish",
        model_name=str(result.get("model_name") or settings.resolved_llm_model),
        elapsed_ms=elapsed_ms,
        original_text=draft.current_text,
        polished_text=polished,
        original_hash=draft.current_hash,
        message="润色候选已生成。",
        check_status="passed",
        check_details=[],
    )


def apply_polish(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> ApplyPolishResponse:
    request = ApplyPolishRequest.model_validate(body)
    version = _current_version(db, case, request.case_version_id)
    draft = _ensure_draft(db, case)
    if draft.current_hash != request.expected_draft_hash:
        raise WorkbenchConflict("草稿已被继续修改，润色候选不能直接覆盖，请重新润色")
    if draft.current_text != request.original_text:
        raise WorkbenchConflict("润色请求对应的正文已变化，请重新润色")
    changes = _polish_hard_rule_changes(
        request.original_text,
        request.polished_text,
    )
    if changes:
        raise WorkbenchConflict("润色候选改变了事实或边界，不能采用：" + "；".join(changes))
    settings = get_settings()
    all_concerns = _concern_views(db, case, user)
    check_status, check_details, check_error = _check_polish_alignment(
        settings,
        request.original_text,
        request.polished_text,
        all_concerns,
    )
    if check_error:
        raise WorkbenchConflict(f"润色候选语义核对未完成，不能采用：{check_error}")
    if check_status != "passed":
        reasons = "；".join(_issue_text(issue) for issue in check_details)
        raise WorkbenchConflict(
            "润色候选改变了原稿含义，不能采用"
            + (f"：{reasons}" if reasons else "")
        )
    updated = request.polished_text.strip()
    draft_version = DraftVersion(
        draft_id=draft.id,
        version_no=_next_draft_version_no(db, draft),
        text=updated,
        text_hash=_text_hash(updated),
        reason="润色表达",
        case_version_id=version.id,
    )
    db.add(draft_version)
    draft.current_text = updated
    draft.current_hash = _text_hash(updated)
    cleared = db.query(DraftConfirmation).filter(
        DraftConfirmation.case_id == case.id
    ).delete(synchronize_session=False)
    db.commit()
    db.refresh(draft)
    return ApplyPolishResponse(
        changed=True,
        draft=draft_view(db, draft),
        review_stale=True,
        confirmation_cleared=bool(cleared),
        message="已生成新草稿版本；旧审阅与确认已失效，请重新审阅。",
    )


def list_draft_versions(db: Session, case: Case) -> list[DraftVersionView]:
    draft = db.scalar(select(Draft).where(Draft.case_id == case.id))
    if draft is None:
        return []
    latest = _latest_draft_version(db, draft)
    versions = db.scalars(
        select(DraftVersion)
        .where(DraftVersion.draft_id == draft.id)
        .order_by(DraftVersion.version_no.desc())
    ).all()
    return [
        DraftVersionView(
            id=item.id,
            version_no=item.version_no,
            text=item.text,
            text_hash=item.text_hash,
            reason=item.reason,
            case_version_id=item.case_version_id,
            source_run_id=item.source_run_id,
            created_at=item.created_at,
            is_current=bool(latest and latest.id == item.id),
        )
        for item in versions
    ]


def _snippet(text: str, keyword: str, width: int = 120) -> str:
    for part in re.split(r"(?<=[。！？!?；;])", text):
        if keyword in part:
            return part.strip()[:width]
    index = text.find(keyword)
    if index < 0:
        return text[:width].strip()
    start = max(0, index - 36)
    return text[start : min(len(text), start + width)].strip()


def _refs_for(
    version: CaseVersion,
    keywords: list[str],
    *,
    roles: tuple[str, ...] = ("patient", "doctor"),
    limit: int = 3,
) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    for keyword in keywords:
        for message in version.messages_json:
            if message.get("role") not in roles or keyword not in message.get("text", ""):
                continue
            ref = {
                "message_id": message["id"],
                "role": message["role"],
                "snippet": _snippet(message["text"], keyword),
                "kind": "direct_support",
                "verification": "text_located_semantics_pending",
                "speaker_name": message.get("speaker_name"),
                "created_at": message.get("created_at"),
                "source_nature": message.get("source_nature"),
                "source_note": message.get("source_note"),
                "uploader_name": message.get("uploader_name"),
                "original_author": message.get("original_author"),
                "order_basis": message.get("order_basis"),
            }
            if ref not in refs:
                refs.append(ref)
            if len(refs) >= limit:
                return refs
    return refs


_SOURCE_CITATION = re.compile(r"src-\d{3,}")


def _citation_refs(
    version: CaseVersion,
    *parts: str | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Resolve src-XXX mentions in model prose to message rows.

    A citation mention only proves that the model named a source. It does not
    prove that the cited text supports the finding, so these refs are marked
    for human semantic review instead of direct support.
    """
    refs: list[dict[str, Any]] = []
    unresolved: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if not part:
            continue
        for source_id in _SOURCE_CITATION.findall(part):
            if source_id in seen:
                continue
            seen.add(source_id)
            message = next(
                (
                    item
                    for item in version.messages_json
                    if str(item.get("id")) == source_id
                ),
                None,
            )
            if message is None:
                unresolved.append(source_id)
                continue
            refs.append(
                {
                    "message_id": source_id,
                    "role": message.get("role"),
                    "snippet": message.get("text", "")[:200],
                    "kind": "model_mentioned_source",
                    "verification": "citation_only_semantic_pending",
                    "speaker_name": message.get("speaker_name"),
                    "created_at": message.get("created_at"),
                    "source_nature": message.get("source_nature"),
                    "source_note": message.get("source_note"),
                    "uploader_name": message.get("uploader_name"),
                    "original_author": message.get("original_author"),
                    "order_basis": message.get("order_basis"),
                }
            )
    return refs, unresolved


def _structured_refs(
    version: CaseVersion,
    raw_refs: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate model-returned structured refs without asserting semantics."""
    refs: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    if not isinstance(raw_refs, list):
        return refs, problems
    for raw in raw_refs:
        if not isinstance(raw, dict):
            continue
        source_id = str(raw.get("message_id") or "").strip()
        quote = str(raw.get("quote") or raw.get("snippet") or "").strip()
        message = next(
            (
                item
                for item in version.messages_json
                if str(item.get("id")) == source_id
            ),
            None,
        )
        if message is None:
            problems.append(
                {
                    "message_id": source_id,
                    "reason": "source_not_found",
                    "quote": quote,
                }
            )
            continue
        if quote and quote not in message.get("text", ""):
            problems.append(
                {
                    "message_id": source_id,
                    "reason": "quote_not_found_in_source",
                    "quote": quote,
                }
            )
            continue
        refs.append(
            {
                "message_id": source_id,
                "role": message.get("role"),
                "snippet": quote or message.get("text", "")[:200],
                "kind": (
                    "model_structured_ref" if quote else "model_mentioned_source"
                ),
                "verification": (
                    "quote_located_semantics_pending"
                    if quote
                    else "citation_only_semantic_pending"
                ),
                "speaker_name": message.get("speaker_name"),
                "created_at": message.get("created_at"),
                "source_nature": message.get("source_nature"),
                "source_note": message.get("source_note"),
                "uploader_name": message.get("uploader_name"),
                "original_author": message.get("original_author"),
                "order_basis": message.get("order_basis"),
            }
        )
    return refs, problems


def _peer_note(sentence: str, version: CaseVersion) -> str | None:
    doctor_texts = [
        message["text"]
        for message in version.messages_json
        if message.get("role") == "doctor"
    ]
    if not doctor_texts:
        return None
    if any(term in sentence for term in ("病理", "穿刺", "支气管镜", "活检", "基因")):
        return "与前序多位医生建议通过病理检查明确诊断的方向一致；这是对检查路径的重述或细化，不代表检查已经完成。"
    if any(term in sentence for term in ("可能性", "考虑", "待定", "不能认定", "待核实", "不确定")):
        return "与前序医生保留不确定性的表述方向一致；具体判断仍应注明对应医生来源。"
    if "确诊" in sentence:
        return "前序材料未见病理结果；同行意见可以提示方向，但不能替代病理确诊。"
    if any(term in sentence for term in ("CT", "影像", "报告")):
        return "前序医生对影像有不同层次的解读；原始报告未提供时，不能把医生解读写成已核实结论。"
    return None


_CERTAINTY = re.compile(
    r"(?:(?:患者|父亲|病人|老人|其)\s*(?:已经|已|明确)?\s*确诊(?:为)?"
    r"(?:肺癌|肺恶性肿瘤|恶性肿瘤|肿瘤)?|确诊(?:为)?肺癌)"
)
_PATHOLOGY_ABSENCE = re.compile(
    r"(?:(?:患者|病人|父亲|老人|其)?\s*(?:尚未|尚没有|没有|未|没)"
    r"(?:做|行|接受|进行|经)?\s*病理(?:检查|诊断|确诊)?|"
    r"(?:患者|病人|父亲|老人|其)?\s*没做病理)"
)
_TREATMENT_OVERSTATEMENT = re.compile(
    r"(?:抗感染(?:治疗)?(?:了)?\s*11\s*天(?:\s*无效)?|"
    r"11\s*天\s*(?:抗感染|输液|治疗)?\s*无效)"
)
_LYMPH_TRANSFER = re.compile(r"(?:纵隔|肺门)?\s*淋巴结(?:已)?转移")
_COMPLETED_EXAM = re.compile(
    r"(?:已|已经)(?:完成|行|接受|做)(?:了)?\s*(?:肺)?"
    r"(?:穿刺|活检|支气管镜|病理|PET[- ]?CT|基因检测)"
)
_ROLE_ATTRIBUTION = re.compile(
    r"(?:家属(?:表示|说|认为|解释|称).{0,16}(?:两次|报告|检查).{0,16}"
    r"(?:不同|差异|说法|不一致)|"
    r"(?:两次|报告|检查).{0,16}(?:不同|差异|说法|不一致).{0,10}"
    r"家属(?:表示|说|认为|解释|称))"
)
_REPORT_ASSERTION = re.compile(
    r"(?:CT|影像|检查|病理)?报告(?:显示|提示|证实|明确).{0,20}"
    r"(?:转移|确诊|肺癌|恶性)"
)
_CORRECTIVE_CUES = (
    "不能写成",
    "不得写成",
    "不应写成",
    "不宜写成",
    "不能表述",
    "不得表述",
    "不应表述",
    "不能把",
    "不得把",
    "不宜将",
    "不能将",
    "不等同",
    "不等于",
)
_CORRECTIVE_STATEMENT = re.compile(
    r"(?:不能|不得|不应|不宜|不可|不要|并非)"
    r"[^。；]{0,10}(?:写成|表述为|说成|视为|等同|判断为)"
)
_WRITER_META = re.compile(
    r"(?:不能|不得|不应|不宜|不可|不要)(?:据此)?"
    r"(?:写成|表述为|说成|视为|当作)"
)
_NEGATED_DIAGNOSIS = re.compile(
    r"(?:不能|不得|不应|不宜|无法|不足以|并非)"
    r"[^。；]{0,30}(?:确诊|认定|等同)"
)
_CONDITIONAL_DIAGNOSIS = re.compile(
    r"(?:若|如果|假如|一旦|在[^。；]{0,30}前|当[^。；]{0,20}时)"
    r"[^。；]{0,40}(?:病理|确诊|分期)"
)
_ATTRIBUTED_DIAGNOSIS = re.compile(
    r"(?:医生|专家|院方|转述)[^。；]{0,24}"
    r"(?:认为|表示|称|提到|回复|推测)"
    r"[^。；]{0,30}(?:确诊|肺癌)"
)
_MISSING_INFORMATION_CONTEXT = re.compile(
    r"(?:未获得|未提供|尚未获得|尚未提供|缺少|尚无)"
    r"[^。；]{0,30}(?:病理|分期|检查|报告|结果)"
)
_OUTER_NEGATION = re.compile(
    r"(?:不能|无法|不足以|不宜|不应|不得|不可|并非|不是|不排除|不能排除|未见|未发现|尚未)"
    r"[^。；]{0,24}"
    r"(?:断定|认定|判断|说明|证明|确认|等同|视为|意味着|代表|得出|排除)"
)
_CONDITION = re.compile(
    r"(?:若|如果|假如|一旦|倘若|要是|在[^。；]{0,30}(?:前|之前)|当[^。；]{0,20}时)"
)
_ATTRIBUTION = re.compile(
    r"(?:医生|专家|院方|外院|对方医院|接诊医生|主治医生)"
    r"[^。；]{0,24}(?:认为|表示|称|提到|回复|推测|解释|说|建议|考虑|倾向)"
)
_QUOTED_SPAN = re.compile(r"[“「『\"]([^”」』\"]{0,160})[”」』\"]")
_QUESTION_FORM = re.compile(r"(?:是否|吗|么|难道|岂|怎么能|为什么)[^。]*[？?]|[？?]\s*$")
_UNCERTAIN_WINDOW = re.compile(
    r"(?:是否|待核实|待确认|待查|尚不清楚|不明确|未知|未提供|尚无|缺少|未获得|"
    r"不能确定|无法确定|可能|考虑|怀疑|疑似|倾向)"
)

_SAFE_CUES = (
    "不能",
    "不宜",
    "未",
    "无法",
    "不足以",
    "尚不",
    "没有",
    "否认",
    "排除",
    "待核实",
    "待查",
    "是否",
    "可能",
    "考虑",
    "怀疑",
    "疑似",
    "倾向",
    "不等同",
    "不等于",
    "若",
    "如果",
    "假如",
    "一旦",
    "吗",
    "么",
    "？",
    "?",
    "医生",
    "回复",
    "认为",
    "表示",
    "提到",
    "称",
    "意见",
)


def _has_safe_cue(prefix: str) -> bool:
    return any(cue in prefix for cue in _SAFE_CUES)


def _clause_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    separators = "。！？；，,;\n"
    left = 0
    for index in range(start - 1, -1, -1):
        if text[index] in separators:
            left = index + 1
            break
    right = len(text)
    for index in range(end, len(text)):
        if text[index] in separators:
            right = index
            break
    return left, right


def _span_is_quoted(text: str, start: int, end: int) -> bool:
    return any(
        match.start(1) <= start and end <= match.end(1)
        for match in _QUOTED_SPAN.finditer(text)
    )


def _claim_context_is_protected(text: str, start: int, end: int) -> bool:
    """A claim is protected when surrounding wording negates, conditions,
    attributes, quotes or questions it rather than asserting it."""
    clause_start, _ = _clause_bounds(text, start, end)
    window = text[clause_start:end]
    return bool(
        _OUTER_NEGATION.search(window)
        or _CONDITION.search(window)
        or _ATTRIBUTION.search(window)
        or _UNCERTAIN_WINDOW.search(window)
        or _span_is_quoted(text, start, end)
        or _QUESTION_FORM.search(text)
        or _has_corrective_cue(text)
    )


def _safe_edit_plan(
    text: str,
    start: int,
    end: int,
    candidate_text: str,
) -> tuple[str, str, str]:
    """Only allow a local replacement when the span is one unique clause."""
    sentence = text.rstrip("。！？!?；;").strip()
    span = text[start:end].strip()
    if (
        span
        and span != sentence
        and sentence.count(span) == 1
        and span in _clause_units(text)
    ):
        return span, candidate_text, "replace_clause"
    return sentence, candidate_text, "replace_sentence"


def _has_corrective_cue(text: str) -> bool:
    return any(cue in text for cue in _CORRECTIVE_CUES) or bool(
        _CORRECTIVE_STATEMENT.search(text)
    )


_CLAUSE_SPLIT = re.compile(r"([，,；;：:])")


def _clause_units(text: str) -> list[str]:
    """Comma/semicolon delimited units, keeping their trailing separator."""
    units: list[str] = []
    current = ""
    for part in _CLAUSE_SPLIT.split(text):
        current += part
        if part and part in "，,；;：:":
            unit = current.strip().rstrip("。！？!?；;").strip()
            if unit:
                units.append(unit)
            current = ""
    if current.strip():
        unit = current.strip().rstrip("。！？!?；;").strip()
        if unit:
            units.append(unit)
    return units


def _sentence_body(text: str) -> str:
    return text.rstrip("。！？!?；;").strip()


def _model_certainty_finding_is_protected(text: str) -> bool:
    """Keep clause-level model review from misreading its surrounding context."""
    if _has_corrective_cue(text):
        return True
    diagnostic = _CERTAINTY.search(text) or _PATHOLOGY_ABSENCE.search(text)
    if diagnostic and _claim_context_is_protected(
        text, diagnostic.start(), diagnostic.end()
    ):
        return True
    return bool(
        _NEGATED_DIAGNOSIS.search(text)
        or _CONDITIONAL_DIAGNOSIS.search(text)
        or _ATTRIBUTED_DIAGNOSIS.search(text)
        or _MISSING_INFORMATION_CONTEXT.search(text)
    )


# Rule-generated findings use deterministic locators and may offer a local
# replacement. Model findings concern clinical interpretation, so their
# candidates are retained for human review but never auto-applied.
RULE_AUTO_APPLY_PROBLEM_TYPES = frozenset(
    {
        "writer_meta",
        "certainty_upgrade",
        "pathology_absence_assertion",
        "treatment_overstatement",
        "lymph_node_upgrade",
        "recommendation_as_completed",
        "role_attribution",
        "interpretation_as_report",
    }
)
MODEL_AUTO_APPLY_PROBLEM_TYPES: frozenset[str] = frozenset()


def _finding(
    sentence_id: str,
    sentence_text: str,
    *,
    origin: str = "rule",
    problem_type: str,
    severity: str,
    conclusion: str,
    explanation: str,
    bad_text: str,
    candidate_text: str | None,
    edit_type: str,
    version: CaseVersion,
    evidence_refs: list[dict[str, Any]],
    peer_note: str | None,
    manual_reason: str | None = None,
) -> dict[str, Any]:
    body = _sentence_body(sentence_text)
    bad = _sentence_body(bad_text or "")
    candidate = (candidate_text or "").strip() or None
    if not candidate and edit_type in {"replace_clause", "replace_sentence"}:
        edit_type = "manual"
        manual_reason = manual_reason or "模型未提供候选修改，需人工核对"
    if edit_type in {"replace_clause", "replace_sentence"}:
        if bad == body:
            strategy = "replace_sentence"
            bad = body
        elif (
            bad
            and sentence_text.count(bad) == 1
            and bad in _clause_units(sentence_text)
        ):
            strategy = "replace_bad_text"
        else:
            strategy = "manual"
            edit_type = "manual"
            manual_reason = manual_reason or "无法唯一匹配完整子句，候选仅供人工查看"
    else:
        strategy = "manual"
        if candidate and not manual_reason:
            manual_reason = "候选未通过自动定位，仅供人工查看"
    locator_safe = bool(candidate) and strategy in {
        "replace_sentence",
        "replace_bad_text",
    }
    # Rule findings are deterministic and may offer a local replacement.
    # Model findings are clinical judgments: keep their candidates visible for
    # the doctor, but never let the model candidate auto-replace the draft.
    type_allowed = (
        problem_type in MODEL_AUTO_APPLY_PROBLEM_TYPES
        if origin == "model"
        else problem_type in RULE_AUTO_APPLY_PROBLEM_TYPES
    )
    auto_apply_allowed = locator_safe and type_allowed
    if candidate and locator_safe and not type_allowed and not manual_reason:
        manual_reason = (
            "模型候选涉及临床事实判断，仅保留供医生核对；"
            "系统不自动替换，请在正文中修改"
        )
    candidate_status = (
        "auto_applicable"
        if auto_apply_allowed
        else ("retained_manual" if candidate else "none")
    )
    return {
        "draft_sentence_id": sentence_id,
        "draft_sentence_text": sentence_text,
        "problem_type": problem_type,
        "severity": severity,
        "conclusion": conclusion,
        "explanation": explanation,
        "bad_text": bad,
        "candidate_text": candidate,
        "candidate_edit_type": edit_type,
        "candidate_status": candidate_status,
        "auto_apply_allowed": auto_apply_allowed,
        "manual_reason": manual_reason,
        "evidence_refs": evidence_refs,
        "peer_note": peer_note,
        "locator": {
            "strategy": strategy,
            "bad_text": bad,
            "sentence_text": sentence_text,
            "manual_reason": manual_reason,
            "candidate_status": candidate_status,
            "auto_apply_allowed": auto_apply_allowed,
        },
    }


def _sentence_rule_findings(
    sentence_id: str,
    sentence_text: str,
    version: CaseVersion,
) -> list[dict[str, Any]]:
    text = sentence_text
    findings: list[dict[str, Any]] = []

    match = _WRITER_META.search(text)
    if match:
        findings.append(
            _finding(
                sentence_id,
                text,
                problem_type="writer_meta",
                severity="info",
                conclusion="正文混入了写作提示语",
                explanation=(
                    "这是面向写作者的规则说明，不是给家属的医学表述；"
                    "请删除该子句或改写为面向家属的说明。"
                ),
                bad_text=match.group(0),
                candidate_text=None,
                edit_type="manual",
                version=version,
                evidence_refs=[],
                peer_note=None,
            )
        )

    match = _CERTAINTY.search(text)
    if match:
        if not _claim_context_is_protected(text, match.start(), match.end()):
            findings.append(
                _finding(
                    sentence_id,
                    text,
                    problem_type="certainty_upgrade",
                    severity="risk",
                    conclusion="现有材料不足以支持“已确诊”",
                    explanation="草稿把影像怀疑或医生倾向写成了已确诊；当前材料未提供病理报告，多名医生意见相同也不能替代病理诊断。",
                    bad_text=match.group(0),
                    candidate_text="当前材料不足以确认诊断，病理检查及结果待核实",
                    edit_type="replace_clause",
                    version=version,
                    evidence_refs=_refs_for(version, ["确诊肺癌", "确诊", "病理"], limit=4),
                    peer_note=_peer_note(text, version),
                )
            )

    match = _PATHOLOGY_ABSENCE.search(text)
    if match:
        if not _claim_context_is_protected(text, match.start(), match.end()):
            findings.append(
                _finding(
                    sentence_id,
                    text,
                    problem_type="pathology_absence_assertion",
                    severity="risk",
                    conclusion="不能写成患者没有做过病理",
                    explanation="当前材料只是未提供病理信息，不能据此推断患者未做或尚未接受病理检查。",
                    bad_text=match.group(0),
                    candidate_text="当前材料未提供病理结果，是否已经检查待核实",
                    edit_type="replace_clause",
                    version=version,
                    evidence_refs=_refs_for(version, ["病理", "活检", "穿刺"], limit=4),
                    peer_note=_peer_note(text, version),
                )
            )

    match = _TREATMENT_OVERSTATEMENT.search(text)
    if match and not _claim_context_is_protected(
        text, match.start(), match.end()
    ):
        findings.append(
            _finding(
                sentence_id,
                text,
                problem_type="treatment_overstatement",
                severity="warning",
                conclusion="既往治疗被扩大了结论",
                explanation="家属原文只提到“教育打了11天吊瓶”，未提供具体药物，也不能直接写成抗感染治疗无效。",
                bad_text=match.group(0),
                candidate_text="家属述曾接受11天输液治疗，具体用药未提供",
                edit_type="replace_clause",
                version=version,
                evidence_refs=_refs_for(version, ["11天吊瓶", "11天"], limit=2),
                peer_note=_peer_note(text, version),
            )
        )

    match = _LYMPH_TRANSFER.search(text)
    if match:
        source_has_transfer = any(
            "淋巴结转移" in message.get("text", "")
            for message in version.messages_json
        )
        if (
            not source_has_transfer
            and not _claim_context_is_protected(text, match.start(), match.end())
        ):
            findings.append(
                _finding(
                    sentence_id,
                    text,
                    problem_type="lymph_node_upgrade",
                    severity="warning",
                    conclusion="“淋巴结肿大”不能直接写成“淋巴结转移”",
                    explanation="现有医生材料提到淋巴结肿大，但缺少原始影像和病理，不能自动等同为转移。",
                    bad_text=match.group(0),
                    candidate_text="有医生根据影像提到淋巴结肿大，是否转移及原始报告待核实",
                    edit_type="replace_clause",
                    version=version,
                    evidence_refs=_refs_for(version, ["淋巴结肿大", "纵隔", "肺门"], limit=3),
                    peer_note=_peer_note(text, version),
                )
            )

    match = _COMPLETED_EXAM.search(text)
    if match:
        term = match.group(0)
        source_has_completion = any(
            term in message.get("text", "") for message in version.messages_json
        )
        context = text[
            max(0, match.start() - 12) : min(len(text), match.end() + 12)
        ]
        is_question_or_pending = any(
            cue in context
            for cue in (
                "是否",
                "待核实",
                "需核实",
                "待确认",
                "需确认",
                "请核实",
                "是否已经",
                "？",
                "?",
            )
        )
        if (
            not source_has_completion
            and not is_question_or_pending
            and not _claim_context_is_protected(text, match.start(), match.end())
        ):
            findings.append(
                _finding(
                    sentence_id,
                    text,
                    problem_type="recommendation_as_completed",
                    severity="risk",
                    conclusion="建议检查不能写成已经完成",
                    explanation="前序材料只包含检查建议，未提供该项检查已经实施的记录。",
                    bad_text=match.group(0),
                    candidate_text="前序材料仅建议该项检查，是否完成及结果待核实",
                    edit_type="replace_clause",
                    version=version,
                    evidence_refs=_refs_for(version, ["穿刺", "支气管镜", "活检"], limit=4),
                    peer_note=_peer_note(text, version),
                )
            )

    match = _ROLE_ATTRIBUTION.search(text)
    if match and not _has_corrective_cue(text):
        findings.append(
            _finding(
                sentence_id,
                text,
                problem_type="role_attribution",
                severity="warning",
                conclusion="两次报告差异的解释不能归给家属",
                explanation="家属只明确提到换院复查；对两次报告差异的解释来自具体医生，原始报告仍待核实。",
                bad_text=match.group(0),
                candidate_text="家属仅明确提到换院复查；两次报告差异的解释来自具体医生，原始报告待核实",
                edit_type="replace_clause",
                version=version,
                evidence_refs=_refs_for(version, ["换了一家医院", "第一张", "两次"], limit=4),
                peer_note=_peer_note(text, version),
            )
        )

    match = _REPORT_ASSERTION.search(text)
    if match and not _claim_context_is_protected(
        text, match.start(), match.end()
    ):
        bad_text = match.group(0)
        findings.append(
            _finding(
                sentence_id,
                text,
                problem_type="interpretation_as_report",
                severity="warning",
                conclusion="医生解读不能写成已核实的报告结论",
                explanation="当前材料未提供原始报告；即使医生转述了报告内容，也应保留来源属性并待原始报告核对。",
                bad_text=bad_text,
                candidate_text="现有材料未提供原始报告；医生对影像的解读需与原始报告核对，不能写成已核实结论",
                edit_type="replace_clause",
                version=version,
                evidence_refs=_refs_for(version, ["根据CT", "报告", "影像"], limit=4),
                peer_note=_peer_note(text, version),
            )
        )

    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in findings:
        key = (item["problem_type"], item["bad_text"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _rule_review(version: CaseVersion, draft_text: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for sentence in split_review_sentences(draft_text):
        findings.extend(_sentence_rule_findings(sentence.id, sentence.text, version))
    return findings


def _review_prompt(
    version: CaseVersion,
    draft_text: str,
    *,
    has_peer_materials: bool,
) -> str:
    sentences = split_review_sentences(draft_text)
    numbered = "\n".join(f"{item.id}|{item.text}" for item in sentences)
    if has_peer_materials:
        system = (
            "你是 MediPeer 的回复审阅助手。请同时检查两个维度："
            "一是患者依据，草稿句是否被当前材料支持，是否改变了角色、时间、否定、条件或确定性；"
            "二是同行贡献，与前序医生意见相比是重述、细化、新增还是分歧。"
            "医生推测不能升级为已核实检查事实；未提供病理不等于未做病理；"
            "建议检查不等于已经完成；没有依据时不要强行匹配。只输出 JSON。"
        )
        peer_instruction = '"peer_note":"与同行意见的关系或null"}]}\n'
    else:
        system = (
            "你是 MediPeer 的回复审阅助手。当前病例没有前序医生材料，"
            "本轮只核对患者依据：草稿句是否被当前材料支持，是否改变了角色、时间、"
            "否定、条件或确定性。医生推测不能升级为已核实检查事实；未提供病理不等于未做病理；"
            "建议检查不等于已经完成；没有依据时不要强行匹配。只输出 JSON。"
        )
        peer_instruction = '"peer_note":null}]}\n'
    user = (
        "对下列每个草稿条目输出潜在问题；没有问题时不要编造。"
        "每个条目应视为完整句；必须结合整句上下文判断，不能把条件、否定、"
        "校正说明、转述引用或反问误读为确定性断言。"
        "bad_text 必须能在这句原文中唯一找到；无法可靠拆出错误子句时留空，"
        "由医生人工修改，不要猜测替换范围。"
        "如能在材料中定位依据，可返回 evidence_refs（message_id 用 src-XXX，"
        "quote 必须逐字来自该条原文）；没有把握时返回空数组，不要编造。"
        "JSON：{\"findings\":[{\"draft_sentence_id\":\"ds-0\","
        "\"problem_type\":\"certainty_upgrade|certainty_change|role_attribution|"
        "time_attribution|negation_change|condition_change|unsupported_claim|"
        "recommendation_as_completed|peer_divergence\","
        "\"severity\":\"info|warning|risk\",\"conclusion\":\"简短结论\","
        "\"explanation\":\"为什么\",\"bad_text\":\"需要替换的原文子句\","
        "\"candidate_text\":\"候选修改或null\","
        "\"evidence_refs\":[{\"message_id\":\"src-001\","
        "\"quote\":\"可选原文片段\"}],"
        f"{peer_instruction}"
        f"【材料】\n{_message_block(version)}\n"
        f"【草稿条目】\n{numbered}"
    )
    return system + "\n\n" + user


def _merge_model_findings(
    version: CaseVersion,
    draft_text: str,
    rule_findings: list[dict[str, Any]],
    *,
    has_peer_materials: bool,
) -> tuple[list[dict[str, Any]], str, str | None]:
    settings = get_settings()
    if settings.resolved_llm_provider == "stub":
        return rule_findings, "rule", None
    result = complete_json(
        *_review_prompt(
            version,
            draft_text,
            has_peer_materials=has_peer_materials,
        ).split("\n\n", 1),
        settings,
        max_tokens=1800,
    )
    if result["status"] != "ok":
        return (
            rule_findings,
            "rule",
            f"{result.get('error_class')}: {result.get('error')}",
        )
    sentences = {item.id: item.text for item in split_review_sentences(draft_text)}
    merged = list(rule_findings)
    existing = {
        (item["draft_sentence_id"], item["problem_type"]) for item in merged
    }
    for raw in (result.get("content") or {}).get("findings") or []:
        if not isinstance(raw, dict):
            continue
        sentence_id = str(raw.get("draft_sentence_id") or "")
        sentence_text = sentences.get(sentence_id)
        if not sentence_text:
            continue
        problem_type = str(raw.get("problem_type") or "unsupported_claim")
        if (sentence_id, problem_type) in existing:
            continue
        if (
            problem_type in {
                "certainty_upgrade",
                "certainty_change",
                "negation_change",
                "condition_change",
            }
            and _model_certainty_finding_is_protected(sentence_text)
        ):
            continue
        severity = str(raw.get("severity") or "warning")
        if severity not in ("info", "warning", "risk"):
            severity = "warning"
        raw_bad_text = _sentence_body(str(raw.get("bad_text") or ""))
        sentence_body = sentence_text.rstrip("。！？!?；;").strip()
        candidate_raw = str(raw.get("candidate_text") or "").strip() or None
        manual_reason: str | None = None
        if not candidate_raw:
            bad_text = raw_bad_text or sentence_body
            edit_type = "manual"
            manual_reason = "模型未提供候选修改，需人工核对"
        elif raw_bad_text and raw_bad_text == sentence_body:
            bad_text = sentence_body
            edit_type = "replace_sentence"
        elif (
            raw_bad_text
            and sentence_text.count(raw_bad_text) == 1
            and raw_bad_text in _clause_units(sentence_text)
        ):
            bad_text = raw_bad_text
            edit_type = "replace_clause"
        else:
            bad_text = raw_bad_text or sentence_body
            edit_type = "manual"
            if raw_bad_text and raw_bad_text != sentence_body:
                manual_reason = (
                    "候选修改未能唯一匹配完整子句，已保留候选，仅供人工查看，"
                    "系统不自动整句替换"
                )
            else:
                manual_reason = "候选修改缺少可定位的错误片段，需人工核对"
        explanation = str(
            raw.get("explanation") or "模型提示该句需要结合证据核对。"
        )
        peer_note = (
            str(raw["peer_note"]) if raw.get("peer_note") else None
        )
        citation_refs, unresolved_citations = _citation_refs(
            version, explanation, peer_note
        )
        structured_refs, structured_problems = _structured_refs(
            version, raw.get("evidence_refs")
        )
        direct_refs = (
            _refs_for(version, [bad_text], limit=3) if bad_text else []
        )
        merged.append(
            _finding(
                sentence_id,
                sentence_text,
                origin="model",
                problem_type=problem_type,
                severity=severity,
                conclusion=str(raw.get("conclusion") or "需要人工核对"),
                explanation=explanation,
                bad_text=bad_text,
                candidate_text=candidate_raw,
                edit_type=edit_type,
                version=version,
                evidence_refs=direct_refs + citation_refs + structured_refs,
                peer_note=peer_note,
                manual_reason=manual_reason,
            )
        )
        if unresolved_citations:
            merged[-1]["unresolved_citations"] = unresolved_citations
            merged[-1]["locator"]["unresolved_citations"] = unresolved_citations
        if structured_problems:
            merged[-1]["locator"]["reference_problems"] = structured_problems
        existing.add((sentence_id, problem_type))
    return merged, "hybrid", None


def _persist_findings(
    db: Session,
    case: Case,
    version: CaseVersion,
    run: AnalysisRun,
    draft_text: str,
    items: list[dict[str, Any]],
) -> list[ReviewFindingView]:
    stored: list[ReviewFindingView] = []
    for item in items:
        signature = _json_hash(
            {
                "sentence": item["draft_sentence_text"],
                "problem": item["problem_type"],
                "bad_text": item["bad_text"],
                "candidate": item["candidate_text"],
            }
        )
        row = Finding(
            run_id=run.id,
            case_id=case.id,
            draft_sentence_id=item["draft_sentence_id"],
            draft_sentence_text=item["draft_sentence_text"],
            contribution="unsupported_claim",
            patient_grounding="unmentioned",
            explanation=item["explanation"],
            evidence_refs=item["evidence_refs"],
            related_fact_ids=[],
            related_claim_ids=[],
            checked_message_ids=[message["id"] for message in version.messages_json],
            suggested_action=(
                "revise_fact_statement"
                if item["candidate_text"]
                else "clarify_or_revise"
            ),
            review_status="pending",
            signature=signature,
            problem_type=item["problem_type"],
            severity=item["severity"],
            candidate_text=item["candidate_text"],
            candidate_edit_type=item["candidate_edit_type"],
            locator_json=item["locator"],
            peer_note=item["peer_note"],
        )
        db.add(row)
        db.flush()
        stored.append(
            ReviewFindingView(
                id=row.id,
                draft_sentence_id=row.draft_sentence_id,
                draft_sentence_text=row.draft_sentence_text,
                problem_type=row.problem_type or "unsupported_claim",
                severity=row.severity,  # type: ignore[arg-type]
                conclusion=item["conclusion"],
                explanation=row.explanation,
                evidence_refs=row.evidence_refs or [],
                peer_note=row.peer_note,
                suggested_action=row.suggested_action,
                candidate_text=row.candidate_text,
                candidate_edit_type=row.candidate_edit_type,
                candidate_status=str(
                    (row.locator_json or {}).get("candidate_status") or "none"
                ),
                auto_apply_allowed=bool(
                    (row.locator_json or {}).get("auto_apply_allowed")
                ),
                manual_reason=(
                    str((row.locator_json or {}).get("manual_reason"))
                    if (row.locator_json or {}).get("manual_reason")
                    else None
                ),
                locator=row.locator_json or {},
                review_status=row.review_status,
            )
        )
    return stored


def review_draft(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> ReviewResponse:
    version = _current_version(db, case, str(body["case_version_id"]))
    draft = _ensure_draft(db, case)
    draft_version = _latest_draft_version(db, draft)
    if not draft.current_text.strip():
        raise WorkbenchConflict("草稿为空，无法审阅")
    if draft_version is None:
        raise WorkbenchConflict("草稿版本不存在")
    if draft_version.text_hash != draft.current_hash:
        raise WorkbenchConflict("草稿版本与当前正文不一致，请先保存草稿再审阅")
    run = AnalysisRun(
        case_id=case.id,
        case_version_id=version.id,
        draft_id=draft.id,
        draft_version_id=draft_version.id,
        focus_message_id=None,
        scope_message_ids=[message["id"] for message in version.messages_json],
        excluded_message_ids=[],
        exclusion_reasons={},
        input_chars=sum(len(message.get("text", "")) for message in version.messages_json)
        + len(draft.current_text),
        model_name="规则核对 v1",
        prompt_versions={"workbench_review": "v1"},
        rules_version=get_settings().rules_version,
        source_mode="rule",
        review_mode="workbench_review",
        status="running",
        started_at=_now(),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    started = time.monotonic()
    reviewed_text = draft.current_text
    reviewed_hash = draft.current_hash
    has_peer_materials = any(
        message.get("role") == "doctor" for message in version.messages_json
    )
    rule_items = _rule_review(version, draft.current_text)
    items, source_mode, model_error = _merge_model_findings(
        version,
        draft.current_text,
        rule_items,
        has_peer_materials=has_peer_materials,
    )
    db.refresh(draft)
    if draft.current_hash != reviewed_hash or draft.current_text != reviewed_text:
        run.status = "conflict"
        run.error = "草稿在审阅期间已被修改，迟到结果未写入"
        run.finished_at = _now()
        run.elapsed_ms = int((time.monotonic() - started) * 1000)
        db.commit()
        raise WorkbenchConflict("草稿在审阅期间已被修改，迟到结果未写入，请重新审阅")
    views = _persist_findings(db, case, version, run, reviewed_text, items)
    risk_count = sum(1 for item in views if item.severity == "risk")
    warning_count = sum(1 for item in views if item.severity == "warning")
    info_count = sum(1 for item in views if item.severity == "info")
    run.status = "succeeded"
    run.source_mode = source_mode
    run.model_name = (
        get_settings().resolved_llm_model if source_mode == "hybrid" else "规则核对 v1"
    )
    run.error = model_error
    run.finished_at = _now()
    db.commit()
    return ReviewResponse(
        review_id=run.id,
        case_id=case.id,
        case_version_id=version.id,
        draft_version_id=draft_version.id,
        status="succeeded",
        source_mode=source_mode,
        model_name=run.model_name,
        summary={
            "finding_count": len(views),
            "risk_count": risk_count,
            "warning_count": warning_count,
            "info_count": info_count,
            "checked_sentences": len(split_review_sentences(draft.current_text)),
            "peer_dimension_checked": has_peer_materials,
            "model_error": model_error,
            "note": "模型附加审阅不可用，以下为规则检查结果。" if model_error else "",
            "result_basis": (
                "rule_and_model"
                if source_mode == "hybrid"
                else "rule_only"
            ),
        },
        findings=views,
        reviewed_at=run.finished_at or _now(),
    )


def _replace_clause(
    draft_text: str,
    sentence_text: str,
    bad_text: str,
    candidate_text: str,
) -> tuple[str, bool, str, str, str]:
    if draft_text.count(sentence_text) != 1:
        return (
            draft_text,
            False,
            "原句在当前草稿中不唯一，无法确定替换位置，请人工修改",
            "",
            sentence_text,
        )
    sentence_index = draft_text.find(sentence_text)
    body = _sentence_body(sentence_text)
    bad_text = bad_text.strip()
    if not bad_text:
        return (
            draft_text,
            False,
            "无法可靠拆分错误子句，请人工修改",
            "",
            sentence_text,
        )
    if bad_text == body:
        bad_index = 0
        bad_length = len(sentence_text)
        terminator = sentence_text[len(body) :].strip()
        replacement = candidate_text.strip()
        if terminator and not replacement.endswith(tuple("。！？!?；;")):
            replacement += terminator
    else:
        if sentence_text.count(bad_text) != 1:
            return (
                draft_text,
                False,
                "目标子句在原句中不唯一，请人工修改",
                "",
                sentence_text,
            )
        if bad_text not in _clause_units(sentence_text):
            return (
                draft_text,
                False,
                "目标片段不是完整子句，无法安全局部替换，请人工修改",
                "",
                sentence_text,
            )
        bad_index = sentence_text.find(bad_text)
        bad_length = len(bad_text)
        replacement = candidate_text.strip().rstrip("。！？!?；;").strip()
        if not replacement:
            return (
                draft_text,
                False,
                "候选修改为空，请人工核对",
                "",
                sentence_text,
            )
    absolute_start = sentence_index + bad_index
    updated = (
        draft_text[:absolute_start]
        + replacement
        + draft_text[absolute_start + bad_length :]
    )
    updated_sentence = (
        sentence_text[:bad_index] + replacement + sentence_text[bad_index + bad_length :]
    )
    return updated, updated != draft_text, "", bad_text, updated_sentence


def apply_correction(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> CorrectionApplyResponse:
    request = ApplyCorrectionRequest.model_validate(body)
    finding = db.get(Finding, request.finding_id)
    if finding is None or finding.case_id != case.id:
        raise KeyError("finding not found in this case")
    draft = _ensure_draft(db, case)
    if draft.current_hash != request.expected_draft_hash:
        raise WorkbenchConflict("草稿已更新，旧建议不能按原位置替换，请重新审阅")
    if request.expected_sentence not in draft.current_text:
        raise WorkbenchConflict("当前草稿已不包含原句，请重新审阅")
    if draft.current_text.count(request.expected_sentence) != 1:
        return CorrectionApplyResponse(
            finding_id=finding.id,
            changed=False,
            previous_text=request.expected_sentence,
            updated_text=request.expected_sentence,
            draft=draft_view(db, draft),
            review_stale=True,
            manual_confirmation_required=True,
            message="原句在当前草稿中出现多次，无法确定替换位置，请人工修改",
        )

    candidate = request.candidate_text or finding.candidate_text
    if not candidate:
        return CorrectionApplyResponse(
            finding_id=finding.id,
            changed=False,
            previous_text=request.expected_sentence,
            updated_text=request.expected_sentence,
            draft=draft_view(db, draft),
            review_stale=True,
            manual_confirmation_required=True,
            message="该提示没有可靠候选修改，请人工编辑",
        )
    locator = finding.locator_json or {}
    if str(locator.get("strategy") or "") == "manual":
        return CorrectionApplyResponse(
            finding_id=finding.id,
            changed=False,
            previous_text=request.expected_sentence,
            updated_text=request.expected_sentence,
            draft=draft_view(db, draft),
            review_stale=True,
            manual_confirmation_required=True,
            message=str(
                locator.get("manual_reason")
                or "候选无法安全定位到唯一子句，系统不自动整句替换，请在正文中人工修改"
            ),
        )
    auto_allowed = locator.get("auto_apply_allowed")
    if auto_allowed is None:
        # Older stored rule findings predate the explicit flag.
        auto_allowed = str(locator.get("strategy") or "") in {
            "replace_sentence",
            "replace_bad_text",
        }
    if not bool(auto_allowed):
        return CorrectionApplyResponse(
            finding_id=finding.id,
            changed=False,
            previous_text=request.expected_sentence,
            updated_text=request.expected_sentence,
            draft=draft_view(db, draft),
            review_stale=True,
            manual_confirmation_required=True,
            message=str(
                locator.get("manual_reason")
                or "该候选仅保留供人工查看，系统不会自动替换，请在正文中修改"
            ),
        )
    bad_text = str(locator.get("bad_text") or "")
    sentence_text = str(locator.get("sentence_text") or request.expected_sentence)
    updated, changed, reason, replaced_text, updated_sentence = _replace_clause(
        draft.current_text,
        sentence_text,
        bad_text,
        candidate,
    )
    if not changed:
        return CorrectionApplyResponse(
            finding_id=finding.id,
            changed=False,
            previous_text=request.expected_sentence,
            updated_text=request.expected_sentence,
            draft=draft_view(db, draft),
            review_stale=True,
            manual_confirmation_required=True,
            message=reason or "未发生可确认的局部替换，请人工核对",
        )

    draft_version = DraftVersion(
        draft_id=draft.id,
        version_no=_next_draft_version_no(db, draft),
        text=updated,
        text_hash=_text_hash(updated),
        reason=f"采用局部修正：{finding.problem_type or '审核提示'}",
        case_version_id=case.current_version_id,
        source_run_id=finding.run_id,
    )
    db.add(draft_version)
    draft.current_text = updated
    draft.current_hash = _text_hash(updated)
    finding.review_status = "revised"
    # A new draft version invalidates any confirmation tied to the old text.
    db.query(DraftConfirmation).filter(
        DraftConfirmation.case_id == case.id
    ).delete(synchronize_session=False)
    db.add(
        ReviewAction(
            finding_id=finding.id,
            run_id=finding.run_id,
            action="revised",
            note=request.note or "采用局部修正",
            suggested_text=candidate,
            created_by=user.username,
        )
    )
    db.commit()
    db.refresh(draft)
    return CorrectionApplyResponse(
        finding_id=finding.id,
        changed=True,
        previous_text=request.expected_sentence,
        updated_text=updated_sentence,
        replaced_text=replaced_text,
        draft=draft_view(db, draft),
        review_stale=True,
        manual_confirmation_required=False,
        message=(
            (
                "已仅替换定位到的错误子句；该结论只针对本次局部替换，"
                "请复核其余正文并重新审阅后再确认"
            )
            if replaced_text and replaced_text != _sentence_body(request.expected_sentence)
            else "已替换当前整句；其余正文未改动，请复核并重新审阅后再确认"
        ),
    )


def confirm_draft(
    db: Session,
    case: Case,
    user: User,
    body: dict[str, Any],
) -> ConfirmationView:
    version = _current_version(db, case, str(body["case_version_id"]))
    draft = _ensure_draft(db, case)
    if draft.current_hash != str(body["expected_text_hash"]):
        raise WorkbenchConflict("草稿正文已变化，请重新审阅后再确认")
    draft_version = _latest_draft_version(db, draft)
    if draft_version is None:
        raise WorkbenchConflict("草稿版本不存在")
    review = db.scalar(
        select(AnalysisRun)
        .where(
            AnalysisRun.case_id == case.id,
            AnalysisRun.case_version_id == version.id,
            AnalysisRun.draft_version_id == draft_version.id,
            AnalysisRun.review_mode == "workbench_review",
            AnalysisRun.status == "succeeded",
        )
        .order_by(AnalysisRun.created_at.desc())
        .limit(1)
    )
    if review is None:
        raise WorkbenchConflict("当前草稿版本尚未完成审阅，不能确认")
    existing = db.scalar(
        select(DraftConfirmation)
        .where(
            DraftConfirmation.case_id == case.id,
            DraftConfirmation.case_version_id == version.id,
            DraftConfirmation.draft_version_id == draft_version.id,
            DraftConfirmation.text_hash == draft.current_hash,
        )
        .order_by(DraftConfirmation.created_at.desc())
        .limit(1)
    )
    if existing is None:
        existing = DraftConfirmation(
            case_id=case.id,
            case_version_id=version.id,
            draft_version_id=draft_version.id,
            text_hash=draft.current_hash,
            confirmed_text=draft.current_text,
            confirmed_by=user.username,
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)
    return _confirmation_view(existing)


def _confirmation_view(row: DraftConfirmation) -> ConfirmationView:
    return ConfirmationView(
        id=row.id,
        case_id=row.case_id,
        case_version_id=row.case_version_id,
        draft_version_id=row.draft_version_id,
        text_hash=row.text_hash,
        confirmed_text=row.confirmed_text,
        confirmed_by=row.confirmed_by,
        created_at=row.created_at,
    )


def get_confirmation(
    db: Session,
    case: Case,
) -> ConfirmationView | None:
    if not case.current_version_id:
        return None
    draft = db.scalar(select(Draft).where(Draft.case_id == case.id))
    if draft is None:
        return None
    draft_version = _latest_draft_version(db, draft)
    if draft_version is None:
        return None
    row = db.scalar(
        select(DraftConfirmation)
        .where(
            DraftConfirmation.case_id == case.id,
            DraftConfirmation.case_version_id == case.current_version_id,
            DraftConfirmation.draft_version_id == draft_version.id,
            DraftConfirmation.text_hash == draft.current_hash,
        )
        .order_by(DraftConfirmation.created_at.desc())
        .limit(1)
    )
    return _confirmation_view(row) if row else None


def get_activity(db: Session, case: Case) -> WorkbenchActivityResponse:
    draft = db.scalar(select(Draft).where(Draft.case_id == case.id))
    latest = _latest_draft_version(db, draft) if draft else None
    generation_runs = db.scalars(
        select(DraftGenerationRun)
        .where(DraftGenerationRun.case_id == case.id)
        .order_by(DraftGenerationRun.created_at.desc())
        .limit(12)
    ).all()
    reviews = db.scalars(
        select(AnalysisRun)
        .where(
            AnalysisRun.case_id == case.id,
            AnalysisRun.review_mode == "workbench_review",
        )
        .order_by(AnalysisRun.created_at.desc())
        .limit(12)
    ).all()
    confirmations = db.scalars(
        select(DraftConfirmation)
        .where(DraftConfirmation.case_id == case.id)
        .order_by(DraftConfirmation.created_at.desc())
        .limit(12)
    ).all()
    supplements = db.scalars(
        select(Supplement)
        .where(Supplement.case_id == case.id)
        .order_by(Supplement.created_at.desc())
        .limit(20)
    ).all()
    return WorkbenchActivityResponse(
        case_id=case.id,
        case_version_id=case.current_version_id or "",
        draft_version_id=latest.id if latest else None,
        generation_runs=[
            {
                "id": row.id,
                "status": row.status,
                "source_mode": row.source_mode,
                "model_name": row.model_name,
                "prompt_version": getattr(row, "prompt_version", "") or "",
                "elapsed_ms": row.elapsed_ms,
                "error": row.error,
                "created_at": row.created_at,
                "finished_at": row.finished_at,
            }
            for row in generation_runs
        ],
        reviews=[
            {
                "id": row.id,
                "status": row.status,
                "source_mode": row.source_mode,
                "model_name": row.model_name,
                "draft_version_id": row.draft_version_id,
                "error": row.error,
                "created_at": row.created_at,
                "finished_at": row.finished_at,
            }
            for row in reviews
        ],
        draft_versions=list_draft_versions(db, case),
        confirmations=[_confirmation_view(row) for row in confirmations],
        supplements=[
            {
                "id": row.id,
                "role": row.role,
                "speaker_name": row.speaker_name,
                "source_type": row.source_type,
                "source_time": row.source_time,
                "source_nature": row.source_nature,
                "uploader_name": row.uploader_name,
                "original_author": row.original_author,
                "content": row.content,
                "case_version_id": row.case_version_id,
                "created_at": row.created_at,
            }
            for row in supplements
        ],
    )


_ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
_ATTACHMENT_KINDS = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def _attachment_root() -> Path:
    return Path(__file__).resolve().parents[3] / "data" / "uploads"


def _attachment_view(row: Supplement, duplicate: bool = False) -> AttachmentView:
    return AttachmentView(
        id=row.id,
        case_id=row.case_id,
        case_version_id=row.case_version_id,
        file_name=row.file_name or "未命名附件",
        mime_type=row.mime_type or "application/octet-stream",
        file_size=row.file_size or 0,
        file_hash=row.file_hash or "",
        parse_status=row.parse_status or "none",
        derived_text=row.derived_text or "",
        attachment_status=row.attachment_status or "pending",
        role=row.role,
        speaker_name=row.speaker_name,
        source_time=row.source_time,
        source_nature=row.source_nature,
        uploader_name=row.uploader_name,
        original_author=row.original_author,
        created_at=row.created_at,
        preview_url=f"/api/cases/{row.case_id}/attachments/{row.id}/file",
        duplicate=duplicate,
        parse_note=(
            "已提取文本，仍需人工核对后确认加入"
            if row.parse_status == "parsed"
            else "未自动识别文字；请人工补录可分析内容后再确认加入"
        ),
    )


def _extract_attachment_text(file_name: str, data: bytes) -> tuple[str, str]:
    suffix = Path(file_name).suffix.lower()
    if suffix == ".txt":
        for encoding in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                return data.decode(encoding).strip(), "parsed"
            except UnicodeDecodeError:
                continue
        return "", "needs_manual_text"
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return "", "needs_manual_text"
        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
        except Exception:
            return "", "parse_failed"
        return (text, "parsed" if text else "needs_manual_text")
    return "", "needs_manual_text"


def create_attachment(
    db: Session,
    case: Case,
    user: User,
    *,
    file_name: str,
    data: bytes,
    role: str,
    speaker_name: str | None,
    source_time: str | None,
    source_nature: str | None,
    original_author: str | None,
) -> AttachmentView:
    safe_name = Path(file_name or "attachment").name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in _ATTACHMENT_KINDS:
        raise ValueError("仅支持 PDF、TXT、PNG、JPG 文件")
    if not data:
        raise ValueError("文件为空")
    if len(data) > _ATTACHMENT_MAX_BYTES:
        raise ValueError("文件超过 10 MB 限制")
    digest = hashlib.sha256(data).hexdigest()
    existing = db.scalar(
        select(Supplement)
        .where(
            Supplement.case_id == case.id,
            Supplement.file_hash == digest,
            Supplement.is_attachment.is_(True),
            Supplement.attachment_status.in_(["pending", "confirmed"]),
        )
        .limit(1)
    )
    if existing is not None:
        return _attachment_view(existing, duplicate=True)

    relative = f"{case.id}/{uuid.uuid4().hex}{suffix}"
    target = _attachment_root() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    derived_text, parse_status = _extract_attachment_text(safe_name, data)
    display_role = role if role in {"patient", "doctor"} else "patient"
    row = Supplement(
        case_id=case.id,
        case_version_id=None,
        source_type="uploaded_document",
        role=display_role,
        speaker_name=speaker_name
        or ("患者家属（上传附件）" if display_role == "patient" else "医生（上传附件）"),
        source_time=source_time or None,
        source_nature=source_nature or "上传附件（文字待人工核对）",
        uploader_name=user.display_name or user.username,
        original_author=original_author or speaker_name or "",
        content=derived_text,
        attachment_status="pending",
        file_name=safe_name,
        file_path=relative,
        mime_type=_ATTACHMENT_KINDS[suffix],
        file_size=len(data),
        file_hash=digest,
        derived_text=derived_text,
        parse_status=parse_status,
        is_attachment=True,
        created_by=user.username,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _attachment_view(row)


def get_attachment_row(db: Session, case: Case, attachment_id: str) -> Supplement:
    row = db.get(Supplement, attachment_id)
    if (
        row is None
        or row.case_id != case.id
        or not row.is_attachment
        or row.attachment_status == "cancelled"
    ):
        raise KeyError("attachment not found in this case")
    return row


def attachment_file_path(row: Supplement) -> Path:
    if not row.file_path:
        raise KeyError("attachment file missing")
    path = (_attachment_root() / row.file_path).resolve()
    root = _attachment_root().resolve()
    if root not in path.parents:
        raise KeyError("attachment path invalid")
    return path


def update_attachment_text(
    db: Session,
    case: Case,
    attachment_id: str,
    derived_text: str,
) -> AttachmentView:
    row = get_attachment_row(db, case, attachment_id)
    if row.attachment_status != "pending":
        raise ValueError("该附件已确认加入，不能修改识别文本")
    row.derived_text = derived_text.strip()
    row.content = row.derived_text
    db.commit()
    db.refresh(row)
    return _attachment_view(row)


def confirm_attachment(
    db: Session,
    case: Case,
    user: User,
    attachment_id: str,
    body: dict[str, Any],
) -> AttachmentView:
    request = AttachmentConfirmRequest.model_validate(body)
    row = get_attachment_row(db, case, attachment_id)
    if row.attachment_status != "pending":
        raise ValueError("该附件不在待确认状态")
    current = db.get(CaseVersion, case.current_version_id)
    if current is None:
        raise ValueError("病例没有当前材料版本")
    if current.id != request.expected_case_version_id:
        raise ValueError("材料版本已更新，请重新打开附件后再确认")
    content = request.content.strip()
    if not content:
        raise ValueError("请先补充或确认可分析文字")
    message_id = f"app-msg-{uuid.uuid4().hex[:12]}"
    source_nature = request.source_nature or f"上传文件：{row.file_name}（人工核对文字）"
    messages = [dict(item) for item in current.messages_json]
    messages.append(
        {
            "id": message_id,
            "role": request.role,
            "speaker_id": f"{request.role}-current",
            "speaker_name": request.speaker_name
            or ("患者家属（上传附件）" if request.role == "patient" else "医生（上传附件）"),
            "text": content,
            "created_at": request.source_time or None,
            "order_basis": "attachment_supplement",
            "source_type": "uploaded_document",
            "source_nature": source_nature,
            "uploader_name": user.display_name or user.username,
            "original_author": request.original_author or "",
            "source_note": "附件原文件已保存；纳入分析的文字经人工核对。",
            "needs_review": False,
        }
    )
    version_no = current.version_no + 1
    version = CaseVersion(
        case_id=case.id,
        version_no=version_no,
        reason=f"确认加入附件：{row.file_name}",
        created_by=user.username,
        messages_json=messages,
        messages_hash=_json_hash(messages),
    )
    db.add(version)
    db.flush()
    case.current_version_id = version.id
    case.version_no = version_no
    row.case_version_id = version.id
    row.attachment_status = "confirmed"
    row.content = content
    row.derived_text = content
    row.role = request.role
    row.speaker_name = request.speaker_name or row.speaker_name
    row.source_time = request.source_time or None
    row.source_nature = source_nature
    row.original_author = request.original_author or row.original_author
    db.commit()
    db.refresh(row)
    view = _attachment_view(row)
    view.message_id = message_id
    view.version_no = version_no
    return view


def cancel_attachment(
    db: Session,
    case: Case,
    attachment_id: str,
) -> AttachmentView:
    row = get_attachment_row(db, case, attachment_id)
    if row.attachment_status != "pending":
        raise ValueError("只有待确认附件可以取消")
    row.attachment_status = "cancelled"
    db.commit()
    db.refresh(row)
    return _attachment_view(row)


def build_workbench_export(
    db: Session,
    case: Case,
    user: User,
    fmt: str,
) -> CaseExportView:
    version = db.get(CaseVersion, case.current_version_id)
    if version is None:
        raise WorkbenchConflict("病例没有当前材料版本")
    draft = _ensure_draft(db, case)
    draft_version = _latest_draft_version(db, draft)
    review = db.scalar(
        select(AnalysisRun)
        .where(
            AnalysisRun.case_id == case.id,
            AnalysisRun.case_version_id == version.id,
            AnalysisRun.draft_version_id
            == (draft_version.id if draft_version else ""),
            AnalysisRun.review_mode == "workbench_review",
            AnalysisRun.status == "succeeded",
        )
        .order_by(AnalysisRun.created_at.desc())
        .limit(1)
    )
    findings: list[dict[str, Any]] = []
    if review is not None:
        rows = db.scalars(
            select(Finding).where(Finding.run_id == review.id).order_by(Finding.id)
        ).all()
        findings = [
            {
                "id": row.id,
                "draft_sentence_id": row.draft_sentence_id,
                "draft_sentence_text": row.draft_sentence_text,
                "problem_type": row.problem_type,
                "severity": row.severity,
                "explanation": row.explanation,
                "candidate_text": row.candidate_text,
                "peer_note": row.peer_note,
                "review_status": row.review_status,
                "evidence_refs": row.evidence_refs or [],
            }
            for row in rows
        ]
    confirmation = get_confirmation(db, case)
    payload = {
        "export_kind": "medipeer_workbench_record",
        "export_version": "1",
        "generated_at": _now(),
        "case": {
            "id": case.id,
            "title": case.title,
            "source_case_id": _template_for_case(case).get("source_case_id"),
            "material_note": _template_for_case(case).get("material_note"),
        },
        "case_version": {
            "id": version.id,
            "version_no": version.version_no,
            "message_count": len(version.messages_json),
            "cutoff_note": (
                "T0包含本文件所列全部咨询文字，不代表真实入院截止点；"
                "患者提问时间未提供，不补造时间。"
            ),
        },
        "draft": {
            "id": draft.id,
            "version_id": draft_version.id if draft_version else None,
            "version_no": draft_version.version_no if draft_version else None,
            "text_hash": draft.current_hash,
            "text": draft.current_text,
        },
        "review": {
            "run_id": review.id if review else None,
            "source_mode": review.source_mode if review else None,
            "model_name": review.model_name if review else None,
            "findings": findings,
        },
        "confirmation": (
            confirmation.model_dump() if confirmation is not None else None
        ),
        "messages": [
            {
                "id": message["id"],
                "role": message.get("role"),
                "speaker_name": message.get("speaker_name"),
                "created_at": message.get("created_at"),
                "source_nature": message.get("source_nature"),
                "uploader_name": message.get("uploader_name"),
                "original_author": message.get("original_author"),
                "content": (
                    f"【来源角色】{message.get('role') or '未标注'}\n"
                    f"【发言者】{message.get('speaker_name') or '未标注'}\n"
                    f"【可用时间】{message.get('created_at') or '未提供'}\n"
                    f"【来源性质】{message.get('source_nature') or '未标注'}\n"
                    f"【上传者】{message.get('uploader_name') or '未标注'}\n"
                    f"【原作者】{message.get('original_author') or '未标注'}\n\n"
                    f"{message.get('text') or ''}"
                ),
                "text": message.get("text"),
            }
            for message in version.messages_json
        ],
    }
    export_id = uuid.uuid4().hex[:12]
    if fmt == "json":
        content = json.dumps(payload, ensure_ascii=False, indent=2)
        file_name = f"medipeer_workbench_{case.id[:8]}_{export_id}.json"
    else:
        lines = [
            f"# {case.title}",
            "",
            f"- 病例ID：{case.id}",
            f"- 材料版本：v{version.version_no}",
            f"- 草稿版本：v{draft_version.version_no if draft_version else '-'}",
            f"- 审阅运行：{review.id if review else '未审阅'}",
            f"- 确认状态：{'已确认' if confirmation else '未确认'}",
            "",
            "## 回复正文",
            "",
            draft.current_text,
            "",
            "## 审阅提示（规则/模型运行结果，不代表医学正确）",
            "",
        ]
        if findings:
            for item in findings:
                lines.append(
                    f"- [{item['severity']}] {item['problem_type']}："
                    f"{item['draft_sentence_text']} -> {item['candidate_text'] or '人工核对'}"
                )
        else:
            lines.append("- 本轮未发现需提示的问题。")
        lines.extend(["", "## 材料原文", ""])
        for message in version.messages_json:
            lines.append(
                f"### {message.get('speaker_name') or message.get('role')} "
                f"（{message.get('created_at') or '时间未提供'}）\n"
                f"来源性质：{message.get('source_nature') or '未标注'}\n\n"
                f"{message.get('text')}\n"
            )
        content = "\n".join(lines)
        file_name = f"medipeer_workbench_{case.id[:8]}_{export_id}.md"
    return CaseExportView(
        export_id=export_id,
        case_id=case.id,
        run_id=review.id if review else "",
        format=fmt,  # type: ignore[arg-type]
        file_name=file_name,
        content=content,
        created_at=_now(),
    )
