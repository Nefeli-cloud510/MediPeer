from __future__ import annotations

import argparse
import contextlib
import csv
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PYARROW_DIR = ROOT / ".pyarrow"
if str(PYARROW_DIR) not in sys.path:
    sys.path.insert(0, str(PYARROW_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


DEMO_LUNG_CASE_ID = "wy_con_93464392783396864"
T4_MESSAGES = ROOT / "data_app_chain/runs/t4_20261105T152301Z/deidentified_messages.parquet"
T5_INDEX = ROOT / "data_app_chain/runs/t5_20261105T152844Z/case_index.parquet"
SELECTION_SALT = "defense_eval_v2:"

STATE: dict[str, Any] = {
    "out_dir": None,
    "calls_dir": None,
    "case_id": None,
    "label": None,
    "calls": [],
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, Path):
        return str(value)
    return str(value)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=json_default),
        encoding="utf-8",
    )


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def log(message: str) -> None:
    line = f"[{utc_now()}] {message}"
    print(line, flush=True)
    out_dir = STATE.get("out_dir")
    if out_dir:
        with (Path(out_dir) / "run.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value)
    return cleaned[:100] or "item"


@contextlib.contextmanager
def call_context(case_id: str, label: str):
    previous_case = STATE.get("case_id")
    previous_label = STATE.get("label")
    STATE["case_id"] = case_id
    STATE["label"] = label
    try:
        yield
    finally:
        STATE["case_id"] = previous_case
        STATE["label"] = previous_label


def _record_http_call(record: dict[str, Any]) -> None:
    calls = STATE["calls"]
    calls.append(record)
    calls_dir = STATE["calls_dir"]
    if not calls_dir:
        return
    index = len(calls)
    case_id = safe_name(str(record.get("case_id") or "unknown"))
    label = safe_name(str(record.get("label") or "call"))
    write_json(Path(calls_dir) / f"{index:03d}_{case_id}_{label}.json", record)


def install_http_recorder() -> None:
    import httpx

    original_post = httpx.post
    if getattr(original_post, "_defense_eval_recorder", False):
        return

    def recorded_post(url: str, **kwargs: Any):
        payload = kwargs.get("json") or {}
        messages = payload.get("messages") or []
        prompt_sha = sha256_text(
            json.dumps(messages, ensure_ascii=False, sort_keys=True)
        )
        started_at = utc_now()
        started = time.monotonic()
        record: dict[str, Any] = {
            "case_id": STATE.get("case_id"),
            "label": STATE.get("label"),
            "url": url,
            "method": "POST",
            "request": {
                "model": payload.get("model"),
                "messages": messages,
                "max_tokens": payload.get("max_tokens"),
                "temperature": payload.get("temperature"),
                "response_format": payload.get("response_format"),
                "seed": payload.get("seed"),
                "timeout_seconds": kwargs.get("timeout"),
            },
            "prompt_sha256": prompt_sha,
            "auth_header_logged": False,
            "headers_logged": False,
            "started_at": started_at,
        }
        try:
            response = original_post(url, **kwargs)
            record["http_status"] = response.status_code
            try:
                body = response.json()
            except Exception:
                body = None
                record["response_text_preview"] = response.text[:4000]
            if isinstance(body, dict):
                record["response"] = {
                    "model": body.get("model"),
                    "id": body.get("id"),
                    "created": body.get("created"),
                    "usage": body.get("usage"),
                    "content": (
                        ((body.get("choices") or [{}])[0].get("message") or {}).get(
                            "content"
                        )
                    ),
                    "finish_reason": (
                        (body.get("choices") or [{}])[0].get("finish_reason")
                    ),
                }
                if body.get("error") is not None:
                    record["response"]["error"] = body.get("error")
            record["latency_ms"] = int((time.monotonic() - started) * 1000)
            record["finished_at"] = utc_now()
            record["error"] = None
            return response
        except Exception as exc:
            record["latency_ms"] = int((time.monotonic() - started) * 1000)
            record["finished_at"] = utc_now()
            record["error_class"] = exc.__class__.__name__
            record["error"] = str(exc)
            raise
        finally:
            _record_http_call(record)

    recorded_post._defense_eval_recorder = True  # type: ignore[attr-defined]
    httpx.post = recorded_post  # type: ignore[assignment]


def load_frozen_cases(limit: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import pyarrow.parquet as pq

    index_rows = pq.read_table(T5_INDEX).to_pylist()
    message_rows = pq.read_table(T4_MESSAGES).to_pylist()
    by_consult: dict[str, list[dict[str, Any]]] = {}
    for row in message_rows:
        by_consult.setdefault(row["consult_id"], []).append(row)

    eligible: list[dict[str, Any]] = []
    for row in index_rows:
        if not (
            row["respiratory_candidate"]
            and row["joint_review_eligible"]
            and row["patient_text_available"]
        ):
            continue
        if not (2 <= int(row["identified_doctor_count"]) <= 8):
            continue
        if row["order_unknown_message_count"] or row["order_conflict_message_count"]:
            continue
        if row["consult_id"] == DEMO_LUNG_CASE_ID:
            continue
        rows = by_consult.get(row["consult_id"], [])
        if not rows:
            continue
        total_chars = sum(len(item["text"]) for item in rows)
        if not (600 <= total_chars <= 12000):
            continue
        patient_rows = [item for item in rows if item["role"] == "patient"]
        if not patient_rows or len(patient_rows[0]["text"]) < 40:
            continue
        rank_hash = hashlib.sha256(
            (SELECTION_SALT + row["consult_id"]).encode("utf-8")
        ).hexdigest()
        eligible.append(
            {
                "consult_id": row["consult_id"],
                "source_question_id": row["source_question_id"],
                "rank_hash": rank_hash,
                "department": row["dept_values"],
                "tags": row["tag_values"],
                "doctor_count": int(row["identified_doctor_count"]),
                "message_count": len(rows),
                "total_chars": total_chars,
                "rows": sorted(rows, key=lambda item: item["created_at"]),
            }
        )

    eligible.sort(key=lambda item: item["rank_hash"])
    selected = eligible[:limit]
    frozen: list[dict[str, Any]] = []
    for rank, item in enumerate(selected, start=1):
        messages = []
        for position, row in enumerate(item["rows"], start=1):
            messages.append(
                {
                    "source_message_id": row["message_id"],
                    "source_record_id": row["source_record_id"],
                    "role": row["role"],
                    "created_at": row["created_at"].isoformat(timespec="seconds"),
                    "text": row["text"],
                    "order_basis": row["order_basis"],
                    "source_platform": row["source_platform"],
                    "deid_status": row["deid_status"],
                    "local_id": f"src-{position:03d}",
                }
            )
        patient_question = next(
            (item["text"] for item in messages if item["role"] == "patient"), ""
        )
        frozen.append(
            {
                "case_id": item["consult_id"],
                "selection_rank": rank,
                "rank_hash": item["rank_hash"],
                "source_question_id": item["source_question_id"],
                "department": item["department"],
                "tags": item["tags"],
                "doctor_count": item["doctor_count"],
                "message_count": item["message_count"],
                "total_chars": item["total_chars"],
                "patient_question": patient_question,
                "messages": messages,
                "messages_sha256": sha256_text(
                    json.dumps(messages, ensure_ascii=False, sort_keys=True)
                ),
                "is_demo_development_case": item["consult_id"] == DEMO_LUNG_CASE_ID,
            }
        )

    rule = {
        "rule_version": "defense-eval-selection-v2",
        "source_index": str(T5_INDEX.relative_to(ROOT)),
        "source_messages": str(T4_MESSAGES.relative_to(ROOT)),
        "conditions": [
            "respiratory_candidate=true",
            "joint_review_eligible=true",
            "patient_text_available=true",
            "2 <= identified_doctor_count <= 8",
            "order_unknown_message_count=0 and order_conflict_message_count=0",
            "600 <= total message chars <= 12000",
            "first patient question length >= 40 chars",
            f"consult_id != {DEMO_LUNG_CASE_ID}",
        ],
        "ranking": f"sha256('{SELECTION_SALT}' + consult_id) ascending",
        "selected_case_ids": [item["case_id"] for item in frozen],
        "note": (
            "规则在模型调用前执行并落盘；不按运行效果替换病例，"
            "失败病例保留在结果中。"
        ),
    }
    return frozen, rule


def render_messages_for_prompt(case: dict[str, Any]) -> str:
    lines: list[str] = []
    for message in case["messages"]:
        role = "患者/家属" if message["role"] == "patient" else "医生"
        nature = (
            "历史咨询患者原文（脱敏）"
            if message["role"] == "patient"
            else "历史医生回复（脱敏）"
        )
        lines.append(
            f"[{message['local_id']}] {role}｜{message['created_at']}｜{nature}\n"
            f"{message['text']}"
        )
    return "\n\n".join(lines)


def build_baseline_prompt(case: dict[str, Any]) -> tuple[str, str]:
    system = (
        "你是接诊医生本人，正在给患者或家属写一条在线咨询回复。"
        "请只依据下面提供的全部咨询材料，直接回答对方最关心的问题，"
        "说明目前已知什么、哪些判断还不确定、下一步需要补充或核实什么。"
        "用第一人称“我们/我”说话。不得编造材料中没有的年龄、检查结果、"
        "诊断、病理、用药或已经实施的治疗；医生推测不能写成已核实事实；"
        "材料未提供病理结果，不等于患者没有做过病理。"
        "回复面向患者，不要写内部摘要、审阅标签或分析过程。"
        "只输出 JSON，格式为 {\"draft_text\":\"回复正文\"}。"
    )
    user = (
        "请写一条可以直接发给家属的接续回复，约200到350字，"
        "先回应最具体的担忧，再说明还需要核实什么。\n"
        f"【全部咨询材料】\n{render_messages_for_prompt(case)}"
    )
    return system, user


def local_case_messages(case: dict[str, Any]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for message in case["messages"]:
        is_patient = message["role"] == "patient"
        messages.append(
            {
                "id": message["local_id"],
                "role": message["role"],
                "speaker_name": "患者/家属" if is_patient else "接诊医生（历史回复）",
                "text": message["text"],
                "created_at": message["created_at"],
                "order_basis": "question_create_time"
                if is_patient
                else "answer_create_time",
                "needs_review": False,
                "source_id": message["source_message_id"],
                "source_nature": (
                    "历史咨询患者原文（脱敏）"
                    if is_patient
                    else "历史医生回复（脱敏）"
                ),
                "source_note": "来自已脱敏历史咨询材料，未补造时间。",
                "uploader_name": "defense_eval",
                "original_author": "患者/家属" if is_patient else "医生",
            }
        )
    return messages


def create_eval_case(db: Any, models: Any, user: Any, case: dict[str, Any]) -> Any:
    messages = local_case_messages(case)
    title = case["patient_question"].splitlines()[0][:30].rstrip("，。！？,.!?")
    row = models.Case(
        owner_id=user.id,
        title=title or case["case_id"],
        department=case["department"][:120],
        platform="weiyi",
        source_note=(
            f"评测冻结病例：{case['case_id']}；"
            "来源为工程内已脱敏历史咨询材料；未修改原始文件。"
        ),
        validation_scope="deidentified_real_consultation",
    )
    db.add(row)
    db.flush()
    version = models.CaseVersion(
        case_id=row.id,
        version_no=1,
        reason="评测冻结病例导入",
        created_by=user.username,
        messages_json=messages,
        messages_hash=sha256_text(
            json.dumps(messages, ensure_ascii=False, sort_keys=True)
        ),
    )
    db.add(version)
    db.flush()
    row.current_version_id = version.id
    draft = models.Draft(case_id=row.id, current_text="", current_hash=sha256_text(""))
    db.add(draft)
    db.flush()
    db.add(
        models.DraftVersion(
            draft_id=draft.id,
            version_no=1,
            text="",
            text_hash=sha256_text(""),
            reason="空白初始稿",
            case_version_id=version.id,
        )
    )
    db.commit()
    db.refresh(row)
    return row


def extract_draft_text(result: dict[str, Any]) -> str:
    content = result.get("content")
    if isinstance(content, dict):
        return str(content.get("draft_text") or "").strip()
    return ""


def call_summary(case_id: str) -> dict[str, Any]:
    calls = [item for item in STATE["calls"] if item.get("case_id") == case_id]
    usage_total = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }
    usage_seen = False
    for call in calls:
        usage = ((call.get("response") or {}).get("usage") or {})
        if usage:
            usage_seen = True
        for key in usage_total:
            value = usage.get(key)
            if isinstance(value, (int, float)):
                usage_total[key] += int(value)
    return {
        "call_count": len(calls),
        "latency_ms": sum(int(item.get("latency_ms") or 0) for item in calls),
        "labels": [item.get("label") for item in calls],
        "usage": usage_total if usage_seen else None,
        "errors": [
            {
                "label": item.get("label"),
                "error_class": item.get("error_class"),
                "error": item.get("error"),
                "http_status": item.get("http_status"),
            }
            for item in calls
            if item.get("error") or item.get("error_class")
        ],
    }


def structural_check(text: str, case: dict[str, Any], *, is_baseline: bool) -> dict[str, Any]:
    material = "\n".join(item["text"] for item in case["messages"])
    cleaned = text.strip()
    numeric_tokens = re.findall(
        r"\d+(?:\.\d+)?(?:天|周|个月|月|岁|℃|度|mg|毫克|克|次|年)?", cleaned
    )
    unmatched_numbers = [
        token for token in numeric_tokens if token and token not in material
    ]
    case_specific = ["9月", "肺炎", "CT", "病理", "淋巴结", "肺癌"]
    leakage_terms = [
        term for term in case_specific if term in cleaned and term not in material
    ]
    meta_markers = ["思维过程", "作为AI", "分析过程", "审阅标签"]
    return {
        "empty": not bool(cleaned),
        "chars": len(cleaned),
        "has_json_residue": cleaned.startswith("{") or cleaned.endswith("}"),
        "has_meta_marker": any(marker in cleaned for marker in meta_markers),
        "unmatched_numeric_tokens": unmatched_numbers[:20],
        "possible_prompt_leakage_terms": leakage_terms,
        "first_person_present": any(word in cleaned for word in ("我们", "我")),
        "baseline": is_baseline,
        "note": (
            "结构检查只提示空输出、JSON残留、数字未在材料中出现及固定词泄漏风险，"
            "不判断医学语义是否正确。"
        ),
    }


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?；;\n])", text)
    return [part.strip() for part in parts if part.strip()]


