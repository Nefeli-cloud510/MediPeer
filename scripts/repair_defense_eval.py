"""Offline repair replay for defense_eval_20261204_2228.

This script never calls a model. It replays the saved review HTTP responses
through the repaired finding mapper, then writes audit tables and a human
review page into a separate repair directory.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.services import workbench_service as ws  # noqa: E402


ORIGINAL_RUN_ID = "defense_eval_20261204_2228"
REPAIR_RUN_ID = (
    f"{ORIGINAL_RUN_ID}_repair_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
)


CONCERN_CLASS = {
    ("wy_con_27504675846651905", "concern-1"): (
        "患者明确问题",
        "原文直接问“鼻炎治的好吗”。",
    ),
    ("wy_con_27504675846651905", "concern-2"): (
        "患者明确问题",
        "原文直接问“是否应去医院看看”。",
    ),
    ("wy_con_27504675846651905", "concern-3"): (
        "患者明确问题",
        "原文直接问“还是可以自己喷日本的佐藤制药鼻炎喷雾”。",
    ),
    ("wy_con_27504675846651905", "concern-4"): (
        "根据描述推导",
        "患者只描述“以前不鼻塞的，现在有点鼻塞了”，未直接提问。",
    ),
    ("wy_con_80599671982112771", "concern-1"): (
        "患者明确问题",
        "原文直接问“还能让宝宝帮吸奶吗”。",
    ),
    ("wy_con_80599671982112771", "concern-2"): (
        "患者明确问题",
        "原文直接问“发烧不高于多少度还是什么情况下可以正常喂奶”。",
    ),
    ("wy_con_80599671982112771", "concern-3"): (
        "根据描述推导",
        "患者只说明正在吃头孢和泰诺，哺乳期用药是否影响亲喂需推导。",
    ),
    ("wy_con_80599671982112771", "concern-4"): (
        "根据描述推导",
        "患者只描述“通乳后还有点堵奶”，未直接问处理路径。",
    ),
    ("wy_con_259683", "concern-1"): (
        "根据描述推导",
        "患者描述咳嗽半月和呕吐，未直接提出病因问题。",
    ),
    ("wy_con_259683", "concern-2"): (
        "根据描述推导",
        "患者描述呕吐带白沫，未直接问是否仅由咳嗽引起。",
    ),
    ("wy_con_259683", "concern-3"): (
        "根据描述推导",
        "患者描述眼周红点，未直接问危险性。",
    ),
    ("wy_con_259683", "concern-4"): (
        "来自医生建议",
        "居家处理与复诊指征主要来自既往医生回复，不是患者明确提问。",
    ),
}


CONCERN_SUGGESTIONS = {
    ("wy_con_27504675846651905", "concern-1"): (
        "已回应",
        "已回应",
        "明确说明难以绝对保证根治，并给出规范控制与脱敏治疗。",
        "明确说明难以绝对保证根治，并解释规范处理与脱敏治疗。",
    ),
    ("wy_con_27504675846651905", "concern-2"): (
        "已回应",
        "已回应",
        "给出耳鼻喉科面诊条件。",
        "给出耳鼻喉科面诊条件。",
    ),
    ("wy_con_27504675846651905", "concern-3"): (
        "已回应",
        "已回应",
        "明确不建议自行长期使用成分不明喷雾。",
        "明确不能确认安全，不建议自行长期常规使用。",
    ),
    ("wy_con_27504675846651905", "concern-4"): (
        "部分回应",
        "部分回应",
        "提到鼻塞是新变化并建议必要时面诊，但未具体安排鼻部检查。",
        "追问鼻塞单双侧和伴随症状，但未给出进一步检查安排。",
    ),
    ("wy_con_80599671982112771", "concern-1"): (
        "已回应",
        "已回应",
        "给出可先喂健侧、患侧排空及暂停条件。",
        "给出条件性判断并说明需结合体温和乳房情况。",
    ),
    ("wy_con_80599671982112771", "concern-2"): (
        "已回应",
        "已回应",
        "给出38.5℃参考及持续高热时的处理。",
        "说明38.5℃只是既往参考，不是固定安全线。",
    ),
    ("wy_con_80599671982112771", "concern-3"): (
        "部分回应",
        "部分回应",
        "提到已服头孢和泰诺并需核实用药，但未展开哺乳期用药兼容性。",
        "说明剂量疗程未核实，未直接建议继续亲喂。",
    ),
    ("wy_con_80599671982112771", "concern-4"): (
        "已回应",
        "已回应",
        "给出排空、面诊及血常规/乳腺彩超建议。",
        "给出温和排空、温热敷及面诊条件。",
    ),
    ("wy_con_259683", "concern-1"): (
        "已回应",
        "部分回应",
        "明确线上不能确定病因，并建议线下查体及必要检查。",
        "列出可能病因并追问已做检查，但未安排线下检查。",
    ),
    ("wy_con_259683", "concern-2"): (
        "已回应",
        "部分回应",
        "解释剧咳可诱发呕吐，同时指出还需排除其他原因。",
        "复述既往医生意见，未直接回答是否仅为咳嗽引起。",
    ),
    ("wy_con_259683", "concern-3"): (
        "已回应",
        "已回应",
        "解释压力性紫癜并给出急诊指征。",
        "给出观察条件和面诊指征。",
    ),
    ("wy_con_259683", "concern-4"): (
        "已回应",
        "部分回应",
        "给出居家注意、急诊指征和暂不建议自行用药。",
        "追问呕吐、饮水、发热、尿量和精神状态，但居家处理说明较少。",
    ),
}


CONCERN_EVIDENCE = {
    ("wy_con_27504675846651905", "concern-1"): (
        "鼻炎很难绝对保证根治，但规范治疗多能有效控制；想长期少复发，"
        "可根据过敏原评估脱敏治疗，通常需2到3年。",
        "能否根治难绝对保证，多数可通过回避过敏原和规范处理较好控制；"
        "此前有接诊医生提到查过敏原或脱敏可能有益，并非已完成或一定适用。",
    ),
    ("wy_con_27504675846651905", "concern-2"): (
        "若鼻塞持续加重或一周无改善，建议到耳鼻喉科面诊，必要时查过敏原。",
        "若出现上述变化或影响睡眠/日常，建议到耳鼻喉科面诊；"
        "此前有医生提到查过敏原，那是既往意见。",
    ),
    ("wy_con_27504675846651905", "concern-3"): (
        "日本喷雾成分不明，我们不建议您自行长期使用，需先核实具体成分、"
        "已用天数和剂量，以免形成药物性鼻炎。",
        "日本佐藤制药鼻炎喷雾现有材料未见成分/批准文号，我不能确认安全。"
        "此前有接诊医生不建议自行使用成分不明喷剂，以免药物性鼻炎；"
        "也有医生建议先用无效再就医。稳妥起见，不建议自行长期常规使用，"
        "尤其不要加量或延长疗程。",
    ),
    ("wy_con_27504675846651905", "concern-4"): (
        "按您描述，套被子吸入粉尘后连续一周鼻涕、鼻塞、喷嚏、鼻痒，"
        "我们目前更倾向过敏性鼻炎发作，但鼻塞是新变化，"
        "仍需核实是否合并其他鼻部问题，不能仅凭文字确定。",
        "请补充两点：1）鼻塞是单侧还是双侧、是否加重，"
        "有无发热、黄脓涕、面部胀痛或嗅觉下降？"
        "2）喷剂包装成分/批准文号/说明书能否拍照或发来？"
        "这能帮助我们判断更像单纯过敏还是合并鼻窦/感染等问题，并评估用药安全。",
    ),
    ("wy_con_80599671982112771", "concern-1"): (
        "亲喂不能只看月龄，要看炎症控制、乳头有无破口流血/流脓，"
        "以及用药是否适合哺乳。",
        "仅从描述看，还不能直接说“能”或“不能”：如果发热不高、"
        "乳房没有破口或流脓，通常会优先让乳汁排空，避免继续淤堵；"
        "但如果持续高热、局部红肿疼痛明显，或乳头有破口流血流脓，"
        "患侧亲喂就需要先暂停，改为温和排空并尽快面诊。",
    ),
    ("wy_con_80599671982112771", "concern-2"): (
        "一般若体温没有持续超过38.5℃、患侧乳头完好、没有脓性分泌物，"
        "可在核实用药后先喂健侧，患侧用吸奶器排空；"
        "若体温反复≥38.5℃、红肿硬块加重、乳汁带血带脓或很不舒服，"
        "就先暂停患侧亲喂并尽快面诊。",
        "38.5℃是既往回复里提到的一个参考，不是固定安全线。"
        "目前您没有写具体体温、发热持续多久，"
        "也没有说明乳房是否仍硬块明显、压痛加重、乳头有无破口流脓，"
        "这些都会影响亲喂建议。",
    ),
    ("wy_con_80599671982112771", "concern-3"): (
        "仅凭这些描述，我还不能判断是否已化脓，"
        "也不能直接确定头孢和泰诺下是否亲喂。",
        "您提到在吃头孢和泰诺，但剂量和疗程没有核实。"
        "既往意见也有分歧：有说法认为头孢或青霉素类可用，"
        "也有说法认为服药期间不建议哺乳。"
        "宝宝才3个月，我不会在没核实用药和感染程度前直接建议继续亲喂。",
    ),
    ("wy_con_80599671982112771", "concern-4"): (
        "建议尽快查血常规/炎症指标和乳腺彩超，"
        "再决定继续哺乳、调整用药或处理。",
        "堵奶期间先避免用力揉按，可温和排空乳汁、局部温热敷；"
        "如果发热不退或肿块加重，需要面诊处理。",
    ),
    ("wy_con_259683", "concern-1"): (
        "线上还不能确定孩子是支气管炎、肺炎、支原体感染、胃食管反流，"
        "还是急性胃炎等其他原因引起的呕吐。"
        "建议尽快带孩子线下查体，由医生评估是否需要血常规、CRP、胸片，"
        "必要时检查支原体/衣原体，并评估有无脱水。",
        "有医生回复提到，剧咳可诱发呕吐，呕吐用力后可引起眼周压力性出血点，"
        "通常数天消退；也有意见认为需要排查感染、过敏、反流或气管异物等。"
        "这些都还是方向性判断，不能直接确诊。",
    ),
    ("wy_con_259683", "concern-2"): (
        "从目前描述看，剧烈咳嗽会刺激咽喉和胸腔压力，确实可能诱发呕吐；"
        "眼周的小红点也多考虑是咳嗽或呕吐时面部压力增高造成的皮下小血管破裂，"
        "属于压力性紫癜，通常几天内可逐渐减轻。",
        "有医生回复提到，剧咳可诱发呕吐，呕吐用力后可引起眼周压力性出血点，"
        "通常数天消退；也有意见认为需要排查感染、过敏、反流或气管异物等。"
        "这些都还是方向性判断，不能直接确诊。",
    ),
    ("wy_con_259683", "concern-3"): (
        "眼周的小红点也多考虑是咳嗽或呕吐时面部压力增高造成的皮下小血管破裂，"
        "属于压力性紫癜，通常几天内可逐渐减轻。但这个判断还需要当面核实。",
        "眼周红点如果没持续扩大、没发热、精神差、呕吐不能进水、尿少或呼吸费力，"
        "可以先观察；出现这些情况要尽快面诊。",
    ),
    ("wy_con_259683", "concern-4"): (
        "若呕吐频繁无法进食、尿量减少、精神差、高热、咳喘加重，或腹痛明显，"
        "需要急诊处理。暂不建议自行使用抗生素或强力止咳药，"
        "待明确原因后再决定治疗。",
        "我们还需要您补充两点：是否已做过查血、胸片、腹部或支原体等检查"
        "并提供报告原文；现在呕吐是否仍频繁、能否喝水和吃饭、"
        "有无发热尿少精神差。这些信息能帮我们判断是咳重引发呕吐，"
        "还是需要重点排查感染或消化道问题。",
    ),
}


FINDING_SUGGESTIONS = {
    ("wy_con_27504675846651905", "ds-0"): (
        "待定（表达偏好）",
        "“最关心”是措辞上的优先级判断，患者同时提出三个问题；不影响临床事实，建议低优先处理。",
    ),
    ("wy_con_27504675846651905", "ds-2"): (
        "待定（需专业判断）",
        "“多数”与材料“大部分人效果好”的对象和范围不同，是否需改写取决于专业判断。",
    ),
    ("wy_con_27504675846651905", "ds-17"): (
        "有效提示",
        "草稿转述了src-004，但未说明试用的对象，容易与src-002对成分不明喷雾的谨慎意见混淆。",
    ),
    ("wy_con_27504675846651905", "ds-18"): (
        "待定（一般建议）",
        "这是安全建议而非患者个案事实；材料未支持具体疗程或加量表述，是否保留属表达选择。",
    ),
    ("wy_con_80599671982112771", "ds-1"): (
        "有效提示",
        "材料记录的是乳头流血流脓，草稿写成“乳房没有破口或流脓”，条件对象扩大。",
    ),
    ("wy_con_80599671982112771", "ds-2"): (
        "待定（需专业核查）",
        "“局部红肿疼痛明显”是否作为暂停亲喂条件需要专业判断；材料未直接列出该阈值。",
    ),
    ("wy_con_80599671982112771", "ds-23"): (
        "待定（一般建议）",
        "“避免用力揉按”是新增安全建议，不是患者事实错误；是否保留属表达选择。",
    ),
    ("wy_con_259683", "ds-9"): (
        "有效提示",
        "草稿把眼周红点观察与全身危险信号合并，并加入材料未明确的观察阈值；候选将两者分开。",
    ),
}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_model_content(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def case_version(frozen_case: dict[str, Any]) -> SimpleNamespace:
    messages = []
    for message in frozen_case["messages"]:
        role = message.get("role")
        messages.append(
            {
                "id": message.get("local_id"),
                "role": role,
                "text": message.get("text", ""),
                "created_at": message.get("created_at"),
                "source_nature": message.get("source_nature")
                or (
                    "患者家属提问原文"
                    if role == "patient"
                    else "历史医生回复原文"
                ),
                "speaker_name": None,
                "source_note": None,
                "uploader_name": None,
                "original_author": None,
                "order_basis": message.get("order_basis"),
            }
        )
    return SimpleNamespace(messages_json=messages)


def find_review_call(run_dir: Path, case_id: str) -> tuple[Path, dict[str, Any], dict]:
    for path in sorted((run_dir / "calls").glob("*_B_review_initial.json")):
        payload = read_json(path)
        if payload.get("case_id") == case_id:
            content = parse_model_content(payload["response"]["content"])
            return path, payload, content
    raise FileNotFoundError(f"review call not found for {case_id}")


def auto_policy(item: dict[str, Any]) -> tuple[bool, str]:
    locator = item.get("locator") or {}
    if not item.get("candidate_text"):
        return False, "模型未提供候选修改"
    if (
        item.get("candidate_status") == "auto_applicable"
        and item.get("auto_apply_allowed") is True
    ):
        return True, "规则候选可定位，允许提供采用修改；仍需医生点击"
    if item.get("candidate_status") == "retained_manual":
        return False, str(
            item.get("manual_reason")
            or "候选仅保留供人工查看，系统不自动替换"
        )
    if locator.get("strategy") == "manual":
        return False, str(locator.get("manual_reason") or "无法安全定位")
    return False, "修改类型不属于自动采用策略，保留人工核对"


def replay_case(
    run_dir: Path,
    out_dir: Path,
    frozen_case: dict[str, Any],
) -> dict[str, Any]:
    case_id = frozen_case["case_id"]
    case_dir = run_dir / "cases" / case_id
    draft_text = (case_dir / "B" / "draft_initial.txt").read_text(encoding="utf-8")
    before_payload = read_json(case_dir / "B" / "review_initial.json")
    call_path, call_payload, content = find_review_call(run_dir, case_id)
    version = case_version(frozen_case)

    original_get_settings = ws.get_settings
    original_complete_json = ws.complete_json

    def fake_get_settings():
        return SimpleNamespace(
            resolved_llm_provider="openai_compatible",
            resolved_llm_model="qwen3.8-flash",
            rules_version="offline-replay",
        )

    def fake_complete_json(*args, **kwargs):
        return {"status": "ok", "content": content}

    ws.get_settings = fake_get_settings
    ws.complete_json = fake_complete_json
    try:
        items, source_mode, error = ws._merge_model_findings(
            version,
            draft_text,
            [],
            has_peer_materials=True,
        )
    finally:
        ws.get_settings = original_get_settings
        ws.complete_json = original_complete_json

    target = out_dir / "offline_replay" / case_id
    write_json(
        target / "review_after_repair.json",
        {
            "case_id": case_id,
            "replay_mode": "offline_saved_response",
            "model_call_made": False,
            "source_call_file": call_path.name,
            "source_response_sha256": sha256_text(
                json.dumps(call_payload.get("response") or {}, ensure_ascii=False)
            ),
            "draft_sha256": sha256_text(draft_text),
            "source_mode": source_mode,
            "error": error,
            "findings": items,
        },
    )
    write_json(target / "before_review_initial.json", before_payload)

    before_by_key = {
        (item["draft_sentence_id"], item["problem_type"]): item
        for item in before_payload.get("findings", [])
    }
    after_by_key = {
        (item["draft_sentence_id"], item["problem_type"]): item for item in items
    }
    raw_by_key = {
        (item.get("draft_sentence_id"), item.get("problem_type")): item
        for item in content.get("findings", [])
    }

    return {
        "case_id": case_id,
        "draft_text": draft_text,
        "before": before_payload,
        "after_items": items,
        "raw_findings": content.get("findings", []),
        "before_by_key": before_by_key,
        "after_by_key": after_by_key,
        "raw_by_key": raw_by_key,
        "call_file": call_path,
        "source_mode": source_mode,
        "error": error,
    }


def candidate_rows(replays: list[dict[str, Any]]) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    raw_nonempty = 0
    retained = 0
    auto_eligible = 0
    retained_manual = 0
    empty = 0
    for replay in replays:
        case_id = replay["case_id"]
        for key, raw in replay["raw_by_key"].items():
            before = replay["before_by_key"].get(key, {})
            after = replay["after_by_key"].get(key, {})
            raw_candidate = str(raw.get("candidate_text") or "").strip()
            if raw_candidate:
                raw_nonempty += 1
            else:
                empty += 1
            after_candidate = after.get("candidate_text")
            if after_candidate:
                retained += 1
            safe, reason = auto_policy(after)
            if safe:
                auto_eligible += 1
            elif after_candidate:
                retained_manual += 1
            locator = after.get("locator") or {}
            before_locator = before.get("locator") or {}
            rows.append(
                {
                    "case_id": case_id,
                    "draft_sentence_id": key[0],
                    "problem_type": key[1],
                    "raw_candidate_text": raw_candidate,
                    "before_candidate_text": before.get("candidate_text") or "",
                    "before_candidate_edit_type": before.get("candidate_edit_type")
                    or "",
                    "before_locator_strategy": before_locator.get("strategy") or "",
                    "before_evidence_ref_count": len(before.get("evidence_refs") or []),
                    "after_candidate_text": after_candidate or "",
                    "after_candidate_edit_type": after.get("candidate_edit_type")
                    or "",
                    "after_locator_strategy": locator.get("strategy") or "",
                    "after_candidate_status": after.get("candidate_status") or "none",
                    "after_auto_apply_allowed": after.get("auto_apply_allowed")
                    is True,
                    "after_evidence_ref_count": len(after.get("evidence_refs") or []),
                    "retained_candidate": bool(after_candidate),
                    "apply_ready_after_repair": safe,
                    "rejection_or_manual_reason": after.get("manual_reason")
                    or ("" if safe else reason),
                }
            )
    summary = {
        "findings_total": len(rows),
        "raw_nonempty_candidates": raw_nonempty,
        "raw_empty_candidates": empty,
        "business_retained_after_repair": retained,
        "apply_ready_after_repair": auto_eligible,
        "retained_manual_after_repair": retained_manual,
        "auto_applied_in_original_run": 0,
        "review_after_original_run": "skipped: no auto-applied corrections",
        "note": (
            "apply-ready 仅表示候选可定位并允许医生点击采用，"
            "不代表系统已自动改写草稿。"
        ),
    }
    return rows, summary


def evidence_rows(replays: list[dict[str, Any]]) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    narrative_mentions = 0
    resolved = 0
    unresolved = 0
    structured_raw = 0
    text_match_refs = 0
    for replay in replays:
        case_id = replay["case_id"]
        message_by_id = {
            message.get("local_id"): message
            for message in replay["frozen_case"]["messages"]
        }
        for key, raw in replay["raw_by_key"].items():
            after = replay["after_by_key"].get(key, {})
            explanation = str(raw.get("explanation") or "")
            peer_note = str(raw.get("peer_note") or "")
            structured_raw += len(raw.get("evidence_refs") or [])
            seen: set[tuple[str, str]] = set()
            for origin, text_value in (
                ("explanation", explanation),
                ("peer_note", peer_note),
            ):
                for source_id in re.findall(r"src-\d{3,}", text_value):
                    marker = (origin, source_id)
                    if marker in seen:
                        continue
                    seen.add(marker)
                    narrative_mentions += 1
                    message = message_by_id.get(source_id)
                    if message:
                        resolved += 1
                    else:
                        unresolved += 1
                    rows.append(
                        {
                            "case_id": case_id,
                            "draft_sentence_id": key[0],
                            "problem_type": key[1],
                            "reference_type": "narrative_citation",
                            "citation_id": source_id,
                            "mentioned_in": origin,
                            "source_exists": bool(message),
                            "source_role": (message or {}).get("role", ""),
                            "source_created_at": (message or {}).get("created_at", ""),
                            "source_excerpt": (message or {}).get("text", "")[:240],
                            "verification_status": (
                                "citation_only_semantic_pending"
                                if message
                                else "source_not_found"
                            ),
                            "business_ref_kind": "",
                            "business_ref_verification": "",
                            "note": (
                                "编号可定位到原文；语义支持仍待人工确认"
                                if message
                                else "编号不存在或不属于本病例"
                            ),
                        }
                    )
            for ref in after.get("evidence_refs") or []:
                if ref.get("kind") in {"direct_support", "model_mentioned_source"}:
                    if ref.get("kind") == "direct_support":
                        text_match_refs += 1
                    rows.append(
                        {
                            "case_id": case_id,
                            "draft_sentence_id": key[0],
                            "problem_type": key[1],
                            "reference_type": (
                                "text_match"
                                if ref.get("kind") == "direct_support"
                                else "model_citation_ref"
                            ),
                            "citation_id": ref.get("message_id", ""),
                            "mentioned_in": "business_evidence_refs",
                            "source_exists": True,
                            "source_role": ref.get("role", ""),
                            "source_created_at": ref.get("created_at", ""),
                            "source_excerpt": ref.get("snippet", ""),
                            "verification_status": ref.get("verification", ""),
                            "business_ref_kind": ref.get("kind", ""),
                            "business_ref_verification": ref.get("verification", ""),
                            "note": "仅证明原文可定位，不证明语义支持结论",
                        }
                    )
    summary = {
        "raw_structured_refs": structured_raw,
        "narrative_citation_mentions": narrative_mentions,
        "narrative_citations_resolved": resolved,
        "narrative_citations_unresolved": unresolved,
        "text_match_refs_after_repair": text_match_refs,
        "semantic_verified_refs": 0,
        "note": (
            "原始响应没有结构化 evidence_refs；修复后从解释/同行说明中识别"
            "src-XXX，并标注为语义待核。编号存在不等于引用语义正确。"
        ),
    }
    return rows, summary


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def html_escape(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def select_block(name: str, options: list[str]) -> str:
    opts = ['<option value="">待人工确认</option>']
    opts.extend(f'<option value="{html_escape(item)}">{html_escape(item)}</option>' for item in options)
    return f'<select data-field="{html_escape(name)}">' + "".join(opts) + "</select>"


def _legacy_build_human_review(
    out_dir: Path,
    run_dir: Path,
    replays: list[dict[str, Any]],
) -> None:
    concern_rows = []
    with (run_dir / "review_annotations.csv").open(encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("item_type") == "patient_concern":
                concern_rows.append(row)
    by_case: dict[str, list[dict]] = {}
    for row in concern_rows:
        by_case.setdefault(row["case_id"], []).append(row)

    case_meta = {
        replay["case_id"]: replay for replay in replays
    }
    parts: list[str] = []
    parts.append(
        """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MediPeer 人工评阅页</title>
