from __future__ import annotations

from fastapi.testclient import TestClient

from .helpers import login_headers


def test_login_success_and_wrong_password(client: TestClient):
    ok = client.post(
        "/api/auth/login",
        json={"username": "demo", "password": "demo1234"},
    )
    assert ok.status_code == 200
    assert ok.json()["user"]["username"] == "demo"
    assert ok.json()["token"]

    bad = client.post(
        "/api/auth/login",
        json={"username": "demo", "password": "wrong"},
    )
    assert bad.status_code == 401


def test_demo_templates_listed(client: TestClient):
    headers = login_headers(client)
    response = client.get("/api/demo/templates", headers=headers)
    assert response.status_code == 200
    keys = {item["key"] for item in response.json()}
    assert "demo_respiratory_multi_doctor" in keys
    assert "demo_respiratory_single_doctor" in keys
    assert "demo_rhinitis_consultation" in keys
    assert "demo_mastitis_lactation_consultation" in keys
    assert "demo_child_cough_vomiting_consultation" in keys


def test_history_consult_templates_keep_roles_and_times(client: TestClient):
    headers = login_headers(client)
    expected = {
        "demo_rhinitis_consultation": ("wy_con_27504675846651905", "2018-10-13T14:22:04+08:00"),
        "demo_mastitis_lactation_consultation": ("wy_con_80599671982112771", "2019-08-02T15:03:22+08:00"),
        "demo_child_cough_vomiting_consultation": ("wy_con_259683", "2018-04-30T23:40:34+08:00"),
    }
    for key, (case_id, patient_time) in expected.items():
        detail = client.get(f"/api/demo/templates/{key}", headers=headers)
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["messages"][0]["role"] == "patient"
        assert body["messages"][0]["created_at"] == patient_time
        assert body["messages"][0]["text"] == body["patient_question"]
        assert all(item["role"] == "doctor" for item in body["messages"][1:])
        assert len(body["messages"]) > 2