_STOP = {
    "患者",
    "家属",
    "医生",
    "我们",
    "目前",
    "可以",
    "需要",
    "建议",
    "如果",
    "这个",
    "那个",
    "什么",
    "怎么",
    "是否",
    "还是",
    "因为",
    "所以",
    "但是",
    "以及",
    "还有",
    "就是",
    "已经",
    "可能",
    "情况",
    "问题",
    "治疗",
    "检查",
    "医院",
}


def keywords(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in re.findall(r"[A-Za-z]+|\d+(?:\.\d+)?", text):
        if len(match) >= 2:
            tokens.add(match.lower())
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(run) <= 4:
            tokens.add(run)
        else:
            for index in range(len(run) - 1):
                tokens.add(run[index : index + 2])
    return {token for token in tokens if token not in _STOP and len(token) >= 2}


_RESPONSE_CUES = (
    "建议",
    "需要",
    "可以",
    "考虑",
    "进一步",
    "复查",
    "检查",
    "治疗",
    "就诊",
    "补充",
    "如果",
    "目前",
    "可能",
    "不确定",
    "待核实",
    "不",
)


def concern_hint(question: str, text: str) -> dict[str, Any]:
    q_keys = keywords(question)
    best_sentence = ""
    best_overlap = 0
    for sentence in split_sentences(text):
        overlap = len(q_keys & keywords(sentence))
        if overlap > best_overlap:
            best_overlap = overlap
            best_sentence = sentence
    if best_overlap >= 2 and any(cue in best_sentence for cue in _RESPONSE_CUES):
        hint = "possible_coverage"
    elif best_overlap >= 1:
        hint = "weak_mention"
    else:
        hint = "no_clear_match"
    return {
        "hint": hint,
        "overlap": best_overlap,
        "sentence": best_sentence,
        "note": "关键词与回应线索提示，仅供人工评阅前定位，不是覆盖率结论。",
    }


_FACT_FLAGS = (
    "确诊",
    "已经",
    "已做",
    "已完成",
    "未做",
    "没有做",
    "一定",
    "肯定",
    "保证",
    "绝对",
    "正常",
    "没问题",
    "排除",
    "治愈",
    "不需要",
    "不用",
    "必须",
    "完全",
    "就是",
)


def factual_hints(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sentence in split_sentences(text):
        matched = [term for term in _FACT_FLAGS if term in sentence]
        if not matched:
            continue
        rows.append(
            {
                "sentence": sentence,
                "matched_terms": matched,
                "note": "确定性、否定或实施状态词提示，需对照原文人工确认。",
            }
        )
        if len(rows) >= 12:
            break
    return rows


def source_locator(
    query: str,
    case: dict[str, Any],
    preferred_message_ids: list[str] | None = None,
) -> dict[str, str]:
    preferred = {str(item) for item in (preferred_message_ids or [])}
    messages = [
        message
        for message in case["messages"]
        if not preferred or str(message.get("local_id")) in preferred
    ]
    q_keys = keywords(query)
    best = ""
    best_overlap = 0
    best_message_id = ""
    for message in messages:
        for sentence in split_sentences(message["text"]):
            overlap = len(q_keys & keywords(sentence))
            if overlap > best_overlap:
                best_overlap = overlap
                best = sentence
                best_message_id = str(message.get("local_id") or "")
    if best:
        return {
            "quote": best,
            "message_ids": best_message_id,
            "status": "keyword_match",
        }
    if preferred:
        first = next(
            (
                message
                for message in case["messages"]
                if str(message.get("local_id")) in preferred
            ),
            None,
        )
        if first:
            quote = split_sentences(first["text"])
            return {
                "quote": quote[0] if quote else first["text"],
                "message_ids": str(first.get("local_id") or ""),
                "status": "preferred_first_message",
            }
    return {"quote": "", "message_ids": "", "status": "no_direct_match"}


def build_annotation_rows(
    case: dict[str, Any],
    concerns: list[dict[str, Any]],
    a_text: str,
    b_text: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, concern in enumerate(concerns, start=1):
        question = str(concern.get("question") or concern.get("title") or "")
        title = str(concern.get("title") or question)
        locator = source_locator(
            f"{title} {question}",
            case,
            concern.get("evidence_message_ids") or [],
        )
        a_hint = concern_hint(question, a_text)
        b_hint = concern_hint(question, b_text)
        rows.append(
            {
                "case_id": case["case_id"],
                "item_type": "patient_concern",
                "item_id": f"concern-{index}",
                "concern_or_claim": title,
                "source_quote": locator["quote"],
                "source_message_ids": locator["message_ids"],
                "A_evidence_sentence": a_hint["sentence"],
                "B_evidence_sentence": b_hint["sentence"],
                "A_candidate_status": a_hint["hint"],
                "B_candidate_status": b_hint["hint"],
                "candidate_reason": (
                    f"关键词重叠={a_hint['overlap']}/{b_hint['overlap']}；"
                    f"来源定位={locator['status']}；仅为候选提示，不是人工判定。"
                ),
                "confirmed_status": "待人工确认",
                "reviewer": "",
            }
        )
    for side, text in (("A", a_text), ("B", b_text)):
        for index, hint in enumerate(factual_hints(text), start=1):
            locator = source_locator(hint["sentence"], case)
            locator_note = (
                ""
                if locator["status"] != "no_direct_match"
                else "未找到直接原文，需人工定位。"
            )
            rows.append(
                {
                    "case_id": case["case_id"],
                    "item_type": "patient_fact_candidate",
                    "item_id": f"{side.lower()}-fact-{index}",
                    "concern_or_claim": "疑似需要核对的个案事实陈述",
                    "source_quote": locator["quote"],
                    "source_message_ids": locator["message_ids"],
                    "A_evidence_sentence": hint["sentence"] if side == "A" else "",
                    "B_evidence_sentence": hint["sentence"] if side == "B" else "",
                    "A_candidate_status": "needs_human_check" if side == "A" else "",
                    "B_candidate_status": "needs_human_check" if side == "B" else "",
                    "candidate_reason": (
                        locator_note
                        + "命中词："
                        + "、".join(hint["matched_terms"])
                        + "；"
                        "需对照原文确认是否改变确定性、否定、角色、时间或实施状态。"
                    ),
                    "confirmed_status": "待人工确认",
                    "reviewer": "",
                }
            )
    return rows


def fallback_concerns(case: dict[str, Any]) -> list[dict[str, Any]]:
    question = case["patient_question"]
    parts = [
        part.strip("，,。；; ")
        for part in re.split(r"[。！？!?；;]", question)
        if part.strip("，,。；; ")
    ]
    if not parts:
        parts = [question]
    return [
        {
            "id": f"fallback-{index}",
            "title": part[:60],
            "question": part,
            "evidence_message_ids": [case["messages"][0]["local_id"]],
        }
        for index, part in enumerate(parts, start=1)
    ]


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def markdown_cell(value: Any) -> str:
    return (
        str(value or "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("|", r"\|")
        .replace("\n", "<br>")
    )


def review_source_audit(
    review: dict[str, Any], allowed_source_ids: set[str]
) -> dict[str, Any]:
    findings = review.get("findings") or []
    structured_ref_count = 0
    findings_without_structured_refs = 0
    for finding in findings:
        refs = finding.get("evidence_refs") or []
        ref_count = len(refs) if isinstance(refs, list) else 0
        structured_ref_count += ref_count
        if ref_count == 0:
            findings_without_structured_refs += 1
    narrative_source_ids = sorted(
        set(re.findall(r"src-\d{3}", json.dumps(findings, ensure_ascii=False)))
    )
    return {
        "finding_count": len(findings),
        "structured_evidence_refs": structured_ref_count,
        "findings_without_structured_refs": findings_without_structured_refs,
        "narrative_source_ids": narrative_source_ids,
        "narrative_source_ids_outside_case": sorted(
            set(narrative_source_ids) - allowed_source_ids
        ),
        "case_version_id_present": bool(review.get("case_version_id")),
        "draft_version_id_present": bool(review.get("draft_version_id")),
    }


def git_value(*args: str) -> str:
    try:
        return subprocess.check_output(
            ["git", *args], cwd=ROOT, text=True, encoding="utf-8", errors="replace"
        ).strip()
    except Exception as exc:
        return f"<unavailable: {exc}>"


def compute_usage_totals(calls: list[dict[str, Any]]) -> tuple[dict[str, int], bool]:
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    usage_seen = False
    for call in calls:
        usage = ((call.get("response") or {}).get("usage") or {})
        if usage:
            usage_seen = True
        for key in usage_total:
            value = usage.get(key)
            if isinstance(value, (int, float)):
                usage_total[key] += int(value)
    return usage_total, usage_seen


def build_source_reference_check(case_results: list[dict[str, Any]]) -> dict[str, Any]:
    source_audits = [
        item["B"]["review_initial"].get("source_reference_audit", {})
        for item in case_results
        if item.get("B", {}).get("review_initial")
    ]
    return {
        "review_findings_total": sum(
            int(item.get("finding_count") or 0) for item in source_audits
        ),
        "structured_evidence_refs_total": sum(
            int(item.get("structured_evidence_refs") or 0) for item in source_audits
        ),
        "findings_without_structured_refs_total": sum(
            int(item.get("findings_without_structured_refs") or 0)
            for item in source_audits
        ),
        "narrative_source_ids_by_case": {
            item["case_id"]: item["B"]["review_initial"]["source_reference_audit"][
                "narrative_source_ids"
            ]
            for item in case_results
            if item.get("B", {}).get("review_initial")
        },
        "narrative_source_ids_outside_case": sorted(
            {
                source_id
                for item in source_audits
                for source_id in item.get("narrative_source_ids_outside_case", [])
            }
        ),
        "review_case_version_ids_present": sum(
            1 for item in source_audits if item.get("case_version_id_present")
        ),
        "review_draft_version_ids_present": sum(
            1 for item in source_audits if item.get("draft_version_id_present")
        ),
        "note": (
            "结构化 evidence_refs 数量来自审阅载荷；为 0 表示模型未产出可定位引用。"
            "叙述中出现的 src-XXX 仅做编号归属检查，编号存在不等于引用语义正确。"
            "版本 ID 存在只说明载荷包含绑定字段。"
        ),
    }


def build_metrics(
    *,
    run_id: str,
    finished_at: str,
    case_results: list[dict[str, Any]],
    selection_rule: dict[str, Any],
    model_provider: str,
    model_name: str,
    cases_requested: int,
    usage_total: dict[str, int],
    usage_seen: bool,
) -> dict[str, Any]:
    all_annotation_rows = [
        row for item in case_results for row in item.get("annotation_rows", [])
    ]
    a_success = sum(
        1 for item in case_results if item["A"].get("status") == "succeeded"
    )
    b_success = sum(
        1
        for item in case_results
        if str(item["B"].get("status", "")).startswith("succeeded")
    )
    a_calls = sum(item["calls"]["A"]["call_count"] for item in case_results)
    b_calls = sum(item["calls"]["B"]["call_count"] for item in case_results)
    a_latency = sum(item["calls"]["A"]["latency_ms"] for item in case_results)
    b_latency = sum(item["calls"]["B"]["latency_ms"] for item in case_results)
    candidate_concern_count = sum(
        1 for row in all_annotation_rows if row["item_type"] == "patient_concern"
    )
    candidate_fact_a = sum(
        1
        for row in all_annotation_rows
        if row["item_type"] == "patient_fact_candidate"
        and row["A_candidate_status"] == "needs_human_check"
    )
    candidate_fact_b = sum(
        1
        for row in all_annotation_rows
        if row["item_type"] == "patient_fact_candidate"
        and row["B_candidate_status"] == "needs_human_check"
    )
    candidate_possible_a = sum(
        1
        for row in all_annotation_rows
        if row["item_type"] == "patient_concern"
        and row["A_candidate_status"] == "possible_coverage"
    )
    candidate_possible_b = sum(
        1
        for row in all_annotation_rows
        if row["item_type"] == "patient_concern"
        and row["B_candidate_status"] == "possible_coverage"
    )
    return {
        "run_id": run_id,
        "generated_at": finished_at,
        "scope": {
            "cases_selected": len(case_results),
            "cases_requested": cases_requested,
            "selection_rule_version": selection_rule["rule_version"],
            "demo_development_case_excluded": DEMO_LUNG_CASE_ID,
            "model_provider": model_provider,
            "model_name": model_name,
        },
        "engineering": {
            "A": {
                "attempted": len(case_results),
                "succeeded": a_success,
                "failed": len(case_results) - a_success,
                "calls": a_calls,
                "latency_ms": a_latency,
            },
            "B": {
                "attempted": len(case_results),
                "succeeded": b_success,
                "failed": len(case_results) - b_success,
                "calls": b_calls,
                "latency_ms": b_latency,
            },
            "total_calls": a_calls + b_calls,
            "total_latency_ms": a_latency + b_latency,
            "usage": usage_total if usage_seen else None,
            "retry_count": 0,
            "note": (
                "调用次数来自实际 HTTP 记录；complete_json 当前每次只发起一次请求，"
                "未发生自动重试。"
            ),
        },
        "content_review": {
            "human_confirmation_status": "pending",
            "confirmed_concern_total": None,
            "confirmed_addressed_A": None,
            "confirmed_partial_A": None,
            "confirmed_not_addressed_A": None,
            "confirmed_addressed_B": None,
            "confirmed_partial_B": None,
            "confirmed_not_addressed_B": None,
            "confirmed_factual_issues_A": None,
            "confirmed_factual_issues_B": None,
            "candidate_only": {
                "concern_total": candidate_concern_count,
                "A_possible_coverage_hints": candidate_possible_a,
                "B_possible_coverage_hints": candidate_possible_b,
                "A_factual_flags": candidate_fact_a,
                "B_factual_flags": candidate_fact_b,
                "note": (
                    "以上为关键词/结构候选提示，不是人工确认的覆盖率或错误数；"
                    "不得作为正式效果数字。"
                ),
            },
        },
        "source_reference_check": build_source_reference_check(case_results),
        "limitations": [
            "单例样本很小，不做显著性检验。",
            "未计算临床准确率、召回率、F1 或效率提升比例。",
            "内容评阅尚未人工确认，相关字段保持 null。",
            "B 的局部修正只自动采用可定位错误子句，整句替换保留人工确认。",
        ],
    }


def build_comparison_rows(case_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in case_results:
        rows.append(
            {
                "case_id": item["case_id"],
                "selection_rank": item["selection_rank"],
                "department": item["department"],
                "A_status": item["A"].get("status"),
                "A_calls": item["calls"]["A"]["call_count"],
                "A_latency_ms": item["calls"]["A"]["latency_ms"],
                "A_output_chars": item["A"].get("structural", {}).get("chars", 0),
                "A_struct_ok": not item["A"].get("structural", {}).get("empty", True),
                "B_status": item["B"].get("status"),
                "B_calls": item["calls"]["B"]["call_count"],
                "B_latency_ms": item["calls"]["B"]["latency_ms"],
                "B_initial_chars": len(item["B"].get("initial_text", "")),
                "B_final_chars": len(item["B"].get("final_text", "")),
                "B_findings": item["B"].get("review_initial", {})
                .get("summary", {})
                .get("finding_count"),
                "B_applied_corrections": item["B"].get("applied_corrections", 0),
                "A_concerns_addressed_human_confirmed": "",
                "B_concerns_addressed_human_confirmed": "",
                "A_patient_fact_issues_human_confirmed": "",
                "B_patient_fact_issues_human_confirmed": "",
                "content_review_status": "待人工确认",
            }
        )
    return rows


def _local_time(value: str) -> str:
    try:
        return datetime.fromisoformat(value).astimezone().isoformat(timespec="seconds")
    except Exception:
        return value


def render_markdown_report(
    *,
    out_dir: Path,
    started_at: str,
    finished_at: str,
    model_name: str,
    model_provider: str,
    case_results: list[dict[str, Any]],
    selection_rule: dict[str, Any],
    metrics: dict[str, Any],
) -> str:
    engineering = metrics["engineering"]
    candidate = metrics["content_review"]["candidate_only"]
    source_reference_check = metrics["source_reference_check"]
    per_case_lines = []
    for item in case_results:
        per_case_lines.append(
            f"| {markdown_cell(item['case_id'])} | "
            f"{markdown_cell(item['department'])} | "
            f"{item['A'].get('status')} | {item['calls']['A']['call_count']} | "
            f"{item['calls']['A']['latency_ms']} | "
            f"{item['B'].get('status')} | {item['calls']['B']['call_count']} | "
            f"{item['calls']['B']['latency_ms']} | "
            f"{item['B'].get('review_initial', {}).get('summary', {}).get('finding_count', '')} |"
        )
    return f"""# MediPeer 真实模型配对测试报告

## 范围

- 测试对象：MediPeer 医知协同当前工程，不是 MediTrace。
- 测试时间：{started_at} 至 {finished_at}（UTC；本地约 {_local_time(started_at)} 至 {_local_time(finished_at)}）
- 模型：{model_name}（{model_provider}）
- 病例：{len(case_results)} 例工程内已脱敏真实咨询，按冻结规则在模型调用前选出。
- 演示开发病例 `{DEMO_LUNG_CASE_ID}` 已明确排除，未计入本轮独立测试病例。
- 未修改产品代码、PPT、演示视频或原始数据文件。

## 病例选择

规则版本：`{selection_rule['rule_version']}`

{chr(10).join('- ' + item for item in selection_rule['conditions'])}

排序：`{selection_rule['ranking']}`。选择结果在 `cases_frozen.json` 中落盘，失败病例未替换。

## 两组条件

- A 直接生成基线：同一模型、同一完整材料范围、同一生成上限，直接要求写接续回复；不运行独立接诊概览、关切识别和审阅修订。
- B MediPeer 完整流程：接诊概览 → 关切识别 → 生成回复 → 审阅 → 仅对可定位错误子句自动采用局部修正 → 需要时复审。
- A、B 使用相同模型和相同材料文本；温度配置未设置，seed 未使用。
- B 的自动采用策略只处理 `replace_clause` 且定位为唯一完整子句的确定性、否定、角色、时间或实施状态问题；整句替换不做自动采用，保留人工确认。

## 实际运行

| 病例 | 科室/标签 | A状态 | A调用 | A耗时ms | B状态 | B调用 | B耗时ms | B初审提示数 |
|---|---|---|---|---:|---:|---|---:|---:|---:|
{chr(10).join(per_case_lines)}

汇总：A 成功 {engineering['A']['succeeded']}/{len(case_results)}，B 成功 {engineering['B']['succeeded']}/{len(case_results)}；A 调用 {engineering['A']['calls']} 次、总耗时 {engineering['A']['latency_ms']} ms；B 调用 {engineering['B']['calls']} 次、总耗时 {engineering['B']['latency_ms']} ms。未发生自动重试。

Token 用量：{json.dumps(engineering['usage'], ensure_ascii=False)}。

## 程序检查

- 输出非空、长度下限、JSON 残留、固定提示词泄漏词和未在材料中出现的数字均由程序标记。
- B 的审阅载荷共 {source_reference_check['review_findings_total']} 条 findings，结构化 `evidence_refs` 共 {source_reference_check['structured_evidence_refs_total']} 条；{source_reference_check['findings_without_structured_refs_total']} 条 findings 未产出可定位引用。
- 审阅文本中叙述性出现的 `src-XXX` 已按病例材料编号检查，越界编号 {len(source_reference_check['narrative_source_ids_outside_case'])} 个；编号存在不等于引用语义正确。
- {source_reference_check['review_case_version_ids_present']}/{len(case_results)} 个审阅载荷包含病例版本 ID，{source_reference_check['review_draft_version_ids_present']}/{len(case_results)} 个包含草稿版本 ID；这只证明绑定字段存在，不等于医学语义已核验。
- 内容质量评阅尚未人工确认，`metrics.json` 中的内容指标保持 `null`；`review_annotations.csv` 中的状态是候选提示或“待人工确认”，不能当作正式效果数字。

## 内容评阅状态

候选关切 {candidate['concern_total']} 条，A 关键词覆盖提示 {candidate['A_possible_coverage_hints']} 条，B 关键词覆盖提示 {candidate['B_possible_coverage_hints']} 条；A 事实核对候选 {candidate['A_factual_flags']} 条，B 事实核对候选 {candidate['B_factual_flags']} 条。以上均未人工确认。

## 待人工立即核对

请优先打开 `review_annotations.csv` 中 `confirmed_status=待人工确认` 的行，重点核对：

1. B 是否把历史医生推测写成已核实检查事实。
2. B 是否把“未提供病理/检查结果”写成“患者没有做”。
3. A、B 是否把建议检查写成已经完成，或把家属转述写成报告原文。

## 限制

- 样本很小，只报告原始数量，不做显著性检验。
- 不使用临床准确率、临床验证、召回率、F1 或效率提升比例等表述。
- 内容评阅未完成前，不生成质量提升结论。
- 如果 B 出现退化，结果按实际保留，不替换病例或重跑择优。

## 复现

```powershell
python -X utf8 scripts/run_defense_eval.py --cases 3
```

产物目录：`{out_dir}`
"""


def render_oral_results(model_name: str, metrics: dict[str, Any]) -> str:
    engineering = metrics["engineering"]
    return (
        f"本次在 MediPeer 当前真实模型 {model_name} 上，"
        f"完成 {metrics['scope']['cases_selected']} 例脱敏真实咨询的 A/B 配对运行。"
        f"A 直接生成成功 {engineering['A']['succeeded']} 例，"
        f"共 {engineering['A']['calls']} 次调用、总耗时 {engineering['A']['latency_ms']} 毫秒；"
        f"B 走接诊概览、关切识别、生成、审阅和局部修正，"
        f"成功 {engineering['B']['succeeded']} 例，"
        f"共 {engineering['B']['calls']} 次调用、总耗时 {engineering['B']['latency_ms']} 毫秒。"
        "内容质量评阅尚待人工确认，因此这里不报告效果提升数字。"
    )


def write_derived_artifacts(
    *,
    out_dir: Path,
    run_id: str,
    started_at: str,
    finished_at: str,
    case_results: list[dict[str, Any]],
    selection_rule: dict[str, Any],
    model_provider: str,
    model_name: str,
    cases_requested: int,
    calls: list[dict[str, Any]],
) -> dict[str, Any]:
    usage_total, usage_seen = compute_usage_totals(calls)
    metrics = build_metrics(
        run_id=run_id,
        finished_at=finished_at,
        case_results=case_results,
        selection_rule=selection_rule,
        model_provider=model_provider,
        model_name=model_name,
        cases_requested=cases_requested,
        usage_total=usage_total,
        usage_seen=usage_seen,
    )
    write_json(out_dir / "metrics.json", metrics)

    comparison_rows = build_comparison_rows(case_results)
    write_csv(
        out_dir / "case_comparison.csv",
        comparison_rows,
        list(comparison_rows[0].keys()),
    )
    all_annotation_rows = [
        row for item in case_results for row in item.get("annotation_rows", [])
    ]
    write_csv(
        out_dir / "review_annotations.csv",
        all_annotation_rows,
        list(all_annotation_rows[0].keys()) if all_annotation_rows else [],
    )

    write_text(
        out_dir / "test_report.md",
        render_markdown_report(
            out_dir=out_dir,
            started_at=started_at,
            finished_at=finished_at,
            model_name=model_name,
            model_provider=model_provider,
            case_results=case_results,
            selection_rule=selection_rule,
            metrics=metrics,
        ),
    )
    write_text(out_dir / "oral_results.txt", render_oral_results(model_name, metrics))
    return metrics


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=int, default=3)
    parser.add_argument("--out-root", default=str(ROOT / "outputs"))
    parser.add_argument("--run-id", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    run_id = args.run_id or (
        "defense_eval_"
        + datetime.now().strftime("%Y%m%d_%H%M%S")
        + "_"
        + uuid.uuid4().hex[:6]
    )
    out_dir = Path(args.out_root) / run_id
    if out_dir.exists():
        raise SystemExit(f"refusing to overwrite existing run: {out_dir}")
    out_dir.mkdir(parents=True)
    STATE["out_dir"] = out_dir
    STATE["calls_dir"] = out_dir / "calls"
    STATE["calls_dir"].mkdir(parents=True, exist_ok=True)

    started_at = utc_now()
    frozen, selection_rule = load_frozen_cases(args.cases)
    if not frozen:
        raise SystemExit("no eligible cases")
    write_json(out_dir / "cases_frozen.json", {"rule": selection_rule, "cases": frozen})
    log(f"frozen {len(frozen)} cases: {[item['case_id'] for item in frozen]}")
    if args.dry_run:
        print(json.dumps(selection_rule, ensure_ascii=False, indent=2))
        return 0

    db_path = out_dir / "eval.db"
    os.environ["MEDIPEEPER_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

    from backend.app.core.config import get_settings
    from backend.app.db import models
    from backend.app.db.migrations import ensure_compat_columns
    from backend.app.db.session import Base, SessionLocal, configure_database, get_engine
    from backend.app.services import workbench_service
    from backend.app.services.auth_service import ensure_seed_users
    from backend.app.services.intake_service import get_or_create_overview
    from backend.app.services.llm_client import complete_json

    from sqlalchemy import select

    settings = get_settings()
    if settings.resolved_llm_provider != "openai_compatible":
        raise SystemExit("real model provider is not configured")
    install_http_recorder()

    configure_database(os.environ["MEDIPEEPER_DATABASE_URL"])
    Base.metadata.create_all(bind=get_engine())
    ensure_compat_columns(get_engine())
    with SessionLocal() as db:
        ensure_seed_users(db)
        user = db.scalar(select(models.User).where(models.User.username == "demo"))
        if user is None:
            raise SystemExit("demo user was not created")

    model_config = {
        "provider": settings.resolved_llm_provider,
        "model": settings.resolved_llm_model,
        "base_url": settings.resolved_llm_base_url,
        "timeout_seconds": settings.llm_timeout_seconds,
        "temperature": settings.llm_temperature,
        "max_tokens_setting": settings.llm_max_tokens,
        "max_tokens_generation": 2600,
        "max_tokens_intake": 2200,
        "max_tokens_review": 1800,
        "seed": None,
        "retry_setting": settings.llm_max_retries,
        "retry_behavior": "no automatic retry in complete_json; each call is one HTTP attempt",
    }

    case_results: list[dict[str, Any]] = []
    for frozen_case in frozen:
        case_id = frozen_case["case_id"]
        case_dir = out_dir / "cases" / safe_name(case_id)
        case_dir.mkdir(parents=True, exist_ok=True)
        write_json(case_dir / "input.json", frozen_case)
        log(f"case {case_id}: start")

        result: dict[str, Any] = {
            "case_id": case_id,
            "selection_rank": frozen_case["selection_rank"],
            "rank_hash": frozen_case["rank_hash"],
            "department": frozen_case["department"],
            "status": "running",
            "A": {},
            "B": {},
            "concerns": [],
            "annotation_rows": [],
        }

        A_dir = case_dir / "A"
        system_prompt, user_prompt = build_baseline_prompt(frozen_case)
        write_json(
            A_dir / "prompt.json",
            {
                "system": system_prompt,
                "user": user_prompt,
                "prompt_sha256": sha256_text(system_prompt + "\n\n" + user_prompt),
            },
        )
        A_text = ""
        try:
            with call_context(case_id, "A_baseline"):
                a_result = complete_json(
                    system_prompt, user_prompt, settings, max_tokens=2600
                )
            A_text = extract_draft_text(a_result)
            A_ok = (
                a_result.get("status") == "ok"
                and len(A_text) >= 40
                and not structural_check(A_text, frozen_case, is_baseline=True)["empty"]
            )
            result["A"] = {
                "status": "succeeded" if A_ok else "failed",
                "model_name": a_result.get("model_name"),
                "latency_ms": a_result.get("latency_ms"),
                "error": a_result.get("error"),
                "error_class": a_result.get("error_class"),
                "text": A_text,
                "text_sha256": sha256_text(A_text) if A_text else "",
                "structural": structural_check(
                    A_text, frozen_case, is_baseline=True
                ),
            }
        except Exception as exc:
            result["A"] = {
                "status": "failed",
                "error_class": exc.__class__.__name__,
                "error": str(exc),
                "text": A_text,
                "traceback": traceback.format_exc(),
            }
        write_json(A_dir / "result.json", result["A"])
        write_text(A_dir / "output.txt", A_text)
        log(f"case {case_id}: A {result['A'].get('status')}")

        b_case = None
        b_intake = None
        b_generation = None
        b_review = None
        b_review_after = None
        b_corrections: list[dict[str, Any]] = []
        b_initial_text = ""
        b_final_text = ""
        b_error: str | None = None
        b_error_class: str | None = None
        try:
            with SessionLocal() as db:
                b_case = create_eval_case(db, models, user, frozen_case)
                case_version_id = b_case.current_version_id
                result["B"]["case_row_id"] = b_case.id
                result["B"]["case_version_id"] = case_version_id

                with call_context(case_id, "B_intake"):
                    b_intake = get_or_create_overview(
                        db, b_case, user, refresh=True
                    )
                write_json(
                    case_dir / "B" / "intake.json", b_intake.model_dump()
                )
                result["B"]["intake"] = {
                    "status": b_intake.status,
                    "source_mode": b_intake.source_mode,
                    "model_name": b_intake.model_name,
                    "elapsed_ms": b_intake.elapsed_ms,
                    "error": b_intake.error,
                    "concern_count": len(b_intake.concerns),
                }
                if b_intake.status != "succeeded" or b_intake.source_mode != "model":
                    raise RuntimeError(
                        f"intake not model-backed: {b_intake.status}/{b_intake.source_mode}"
                    )
                concerns = [item.model_dump() for item in b_intake.concerns]
                result["concerns"] = concerns
                write_json(case_dir / "B" / "concerns.json", concerns)

                with call_context(case_id, "B_generate"):
                    b_generation = workbench_service.generate_draft(
                        db,
                        b_case,
                        user,
                        {
                            "case_version_id": case_version_id,
                            "selected_concern_ids": [
                                item["id"] for item in concerns
                            ],
                            "replace_existing": False,
                        },
                    )
                b_initial_text = b_generation.draft.current_text
                write_json(
                    case_dir / "B" / "draft_initial.json",
                    b_generation.model_dump(),
                )
                write_text(case_dir / "B" / "draft_initial.txt", b_initial_text)
                result["B"]["generation"] = {
                    "status": b_generation.status,
                    "source_mode": b_generation.source_mode,
                    "model_name": b_generation.model_name,
                    "elapsed_ms": b_generation.elapsed_ms,
                    "selected_concern_ids": b_generation.selected_concern_ids,
                    "draft_chars": len(b_initial_text),
                    "draft_sha256": sha256_text(b_initial_text),
                }

                with call_context(case_id, "B_review_initial"):
                    b_review = workbench_service.review_draft(
                        db, b_case, user, {"case_version_id": case_version_id}
                    )
                review_payload = b_review.model_dump()
                write_json(case_dir / "B" / "review_initial.json", review_payload)
                source_audit = review_source_audit(
                    review_payload,
                    {
                        str(message.get("local_id") or "")
                        for message in frozen_case["messages"]
                    },
                )
                result["B"]["review_initial"] = {
                    "review_id": b_review.review_id,
                    "source_mode": b_review.source_mode,
                    "model_name": b_review.model_name,
                    "summary": b_review.summary,
                    "finding_count": len(b_review.findings),
                    "findings": review_payload.get("findings") or [],
                    "source_reference_audit": source_audit,
                }

                for finding in b_review.findings:
                    locator = finding.locator or {}
                    safe_clause = (
                        bool(finding.candidate_text)
                        and finding.candidate_edit_type == "replace_clause"
                        and locator.get("strategy") == "replace_bad_text"
                        and finding.problem_type
                        in {
                            "certainty_upgrade",
                            "certainty_change",
                            "negation_change",
                            "recommendation_as_completed",
                            "role_attribution",
                            "time_attribution",
                        }
                    )
                    if not safe_clause:
                        b_corrections.append(
                            {
                                "finding_id": finding.id,
                                "problem_type": finding.problem_type,
                                "decision": "not_auto_applied",
                                "reason": (
                                    "不是可定位错误子句，或修改类型不属于自动采用策略；"
                                    "保留为人工核对项。"
                                ),
                            }
                        )
                        continue
                    draft_row = db.scalar(
                        select(models.Draft).where(models.Draft.case_id == b_case.id)
                    )
                    correction = workbench_service.apply_correction(
                        db,
                        b_case,
                        user,
                        {
                            "finding_id": finding.id,
                            "expected_draft_hash": draft_row.current_hash,
                            "expected_sentence": finding.draft_sentence_text,
                            "candidate_text": finding.candidate_text,
                            "note": "评测自动采用：仅限可定位错误子句，未经人工确认",
                        },
                    )
                    payload = correction.model_dump()
                    payload["decision"] = (
                        "applied" if correction.changed else "manual_required"
                    )
                    payload["problem_type"] = finding.problem_type
                    b_corrections.append(payload)

                write_json(case_dir / "B" / "corrections.json", b_corrections)
                changed_count = sum(
                    1 for item in b_corrections if item.get("decision") == "applied"
                )
                if changed_count:
                    with call_context(case_id, "B_review_after"):
                        b_review_after = workbench_service.review_draft(
                            db, b_case, user, {"case_version_id": case_version_id}
                        )
                    write_json(
                        case_dir / "B" / "review_after.json",
                        b_review_after.model_dump(),
                    )
                else:
                    write_json(
                        case_dir / "B" / "review_after.json",
                        {
                            "status": "skipped",
                            "reason": "no auto-applied corrections",
                        },
                    )

                draft_row = db.scalar(
                    select(models.Draft).where(models.Draft.case_id == b_case.id)
                )
                b_final_text = draft_row.current_text
                write_text(case_dir / "B" / "draft_final.txt", b_final_text)
                write_json(
                    case_dir / "B" / "draft_final.json",
                    {
                        "text": b_final_text,
                        "text_sha256": sha256_text(b_final_text),
                        "chars": len(b_final_text),
                        "applied_corrections": changed_count,
                    },
                )
                diff_text = "".join(
                    difflib.unified_diff(
                        b_initial_text.splitlines(keepends=True),
                        b_final_text.splitlines(keepends=True),
                        fromfile="B_initial",
                        tofile="B_final",
                    )
                )
                write_text(case_dir / "B" / "diff_initial_to_final.diff", diff_text)

                review_mode = b_review.source_mode
                if review_mode == "hybrid" and changed_count == 0:
                    b_status = "succeeded"
                elif review_mode == "hybrid":
                    b_status = "succeeded_with_local_corrections"
                else:
                    b_status = "succeeded_review_rule_only"
                result["B"].update(
                    {
                        "status": b_status,
                        "initial_text": b_initial_text,
                        "initial_text_sha256": sha256_text(b_initial_text),
                        "final_text": b_final_text,
                        "final_text_sha256": sha256_text(b_final_text),
                        "applied_corrections": changed_count,
                        "structural": structural_check(
                            b_final_text, frozen_case, is_baseline=False
                        ),
                    }
                )
        except Exception as exc:
            b_error = str(exc)
            b_error_class = exc.__class__.__name__
            result["B"].update(
                {
                    "status": "failed",
                    "error_class": b_error_class,
                    "error": b_error,
                    "traceback": traceback.format_exc(),
                    "initial_text": b_initial_text,
                    "final_text": b_final_text,
                }
            )
            write_json(
                case_dir / "B" / "failure.json",
                {
                    "error_class": b_error_class,
                    "error": b_error,
                    "traceback": traceback.format_exc(),
                },
            )
            log(f"case {case_id}: B failed: {b_error_class}: {b_error}")
        finally:
            try:
                with SessionLocal() as db:
                    pass
            except Exception:
                pass

        if not b_initial_text and result["B"].get("status") == "failed":
            b_initial_text = ""
        if not b_final_text:
            b_final_text = b_initial_text

        concerns_for_review = result.get("concerns") or fallback_concerns(frozen_case)
        annotation_rows = build_annotation_rows(
            frozen_case,
            concerns_for_review,
            result["A"].get("text", ""),
            b_final_text,
        )
        result["annotation_rows"] = annotation_rows
        result["status"] = (
            "completed"
            if result["A"].get("status") == "succeeded"
            and result["B"].get("status", "").startswith("succeeded")
            else "partial_or_failed"
        )

        summary = {
            "A": call_summary(case_id + ":A"),
            "B": call_summary(case_id + ":B"),
        }
        # call_summary filters exact case_id; the calls use the bare case id.
        summary = {
            "A": {
                "call_count": sum(
                    1
                    for item in STATE["calls"]
                    if item.get("case_id") == case_id
                    and item.get("label") == "A_baseline"
                ),
                "latency_ms": sum(
                    int(item.get("latency_ms") or 0)
                    for item in STATE["calls"]
                    if item.get("case_id") == case_id
                    and item.get("label") == "A_baseline"
                ),
            },
            "B": {
                "call_count": sum(
                    1
                    for item in STATE["calls"]
                    if item.get("case_id") == case_id
                    and str(item.get("label", "")).startswith("B_")
                ),
                "latency_ms": sum(
                    int(item.get("latency_ms") or 0)
                    for item in STATE["calls"]
                    if item.get("case_id") == case_id
                    and str(item.get("label", "")).startswith("B_")
                ),
            },
        }
        result["calls"] = summary
        case_results.append(result)
        write_json(case_dir / "case_result.json", result)
        log(
            f"case {case_id}: finished A={result['A'].get('status')} "
            f"B={result['B'].get('status')} calls="
            f"{summary['A']['call_count']}+{summary['B']['call_count']}"
        )

    finished_at = utc_now()
    metrics = write_derived_artifacts(
        out_dir=out_dir,
        run_id=run_id,
        started_at=started_at,
        finished_at=finished_at,
        case_results=case_results,
        selection_rule=selection_rule,
        model_provider=settings.resolved_llm_provider,
        model_name=settings.resolved_llm_model,
        cases_requested=args.cases,
        calls=STATE["calls"],
    )

    manifest = {
        "run_id": run_id,
        "started_at": started_at,
        "finished_at": finished_at,
        "command": " ".join([sys.executable, *sys.argv]),
        "git": {
            "branch": git_value("rev-parse", "--abbrev-ref", "HEAD"),
            "commit": git_value("rev-parse", "HEAD"),
            "status_porcelain": git_value("status", "--porcelain"),
        },
        "runtime": {
            "python": sys.version,
            "platform": sys.platform,
        },
        "model_config": model_config,
        "selection_rule": selection_rule,
        "cases": [
            {
                "case_id": item["case_id"],
                "selection_rank": item["selection_rank"],
                "rank_hash": item["rank_hash"],
                "messages_sha256": item["messages_sha256"],
                "message_count": item["message_count"],
                "doctor_count": item["doctor_count"],
                "total_chars": item["total_chars"],
            }
            for item in frozen
        ],
        "source_file_sha256": {
            str(T4_MESSAGES.relative_to(ROOT)): sha256_file(T4_MESSAGES),
            str(T5_INDEX.relative_to(ROOT)): sha256_file(T5_INDEX),
            "backend/app/services/intake_service.py": sha256_file(
                ROOT / "backend/app/services/intake_service.py"
            ),
            "backend/app/services/workbench_service.py": sha256_file(
                ROOT / "backend/app/services/workbench_service.py"
            ),
            "backend/app/services/llm_client.py": sha256_file(
                ROOT / "backend/app/services/llm_client.py"
            ),
            "backend/app/demo/templates.py": sha256_file(
                ROOT / "backend/app/demo/templates.py"
            ),
        },
        "prompt_versions": {
            "patient_reply": getattr(
                workbench_service, "PROMPT_VERSION_PATIENT_REPLY", None
            ),
            "review": "workbench_review:v1",
            "intake": "inline intake prompt in intake_service.py",
            "baseline": "defense_eval_baseline_v1",
        },
        "prompt_hashes": [
            {
                "case_id": call.get("case_id"),
                "label": call.get("label"),
                "prompt_sha256": call.get("prompt_sha256"),
            }
            for call in STATE["calls"]
        ],
        "credentials_logged": False,
        "authorization_header_logged": False,
        "artifacts": {
            "report": "test_report.md",
            "metrics": "metrics.json",
            "comparison": "case_comparison.csv",
            "annotations": "review_annotations.csv",
            "cases": "cases/",
            "calls": "calls/",
        },
    }
    write_json(out_dir / "run_manifest.json", manifest)

    log("run complete")
    engineering = metrics["engineering"]
    print(
        json.dumps(
            {
                "run_id": run_id,
                "out_dir": str(out_dir),
                "A": {
                    "succeeded": engineering["A"]["succeeded"],
                    "calls": engineering["A"]["calls"],
                    "latency_ms": engineering["A"]["latency_ms"],
                },
                "B": {
                    "succeeded": engineering["B"]["succeeded"],
                    "calls": engineering["B"]["calls"],
                    "latency_ms": engineering["B"]["latency_ms"],
                },
                "content_review": "pending_human_confirmation",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
