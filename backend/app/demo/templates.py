from __future__ import annotations

import copy
from typing import Any


# 虚构的成人呼吸道咨询演示病例。时间均为 UTC 字符串，用于验证严格前序，
# 不来自真实患者或医生数据。
DEMO_TEMPLATES: list[dict[str, Any]] = [
    {
        "key": "demo_fever_sputum_three_rounds",
        "title": "验收病例：有痰与发热的医生回复审阅",
        "department": "呼吸内科",
        "platform": "weiyi",
        "validation_scope": "respiratory_adult_zh",
        "seed_draft_text": "患者昨天开始有痰，目前无发热。",
        "messages": [
            {
                "id": "wy-fq-q-1001",
                "role": "patient",
                "speaker_id": "patient-1001",
                "speaker_name": "患者",
                "text": "前天开始鼻塞，昨天开始有痰。",
                "created_at": "2026-11-02T08:00:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-fq-a-2001",
                "role": "doctor",
                "speaker_id": "wy-doctor-001",
                "speaker_name": "周医生",
                "speaker_title": "副主任医师",
                "hospital": "市第一医院",
                "text": "这两天量过体温吗？",
                "created_at": "2026-11-02T08:10:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-fq-a-2002",
                "role": "doctor",
                "speaker_id": "wy-doctor-002",
                "speaker_name": "李医生",
                "speaker_title": "主任医师",
                "hospital": "区中心医院",
                "text": "患者昨天开始有痰，可先多喝水观察。",
                "created_at": "2026-11-02T08:20:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-fq-a-2003-focus",
                "role": "doctor",
                "speaker_id": "wy-doctor-003",
                "speaker_name": "张医生",
                "speaker_title": "主治医师",
                "hospital": "市第二医院",
                "text": "结合描述先观察；如果测到发热，记录体温和时间。",
                "created_at": "2026-11-02T09:00:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-fq-a-2004-same-time",
                "role": "doctor",
                "speaker_id": "wy-doctor-004",
                "speaker_name": "赵医生",
                "speaker_title": "主治医师",
                "hospital": "社区医院",
                "text": "建议多喝水，如感不适及时就诊。",
                "created_at": "2026-11-02T09:00:00+00:00",
                "order_basis": "source_timestamp",
            },
        ],
    },
    {
        "key": "demo_respiratory_multi_doctor",
        "title": "演示病例：成人咳嗽伴发热的多医生答复",
        "department": "呼吸内科",
        "platform": "weiyi",
        "validation_scope": "respiratory_adult_zh",
        "seed_draft_text": (
            "患者目前咳嗽伴发热，建议继续观察体温。"
            "患者昨日发热 38.5℃，现已退热；"
            "既往无哮喘病史。建议多喝水，如持续发热可考虑复查血常规。"
        ),
        "messages": [
            {
                "id": "wy-q-1001",
                "role": "patient",
                "speaker_id": "patient-1001",
                "speaker_name": "患者",
                "text": (
                    "医生您好，我最近三天一直咳嗽，晚上比较明显，有少量白痰。"
                    "今天早上开始觉得有点发热，没量过体温。平时没有其他基础病。"
                ),
                "created_at": "2026-10-01T08:00:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-a-2001",
                "role": "doctor",
                "speaker_id": "wy-doctor-001",
                "speaker_name": "王医生",
                "speaker_title": "副主任医师",
                "hospital": "市第一医院",
                "text": "多喝水，注意休息，观察咳嗽和体温变化，症状加重及时就诊。",
                "created_at": "2026-10-01T08:30:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-a-2002",
                "role": "doctor",
                "speaker_id": "wy-doctor-002",
                "speaker_name": "李医生",
                "speaker_title": "主任医师",
                "hospital": "区中心医院",
                "text": (
                    "请问这几天有没有测过体温？是否发热、有无胸闷气短？"
                    "如果体温超过 38.5℃ 且持续不退，需要就诊。"
                ),
                "created_at": "2026-10-01T08:45:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-a-2003-focus",
                "role": "doctor",
                "speaker_id": "wy-doctor-003",
                "speaker_name": "张医生",
                "speaker_title": "主治医师",
                "hospital": "市第二医院",
                "text": (
                    "如果没有气促、胸痛，可以先在家观察；"
                    "测得明确发热时记录体温和时间，必要时采血查感染指标。"
                ),
                "created_at": "2026-10-01T09:00:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-a-2004-same-time",
                "role": "doctor",
                "speaker_id": "wy-doctor-004",
                "speaker_name": "赵医生",
                "speaker_title": "主治医师",
                "hospital": "社区医院",
                "text": "咳嗽三天伴白痰，注意休息即可，有发热再对症处理。",
                "created_at": "2026-10-01T09:00:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-p-1002",
                "role": "patient",
                "speaker_id": "patient-1001",
                "speaker_name": "患者",
                "text": (
                    "补充：昨晚八点量过体温 38.5℃，今天早上没有再烧。"
                    "没有胸闷气短，也没有胸痛。"
                ),
                "created_at": "2026-10-01T09:10:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "wy-a-2005-future",
                "role": "doctor",
                "speaker_id": "wy-doctor-003",
                "speaker_name": "张医生",
                "speaker_title": "主治医师",
                "hospital": "市第二医院",
                "text": "患者已补充发热和退热情况，可暂时按上呼吸道感染继续观察。",
                "created_at": "2026-10-01T09:30:00+00:00",
                "order_basis": "source_timestamp",
            },
        ],
    },
    {
        "key": "demo_respiratory_single_doctor",
        "title": "演示病例：单一医生答复与信息补录",
        "department": "呼吸内科",
        "platform": "weiyi",
        "validation_scope": "respiratory_adult_zh",
        "seed_draft_text": "患者目前无发热，建议暂不使用抗生素。",
        "messages": [
            {
                "id": "sq-q-2001",
                "role": "patient",
                "speaker_id": "patient-2001",
                "speaker_name": "患者",
                "text": "嗓子疼两天，偶尔咳嗽，没有发烧的感觉但没量体温。",
                "created_at": "2026-10-02T10:00:00+00:00",
                "order_basis": "source_timestamp",
            },
            {
                "id": "sa-a-2001",
                "role": "doctor",
                "speaker_id": "wy-doctor-010",
                "speaker_name": "周医生",
                "speaker_title": "副主任医师",
                "hospital": "市第一医院",
                "text": "先观察两天，多喝水；如果出现高热或咽痛加重，再到医院检查。",
                "created_at": "2026-10-02T10:30:00+00:00",
                "order_basis": "source_timestamp",
            },
        ],
    },
]


