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


def _history_consult_template(
    *,
    key: str,
    title: str,
    department: str,
    case_id: str,
    patient_question: str,
    patient_created_at: str,
    overview_seed: dict[str, Any],
    concerns_seed: list[dict[str, Any]],
    replies: list[tuple[str, str, str]],
) -> dict[str, Any]:
    """Build a demo template from a de-identified historical consultation."""
    messages: list[dict[str, Any]] = [
        {
            "id": f"wy_msg_{case_id}_q",
            "role": "patient",
            "speaker_id": f"patient-{case_id}",
            "speaker_name": "患者/家属",
            "text": patient_question,
            "created_at": patient_created_at,
            "order_basis": "source_timestamp",
            "source_id": f"wy_msg_{case_id}_q",
            "source_nature": "患者/家属提问原文",
            "source_note": "原始消息ID与提问时间来自平台脱敏记录。",
            "needs_review": False,
        }
    ]
    for index, (message_id, created_at, text) in enumerate(replies, start=1):
        messages.append(
            {
                "id": message_id,
                "role": "doctor",
                "speaker_id": f"anonymous-doctor-{case_id}-{index}",
                "speaker_name": f"匿名医生{index}",
                "speaker_title": None,
                "hospital": None,
                "text": text,
                "created_at": created_at,
                "order_basis": "source_timestamp",
                "source_id": message_id,
                "source_nature": "历史医生回复（案例材料，非当前诊疗指南）",
                "source_note": "原始消息ID与时间来自平台脱敏记录。",
                "original_author": f"匿名医生{index}",
                "uploader_name": "平台脱敏记录",
                "needs_review": False,
            }
        )
    return {
        "key": key,
        "title": title,
        "department": department,
        "platform": "weiyi",
        "validation_scope": "generic_text",
        "source_case_id": case_id,
        "source_file": "平台脱敏在线咨询材料",
        "patient_question": patient_question,
        "material_note": (
            "基于历史在线咨询材料整理的教学演示，非真实住院病历；"
            "材料仅为平台文字摘录，未包含原始检查报告。"
        ),
        "seed_draft_text": "",
        "messages": messages,
        "overview_seed": overview_seed,
        "concerns_seed": concerns_seed,
    }


_RHINITIS_QUESTION = (
    "最近鼻炎犯了，去年看过一次就没看过。这周套了被子，吸入粉尘多后鼻子不舒服，"
    "连续一周流鼻涕，轻微鼻塞，上午打好多个喷嚏，鼻子痒。以前不鼻塞的，现在有点鼻塞了。"
    "鼻炎治的好吗，是否应去医院看看，还是可以自己喷日本的佐藤制药鼻炎喷雾？"
)