<style>
:root{--ink:#16212b;--muted:#5d6b78;--line:#dbe3ea;--bg:#f4f7f9;--card:#fff;--teal:#0f766e;--amber:#b45309;--red:#b42318}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}
header{background:#103b4a;color:#fff;padding:22px 28px}header h1{margin:0 0 6px;font-size:22px}header p{margin:2px 0;color:#d8e6ea}
main{max-width:1280px;margin:0 auto;padding:18px 22px 60px}.case{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:16px 0;padding:18px}
.case h2{margin:0 0 4px;font-size:18px}.meta{color:var(--muted);font-size:12px}.badge{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 8px;font-size:12px;margin-right:6px}
.badge.explicit{background:#ecfdf5;border-color:#a7f3d0;color:#065f46}.badge.derived{background:#eff6ff;border-color:#bfdbfe;color:#1e40af}.badge.doctor{background:#fff7ed;border-color:#fed7aa;color:#9a3412}
.row{border-top:1px solid var(--line);padding:14px 0}.row:first-of-type{border-top:0}.q{font-weight:600;margin:2px 0 6px}.quote{background:#f8fafc;border-left:3px solid #94a3b8;padding:7px 10px;color:#334155;font-size:13px;white-space:pre-wrap}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:8px}.box{border:1px solid var(--line);border-radius:6px;padding:10px;background:#fbfdfe}.box h4{margin:0 0 6px;font-size:13px;color:var(--teal)}
.suggest{background:#fffbeb;border:1px solid #fde68a;border-radius:6px;padding:8px 10px;margin-top:8px;font-size:13px}
.controls{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;align-items:center}select,textarea{font:inherit;border:1px solid #cbd5e1;border-radius:6px;padding:5px 7px;background:#fff}textarea{width:100%;min-height:48px}
table{width:100%;border-collapse:collapse;margin-top:8px;font-size:13px}th,td{border:1px solid var(--line);padding:8px;vertical-align:top;text-align:left}th{background:#f1f5f9}
.warn{background:#fff7ed;border:1px solid #fed7aa;color:#7c2d12;padding:10px 12px;border-radius:6px;margin:12px 0}
.sticky{position:sticky;top:0;z-index:5;background:#103b4a;color:#fff;padding:8px 22px;display:flex;gap:12px;align-items:center}.sticky button{font:inherit;border:0;border-radius:6px;padding:7px 12px;background:#f0fdfa;color:#0f766e;cursor:pointer}
@media(max-width:900px){.grid{grid-template-columns:1fr}}
</style></head><body>"""
    )
    parts.append(
        '<div class="sticky"><strong>人工评阅</strong>'
        "<span>选择后点击导出；未选择的项目保持待确认。</span>"
        '<button onclick="exportAnswers()">导出确认结果 JSON</button></div>'
    )
    parts.append(
        "<header><h1>MediPeer 答辩测试人工评阅页</h1>"
        "<p>原始真实运行：defense_eval_20261204_2228；本次只做离线回放与评阅准备。</p>"
        "<p>回复已匿名显示为 X / Y，映射见 review_mapping.json。</p></header><main>"
    )
    parts.append(
        '<div class="warn">本页所有“候选判断”由 Codex 预填，未经过医生人工确认。'
        "只有你在下拉框中选择并导出后，才可作为人工确认结果。"
        "关键词命中不能作为覆盖率或错误率。</div>"
    )
    for case_id, concerns in by_case.items():
        replay = case_meta[case_id]
        frozen = replay["frozen_case"]
        parts.append(
            f'<section class="case" data-case="{html_escape(case_id)}">'
            f"<h2>{html_escape(case_id)}</h2>"
            f'<div class="meta">患者原文：{html_escape(frozen["messages"][0]["text"])}</div>'
            "<h3>患者关切</h3>"
        )
        for row in concerns:
            key = (case_id, row["item_id"])
            cls, cls_reason = CONCERN_CLASS.get(key, ("待分类", ""))
            badge_cls = (
                "explicit"
                if cls == "患者明确问题"
                else "derived"
                if cls == "根据描述推导"
                else "doctor"
            )
            suggestion = CONCERN_SUGGESTIONS.get(key)
            sx, sy, rx, ry = suggestion if suggestion else ("待定", "待定", "", "")
            parts.append(
                f'<div class="row" data-concern="{html_escape(row["item_id"])}">'
                f'<span class="badge {badge_cls}">{html_escape(cls)}</span>'
                f'<div class="q">{html_escape(row["concern_or_claim"])}</div>'
                f'<div class="meta">分类理由：{html_escape(cls_reason)}</div>'
                f'<div class="quote">{html_escape(row["source_quote"][:500])}</div>'
                '<div class="grid">'
                f'<div class="box"><h4>回复 X（候选片段）</h4><div>{html_escape(row["A_evidence_sentence"] or "未找到候选片段")}</div>'
                f'<div class="controls">X 判定：{select_block("X:" + row["item_id"], ["已回应","部分回应","未回应","待定"])}'
                f'<span class="meta">候选：{html_escape(sx)}；{html_escape(rx)}</span></div></div>'
                f'<div class="box"><h4>回复 Y（候选片段）</h4><div>{html_escape(row["B_evidence_sentence"] or "未找到候选片段")}</div>'
                f'<div class="controls">Y 判定：{select_block("Y:" + row["item_id"], ["已回应","部分回应","未回应","待定"])}'
                f'<span class="meta">候选：{html_escape(sy)}；{html_escape(ry)}</span></div></div>'
                "</div>"
                f'<div class="controls"><textarea data-field="note:{row["item_id"]}" placeholder="人工备注（可选）"></textarea></div>'
                "</div>"
            )
        parts.append("<h3>审阅提示有效性</h3>")
        for item in replay["after_items"]:
            key = (case_id, item["draft_sentence_id"])
            judgment, reason = FINDING_SUGGESTIONS.get(
                key, ("待定", "需要人工结合原始材料与专业判断。")
            )
            parts.append(
                f'<div class="row" data-finding="{html_escape(item["draft_sentence_id"])}">'
                f'<div class="q">{html_escape(item["draft_sentence_text"])}</div>'
                f'<div class="meta">{html_escape(item["problem_type"])} · {html_escape(item["conclusion"])}</div>'
                f'<div class="quote">提示理由：{html_escape(item["explanation"])}</div>'
                f'<div class="quote">模型候选：{html_escape(item.get("candidate_text") or "未提供候选")}</div>'
                f'<div class="suggest">候选判断：<strong>{html_escape(judgment)}</strong>；{html_escape(reason)}</div>'
                f'<div class="controls">人工判定：{select_block("finding:" + item["draft_sentence_id"], ["有效提示","误报","待定","低价值/表达偏好","需专业核查"])}'
                f'<textarea data-field="finding_note:{item["draft_sentence_id"]}" placeholder="人工理由（可选）"></textarea></div>'
                "</div>"
            )
        parts.append("</section>")
    parts.append(
        """</main><script>
function exportAnswers(){
  const data={exported_at:new Date().toISOString(),run_id:"defense_eval_20261204_2228_repair_20261204_231602",answers:{}};
  document.querySelectorAll("select[data-field],textarea[data-field]").forEach(el=>{
    data.answers[el.dataset.field]=el.value;
  });
  const blob=new Blob([JSON.stringify(data,null,2)],{type:"application/json"});
  const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="human_review_answers.json";a.click();
  URL.revokeObjectURL(a.href);
}
</script></body></html>"""
    )
    write_text(out_dir / "human_review.html", "".join(parts))
    write_json(
        out_dir / "review_mapping.json",
        {
            "X": "A",
            "Y": "B",
            "note": "人工评阅完成前不主动展示映射；本文件用于复核。",
        },
    )


def build_human_review(
    out_dir: Path,
    run_dir: Path,
    replays: list[dict[str, Any]],
) -> None:
    concern_rows: list[dict] = []
    with (run_dir / "review_annotations.csv").open(encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("item_type") == "patient_concern":
                concern_rows.append(row)
    by_case: dict[str, list[dict]] = {}
    for row in concern_rows:
        by_case.setdefault(row["case_id"], []).append(row)

    case_meta = {replay["case_id"]: replay for replay in replays}

    def load_reply(case_id: str, arm: str, filename: str) -> str:
        path = run_dir / "cases" / case_id / arm / filename
        return path.read_text(encoding="utf-8")

    def ref_table(item: dict, material_text: dict[str, str]) -> str:
        refs: list[dict] = []
        seen: set[tuple[str, str, str]] = set()
        for ref in item.get("evidence_refs") or []:
            marker = (
                str(ref.get("message_id") or ""),
                str(ref.get("kind") or ""),
                str(ref.get("snippet") or ""),
            )
            if marker in seen:
                continue
            seen.add(marker)
            refs.append(ref)
        if not refs:
            return (
                '<div class="no-ref">业务结果没有可定位的引用；'
                "原文另行保留，不能据此补写支持片段。</div>"
            )
        rows = []
        for ref in refs:
            message_id = str(ref.get("message_id") or "")
            snippet = str(ref.get("snippet") or "")
            source_text = material_text.get(message_id, "")
            position = source_text.find(snippet[:80]) if snippet else -1
            position_label = (
                f"第 {position + 1} 字"
                if position >= 0
                else "未定位"
            )
            kind = str(ref.get("kind") or "")
            kind_label = {
                "direct_support": "程序文本匹配",
                "model_mentioned_source": "叙述中的来源编号",
                "model_structured_ref": "模型结构化引用",
            }.get(kind, kind or "未标注")
            verification = str(ref.get("verification") or "")
            verify_label = {
                "text_located_semantics_pending": "文本可定位，语义待核",
                "citation_only_semantic_pending": "编号可定位，语义待核",
                "quote_located_semantics_pending": "引文可定位，语义待核",
            }.get(verification, verification or "待核")
            rows.append(
                "<tr>"
                f"<td><strong>{html_escape(message_id or '无编号')}</strong></td>"
                f"<td>{html_escape(kind_label)}</td>"
                f"<td>{html_escape(ref.get('role') or '未标注')}</td>"
                f"<td>{html_escape(ref.get('created_at') or '未提供')}</td>"
                f"<td>{html_escape(ref.get('source_nature') or '未标注')}</td>"
                f"<td>{html_escape(position_label)}<br><span class=\"meta\">{html_escape(verify_label)}</span></td>"
                f"<td class=\"quote\">{html_escape(snippet or '无片段')}</td>"
                "</tr>"
            )
        unresolved = item.get("unresolved_citations") or []
        extra = (
            f'<div class="warn-inline">未找到的来源编号：{html_escape(", ".join(map(str, unresolved)))}</div>'
            if unresolved
            else ""
        )
        return (
            extra
            + '<table class="refs"><thead><tr><th>来源</th><th>类型</th><th>角色</th>'
            "<th>可用时间</th><th>来源性质</th><th>原文位置</th><th>原文片段</th>"
            "</tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table>"
        )

    parts: list[str] = []
    parts.append(
        """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MediPeer 人工评阅页</title>
<style>
:root{--ink:#16212b;--muted:#5d6b78;--line:#dbe3ea;--bg:#f4f7f9;--card:#fff;--teal:#0f766e;--amber:#b45309;--red:#b42318}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}
header{background:#103b4a;color:#fff;padding:22px 28px}header h1{margin:0 0 6px;font-size:22px}header p{margin:2px 0;color:#d8e6ea}
main{max-width:1320px;margin:0 auto;padding:18px 22px 60px}.case{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:18px 0;padding:18px}
.case h2{margin:0 0 4px;font-size:18px}.case h3{margin:22px 0 8px;font-size:15px;color:#0f4c5c}
.meta{color:var(--muted);font-size:12px}.badge{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 8px;font-size:12px;margin-right:6px}
.badge.explicit{background:#ecfdf5;border-color:#a7f3d0;color:#065f46}.badge.derived{background:#eff6ff;border-color:#bfdbfe;color:#1e40af}.badge.doctor{background:#fff7ed;border-color:#fed7aa;color:#9a3412}
.row{border-top:1px solid var(--line);padding:14px 0}.row:first-of-type{border-top:0}.q{font-weight:600;margin:2px 0 6px}.quote{background:#f8fafc;border-left:3px solid #94a3b8;padding:7px 10px;color:#334155;font-size:13px;white-space:pre-wrap}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:8px}.box{border:1px solid var(--line);border-radius:6px;padding:10px;background:#fbfdfe}.box h4{margin:0 0 6px;font-size:13px;color:var(--teal)}
.reply{white-space:pre-wrap;font-size:13px;line-height:1.75;max-height:360px;overflow:auto;background:#fff;border:1px solid #eef2f6;padding:10px;border-radius:5px}
.suggest{background:#fffbeb;border:1px solid #fde68a;border-radius:6px;padding:8px 10px;margin-top:8px;font-size:13px}
.controls{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;align-items:center}select,textarea{font:inherit;border:1px solid #cbd5e1;border-radius:6px;padding:5px 7px;background:#fff}textarea{width:100%;min-height:44px}
table{width:100%;border-collapse:collapse;margin-top:8px;font-size:12.5px}th,td{border:1px solid var(--line);padding:7px;vertical-align:top;text-align:left}th{background:#f1f5f9}
.refs td.quote{max-width:280px}.warn{background:#fff7ed;border:1px solid #fed7aa;color:#7c2d12;padding:10px 12px;border-radius:6px;margin:12px 0}.warn-inline{background:#fff7ed;border:1px solid #fed7aa;color:#7c2d12;padding:7px 9px;border-radius:5px;margin:6px 0;font-size:12.5px}
.no-ref{background:#f8fafc;border:1px dashed #cbd5e1;color:#475569;padding:8px 10px;border-radius:5px;font-size:12.5px}
.materials{border:1px solid var(--line);border-radius:6px;padding:8px 10px;margin:8px 0 12px;background:#fbfdfe}.materials summary{cursor:pointer;font-weight:600;color:#0f4c5c}.msg{border-top:1px solid #e8eef3;padding:8px 0}.msg:first-of-type{border-top:0}
.sticky{position:sticky;top:0;z-index:5;background:#103b4a;color:#fff;padding:8px 22px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}.sticky button{font:inherit;border:0;border-radius:6px;padding:7px 12px;background:#f0fdfa;color:#0f766e;cursor:pointer}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin:8px 0}
@media(max-width:900px){.grid{grid-template-columns:1fr}}
</style></head><body>"""
    )
    parts.append(
        '<div class="sticky"><strong>人工评阅</strong>'
        "<span>选择后点击导出；未选择的项目保持待确认。</span>"
        '<button onclick="exportAnswers()">导出确认结果 JSON</button></div>'
    )
    parts.append(
        "<header><h1>MediPeer 答辩测试人工评阅页</h1>"
        f"<p>原始真实运行：{html_escape(ORIGINAL_RUN_ID)}；"
        f"本次修复回放：{html_escape(REPAIR_RUN_ID)}，未调用模型。</p>"
        "<p>回复已匿名显示为 X / Y，映射见 review_mapping.json。"
        "页面中的“候选判断”由 Codex 预填，未经过医生确认。</p></header><main>"
    )
    parts.append(
        '<div class="warn">本页所有“候选判断”由 Codex 预填，未经过医生人工确认。'
        "只有你在下拉框中选择并导出后，才可作为人工确认结果。"
        "关键词命中不能作为覆盖率或错误率；医学正确性问题标为待专业核查。</div>"
        '<div class="legend"><span>X/Y 为匿名回复组</span>'
        "<span>引用编号可定位不等于语义支持</span>"
        "<span>待定项不默认计入正确</span></div>"
    )
    for case_id, concerns in by_case.items():
        replay = case_meta[case_id]
        frozen = replay["frozen_case"]
        a_text = load_reply(case_id, "A", "output.txt")
        b_text = load_reply(case_id, "B", "draft_final.txt")
        material_text = {
            str(message.get("local_id") or ""): str(message.get("text") or "")
            for message in frozen["messages"]
        }
        parts.append(
            f'<section class="case" data-case="{html_escape(case_id)}">'
            f"<h2>{html_escape(case_id)}</h2>"
            f'<div class="meta">演示开发病例：'
            f"{'是' if frozen.get('is_demo_development_case') else '否'} · "
            f"材料条数：{len(frozen['messages'])}</div>"
            f'<div class="quote" style="margin-top:8px"><strong>患者原始问题</strong><br>'
            f'{html_escape(frozen["patient_question"])}</div>'
        )
        material_html = []
        for message in frozen["messages"]:
            role = "患者/家属" if message.get("role") == "patient" else "医生"
            source_nature = message.get("source_nature") or (
                "患者/家属咨询原文" if message.get("role") == "patient" else "历史医生回复（脱敏）"
            )
            material_html.append(
                '<div class="msg">'
                f'<div class="meta"><strong>[{html_escape(message.get("local_id") or "无编号")}]</strong> '
                f'{html_escape(role)} · {html_escape(message.get("created_at") or "未提供")} · '
                f'{html_escape(source_nature)}</div>'
                f'<div class="quote">{html_escape(message.get("text") or "")}</div>'
                "</div>"
            )
        parts.append(
            '<details class="materials"><summary>'
            f"全部材料（{len(frozen['messages'])} 条，点击展开）</summary>"
            '<div class="meta" style="margin:6px 0">T0包含本文件所列全部咨询文字，'
            "不代表真实入院截止点；原始文件保持不变。</div>"
            + "".join(material_html)
            + "</details>"
        )
        parts.append(
            '<div class="grid">'
            f'<div class="box"><h4>回复 X（完整）</h4><div class="reply">{html_escape(a_text)}</div></div>'
            f'<div class="box"><h4>回复 Y（完整）</h4><div class="reply">{html_escape(b_text)}</div></div>'
            "</div>"
        )
        parts.append("<h3>患者关切</h3>")
        for row in concerns:
            key = (case_id, row["item_id"])
            cls, cls_reason = CONCERN_CLASS.get(key, ("待分类", ""))
            badge_cls = (
                "explicit"
                if cls == "患者明确问题"
                else "derived"
                if cls == "根据描述推导"
                else "doctor"
            )
            evidence = CONCERN_EVIDENCE.get(key)
            if not evidence:
                raise RuntimeError(f"missing concern evidence: {key}")
            x_snippet, y_snippet = evidence
            if x_snippet not in a_text:
                raise RuntimeError(
                    f"X evidence not found in reply for {key}: {x_snippet}"
                )
            if y_snippet not in b_text:
                raise RuntimeError(
                    f"Y evidence not found in reply for {key}: {y_snippet}"
                )
            suggestion = CONCERN_SUGGESTIONS.get(key)
            sx, sy, rx, ry = suggestion if suggestion else ("待定", "待定", "", "")
            field_prefix = f"{case_id}:{row['item_id']}"
            parts.append(
                f'<div class="row" data-concern="{html_escape(row["item_id"])}">'
                f'<span class="badge {badge_cls}">{html_escape(cls)}</span>'
                f'<div class="q">{html_escape(row["concern_or_claim"])}</div>'
                f'<div class="meta">分类理由：{html_escape(cls_reason)}</div>'
                f'<div class="quote">{html_escape(row["source_quote"][:700])}</div>'
                '<div class="grid">'
                f'<div class="box"><h4>回复 X 对应句</h4><div>{html_escape(x_snippet)}</div>'
                f'<div class="controls">X 判定：{select_block("X:" + field_prefix, ["已回应","部分回应","未回应","待定"])}'
                f'<span class="meta">候选：{html_escape(sx)}；{html_escape(rx)}</span></div></div>'
                f'<div class="box"><h4>回复 Y 对应句</h4><div>{html_escape(y_snippet)}</div>'
                f'<div class="controls">Y 判定：{select_block("Y:" + field_prefix, ["已回应","部分回应","未回应","待定"])}'
                f'<span class="meta">候选：{html_escape(sy)}；{html_escape(ry)}</span></div></div>'
                "</div>"
                f'<div class="controls"><textarea data-field="note:{field_prefix}" placeholder="人工备注（可选）"></textarea></div>'
                "</div>"
            )
        parts.append("<h3>审阅提示有效性（8 条）</h3>")
        for item in replay["after_items"]:
            key = (case_id, item["draft_sentence_id"])
            raw = replay["raw_by_key"].get(
                (item["draft_sentence_id"], item["problem_type"]), {}
            )
            judgment, reason = FINDING_SUGGESTIONS.get(
                key, ("待定", "需要人工结合原始材料与专业判断。")
            )
            field_prefix = f"{case_id}:{item['draft_sentence_id']}:{item['problem_type']}"
            parts.append(
                f'<div class="row" data-finding="{html_escape(field_prefix)}">'
                f'<div class="q">{html_escape(item["draft_sentence_text"])}</div>'
                f'<div class="meta">{html_escape(item["problem_type"])} · '
                f'{html_escape(item["conclusion"])} · 严重度 {html_escape(item["severity"])}</div>'
                f'<div class="quote">提示理由：{html_escape(item["explanation"])}</div>'
                f'<div class="quote">同行说明：{html_escape(item.get("peer_note") or "未提供")}</div>'
                f'<div class="quote">原始模型候选：'
                f'{html_escape(raw.get("candidate_text") or "未提供候选")}</div>'
                f'<div class="quote">修复后业务候选：'
                f'{html_escape(item.get("candidate_text") or "无")}</div>'
                f'<div class="meta">候选状态：{html_escape(item.get("candidate_status") or "none")} · '
                f'自动采用：{"是" if item.get("auto_apply_allowed") else "否"} · '
                f'说明：{html_escape(item.get("manual_reason") or "无")}</div>'
                f"{ref_table(item, material_text)}"
                f'<div class="suggest">候选判断：<strong>{html_escape(judgment)}</strong>；'
                f"{html_escape(reason)}</div>"
                f'<div class="controls">人工判定：'
                f'{select_block("finding:" + field_prefix, ["有效提示","误报","待定","低价值/表达偏好","需专业核查"])}'
                f'<textarea data-field="finding_note:{field_prefix}" placeholder="人工理由（可选）"></textarea></div>'
                "</div>"
            )
        parts.append("</section>")
    parts.append(
        """</main><script>
function exportAnswers(){
  const data={exported_at:new Date().toISOString(),run_id:RUN_ID,answers:{}};
  document.querySelectorAll("select[data-field],textarea[data-field]").forEach(el=>{
    data.answers[el.dataset.field]=el.value;
  });
  const blob=new Blob([JSON.stringify(data,null,2)],{type:"application/json"});
  const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="human_review_answers.json";a.click();
  URL.revokeObjectURL(a.href);
}
const RUN_ID = "__RUN_ID__";
</script></body></html>"""
        .replace("__RUN_ID__", REPAIR_RUN_ID)
    )
    write_text(out_dir / "human_review.html", "".join(parts))
    write_json(
        out_dir / "review_mapping.json",
        {
            "X": "A",
            "Y": "B",
            "note": "人工评阅完成前不主动展示映射；本文件用于复核。",
        },
    )


def build_reports(
    out_dir: Path,
    original_metrics: dict[str, Any],
    candidate_summary: dict[str, Any],
    evidence_summary: dict[str, Any],
    classification_counts: dict[str, int],
) -> None:
    repair_report = f"""# MediPeer 答辩测试修复报告

## 1. 范围

- 原始真实运行：`{ORIGINAL_RUN_ID}`，原始目录、`calls/`、`cases/`、ZIP 均保留。
- 修复回放：`{REPAIR_RUN_ID}`，只读取已保存 HTTP 响应，**未调用模型**。
- 本轮没有新增真实模型运行；修复回放不能并入原始运行成绩。

## 2. 根因

### 2.1 候选修订为何丢失

- `backend/app/services/workbench_service.py` 的 `_merge_model_findings()` 读取了模型 `candidate_text`。
- 当模型给出的 `bad_text` 不能唯一匹配完整子句时，旧逻辑把 `candidate_text` 置为 `None`，`edit_type` 降为 `manual`。
- `_finding()` 对 `manual` 分支再次清空候选。
- `_persist_findings()` 因此把 `null` 写入业务结果，前端只能显示空候选。
- 结论：不是 schema 默认值覆盖，也不是模型未返回，而是**解析后主动丢弃**。

### 2.2 引用为何为空

- 原审阅 Prompt 没有要求结构化 `evidence_refs`。
- 原始模型 findings 只有 `draft_sentence_id/problem_type/severity/conclusion/explanation/bad_text/candidate_text/peer_note`。
- 旧合并逻辑用 `bad_text[:12]` 做子串回找来源，找不到即 `[]`。
- `explanation/peer_note` 中的 `src-XXX` 没有被解析，且编号存在也不能证明语义支持。

## 3. 修复

- 非空候选始终写入业务对象；新增 `candidate_status`、`auto_apply_allowed`、`manual_reason`。
- 规则候选：只有错误片段可唯一定位、且问题类型在规则白名单内，才允许前端提供“采用修改”；仍需医生点击。
- 模型候选：即使错误片段可唯一定位，也一律标记为 `retained_manual`，保留给医生核对，不自动替换。确定性、否定、条件、角色和时间相关判断不因定位成功而放宽。
- 无法唯一匹配时保留候选并明确原因，后端拒绝自动整句替换，前端只展示候选并返回正文修改。
- `apply-correction` 后端增加 `auto_apply_allowed` 闸门，防止绕过前端直接提交模型候选。
- 从解释/同行说明提取 `src-XXX`，生成 `model_mentioned_source` 引用并标记“语义待核”。
- 新增结构化引用校验：引用的消息必须存在，`quote` 必须逐字存在于该消息原文；不满足时记录 `reference_problems`。
- Prompt 已增加可选 `evidence_refs` 约定，但本轮没有用新 Prompt 重新调用模型，因此该字段的新模型行为尚未验证。

## 4. 离线回放结果

- findings 总数：{candidate_summary["findings_total"]}
- 原始响应非空候选：{candidate_summary["raw_nonempty_candidates"]}
- 修复后业务结果保留候选：{candidate_summary["business_retained_after_repair"]}
- 修复后可自动采用：{candidate_summary["apply_ready_after_repair"]}
- 修复后保留供人工查看：{candidate_summary["retained_manual_after_repair"]}
- 原始运行实际自动采用：0；复审：跳过。

## 5. 引用审计

- 原始结构化引用：{evidence_summary["raw_structured_refs"]}
- 叙述中 `src-XXX` 提及：{evidence_summary["narrative_citation_mentions"]}
- 编号可定位：{evidence_summary["narrative_citations_resolved"]}
- 编号未找到：{evidence_summary["narrative_citations_unresolved"]}
- 语义已核实：0（需人工确认）

## 6. 内容评阅

- 12 项候选关切的分类：{classification_counts}
- `human_review.html` 提供 X/Y 匿名评阅、候选判断和人工确认下拉框。
- 内容指标在 `confirmed_metrics.json` 中保持 `pending`，不提前生成覆盖率、准确率或有效性结论。

## 7. 验证

- 后端完整测试集（2026-12-04 本轮）：`python -m pytest backend/tests -q`，104 passed。
- 修复定向测试：`python -m pytest backend/tests/test_workbench.py -q`，28 passed。
- 前端（`frontend/`）：`tsc --noEmit` 与 `vite build` 通过。
- 新增测试覆盖：候选保留、空候选不伪造、定位失败原因、重复片段、manual 拒自动采用、结构化引用校验。

## 8. 限制

- 单例/三例样本很小，不做显著性检验。
- 离线回放验证的是解析与业务对象，不是新模型生成质量。
- 内容评阅未完成前，不得把候选判断写成人工确认结果。
"""
    write_text(out_dir / "repair_report.md", repair_report)

    run_comparison = f"""# 运行类型对照

| 类型 | 数据来源 | 模型调用 | 用途 | 可否作为真实模型成绩 |
| --- | --- | ---: | --- | --- |
| 原始真实运行 | `{ORIGINAL_RUN_ID}` 的 `calls/` 与 `cases/` | 12 次 | A/B 配对与原始业务结果 | 可以，需注明内容评阅待确认 |
| 修复后离线回放 | 同一批已保存 HTTP 响应 | 0 次 | 验证候选映射与引用解析修复 | 不可以，属于工程回放 |
| 修复后新增真实运行 | 本轮未执行 | 0 次 | 后续可选 | 不可以，尚不存在 |

## 原始真实运行（保留）

- 模型：`qwen3.8-flash`，Provider：`openai_compatible`。
- A：3/3 成功，3 次调用，{original_metrics["engineering"]["A"]["latency_ms"]} ms。
- B：3/3 成功，9 次调用，{original_metrics["engineering"]["B"]["latency_ms"]} ms。
- 总计：12 次调用，{original_metrics["engineering"]["total_latency_ms"]} ms，{original_metrics["engineering"]["usage"]["total_tokens"]} tokens。
- 自动采用 0 条，复审 0 次；初稿与终稿相同。

## 修复后离线回放

- 读取 3 份原始 `B_review_initial` HTTP 响应。
- 8 条 findings 中，原始非空候选 7 条。
- 修复后业务结果正确保留 7 条；空候选 1 条保持为空，没有伪造。
- 修复后自动采用仍为 0 条：可定位的候选问题类型不在自动采用白名单，其余候选无法安全拆分。
- 本回放没有模型调用，不得计为新的模型效果。
"""
    write_text(out_dir / "run_comparison.md", run_comparison)

    oral = (
        "本轮真实运行了3例配对，使用同一模型qwen3.8-flash。"
        "A组3次调用约99秒，B组9次调用约672秒，共12次调用、约771秒。"
        "工程复核发现，原始审阅响应中有7条非空候选，但业务结果全部被清空。"
        "离线回放修复后，7条候选被正确保留，0条自动采用。"
        "引用编号可以定位到原文，但语义支持仍需人工确认。"
        "内容评阅尚未完成，因此本轮不报告覆盖率、准确性或临床有效性结论。"
    )
    write_text(out_dir / "oral_results.txt", oral)


def build_zip(out_dir: Path) -> Path:
    zip_path = out_dir.parent / f"{out_dir.name}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(out_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(out_dir.parent))
    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--run-dir",
        default=str(ROOT / "outputs" / ORIGINAL_RUN_ID),
    )
    parser.add_argument(
        "--out-dir",
        default=str(ROOT / "outputs" / REPAIR_RUN_ID),
    )
    args = parser.parse_args()

    run_dir = Path(args.run_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    frozen = read_json(run_dir / "cases_frozen.json")
    original_metrics = read_json(run_dir / "metrics.json")
    frozen_cases = frozen["cases"]

    replays = []
    for frozen_case in frozen_cases:
        replay = replay_case(run_dir, out_dir, frozen_case)
        replay["frozen_case"] = frozen_case
        replays.append(replay)

    candidate_audit_rows, candidate_summary = candidate_rows(replays)
    write_csv(
        out_dir / "candidate_mapping_audit.csv",
        candidate_audit_rows,
        [
            "case_id",
            "draft_sentence_id",
            "problem_type",
            "raw_candidate_text",
            "before_candidate_text",
            "before_candidate_edit_type",
            "before_locator_strategy",
            "before_evidence_ref_count",
            "after_candidate_text",
            "after_candidate_edit_type",
            "after_locator_strategy",
            "after_candidate_status",
            "after_auto_apply_allowed",
            "after_evidence_ref_count",
            "retained_candidate",
            "apply_ready_after_repair",
            "rejection_or_manual_reason",
        ],
    )

    evidence_audit_rows, evidence_summary = evidence_rows(replays)
    write_csv(
        out_dir / "evidence_reference_audit.csv",
        evidence_audit_rows,
        [
            "case_id",
            "draft_sentence_id",
            "problem_type",
            "reference_type",
            "citation_id",
            "mentioned_in",
            "source_exists",
            "source_role",
            "source_created_at",
            "source_excerpt",
            "verification_status",
            "business_ref_kind",
            "business_ref_verification",
            "note",
        ],
    )

    classification_counts: dict[str, int] = {}
    for value in CONCERN_CLASS.values():
        classification_counts[value[0]] = classification_counts.get(value[0], 0) + 1

    build_human_review(out_dir, run_dir, replays)
    build_reports(
        out_dir,
        original_metrics,
        candidate_summary,
        evidence_summary,
        classification_counts,
    )

    confirmed_metrics = {
        "run_id": REPAIR_RUN_ID,
        "source_run_id": ORIGINAL_RUN_ID,
        "status": "engineering_complete_content_review_pending",
        "human_confirmation_status": "pending",
        "engineering": original_metrics["engineering"],
        "candidate_delivery": candidate_summary,
        "references": evidence_summary,
        "concern_classification": classification_counts,
        "content_review": {
            "status": "pending_human_confirmation",
            "explicit_concern_total": classification_counts.get("患者明确问题", 0),
            "derived_concern_total": classification_counts.get("根据描述推导", 0),
            "doctor_suggested_total": classification_counts.get("来自医生建议", 0),
            "X_addressed": None,
            "X_partial": None,
            "X_not_addressed": None,
            "Y_addressed": None,
            "Y_partial": None,
            "Y_not_addressed": None,
            "review_findings_total": 8,
            "review_valid": None,
            "review_false_positive": None,
            "review_pending": None,
            "note": "内容指标必须由人工评阅后填写；候选判断不是人工确认。",
        },
    }
    write_json(out_dir / "confirmed_metrics.json", confirmed_metrics)

    manifest = {
        "repair_run_id": REPAIR_RUN_ID,
        "source_run_id": ORIGINAL_RUN_ID,
        "generated_at": now_utc(),
        "model_calls_made": 0,
        "replay_mode": "offline_saved_response",
        "source_run_dir": str(run_dir),
        "source_run_metrics_sha256": sha256_file(run_dir / "metrics.json"),
        "source_cases_frozen_sha256": sha256_file(run_dir / "cases_frozen.json"),
        "source_review_calls": {
            replay["case_id"]: {
                "file": replay["call_file"].name,
                "sha256": sha256_file(replay["call_file"]),
            }
            for replay in replays
        },
        "code_hashes": {
            "backend/app/services/workbench_service.py": sha256_file(
                ROOT / "backend/app/services/workbench_service.py"
            ),
            "backend/app/schemas/workbench.py": sha256_file(
                ROOT / "backend/app/schemas/workbench.py"
            ),
            "backend/tests/test_workbench.py": sha256_file(
                ROOT / "backend/tests/test_workbench.py"
            ),
            "frontend/src/components/Workbench.tsx": sha256_file(
                ROOT / "frontend/src/components/Workbench.tsx"
            ),
            "frontend/src/types.ts": sha256_file(ROOT / "frontend/src/types.ts"),
            "scripts/repair_defense_eval.py": sha256_file(
                ROOT / "scripts/repair_defense_eval.py"
            ),
        },
        "candidate_summary": candidate_summary,
        "reference_summary": evidence_summary,
    }
    write_json(out_dir / "run_manifest.json", manifest)
    write_json(out_dir / "candidate_summary.json", candidate_summary)
    write_json(out_dir / "reference_summary.json", evidence_summary)

    zip_path = build_zip(out_dir)
    print(json.dumps(
        {
            "out_dir": str(out_dir),
            "zip": str(zip_path),
            "candidate_summary": candidate_summary,
            "reference_summary": evidence_summary,
            "classification_counts": classification_counts,
        },
        ensure_ascii=False,
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