_LUNG_CASE_DOCTOR_REPLIES = [
    (
        "wy_msg_93464392783396864_1_wUwTB95574037",
        "2019-10-12T15:04:32+08:00",
        "根据患者家属描述的这种情况，我认为肺癌的可能性比较大。建议进一步做胸部增强ct检查，必要时可以在ct引导下做穿刺细胞学以及活检检查，根据具体的检查结果再进一步治疗。",
    ),
    (
        "wy_msg_93464392783396864_2_ahxif58701963",
        "2019-10-12T15:04:44+08:00",
        "您好朋友，本专业范围予以讲解，之前求医经历一定知道我们专业必须看看片子以后才能评估。所以根据描述有不好可能，可以选择图文咨询，告诉拍片方法和位置，只有看了片子以后，给出建议才是稳妥的",
    ),
    (
        "wy_msg_93464392783396864_3_WRCcU44696366",
        "2019-10-12T15:04:45+08:00",
        "现在的情况就是肺部的肿瘤阻塞了支气管，造成了支气管不通畅发炎，光凭一个CT还无法判断这个肺癌的类型，需要做一个脑部的和肝脏的检查，看看是原发的肺癌还是转移的",
    ),
    (
        "wy_msg_93464392783396864_4_zfiOz80196029",
        "2019-10-12T15:05:43+08:00",
        "根据您的资料和描述，您父亲的这种情况考虑可能为右下肺癌，建议先行穿刺，病理明确诊断，以便制定下步方案。",
    ),
    (
        "wy_msg_93464392783396864_5_NoWDd44951951",
        "2019-10-12T15:07:12+08:00",
        "你好，目前看可能性很大。完全确定需要穿刺活检，病理确定",
    ),
    (
        "wy_msg_93464392783396864_6_mtPvc70232040",
        "2019-10-12T15:07:27+08:00",
        "这个情况没有确定为肺癌，可以穿刺活检病理检查确定有可能是结核，这样治疗效果不错的，先确定再说吧，不要着急",
    ),
    (
        "wy_msg_93464392783396864_7_PerAJ94293172",
        "2019-10-12T15:07:56+08:00",
        "你好！你的父亲肺部发现了占位，目前一个检查提示肺癌，一个检查提示肺结核。我觉得需要进一步检查，可以做结核菌素实验，并行肺部增强CT。这两种疾病都需要积极治疗，治疗得当是可以继续幸福生活的。",
    ),
    (
        "wy_msg_93464392783396864_8_FNrBN108180256",
        "2019-10-12T15:08:13+08:00",
        "目前没有确诊。需要做更全面的检查。建议穿刺活检或者PET/CT检查",
    ),
    (
        "wy_msg_93464392783396864_9_MqTIv28683684",
        "2019-10-12T15:08:40+08:00",
        "通过你的描述，结合你的检查报告结果来看目前考虑还是存在有肺癌的情况。建议可以行手术切除治疗，根据检查报告的结果，做进一步的治疗。",
    ),
    (
        "wy_msg_93464392783396864_10_vErWJ14812303",
        "2019-10-12T15:08:54+08:00",
        "您好，肺癌是可能合并咳嗽的，一般影像学诊断还是很准的，您请不要伤心，尽快治疗吧，可以手术，目前这样子。",
    ),
    (
        "wy_msg_93464392783396864_11_iAMAm96133892",
        "2019-10-12T15:08:58+08:00",
        "根据提供的信息资料分析，这是一个右肺下叶的占位性病变。根据CT报告分析，有纵隔，肺门淋巴结肿大，所以癌症基本上成立，建议进行支气管镜检查，看看取活检，得到病理诊断明确，然后看看有无手术切除的可能性，或靶向药物治疗，放疗，化疗争取达到一个理想的治疗效果。如果能综合治疗，5年的生存有40%以上的可能性。祝福老人早日康复。",
    ),
    (
        "wy_msg_93464392783396864_12_Lkcmu88038944",
        "2019-10-12T15:10:21+08:00",
        "肺占位性质待定。个人认为肿瘤可能性很大。需要进一步确诊，行组织活检。进一步明确病理类型。现在肿瘤治疗手段很多。不要太难过。",
    ),
    (
        "wy_msg_93464392783396864_13_oAquc39972641",
        "2019-10-12T15:11:06+08:00",
        "您好！右下肺空洞性肿块CT增强后强化应考虑肺癌。建议支气管镜检查或肺穿刺细胞学检查明确性，并查肺恶性肿瘤标志物。目前病变局限在右下肺叶，肺门及纵隔淋巴结未见转移，经以上检查诊断一旦确定应尽快手术。",
    ),
    (
        "wy_msg_93464392783396864_14_MQWrG97133516",
        "2019-10-12T15:11:10+08:00",
        "你好，病人目前CT检查发现肺部占位性病变。根据CT检查结果考虑肺癌可能性极大。对比两次检查，病变增大，有淋巴结肿大变化。这种情况可以反复送痰脱落细胞检查，及肺穿刺活检以明确诊断。如果肺门纵隔淋巴结转移，肿瘤考虑中后期。治疗选择必须明确病理",
    ),
    (
        "wy_msg_93464392783396864_15_pMdvf25939749",
        "2019-10-12T15:11:20+08:00",
        "从CT检查描述看，肺部肿瘤可能性大，应该手术治疗。术前可行穿刺活检病理诊断。建议手术治疗，积极治疗是最好的办法。",
    ),
    (
        "wy_msg_93464392783396864_16_akmkO60076974",
        "2019-10-12T15:12:13+08:00",
        "1)目前你父亲的情况为。第一張cT片為右下肺为密度增高阴影考虑TB。2)后一張CT片為右肺下叶占位，考虑肿瘤性病变。肺癌可能性大。大小2.5x5.2cm。3)第二张片子表明右下肺占位性病变。以肺癌可能为大。而第一张没有这样的情况。4)目前应该去三级医院胸外科进一步检查。对右下肺进行穿刺。并送病理检查，明确诊断，及时治疗。",
    ),
    (
        "wy_msg_93464392783396864_17_ebUXB105504610",
        "2019-10-12T15:13:47+08:00",
        "根据你所上传的胸部CT增强报告来看，肺癌的可能性比较大。肿瘤比较大，最大直径达到5cm，所幸的是肿瘤是在右肺下叶，没有靠近肺门，没有侵犯肺门周围大血管，所以可以考虑手术切除。建议手术切除右肺肿瘤，并根据术后病理结果以及基因测定，再考虑是否需要进行术后化疗或者靶向治疗。",
    ),
]


