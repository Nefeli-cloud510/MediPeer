from __future__ import annotations

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.app.services import workbench_service
from backend.app.services.sentence_utils import split_review_sentences

from .helpers import login_headers


LUNG_TEMPLATE = "demo_lung_uncertainty_consultation"
SAFE_DIAGNOSIS_PHRASE = "当前材料不足以确认诊断，病理检查及结果待核实"


def _create_lung_case(client: TestClient, headers: dict[str, str]) -> dict:
    response = client.post(f"/api/cases/demo/{LUNG_TEMPLATE}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _overview(client: TestClient, headers: dict[str, str], case_id: str) -> dict:
    response = client.get(f"/api/cases/{case_id}/intake-overview", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _save_draft(
    client: TestClient,
    headers: dict[str, str],
    case_id: str,
    text: str,
) -> dict:
    response = client.put(
        f"/api/cases/{case_id}/draft",
        headers=headers,
        json={"draft_text": text, "reason": "测试草稿"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _generate(client: TestClient, headers: dict[str, str], case: dict) -> dict:
    response = client.post(
        f"/api/cases/{case['id']}/drafts/generate",
        headers=headers,
        json={"case_version_id": case["current_version_id"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _review(
    client: TestClient,
    headers: dict[str, str],
    case_id: str,
    case_version_id: str,
) -> dict:
    response = client.post(
        f"/api/cases/{case_id}/review",
        headers=headers,
        json={"case_version_id": case_version_id},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _mock_model_review(monkeypatch, findings: list[dict]) -> None:
    monkeypatch.setattr(
        workbench_service,
        "get_settings",
        lambda: SimpleNamespace(
            resolved_llm_provider="openai_compatible",
            resolved_llm_model="review-test-model",
            rules_version="test-rules",
        ),
    )
    monkeypatch.setattr(
        workbench_service,
        "complete_json",
        lambda *args, **kwargs: {
            "status": "ok",
            "content": {"findings": findings},
        },
    )


def _fake_version(messages: list[dict]) -> SimpleNamespace:
    return SimpleNamespace(messages_json=messages)


def test_model_candidate_is_retained_when_locator_is_not_safe(
    monkeypatch,
):
    version = _fake_version(
        [
            {
                "id": "src-001",
                "role": "patient",
                "text": "患者询问多数情况下能否恢复。",
                "created_at": "2026-01-01T00:00:00",
            }
        ]
    )
    _mock_model_review(
        monkeypatch,
        [
            {
                "draft_sentence_id": "ds-0",
                "problem_type": "unsupported_claim",
                "severity": "info",
                "conclusion": "“多数”缺少统计支持",
                "explanation": "参考src-001，材料没有统计多数。",
                "bad_text": "多数",
                "candidate_text": "通常",
            }
        ],
    )
    items, source_mode, error = workbench_service._merge_model_findings(
        version,
        "多数患者恢复较好。",
        [],
        has_peer_materials=True,
    )
    assert source_mode == "hybrid"
    assert error is None
    assert len(items) == 1
    item = items[0]
    assert item["candidate_text"] == "通常"
    assert item["candidate_edit_type"] == "manual"
    assert item["candidate_status"] == "retained_manual"
    assert item["auto_apply_allowed"] is False
    assert "仅供人工查看" in item["manual_reason"]
    assert any(
        ref["kind"] == "model_mentioned_source"
        and ref["message_id"] == "src-001"
        and ref["verification"] == "citation_only_semantic_pending"
        for ref in item["evidence_refs"]
    )


def test_empty_model_candidate_is_not_fabricated(monkeypatch):
    version = _fake_version(
        [{"id": "src-001", "role": "patient", "text": "患者只描述了症状。"}]
    )
    _mock_model_review(
        monkeypatch,
        [
            {
                "draft_sentence_id": "ds-0",
                "problem_type": "unsupported_claim",
                "severity": "info",
                "conclusion": "需要核对",
                "explanation": "模型没有给出修改。",
                "bad_text": "多数",
                "candidate_text": None,
            }
        ],
    )
    items, _, _ = workbench_service._merge_model_findings(
        version,
        "多数患者恢复较好。",
        [],
        has_peer_materials=True,
    )
    assert items[0]["candidate_text"] is None
    assert items[0]["candidate_status"] == "none"
    assert items[0]["auto_apply_allowed"] is False
    assert "未提供候选" in items[0]["manual_reason"]


def test_ambiguous_target_keeps_candidate_and_reports_reason(monkeypatch):
    version = _fake_version(
        [{"id": "src-001", "role": "patient", "text": "材料记录不完整。"}]
    )
    _mock_model_review(
        monkeypatch,
        [
            {
                "draft_sentence_id": "ds-0",
                "problem_type": "unsupported_claim",
                "severity": "info",
                "conclusion": "目标片段重复",
                "explanation": "测试重复片段。",
                "bad_text": "多数",
                "candidate_text": "通常",
            }
        ],
    )
    items, _, _ = workbench_service._merge_model_findings(
        version,
        "多数人恢复好，但多数人仍需复查。",
        [],
        has_peer_materials=True,
    )
    assert items[0]["candidate_text"] == "通常"
    assert items[0]["candidate_edit_type"] == "manual"
    assert "仅供人工查看" in items[0]["manual_reason"]


def test_model_clinical_candidate_never_auto_applies_even_when_clause_is_unique(
    client: TestClient,
    monkeypatch,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    draft = _save_draft(
        client,
        headers,
        case["id"],
        "家属询问治疗方法，患者已确诊肺癌。",
    )
    _mock_model_review(
        monkeypatch,
        [
            {
                "draft_sentence_id": "ds-0",
                "problem_type": "unsupported_claim",
                "severity": "risk",
                "conclusion": "不能写成已确诊",
                "explanation": "现有材料没有病理结果。",
                "bad_text": "患者已确诊肺癌",
                "candidate_text": SAFE_DIAGNOSIS_PHRASE,
            }
        ],
    )
    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    finding = next(
        item
        for item in review["findings"]
        if item["problem_type"] == "unsupported_claim"
    )
    assert finding["candidate_text"] == SAFE_DIAGNOSIS_PHRASE
    assert finding["candidate_edit_type"] == "replace_clause"
    assert finding["locator"]["strategy"] == "replace_bad_text"
    assert finding["candidate_status"] == "retained_manual"
    assert finding["auto_apply_allowed"] is False
    assert "仅保留供医生核对" in finding["manual_reason"]

    applied = client.post(
        f"/api/cases/{case['id']}/apply-correction",
        headers=headers,
        json={
            "finding_id": finding["id"],
            "expected_draft_hash": draft["current_hash"],
            "expected_sentence": finding["draft_sentence_text"],
        },
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["changed"] is False
    assert body["manual_confirmation_required"] is True
    assert "正文中修改" in body["message"]
    current = client.get(
        f"/api/cases/{case['id']}/draft", headers=headers
    ).json()
    assert current["current_text"] == "家属询问治疗方法，患者已确诊肺癌。"


def test_ambiguous_duplicate_clause_is_not_replaced(
    client: TestClient,
    monkeypatch,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    draft = _save_draft(
        client,
        headers,
        case["id"],
        "多数人恢复好，但多数人仍需复查。",
    )
    _mock_model_review(
        monkeypatch,
        [
            {
                "draft_sentence_id": "ds-0",
                "problem_type": "unsupported_claim",
                "severity": "info",
                "conclusion": "“多数”缺少统计支持",
                "explanation": "测试重复片段。",
                "bad_text": "多数",
                "candidate_text": "通常",
            }
        ],
    )
    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    finding = next(
        item
        for item in review["findings"]
        if item["problem_type"] == "unsupported_claim"
    )
    assert finding["candidate_text"] == "通常"
    assert finding["candidate_status"] == "retained_manual"
    assert finding["locator"]["strategy"] == "manual"
    assert "未能唯一匹配完整子句" in finding["manual_reason"]

    applied = client.post(
        f"/api/cases/{case['id']}/apply-correction",
        headers=headers,
        json={
            "finding_id": finding["id"],
            "expected_draft_hash": draft["current_hash"],
            "expected_sentence": finding["draft_sentence_text"],
        },
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["changed"] is False
    assert body["manual_confirmation_required"] is True
    assert "未能唯一匹配完整子句" in body["message"]
    current = client.get(
        f"/api/cases/{case['id']}/draft", headers=headers
    ).json()
    assert current["current_text"] == "多数人恢复好，但多数人仍需复查。"


def test_manual_candidate_cannot_be_auto_applied(client: TestClient, monkeypatch):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    saved = _save_draft(client, headers, case["id"], "多数患者恢复较好。")
    _mock_model_review(
        monkeypatch,
        [
            {
                "draft_sentence_id": "ds-0",
                "problem_type": "unsupported_claim",
                "severity": "info",
                "conclusion": "“多数”缺少统计支持",
                "explanation": "现有材料没有统计多数。",
                "bad_text": "多数",
                "candidate_text": "通常",
            }
        ],
    )
    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    finding = next(
        item for item in review["findings"] if item["candidate_text"] == "通常"
    )
    assert finding["auto_apply_allowed"] is False
    applied = client.post(
        f"/api/cases/{case['id']}/apply-correction",
        headers=headers,
        json={
            "finding_id": finding["id"],
            "expected_draft_hash": saved["current_hash"],
            "expected_sentence": finding["draft_sentence_text"],
            "candidate_text": finding["candidate_text"],
        },
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["changed"] is False
    assert body["manual_confirmation_required"] is True
    assert "人工查看" in body["message"] or "人工修改" in body["message"]
    draft = client.get(
        f"/api/cases/{case['id']}/draft", headers=headers
    ).json()
    assert draft["current_text"] == "多数患者恢复较好。"


def test_structured_quote_is_validated_against_source(monkeypatch):
    version = _fake_version(
        [
            {
                "id": "src-001",
                "role": "patient",
                "text": "患者询问是否可以自行使用喷剂。",
            }
        ]
    )
    _mock_model_review(
        monkeypatch,
        [
            {
                "draft_sentence_id": "ds-0",
                "problem_type": "unsupported_claim",
                "severity": "info",
                "conclusion": "需要核对",
                "explanation": "参考src-001和src-999。",
                "bad_text": "自行使用",
                "candidate_text": "咨询医生后使用",
                "evidence_refs": [
                    {"message_id": "src-001", "quote": "是否可以自行使用喷剂"},
                    {"message_id": "src-001", "quote": "不存在的原文"},
                    {"message_id": "src-999", "quote": "跨病例引用"},
                ],
            }
        ],
    )
    items, _, _ = workbench_service._merge_model_findings(
        version,
        "患者自行使用喷剂。",
        [],
        has_peer_materials=True,
    )
    item = items[0]
    kinds = {ref["kind"] for ref in item["evidence_refs"]}
    assert "model_structured_ref" in kinds
    assert "model_mentioned_source" in kinds
    assert "src-999" in item["locator"]["unresolved_citations"]
    problems = item["locator"]["reference_problems"]
    assert any(
        problem["reason"] == "quote_not_found_in_source" for problem in problems
    )
    assert any(
        problem["reason"] == "source_not_found" for problem in problems
    )


def test_lung_template_has_one_question_and_exactly_17_doctor_replies(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)

    patient_messages = [m for m in case["messages"] if m["role"] == "patient"]
    doctor_messages = [m for m in case["messages"] if m["role"] == "doctor"]
    assert len(patient_messages) == 1
    assert len(doctor_messages) == 17
    assert patient_messages[0]["created_at"] is None
    assert patient_messages[0]["source_id"] == "patient-question"
    assert patient_messages[0]["source_nature"] == "患者家属提问原文"
    assert doctor_messages[0]["source_id"]
    assert doctor_messages[0]["created_at"]
    assert case["source_case_id"] == "wy_con_93464392783396864"
    assert "教育打了11天吊瓶" in patient_messages[0]["text"]
    assert "cutoff_at" not in case


def test_intake_overview_is_bound_to_version_and_states_t0_range(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    body = _overview(client, headers, case["id"])

    assert body["status"] == "succeeded"
    assert body["source_mode"] == "rule_demo"
    assert body["case_version_id"] == case["current_version_id"]
    assert body["range"]["case_version_id"] == case["current_version_id"]
    assert (
        "T0包含本文件所列全部咨询文字，不代表真实入院截止点"
        in body["range"]["cutoff_basis"]
    )
    assert body["range"]["starts_at"]
    assert len(body["range"]["included_message_ids"]) == 18
    assert len(body["concerns"]) >= 4
    assert {item["status"] for item in body["concerns"]} >= {
        "addressed",
        "partially_addressed",
        "needs_information",
    }


def test_generate_preset_then_correct_draft_has_no_rule_findings(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    generated = _generate(client, headers, case)

    assert generated["status"] == "preset"
    assert generated["source_mode"] == "teaching_preset"
    text = generated["draft"]["current_text"]
    assert SAFE_DIAGNOSIS_PHRASE in text
    assert "现有资料不能认定患者已确诊肺癌。" in text
    assert "家属述曾接受11天输液治疗" not in text
    assert text.count("患者已确诊肺癌") == 1
    assert "不能认定患者已确诊肺癌" in text
    assert "患者尚未经病理确诊" not in text
    assert "抗感染治疗11天无效" not in text

    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    assert review["source_mode"] == "rule"
    assert review["findings"] == []
    assert review["summary"]["risk_count"] == 0
    assert review["summary"]["note"] == ""
    assert review["summary"]["result_basis"] == "rule_only"
    assert review["summary"]["peer_dimension_checked"] is True


def test_review_without_prior_doctor_materials_skips_peer_dimension(
    client: TestClient,
):
    headers = login_headers(client)
    created = client.post(
        "/api/cases",
        headers=headers,
        json={
            "title": "无前序回复的新咨询",
            "patient_question": "咳嗽反复两周，现有检查还不能确认原因，需要补充什么资料？",
        },
    )
    assert created.status_code == 200, created.text
    case = created.json()
    _save_draft(
        client,
        headers,
        case["id"],
        "目前能看到的只有您提供的问诊文字，咳嗽原因仍需结合检查进一步核实。",
    )
    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    assert review["summary"]["peer_dimension_checked"] is False
    assert all(item["peer_note"] is None for item in review["findings"])


def test_constructed_draft_flags_only_the_bad_clause_and_preserves_prefix(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    draft = _save_draft(
        client,
        headers,
        case["id"],
        "病例特点：家属询问治疗方法，患者已确诊肺癌。\n\n"
        "拟诊讨论：患者尚未接受病理检查。\n\n"
        "诊疗计划：建议尽快治疗。",
    )
    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    types = {item["problem_type"] for item in review["findings"]}
    assert "certainty_upgrade" in types
    assert "pathology_absence_assertion" in types

    certainty = next(
        item
        for item in review["findings"]
        if item["problem_type"] == "certainty_upgrade"
    )
    assert certainty["candidate_text"] == SAFE_DIAGNOSIS_PHRASE

    applied = client.post(
        f"/api/cases/{case['id']}/apply-correction",
        headers=headers,
        json={
            "finding_id": certainty["id"],
            "expected_draft_hash": draft["current_hash"],
            "expected_sentence": certainty["draft_sentence_text"],
        },
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["changed"] is True
    assert body["manual_confirmation_required"] is False
    updated = body["draft"]["current_text"]
    assert "家属询问治疗方法，" in updated
    assert SAFE_DIAGNOSIS_PHRASE in updated
    assert "患者已确诊肺癌" not in updated
    assert "所有正确内容均已保留" not in (body["message"] or "")
    assert "仅替换定位到的错误子句" in (body["message"] or "")

    recheck = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    assert "certainty_upgrade" not in {
        item["problem_type"] for item in recheck["findings"]
    }


def test_negative_conditional_and_quoted_doctor_opinion_are_not_flagged(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    _save_draft(
        client,
        headers,
        case["id"],
        "现有资料不能认定患者已确诊肺癌。\n"
        "当前在未获得病理和完整分期前，不宜将CT倾向性意见直接等同于确诊。\n"
        "当前材料未显示病理结果，不能写成患者未做病理。\n"
        "不能据此写成患者未做病理；是否已行病理检查需核实。\n"
        "如果病理确诊肺癌，再讨论分期与治疗。\n"
        "医生认为可能为肺癌。\n"
        "家属转述医生称患者已确诊肺癌。",
    )
    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    assert not {
        item["problem_type"]
        for item in review["findings"]
    } & {
        "certainty_upgrade",
        "pathology_absence_assertion",
        "recommendation_as_completed",
    }


def test_model_review_suppresses_context_dependent_certainty_findings(
    client: TestClient,
    monkeypatch,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    draft_text = (
        "当前在未获得病理和完整分期前，不宜将CT倾向性意见直接等同于确诊。\n"
        "如果病理确诊肺癌，再讨论分期与治疗。\n"
        "医生认为可能为肺癌。\n"
        "家属转述医生称患者已确诊肺癌。\n"
        "患者已确诊肺癌。"
    )
    _save_draft(client, headers, case["id"], draft_text)
    sentences = split_review_sentences(draft_text)
    bad_sentence = next(item for item in sentences if item.text == "患者已确诊肺癌。")
    model_findings = [
        {
            "draft_sentence_id": item.id,
            "problem_type": "certainty_change",
            "severity": "warning",
            "conclusion": "模型认为确定性发生变化",
            "explanation": "测试模型提示",
            "bad_text": "",
            "candidate_text": None,
        }
        for item in sentences
            if item.text in {
                "当前在未获得病理和完整分期前，不宜将CT倾向性意见直接等同于确诊。",
                "如果病理确诊肺癌，再讨论分期与治疗。",
                "医生认为可能为肺癌。",
                "家属转述医生称患者已确诊肺癌。",
                bad_sentence.text,
            }
    ]
    monkeypatch.setattr(
        workbench_service,
        "get_settings",
        lambda: SimpleNamespace(
            resolved_llm_provider="openai_compatible",
            resolved_llm_model="review-test-model",
            rules_version="test-rules",
        ),
    )
    monkeypatch.setattr(
        workbench_service,
        "complete_json",
        lambda *args, **kwargs: {
            "status": "ok",
            "content": {"findings": model_findings},
        },
    )

    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    assert review["source_mode"] == "hybrid"
    certainty_changes = [
        item
        for item in review["findings"]
        if item["problem_type"] == "certainty_change"
    ]
    assert len(certainty_changes) == 1
    assert certainty_changes[0]["draft_sentence_text"] == "患者已确诊肺癌。"
    assert "当前在未获得病理和完整分期前，不宜将CT倾向性意见直接等同于确诊。" not in {
        item["draft_sentence_text"] for item in certainty_changes
    }


def test_review_rejects_late_result_when_draft_changed_during_review(
    client: TestClient,
    monkeypatch,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    _save_draft(client, headers, case["id"], "患者已确诊肺癌。")
    state = {"edited": False}

    def fake_complete(system, user, settings, **kwargs):
        if not state["edited"]:
            state["edited"] = True
            edited = client.put(
                f"/api/cases/{case['id']}/draft",
                headers=headers,
                json={"draft_text": "医生修改：患者已确诊肺癌。", "reason": "并发编辑"},
            )
            assert edited.status_code == 200, edited.text
        return {"status": "ok", "content": {"findings": []}}

    monkeypatch.setattr(
        workbench_service,
        "get_settings",
        lambda: SimpleNamespace(
            resolved_llm_provider="openai_compatible",
            resolved_llm_model="review-test-model",
            rules_version="test-rules",
        ),
    )
    monkeypatch.setattr(workbench_service, "complete_json", fake_complete)

    response = client.post(
        f"/api/cases/{case['id']}/review",
        headers=headers,
        json={"case_version_id": case["current_version_id"]},
    )
    assert response.status_code == 409
    assert "迟到结果未写入" in response.json()["detail"]


def test_stale_hash_cannot_apply_old_correction(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    draft = _save_draft(
        client,
        headers,
        case["id"],
        "患者已确诊肺癌。",
    )
    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    certainty = next(
        item
        for item in review["findings"]
        if item["problem_type"] == "certainty_upgrade"
    )
    _save_draft(
        client,
        headers,
        case["id"],
        "医生已修改：患者已确诊肺癌。",
    )
    applied = client.post(
        f"/api/cases/{case['id']}/apply-correction",
        headers=headers,
        json={
            "finding_id": certainty["id"],
            "expected_draft_hash": draft["current_hash"],
            "expected_sentence": certainty["draft_sentence_text"],
        },
    )
    assert applied.status_code == 409
    assert "重新审阅" in applied.json()["detail"]


def test_confirmation_is_bound_to_exact_draft_hash_and_version(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    generated = _generate(client, headers, case)
    _review(client, headers, case["id"], case["current_version_id"])
    draft = generated["draft"]

    confirmed = client.post(
        f"/api/cases/{case['id']}/confirm",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_text_hash": draft["current_hash"],
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["confirmed_text"] == draft["current_text"]

    current = client.get(
        f"/api/cases/{case['id']}/confirmation",
        headers=headers,
    )
    assert current.status_code == 200
    assert current.json()["text_hash"] == draft["current_hash"]

    edited = _save_draft(
        client,
        headers,
        case["id"],
        draft["current_text"] + "\n医生补充：待病理结果回报后复核。",
    )
    stale = client.get(
        f"/api/cases/{case['id']}/confirmation",
        headers=headers,
    )
    assert stale.status_code == 200
    assert stale.json() is None

    blocked = client.post(
        f"/api/cases/{case['id']}/confirm",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_text_hash": draft["current_hash"],
        },
    )
    assert blocked.status_code == 409

    _review(client, headers, case["id"], case["current_version_id"])
    reconfirmed = client.post(
        f"/api/cases/{case['id']}/confirm",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_text_hash": edited["current_hash"],
        },
    )
    assert reconfirmed.status_code == 200


def test_supplement_creates_new_version_and_overview_refresh(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    response = client.post(
        f"/api/cases/{case['id']}/supplements",
        headers=headers,
        json={
            "content": "家属补录：尚未拿到病理报告，具体检查时间待确认。",
            "role": "patient",
            "source_type": "family_dictation",
            "source_nature": "家属补录",
            "uploader_name": "接诊医生",
            "original_author": "患者家属",
        },
    )
    assert response.status_code == 200, response.text
    supplement = response.json()
    assert supplement["case_version_id"] != case["current_version_id"]
    assert supplement["speaker_name"] == "患者（人工补录）"
    assert supplement["original_author"] == "患者家属"
    assert supplement["uploader_name"] == "接诊医生"

    detail = client.get(f"/api/cases/{case['id']}", headers=headers).json()
    assert detail["current_version_id"] == supplement["case_version_id"]
    assert detail["version_no"] == 2
    added = detail["messages"][-1]
    assert added["source_nature"] == "家属补录"
    assert added["uploader_name"] == "接诊医生"
    assert added["original_author"] == "患者家属"
    assert added["created_at"] is None

    refreshed = _overview(client, headers, case["id"])
    assert refreshed["case_version_id"] == supplement["case_version_id"]
    assert any(
        concern["id"] == "concern-supplement"
        for concern in refreshed["concerns"]
    )
    assert any(
        "人工补录" in item for item in refreshed["overview"]["course"]
    )

    replay = client.post(
        f"/api/cases/{case['id']}/replay",
        headers=headers,
        json={
            "focus_message_id": case["messages"][-1]["id"],
            "review_context": "replay",
        },
    )
    assert replay.status_code == 200, replay.text
    visible_ids = [item["id"] for item in replay.json()["visible_messages"]]
    assert supplement["message_id"] not in visible_ids


def test_workbench_export_matches_current_draft_and_keeps_provenance(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    generated = _generate(client, headers, case)
    _review(client, headers, case["id"], case["current_version_id"])
    draft = generated["draft"]
    client.post(
        f"/api/cases/{case['id']}/confirm",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_text_hash": draft["current_hash"],
        },
    )

    response = client.get(
        f"/api/cases/{case['id']}/workbench-export?format=json",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    exported = json.loads(response.json()["content"])
    assert exported["draft"]["text"] == draft["current_text"]
    assert exported["confirmation"]["text_hash"] == draft["current_hash"]
    assert len(exported["messages"]) == 18
    first = exported["messages"][0]
    assert first["role"] == "patient"
    assert first["created_at"] is None
    assert first["source_nature"] == "患者家属提问原文"
    assert first["text"]
    assert "【来源角色】patient" in first["content"]
    assert "【可用时间】未提供" in first["content"]
    assert "【来源性质】患者家属提问原文" in first["content"]
    assert exported["case_version"]["cutoff_note"].startswith("T0包含本文件所列全部咨询文字")


def test_case_isolation_for_generation_and_versions(
    client: TestClient,
):
    headers = login_headers(client)
    first = _create_lung_case(client, headers)
    second = _create_lung_case(client, headers)
    _generate(client, headers, first)

    second_detail = client.get(
        f"/api/cases/{second['id']}",
        headers=headers,
    ).json()
    assert second_detail["draft"]["current_text"] == ""
    versions = client.get(
        f"/api/cases/{first['id']}/draft-versions",
        headers=headers,
    )
    assert versions.status_code == 200
    assert len(versions.json()) >= 2
    second_versions = client.get(
        f"/api/cases/{second['id']}/draft-versions",
        headers=headers,
    )
    assert second_versions.status_code == 200
    assert len(second_versions.json()) == 1


def test_generation_prompt_has_no_copyable_writer_rules():
    case = SimpleNamespace(title="教学病例", template_key=None)
    version = SimpleNamespace(
        version_no=1,
        messages_json=[
            {
                "id": "p1",
                "role": "patient",
                "speaker_name": "家属",
                "created_at": None,
                "source_nature": "患者家属提问原文",
                "text": "请问是否确诊？",
            }
        ],
    )
    prompt = workbench_service._generation_prompt(case, version, [])
    assert "不能写成" not in prompt
    assert "不得写成" not in prompt
    assert "可以直接发给家属" in prompt
    assert "病例特点" not in prompt
    assert "拟诊讨论" not in prompt
    assert "诊疗计划" not in prompt
    assert "有医生回复提到/认为" in prompt
    assert "补问最多两项" in prompt
    assert "不要主动罗列增强CT、穿刺" in prompt
    assert "第一人称" in prompt
    assert "用“我们”“我”" in prompt
    assert "把医生当成第三方" in prompt


def test_doctor_voice_cleanup_removes_third_person_meta_phrases():
    text = (
        "拿到这些信息后，医生才能更准确地判断下一步沟通重点。"
        "这些信息能帮助医生判断。"
    )
    cleaned = workbench_service._normalize_doctor_voice(text)
    assert "医生才能" not in cleaned
    assert "帮助医生" not in cleaned
    assert "我们才能更准确地判断" in cleaned
    assert "帮助我们判断" in cleaned


def test_preset_draft_has_no_writer_meta_language(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    generated = _generate(client, headers, case)
    text = generated["draft"]["current_text"]
    assert "不能把医生推测写成" not in text
    assert "不能写成" not in text
    assert "帮助医生" not in text
    assert "帮助我们" in text


def test_writer_meta_language_requires_manual_edit(
    client: TestClient,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    draft = _save_draft(
        client,
        headers,
        case["id"],
        "诊疗计划：以上均为待安排建议，不能写成已完成。",
    )
    review = _review(
        client,
        headers,
        case["id"],
        case["current_version_id"],
    )
    meta = next(
        item for item in review["findings"] if item["problem_type"] == "writer_meta"
    )
    assert meta["severity"] == "info"
    assert meta["candidate_text"] is None

    applied = client.post(
        f"/api/cases/{case['id']}/apply-correction",
        headers=headers,
        json={
            "finding_id": meta["id"],
            "expected_draft_hash": draft["current_hash"],
            "expected_sentence": meta["draft_sentence_text"],
        },
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["changed"] is False
    assert body["manual_confirmation_required"] is True


def _mock_polish_and_alignment(monkeypatch, polished_text: str, verdict: str, issues=None):
    def fake_complete(system, user, settings, **kwargs):
        if "事实含义核对器" in system:
            return {
                "status": "ok",
                "content": {"verdict": verdict, "issues": issues or []},
            }
        return {
            "status": "ok",
            "model_name": "polish-test-model",
            "content": {"polished_text": polished_text},
        }

    monkeypatch.setattr(
        workbench_service,
        "get_settings",
        lambda: SimpleNamespace(
            resolved_llm_provider="openai_compatible",
            resolved_llm_model="polish-test-model",
            rules_version="test-rules",
        ),
    )
    monkeypatch.setattr(workbench_service, "complete_json", fake_complete)


def test_polish_passes_safe_rephrase_without_keyword_rejection(
    client: TestClient,
    monkeypatch,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    original = "家属希望了解目前能否确诊。当前材料尚无法确认是否已经确诊，病理相关检查及结果仍需核实。"
    draft = _save_draft(client, headers, case["id"], original)
    polished = "家属希望了解当前能否确诊。目前还需要进一步核实诊断，病理相关检查及结果仍需确认。"
    _mock_polish_and_alignment(monkeypatch, polished, "preserved")

    response = client.post(
        f"/api/cases/{case['id']}/drafts/polish",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_draft_hash": draft["current_hash"],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "succeeded", body
    assert body["check_status"] == "passed"
    assert body["polished_text"] == polished


def test_polish_rejects_certainty_upgrade_despite_similar_length(
    client: TestClient,
    monkeypatch,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    original = "家属询问后续处理。是否已经做过病理尚不清楚，建议先核对报告后再判断。"
    draft = _save_draft(client, headers, case["id"], original)
    polished = "家属询问后续处理。还没有做过病理检查，建议先核对报告后再判断。"
    _mock_polish_and_alignment(
        monkeypatch,
        polished,
        "changed",
        [
            {
                "type": "certainty",
                "original": "是否已经做过病理尚不清楚",
                "polished": "还没有做过病理",
                "reason": "未知被改成明确否定",
            }
        ],
    )

    response = client.post(
        f"/api/cases/{case['id']}/drafts/polish",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_draft_hash": draft["current_hash"],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["check_status"] == "changed"
    assert body["constraint_changes"]


def test_apply_polish_blocks_stale_draft(
    client: TestClient,
    monkeypatch,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    original = "家属希望了解目前能否确诊。当前材料尚无法确认是否已经确诊，病理相关检查及结果仍需核实。"
    draft = _save_draft(client, headers, case["id"], original)
    polished = "家属希望了解当前能否确诊。目前还需要进一步核实诊断，病理相关检查及结果仍需确认。"
    _mock_polish_and_alignment(monkeypatch, polished, "preserved")

    _save_draft(client, headers, case["id"], original + "\n医生补充。")
    response = client.post(
        f"/api/cases/{case['id']}/drafts/apply-polish",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_draft_hash": draft["current_hash"],
            "original_text": original,
            "polished_text": polished,
        },
    )
    assert response.status_code == 409
    assert "重新润色" in response.json()["detail"]


def test_applied_polish_clears_confirmation_and_marks_review_stale(
    client: TestClient,
    monkeypatch,
):
    headers = login_headers(client)
    case = _create_lung_case(client, headers)
    generated = _generate(client, headers, case)
    draft = generated["draft"]
    _review(client, headers, case["id"], case["current_version_id"])
    confirmed = client.post(
        f"/api/cases/{case['id']}/confirm",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_text_hash": draft["current_hash"],
        },
    )
    assert confirmed.status_code == 200, confirmed.text

    sentences = [line.strip() for line in draft["current_text"].split("\n") if line.strip()]
    polished = "\n".join(reversed(sentences))
    _mock_polish_and_alignment(monkeypatch, polished, "preserved")
    applied = client.post(
        f"/api/cases/{case['id']}/drafts/apply-polish",
        headers=headers,
        json={
            "case_version_id": case["current_version_id"],
            "expected_draft_hash": draft["current_hash"],
            "original_text": draft["current_text"],
            "polished_text": polished,
        },
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["changed"] is True
    assert body["review_stale"] is True
    assert body["confirmation_cleared"] is True

    current = client.get(
        f"/api/cases/{case['id']}/confirmation",
        headers=headers,
    )
    assert current.status_code == 200
    assert current.json() is None