_RHINITIS_TEMPLATE = _history_consult_template(
    key="demo_rhinitis_consultation",
    title="演示病例：过敏性鼻炎反复发作的用药与就诊咨询",
    department="耳鼻咽喉科",
    case_id="27504675846651905",
    patient_question=_RHINITIS_QUESTION,
    patient_created_at="2018-10-13T14:22:04+08:00",
    replies=[
        (
            "wy_msg_27504675846651905_1_iYvoQ39908591",
            "2018-10-13T14:27:20+08:00",
            "从症状描叙看考虑过敏性鼻炎，为过敏原诱发的表现在鼻腔黏膜的变态反应性炎症，"
            "建议使用鼻喷激素譬如丙酸氟替卡松喷鼻剂喷鼻及或者口服抗过敏药物譬如氯雷他定等控制症状，"
            "医院耳鼻咽喉科就诊查找过敏原，平素要注意尽量避免接触过敏原，或者行免疫脱敏治疗。"
            "您说所说的日本鼻炎喷雾具体成分不明不建议使用，以免形成药物性鼻炎。",
        ),
        (
            "wy_msg_27504675846651905_3_hrvLK78008266",
            "2018-10-13T16:36:28+08:00",
            "应该是过敏性鼻炎，你套被子时粉尘多引起，可到耳鼻喉科检查，平时可常行鼻腔冲洗，"
            "发作时使用药物除了鼻用激素如辅舒良、雷诺考特+抗组胺类药物如氮卓斯汀鼻喷剂外，"
            "严重者还需加用口服抗过敏药物如枸地氯雷他定、孟鲁司特钠等，要想根治可查过敏原，"
            "除了脱离有过敏原的环境外，还可以行脱敏治疗，脱敏治疗需根据你具体情况治疗2到3年，"
            "大部分人效果好。",
        ),
        (
            "wy_msg_27504675846651905_5_HOOvv57035602",
            "2018-10-15T13:22:18+08:00",
            "主要还是一个过敏，反应造成的鼻炎的复发，可以自己先用这种可以先用这个鼻炎喷剂用一下，"
            "如果效果不好的话，再去医院看看",
        ),
        (
            "wy_msg_27504675846651905_6_iGYvn29693796",
            "2018-10-15T14:05:31+08:00",
            "您好。十分理解你心情。应该说按照病史考虑过敏性鼻炎，需要抗过敏处理，结合局部用药。"
            "通常情况下坚持治疗是能够有效控制住的。至于治愈比较难绝对的回复您，主要是看过敏原接触情况。"
            "有鼻塞，鼻氧，看看医生比较放心。平时需要多锻炼身体，增强体质，中成药：玉屏风散，有帮助的，"
            "能够减少发作和改善症状。注意尽量减少过敏原接触，但是比较难。希望分析对您有帮助的。祝早日康复。",
        ),
    ],
    overview_seed={
        "summary": (
            "患者近一周流鼻涕、鼻塞、打喷嚏、鼻痒，自述与套被子后粉尘接触有关；"
            "希望了解鼻炎能否治好、是否需要去医院，以及能否自行使用日本佐藤制药鼻炎喷雾。"
        ),
        "course": [
            "患者诉去年曾就诊一次，之后未再就诊。",
            "患者诉本周套被子、吸入粉尘后鼻部不适，连续一周流鼻涕，轻微鼻塞，上午喷嚏多、鼻痒。",
            "患者诉以前不鼻塞，现在出现鼻塞。",
        ],
        "prior_opinions": [
            "多位医生倾向过敏性鼻炎，建议鼻喷激素、口服抗过敏药、鼻腔冲洗，必要时查过敏原或脱敏治疗。",
            "对日本鼻炎喷雾意见不一致：有医生因成分不明不建议使用，也有医生建议可先试用、效果不好再就医。",
        ],
        "missing_information": [
            "未见原始检查、过敏原结果及鼻喷雾成分或批号。",
            "既往用药剂量、使用天数和症状变化未提供。",
        ],
    },
    concerns_seed=[
        {
            "id": "concern-rhinitis-cure",
            "title": "鼻炎能否治好",
            "question": "患者直接询问“鼻炎治的好吗”。",
            "prior_response": "有医生说明坚持治疗多能有效控制，但能否根治取决于过敏原接触情况。",
            "status": "partially_addressed",
            "status_label": "部分回应",
            "evidence_message_ids": [
                "wy_msg_27504675846651905_3_hrvLK78008266",
                "wy_msg_27504675846651905_6_iGYvn29693796",
            ],
        },
        {
            "id": "concern-rhinitis-visit",
            "title": "是否需要去医院",
            "question": "患者询问是否应去医院看看。",
            "prior_response": "多位医生建议到耳鼻喉科就诊，检查过敏原并评估用药。",
            "status": "addressed",
            "status_label": "已回应",
            "evidence_message_ids": [
                "wy_msg_27504675846651905_1_iYvoQ39908591",
                "wy_msg_27504675846651905_3_hrvLK78008266",
            ],
        },
        {
            "id": "concern-rhinitis-spray",
            "title": "能否自行使用日本鼻炎喷雾",
            "question": "患者询问是否可以自己喷日本佐藤制药鼻炎喷雾。",
            "prior_response": (
                "医生意见存在分歧：有医生因成分不明不建议使用，也有医生建议可先试用、效果不好再就医。"
            ),
            "status": "partially_addressed",
            "status_label": "部分回应",
            "evidence_message_ids": [
                "wy_msg_27504675846651905_1_iYvoQ39908591",
                "wy_msg_27504675846651905_5_HOOvv57035602",
            ],
        },
    ],
)

_MASTITIS_QUESTION = (
    "乳腺炎导致有点发烧，通乳后还有点堵奶，宝宝目前3个月大，还能让宝宝帮吸奶吗？"
    "发烧不高于多少度还是什么情况下可以正常喂奶呢？吃的药是头孢和泰诺退烧药。"
)