def _lung_case_template() -> dict[str, Any]:
    patient_question = (
        "爸爸咳嗽断断续续了一阵子，好了又咳，9月被诊断为肺炎，教育打了11天吊瓶后，"
        "CT结果如左下图，说是肺癌?后换了一家医院进一步CT为右下图。请问确诊肺癌了么？"
        "结果如何解读，如果是肺癌是什么程度的，治疗方法有哪些？情况如何？"
        "父亲是我遇见的最好的人，只希望他能多活几年???希望你们能帮帮我，谢谢！"
    )
    demo_draft_text = (
        "两次检查的说法不一样，您担心父亲是不是已经确诊，这个顾虑很具体。"
        "我们可以先把已知的情况和还需要核实的部分分开来看。\n\n"
        "家里人说父亲反复咳嗽，9月曾按肺炎治疗，并按原文“教育”打了11天吊瓶；"
        "后来做过CT，又换了一家医院复查。这里“打了11天吊瓶”是家属转述，"
        "具体用药和症状变化还没有提供。\n\n"
        "目前能看到的只是文字转述，原始CT影像、完整检查报告和病理结果都还没有提供。"
        "现有资料不能认定患者已确诊肺癌。当前材料不足以确认诊断，病理检查及结果待核实。"
        "多位医生的倾向性意见也需要和原始报告核对，"
        "医生对两次报告差异的解释应注明具体来源。\n\n"
        "如果方便，请补充两次检查的日期和报告原文，并说明是否已经做过病理检查、结果如何；"
        "这些信息能帮助我们判断下一步需要做什么，也能让治疗方向的讨论更有依据。"
    )
    messages: list[dict[str, Any]] = [
        {
            "id": "wy_q_93464392783396864",
            "role": "patient",
            "speaker_id": "patient-family-93464392783396864",
            "speaker_name": "患者家属",
            "text": patient_question,
            "created_at": None,
            "order_basis": "source_order_without_timestamp",
            "source_id": "patient-question",
            "source_nature": "患者家属提问原文",
            "source_note": (
                "案例文件仅提供提问全文，未提供提问消息ID和时间；"
                "家属只明确提到换了一家医院进一步CT，报告差异的解释来自医生。"
            ),
            "needs_review": True,
            "review_reason": "提问时间未知；原文“教育”疑为“输液”但保留原文，需人工核对。",
        }
    ]
    for index, (message_id, created_at, text) in enumerate(
        _LUNG_CASE_DOCTOR_REPLIES, start=1
    ):
        messages.append(
            {
                "id": message_id,
                "role": "doctor",
                "speaker_id": f"anonymous-doctor-{index}",
                "speaker_name": f"匿名医生{index}",
                "speaker_title": None,
                "hospital": None,
                "text": text,
                "created_at": created_at,
                "order_basis": "source_timestamp",
                "source_id": message_id,
                "source_nature": "历史医生回复（案例材料，非当前诊疗指南）",
                "source_note": "原始文件保留脱敏消息ID和时间。",
                "original_author": f"匿名医生{index}",
                "uploader_name": "平台脱敏记录",
                "needs_review": False,
            }
        )
    return {
        "key": "demo_lung_uncertainty_consultation",
        "title": "肺部咨询：两次检查说法不同，家属询问是否确诊",
        "department": "呼吸内科 / 胸外科",
        "platform": "weiyi",
        "validation_scope": "respiratory_adult_zh",
        "source_case_id": "wy_con_93464392783396864",
        "source_file": "outputs/ppt_materials/candidate_real_qa_groups.md",
        "patient_question": patient_question,
        "demo_draft_text": demo_draft_text,
        "material_note": (
            "基于历史咨询材料改编的接诊准备演示，非真实住院病历；"
            "当前材料未包含原始影像及完整检查报告。"
        ),
        "seed_draft_text": "",
        "messages": messages,
        "overview_seed": {
            "summary": "患者家属代父亲咨询反复咳嗽及两次胸部CT说法不一致，核心诉求是判断是否已确诊肺癌、如何理解检查结果以及下一步补充什么资料。",
            "course": [
                "家属诉父亲咳嗽断断续续、反复发作。",
                "家属诉9月曾被诊断为肺炎，并按原文“教育”打了11天吊瓶；原文疑似为“输液”，但未自行改写。",
                "家属诉第一次CT“说是肺癌?”，随后换了一家医院进一步CT。",
            ],
            "prior_opinions": [
                "多位历史医生认为肺癌可能性较大，建议增强CT、穿刺或支气管镜活检取得病理。",
                "也有医生明确写到目前没有确诊，并提到结核等鉴别可能。",
                "个别医生对两次影像的描述不完全一致，需按具体医生原文核对，不能统一归为家属陈述。",
            ],
            "missing_information": [
                "原始CT影像、完整影像报告及病理报告均未提供。",
                "家属提问时间、既往输液具体用药和症状变化未提供。",
                "病灶尺寸、淋巴结情况等只见于部分医生对材料的解读，不能升级为已核实报告事实。",
            ],
        },
        "concerns_seed": [
            {
                "id": "concern-diagnosis",
                "title": "是否已经确诊肺癌",
                "question": "家属直接询问“确诊肺癌了么”，需要区分影像怀疑、医生判断和病理确诊。",
                "prior_response": "有医生认为可能性较大或“基本上成立”，也有医生明确说“目前没有确诊”，均建议进一步病理检查。",
                "status": "partially_addressed",
                "status_label": "部分回应",
                "evidence_message_ids": [
                    "wy_msg_93464392783396864_6_mtPvc70232040",
                    "wy_msg_93464392783396864_8_FNrBN108180256",
                    "wy_msg_93464392783396864_12_Lkcmu88038944",
                ],
            },
            {
                "id": "concern-reports",
                "title": "如何理解两次检查的不同说法",
                "question": "家属希望解释两次CT结果及换院复查的意义。",
                "prior_response": "医生提出需要看原始片子并结合增强CT、病理等进一步判断；两次报告差异的解释属于不同医生的材料解读。",
                "status": "needs_information",
                "status_label": "需要补充信息",
                "evidence_message_ids": [
                    "wy_msg_93464392783396864_2_ahxif58701963",
                    "wy_msg_93464392783396864_16_akmkO60076974",
                ],
            },
            {
                "id": "concern-stage",
                "title": "如果是肺癌，属于什么程度",
                "question": "家属询问分期和病情程度。",
                "prior_response": "历史回复提到病灶大小和淋巴结情况，但在缺少病理、完整分期检查时不能据医生推测直接确定分期。",
                "status": "needs_information",
                "status_label": "需要补充信息",
                "evidence_message_ids": [
                    "wy_msg_93464392783396864_11_iAMAm96133892",
                    "wy_msg_93464392783396864_14_MQWrG97133516",
                ],
            },
            {
                "id": "concern-treatment",
                "title": "下一步治疗和需要补充哪些资料",
                "question": "家属希望知道治疗方法及下一步应做什么。",
                "prior_response": "多位医生建议先通过穿刺或支气管镜取得病理，再由病理类型和分期讨论手术、放疗、化疗或靶向治疗。",
                "status": "addressed",
                "status_label": "已回应",
                "evidence_message_ids": [
                    "wy_msg_93464392783396864_4_zfiOz80196029",
                    "wy_msg_93464392783396864_13_oAquc39972641",
                    "wy_msg_93464392783396864_17_ebUXB105504610",
                ],
            },
        ],
    }


DEMO_TEMPLATES.append(_lung_case_template())


def list_demo_templates() -> list[dict[str, Any]]:
    return copy.deepcopy(DEMO_TEMPLATES)


def get_demo_template(key: str) -> dict[str, Any]:
    for template in list_demo_templates():
        if template["key"] == key:
            return template
    raise KeyError(f"unknown demo template: {key}")