def test_create_and_load_demo_case(client: TestClient):
    headers = login_headers(client)
    created = client.post(
        "/api/cases/demo/demo_respiratory_multi_doctor",
        headers=headers,
    )
    assert created.status_code == 200, created.text
    body = created.json()
    case_id = body["id"]
    assert body["version_no"] == 1
    assert len(body["messages"]) == 7
    assert body["draft"]["current_text"].startswith("患者目前咳嗽伴发热")

    detail = client.get(f"/api/cases/{case_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["id"] == case_id
    assert len(detail.json()["messages"]) == 7

    draft = client.get(f"/api/cases/{case_id}/draft", headers=headers)
    assert draft.status_code == 200
    assert draft.json()["case_id"] == case_id


def test_replay_scope_excludes_focus_later_and_same_time(client: TestClient):
    headers = login_headers(client)
    created = client.post(
        "/api/cases/demo/demo_respiratory_multi_doctor",
        headers=headers,
    ).json()
    case_id = created["id"]
    response = client.post(
        f"/api/cases/{case_id}/replay",
        headers=headers,
        json={"focus_message_id": "wy-a-2003-focus"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["cutoff_at"] == "2026-10-01T09:00:00+00:00"
    assert body["prior_answer_message_ids"] == ["wy-a-2001", "wy-a-2002"]
    assert body["patient_message_ids"] == ["wy-q-1001"]
    visible_ids = [m["id"] for m in body["visible_messages"]]
    assert visible_ids == ["wy-q-1001", "wy-a-2001", "wy-a-2002"]
    assert body["order_quality"] == "ok"

    excluded = body["exclusion_reasons"]
    assert "wy-a-2003-focus" in excluded
    assert "wy-a-2004-same-time" in excluded
    assert "wy-p-1002" in excluded
    assert "wy-a-2005-future" in excluded
    assert "同时刻" in excluded["wy-a-2004-same-time"]
    assert "晚于焦点" in excluded["wy-p-1002"]


def test_replay_unknown_focus_returns_404(client: TestClient):
    headers = login_headers(client)
    case_id = client.post(
        "/api/cases/demo/demo_respiratory_multi_doctor",
        headers=headers,
    ).json()["id"]
    response = client.post(
        f"/api/cases/{case_id}/replay",
        headers=headers,
        json={"focus_message_id": "not-exists"},
    )
    assert response.status_code == 404


def test_case_isolation_between_users(client: TestClient):
    demo_headers = login_headers(client, "demo", "demo1234")
    judge_headers = login_headers(client, "judge", "judge1234")
    demo_case = client.post(
        "/api/cases/demo/demo_respiratory_multi_doctor",
        headers=demo_headers,
    ).json()
    judge_case = client.post(
        "/api/cases/demo/demo_respiratory_multi_doctor",
        headers=judge_headers,
    ).json()
    assert demo_case["id"] != judge_case["id"]

    forbidden = client.get(f"/api/cases/{demo_case['id']}", headers=judge_headers)
    assert forbidden.status_code == 404
    replay = client.post(
        f"/api/cases/{demo_case['id']}/replay",
        headers=judge_headers,
        json={"focus_message_id": "wy-a-2003-focus"},
    )
    assert replay.status_code == 404


def test_case_restored_after_reload(client: TestClient):
    headers = login_headers(client)
    case_id = client.post(
        "/api/cases/demo/demo_respiratory_multi_doctor",
        headers=headers,
    ).json()["id"]
    first = client.get(f"/api/cases/{case_id}", headers=headers).json()
    second = client.get(f"/api/cases/{case_id}", headers=headers).json()
    assert first["id"] == second["id"]
    assert first["messages"] == second["messages"]
    assert first["draft"] == second["draft"]


LUNG_TEMPLATE = "demo_lung_uncertainty_consultation"


def test_create_consultation_from_question_only_starts_blank(client: TestClient):
    headers = login_headers(client)
    created = client.post(
        "/api/cases",
        headers=headers,
        json={
            "patient_question": "家属询问：父亲反复咳嗽，CT提示疑似肺癌，是否已经确诊？",
            "department": "呼吸内科",
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["id"]
    assert body["title"].startswith("家属询问")
    assert body["version_no"] == 1
    assert body["draft"]["current_text"] == ""
    assert body["draft"]["version_no"] == 1
    assert len(body["messages"]) == 1
    patient = body["messages"][0]
    assert patient["role"] == "patient"
    assert patient["created_at"] is None
    assert patient["source_nature"] == "本次问题原文"
    assert patient["original_author"] == "患者/家属"
    assert patient["uploader_name"]

    confirmation = client.get(
        f"/api/cases/{body['id']}/confirmation",
        headers=headers,
    )
    assert confirmation.status_code == 200
    assert confirmation.json() is None


def test_create_consultation_preserves_material_provenance(client: TestClient):
    headers = login_headers(client)
    created = client.post(
        "/api/cases",
        headers=headers,
        json={
            "title": "反复咳嗽待核病例",
            "patient_question": "家属询问是否已确诊，以及下一步应补充哪些资料。",
            "materials": [
                {
                    "role": "doctor",
                    "source_id": "wy-a-2001",
                    "speaker_name": "既往接诊医生",
                    "content": "建议结合影像与病理结果进一步明确诊断。",
                    "source_time": "2019-10-12T15:04:32+08:00",
                    "source_nature": "既往医生回复摘录",
                    "original_author": "呼吸科医生",
                },
                {
                    "role": "patient",
                    "speaker_name": "患者家属",
                    "content": "另一家医院复查后说法不同。",
                },
            ],
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["title"] == "反复咳嗽待核病例"
    assert len(body["messages"]) == 3
    doctor = next(m for m in body["messages"] if m["role"] == "doctor")
    assert doctor["created_at"] == "2019-10-12T15:04:32+08:00"
    assert doctor["source_nature"] == "既往医生回复摘录"
    assert doctor["original_author"] == "呼吸科医生"
    assert doctor["speaker_name"] == "既往接诊医生"
    assert doctor["source_id"] == "wy-a-2001"
    patient_material = next(
        m for m in body["messages"] if m["source_id"] == "material-2"
    )
    assert patient_material["created_at"] is None
    assert patient_material["role"] == "patient"
    assert patient_material["original_author"] == "患者家属"
    assert body["messages"][0]["created_at"] is None


def test_imported_demo_materials_can_be_organized_and_generated(
    client: TestClient,
):
    headers = login_headers(client)
    template = client.get(
        f"/api/demo/templates/{LUNG_TEMPLATE}",
        headers=headers,
    )
    assert template.status_code == 200, template.text
    source = template.json()
    assert source["key"] == LUNG_TEMPLATE
    assert len(source["messages"]) == 18
    assert "seed_draft_text" not in source
    assert "demo_draft_text" not in source
    assert "overview" not in source

    question = next(m for m in source["messages"] if m["role"] == "patient")
    doctors = [m for m in source["messages"] if m["role"] == "doctor"]
    created = client.post(
        "/api/cases",
        headers=headers,
        json={
            "title": "导入演示材料的新咨询",
            "patient_question": question["text"],
            "materials": [
                {
                    "source_id": m.get("source_id"),
                    "role": "doctor",
                    "speaker_name": m.get("speaker_name"),
                    "content": m["text"],
                    "source_time": m.get("created_at"),
                    "source_nature": m.get("source_nature"),
                    "original_author": m.get("original_author"),
                }
                for m in doctors
            ],
        },
    )
    assert created.status_code == 200, created.text
    case = created.json()
    assert case["draft"]["current_text"] == ""
    assert len(case["messages"]) == 18
    imported_doctor_ids = {
        message["source_id"]
        for message in case["messages"]
        if message["role"] == "doctor"
    }
    expected_doctor_ids = {
        message["source_id"]
        for message in doctors
        if message.get("source_id")
    }
    assert imported_doctor_ids == expected_doctor_ids

    overview = client.get(
        f"/api/cases/{case['id']}/intake-overview",
        headers=headers,
    )
    assert overview.status_code == 200, overview.text
    assert overview.json()["case_version_id"] == case["current_version_id"]

    generated = client.post(
        f"/api/cases/{case['id']}/drafts/generate",
        headers=headers,
        json={"case_version_id": case["current_version_id"]},
    )
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["status"] == "preset"
    assert body["draft"]["current_text"]