_MASTITIS_TEMPLATE = _history_consult_template(
    key="demo_mastitis_lactation_consultation",
    title="演示病例：哺乳期乳腺炎发热与继续哺乳咨询",
    department="乳腺外科",
    case_id="80599671982112771",
    patient_question=_MASTITIS_QUESTION,
    patient_created_at="2019-08-02T15:03:22+08:00",
    replies=[
        (
            "wy_msg_80599671982112771_1_czPaB73262409",
            "2019-08-02T15:05:57+08:00",
            "今天不要母乳喂养，带乳腺炎好转后才考虑喂养。应该用吸奶器将母乳排空，保证乳管畅通引流。"
            "慢慢就会好",
        ),
        (
            "wy_msg_80599671982112771_2_WxjCC88723561",
            "2019-08-02T15:06:08+08:00",
            "你好！急性乳腺炎要重视。建议静脉注射青霉素，足量用药。可以用吸奶器将乳汁吸出。健侧可以哺乳。",
        ),
        (
            "wy_msg_80599671982112771_4_pCwWU27387152",
            "2019-08-02T15:07:04+08:00",
            "一般不是持续38.5以上或者乳头流血流脓是建议哺乳的，可以口服，外敷硫酸镁可以查个彩超"
            "明确一下具体情况，另外头孢类和青霉类消炎药可以用，找妇幼保健院按摩疏通，可以物理微波辅助",
        ),
        (
            "wy_msg_80599671982112771_5_IzcIV39972795",
            "2019-08-02T15:10:19+08:00",
            "根据你的描述情况，最好不给小孩喂奶，不是发热高于多少问题，肯定发炎了里面含有细菌，"
            "小孩喝了不放心。建议消炎、热毛巾敷敷，吸奶器吸奶。",
        ),
        (
            "wy_msg_80599671982112771_6_zrOgu77677824",
            "2019-08-02T15:11:13+08:00",
            "建议静脉滴注青霉素抗感染治疗一周，可以考虑继续哺乳！祝您早日康复！",
        ),
        (
            "wy_msg_80599671982112771_8_SYjns102878682",
            "2019-08-02T15:16:37+08:00",
            "患者哺乳期发热，目前诊断乳腺炎建议完善血常规检查，明确炎症程度，决定是否继续服用头孢。"
            "服药期间不建议继续喂奶，如体温超过38.5℃，不需服用泰诺，物理降温即可；"
            "如超过38.5℃，可口服泰诺降温。",
        ),
        (
            "wy_msg_80599671982112771_9_jNnhm101465183",
            "2019-08-02T15:18:42+08:00",
            "急性乳腺炎要抓紧治疗，不然会化脓形成脓肿，要切开引流，受苦可大了。"
            "估计口服药物效果赶不上，建议输液治疗，1.用药用头孢类，小孩也能用的药，不影响小孩，"
            "2.继续通乳，或用吸奶器吸出来。3.乳房局部热疗，用开水毛巾热敷，或开水里加硫酸镁粉或芒硝，"
            "效果更好。小心烧伤。。建议上述方法抓紧治疗，每天保持乳汁通畅，"
            "小孩吃奶必须两个乳腺换着吃，如果只吃了一个，另一个用吸奶器吸掉。小心结奶，容易感染。",
        ),
    ],
    overview_seed={
        "summary": (
            "哺乳期3个月，乳腺炎伴发热、通乳后仍堵奶；已服头孢和泰诺，"
            "询问能否继续让宝宝吸奶及发热时哺乳的条件。"
        ),
        "course": [
            "患者诉乳腺炎导致发热，通乳后仍有堵奶。",
            "宝宝目前3个月大。",
            "患者已服用头孢类抗生素和泰诺退烧药。",
        ],
        "prior_opinions": [
            "对能否继续哺乳意见不一致：有医生建议暂停母乳并用吸奶器排空，也有医生认为健侧可哺乳或可继续哺乳。",
            "有医生以38.5℃作为参考，并建议完善血常规或乳腺彩超评估。",
        ],
        "missing_information": [
            "未提供具体体温、血常规、乳腺彩超及是否化脓。",
            "头孢具体品种、剂量和泰诺服用时间未提供。",
        ],
    },
    concerns_seed=[
        {
            "id": "concern-mastitis-feeding",
            "title": "还能不能让宝宝继续吸奶",
            "question": "患者直接询问能否让3个月大的宝宝继续吸奶。",
            "prior_response": (
                "医生意见存在分歧：有建议暂停母乳并排空乳房，也有认为健侧可哺乳或可继续哺乳。"
            ),
            "status": "partially_addressed",
            "status_label": "部分回应",
            "evidence_message_ids": [
                "wy_msg_80599671982112771_1_czPaB73262409",
                "wy_msg_80599671982112771_2_WxjCC88723561",
                "wy_msg_80599671982112771_6_zrOgu77677824",
            ],
        },
        {
            "id": "concern-mastitis-fever",
            "title": "发烧到什么程度可以正常喂奶",
            "question": "患者询问发烧不高于多少度或在什么情况下可以正常喂奶。",
            "prior_response": "有医生提到38.5℃作为参考，但同时强调需结合炎症和用药情况判断。",
            "status": "partially_addressed",
            "status_label": "部分回应",
            "evidence_message_ids": [
                "wy_msg_80599671982112771_4_pCwWU27387152",
                "wy_msg_80599671982112771_8_SYjns102878682",
            ],
        },
        {
            "id": "concern-mastitis-medication",
            "title": "头孢和泰诺对哺乳的影响",
            "question": "患者说明正在服用头孢和泰诺，需要了解是否影响喂奶。",
            "prior_response": "有医生认为头孢类可用，也有医生对服药期间哺乳持保留意见；泰诺与体温关系的表述不完全一致。",
            "status": "partially_addressed",
            "status_label": "部分回应",
            "evidence_message_ids": [
                "wy_msg_80599671982112771_4_pCwWU27387152",
                "wy_msg_80599671982112771_8_SYjns102878682",
                "wy_msg_80599671982112771_9_jNnhm101465183",
            ],
        },
    ],
)

_CHILD_COUGH_QUESTION = (
    "我女儿今年6岁，咳嗽有半个月了，这几天呕吐的特别让我着急，呕吐把吃的都吐出来了，"
    "还带有白沫，肚子在翻滚，持续一分多钟，眼睛周边出红点。"
    "去医院了医生也没有告诉我是什么病，希望那位医生能够告诉我怎么回事？"
)

_CHILD_COUGH_TEMPLATE = _history_consult_template(
    key="demo_child_cough_vomiting_consultation",
    title="演示病例：6岁儿童咳嗽伴呕吐的咨询",
    department="儿科",
    case_id="259683",
    patient_question=_CHILD_COUGH_QUESTION,
    patient_created_at="2018-04-30T23:40:34+08:00",
    replies=[
        (
            "wy_msg_259683_2_naYgC46790407",
            "2018-05-01T06:14:37+08:00",
            "孩子长期反复刺激性咳嗽，首先考虑过敏造成的，或者是否存在气管异物，"
            "呕吐需要检查是反流性食管炎还是咳嗽刺激造成的，眼睛周围出血点是因为呕吐严重造成的压力性紫癜，"
            "3--5天就可以完全消退的。",
        ),
        (
            "wy_msg_259683_3_iybJn21817458",
            "2018-05-01T06:19:03+08:00",
            "你好，咳剧会压迫咽腭部，产生呕吐反射，面部压力大皮下毛细血管破裂出血造成小红点。"
            "建议拍片查血，彻底缓解咳嗽。雾化吸入药物解痉止咳比较快，如呕吐多次，无法进食，尿量减少，"
            "需要输液治疗。祝福平安～",
        ),
        (
            "wy_msg_259683_5_vAJGK28426748",
            "2018-05-01T07:13:07+08:00",
            "咳嗽半月，首先排除上呼吸道感染，支气管炎，肺炎等疾病，咳嗽剧烈时可以刺激咽部神经反射，"
            "引起呕吐。给予雾化化痰，如果无痰干咳，建议给每晚一次。可以缓解喉部痉挛。"
            "最好医院检查一下，明确诊断，才能确定治疗方案",
        ),
        (
            "wy_msg_259683_6_nhfsA18190414",
            "2018-05-01T07:28:21+08:00",
            "你好。可能还是咳凑引起的吧。。。。。。。。。。",
        ),
        (
            "wy_msg_259683_7_GQbRA53762201",
            "2018-05-01T08:14:07+08:00",
            "宝宝起因与食积受凉有关，已咳嗽半个月，考虑有支气管炎，现呕吐，考虑存在肠系膜淋巴结炎。"
            "建议查血常规，胸部拍片，腹部B超。在家可要注意钦食，少吃点，十十、阿奇霉素糖浆十氯雷他定混悬液。",
        ),
        (
            "wy_msg_259683_1_jegof13683811",
            "2018-05-01T08:27:50+08:00",
            "您好，孩子咳嗽半个月了，要重点注意支原体衣原体感染引起的支气管炎，如果咳得厉害的话，"
            "也是可以引起呕吐的，建议去医院就诊，抽血化验下支原体衣原体感染，看看是否感染了，"
            "如果感染的话就需要希舒美治疗。这几天孩子呕吐得特别厉害的话，应当考虑急性胃炎，"
            "眼周的出血点就是呕吐以后引起的，因为眼周的皮肤是人体最薄最嫩的皮肤，"
            "呕吐或者咳嗽剧烈的时候可以引起皮下出血，没有关系，一般过几天就会好了。"
            "针对呕吐的话，建议买硫糖铝凝胶或者洁维乐凝胶口服复位，买低渗口服补液盐防治脱水"
            "买益生菌调理胃肠道功能，饮食上注意少量多餐饮食，避免油腻刺激性的食物摄入，"
            "如果出现呕吐无缓解，或者发高烧，或者咳嗽明显加剧，就需要到医院就诊复查我。",
        ),
    ],
    overview_seed={
        "summary": (
            "6岁女孩咳嗽半月，近几天频繁呕吐伴白沫、腹部不适，眼周出现红点；"
            "家长希望明确原因和下一步处理。"
        ),
        "course": [
            "家属诉孩子咳嗽已半个月。",
            "家属诉近日呕吐明显，可把吃进去的食物吐出并带白沫，腹部不适持续约一分多钟。",
            "家属诉眼周出现红点，曾到医院就诊但未获得明确诊断。",
        ],
        "prior_opinions": [
            "多位医生提到剧烈咳嗽可诱发呕吐，眼周红点考虑呕吐所致压力性紫癜，通常数天消退。",
            "也有医生提出过敏、支气管炎、支原体感染、肠系膜淋巴结炎等不同考虑。",
        ],
        "missing_information": [
            "未提供体温、肺部听诊、血常规、胸片或腹部超声结果。",
            "呕吐频次、尿量和进食情况未量化。",
        ],
    },
    concerns_seed=[
        {
            "id": "concern-child-vomiting",
            "title": "呕吐是什么原因",
            "question": "家属希望知道孩子频繁呕吐的原因。",
            "prior_response": "多位医生认为剧烈咳嗽可诱发呕吐，同时提出过敏、支气管炎、支原体感染等不同可能，需检查鉴别。",
            "status": "partially_addressed",
            "status_label": "部分回应",
            "evidence_message_ids": [
                "wy_msg_259683_2_naYgC46790407",
                "wy_msg_259683_5_vAJGK28426748",
                "wy_msg_259683_1_jegof13683811",
            ],
        },
        {
            "id": "concern-child-eyes",
            "title": "眼周红点是否要紧",
            "question": "家属描述呕吐后眼睛周边出现红点。",
            "prior_response": "多位医生考虑呕吐或剧烈咳嗽导致的压力性紫癜，通常数天可消退。",
            "status": "addressed",
            "status_label": "已回应",
            "evidence_message_ids": [
                "wy_msg_259683_2_naYgC46790407",
                "wy_msg_259683_3_iybJn21817458",
            ],
        },
        {
            "id": "concern-child-next-step",
            "title": "需要做哪些检查、何时复诊",
            "question": "家属需要明确下一步检查和就诊安排。",
            "prior_response": "医生建议拍片、查血，部分医生提到支原体检测和腹部超声，并说明呕吐加重、尿少时需就医。",
            "status": "partially_addressed",
            "status_label": "部分回应",
            "evidence_message_ids": [
                "wy_msg_259683_3_iybJn21817458",
                "wy_msg_259683_7_GQbRA53762201",
            ],
        },
    ],
)


DEMO_TEMPLATES.extend(
    [_RHINITIS_TEMPLATE, _MASTITIS_TEMPLATE, _CHILD_COUGH_TEMPLATE]
)
DEMO_TEMPLATES.append(_lung_case_template())


def list_demo_templates() -> list[dict[str, Any]]:
    return copy.deepcopy(DEMO_TEMPLATES)


def get_demo_template(key: str) -> dict[str, Any]:
    for template in list_demo_templates():
        if template["key"] == key:
            return template
    raise KeyError(f"unknown demo template: {key}")
