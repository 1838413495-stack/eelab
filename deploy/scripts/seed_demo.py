#!/usr/bin/env python3
"""演示数据种子（issue #18，比赛站点定位）。

为什么要有它：站点交给评委时如果只有一个空管理员账号，#13/#14/#15/#16/#17 做出来的东西
全都看不见——列表是空的、图表是空的、复核队列是空的。这个脚本灌出一份**业务上自洽**的现场：
课程 / 教学班 / 师生账号 / 实验任务 / 生效模板 / 量规与维度 / 报告版本 / AI 结果与逐维度分数
与证据与疑点 / 教师确认与改分流水 / 批语 / 发布批次（含一条已撤回的历史批次与一次重发）。

自洽不是修辞：证据链按 docs/evidence-schema.md 的硬约束生成（每个 ``SUGGEST`` 都有可引用证据、
``NEEDS_HUMAN_REVIEW`` 的维度不出分、有待定维度时总分建议为 ``null``），已发布的报告其 ``HIGH``
疑点必须已裁决——否则教师端一打开就是"闸门该拦却没拦"的假现场，比空白更糟。

用法（由 ``deploy/scripts/seed.sh`` 调用，也可自己送进容器跑）：

    python3 scripts/seed_demo.py --class-size 24 --extra-students 0 --password 'Demo-2026!'

固定随机种子让同一组参数每次都产出同样的分数分布，图表讲出来的故事才可复现。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.response import PageParams
from app.core.security import ROLE_STUDENT, ROLE_TEACHER, CurrentUser, hash_password
from app.db.session import session_scope
from app.db.types import utc_now
from app.modules.ai_review.models import (
    AiEvidence,
    AiResultScore,
    AiReviewJob,
    AiReviewJobItem,
    AiReviewResult,
    AiUncertainty,
    CheckItemSeverity,
    EvidenceKind,
    EvidenceSource,
    JobItemStatus,
    JobStage,
    JobStatus,
    ResultStatus,
    Rubric,
    RubricCheckItem,
    RubricDimension,
    RubricStatus,
    RubricVersion,
    RubricVersionStatus,
    ScoreVerdict,
    UncertaintySeverity,
    UncertaintyStatus,
)
from app.modules.experiments.models import (
    Experiment,
    ExperimentClassTarget,
    ExperimentMaterial,
    ExperimentStatus,
    ExperimentTaskDraft,
    ExperimentTaskDraftField,
    ExperimentTaskFieldEvidence,
    MaterialKind,
    ReportTemplate,
    ReportTemplateSection,
    SectionAnswerType,
    TaskFieldKind,
    TaskFieldStatus,
    TaskDraftStatus,
    TaskUnderstandingJob,
    TemplateSource,
    TemplateStatus,
    UnderstandingJobStage,
    UnderstandingJobStatus,
)
from app.modules.grades.models import (
    GradePublication,
    GradePublicationItem,
    PublicationStatus,
)
from app.modules.grades.service import GradeService
from app.modules.reports.models import (
    Report,
    ReportSource,
    ReportStatus,
    ReportVersion,
    VersionKind,
)
from app.modules.review.models import (
    CommentVisibility,
    ReviewMode,
    ScoreChange,
    TeacherDimensionScore,
    TeacherReview,
    TeacherReviewComment,
    TeacherReviewStatus,
)
from app.modules.review.service import ReviewService
from app.modules.teaching.models import (
    ClassStudent,
    ClassTeacher,
    ClassTeacherRole,
    Course,
    EnrollmentStatus,
    TeachingClass,
    TeachingStatus,
)
from app.modules.users.models import User, UserRole, UserStatus

MARKER_COURSE = "DEMO-EE101"
SURNAMES = "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
GIVEN = "伟芳娜秀英敏静丽强磊军洋勇艳杰娟涛明超秀霞平刚桂英浩然子轩心怡若曦"

# 章节 key 与维度 key 的对应：证据要落在真实存在的章节上，否则查看器一片空白。
SECTIONS = (
    ("purpose", "实验目的", SectionAnswerType.TEXT, True),
    ("principle", "电路原理", SectionAnswerType.TEXT, True),
    ("waveform", "实测波形与数据", SectionAnswerType.DATA_TABLE, True),
    ("result", "结果分析", SectionAnswerType.TEXT, True),
)
# 最后一个数是该维度的得分率均值：把"结果分析"压到及格线以下，#17 的弱项归纳与教师批语讲的
# 就是同一件事（分析节推导偏少），演示时图表和文字对得上；否则共性弱项一栏永远是空的。
DIMENSIONS = (
    ("data", "数据完整性", Decimal("30.00"), "waveform", 0.84),
    ("analysis", "结果分析", Decimal("40.00"), "result", 0.52),
    ("circuit", "电路搭建", Decimal("30.00"), "principle", 0.76),
)
DIMENSION_MEANS = {key: mean for key, _, _, _, mean in DIMENSIONS}
# 判定的严重度是量规自己的枚举（BLOCKING/MAJOR/MINOR），与疑点的 severity 不是一套词表：
# 前者描述"这条判据没过有多严重"，后者描述"模型对这一处的不确定程度"。
CHECK_ITEMS = (
    ("data", "表格与正文数值一致", CheckItemSeverity.BLOCKING, "DATA_CONTRADICTION"),
    ("analysis", "结论有实测支撑", CheckItemSeverity.BLOCKING, "EVIDENCE_MISSING"),
    ("circuit", "电路拓扑与要求一致", CheckItemSeverity.MAJOR, "UNRECOGNIZED_CIRCUIT"),
)
OPEN_CODES = (
    ("VALUE_MISMATCH", UncertaintySeverity.HIGH, "实测时间常数与理论值偏差 23%，超出 10% 阈值"),
    ("CONDITION_MISSING", UncertaintySeverity.MEDIUM, "未注明信号发生器输出阻抗，无法判断负载效应"),
    ("LOW_CONFIDENCE", UncertaintySeverity.LOW, "波形图反光较强，读数置信度偏低"),
)


def money(value: float) -> Decimal:
    return Decimal(f"{value:.2f}")


def name_of(rng: random.Random, index: int) -> str:
    return f"{rng.choice(SURNAMES)}{rng.choice(GIVEN)}{index % 7}"


def content_hash(content: dict[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def draft_content(rng: random.Random) -> dict[str, object]:
    tau = round(rng.uniform(0.32, 0.68), 3)
    return {
        "sections": {
            "purpose": {"text": "观测 RC 串联电路在方波激励下的充放电过程，验证时间常数 τ=RC。"},
            "principle": {
                "text": "电阻 R=10 kΩ、电容 C=47 nF，理论 τ≈0.47 ms；"
                "示波器 CH1 接输入，CH2 接电容两端。"
            },
            "waveform": {
                "rows": [
                    {"cycle": 1, "上升 63% 时刻_ms": tau, "下降 37% 时刻_ms": round(tau * 1.02, 3)},
                    {"cycle": 2, "上升 63% 时刻_ms": round(tau * 0.98, 3), "下降 37% 时刻_ms": tau},
                ]
            },
            "result": {
                "text": f"两次周期测得 τ 平均 {tau} ms，与理论 0.470 ms 偏差 "
                f"{abs(round((tau - 0.470) / 0.470 * 100, 1))}%，在仪器误差范围内。"
            },
        }
    }


def add_user(
    db: Session,
    *,
    role: str,
    name: str,
    password_hash: str,
    student_no: str | None,
    email: str,
) -> User:
    row = User(
        name=name,
        role=UserRole(role),
        status=UserStatus.ACTIVE,
        student_no=student_no,
        email=email,
        password_hash=password_hash,
    )
    db.add(row)
    db.flush()
    return row


def add_experiment(
    db: Session,
    *,
    course: Course,
    owner: User,
    title: str,
    summary: str,
    class_ids: list[int],
    rubric_name: str,
) -> tuple[Experiment, ReportTemplate, RubricVersion, dict[str, RubricDimension]]:
    """一个实验任务连同它的生效模板、生效量规版本与三个维度一次配齐。"""
    experiment = Experiment(
        course_id=course.id,
        title=title,
        summary=summary,
        description=f"{summary}\n\n要求独立完成数据记录，报告按模板四节填写。",
        status=ExperimentStatus.PUBLISHED,
        max_score=Decimal("100.00"),
        published_at=utc_now() - timedelta(days=14),
        due_at=utc_now() + timedelta(days=7),
        created_by=owner.id,
    )
    db.add(experiment)
    db.flush()
    for class_id in class_ids:
        db.add(ExperimentClassTarget(experiment_id=experiment.id, class_id=class_id))

    template = ReportTemplate(
        experiment_id=experiment.id,
        version=1,
        status=TemplateStatus.CONFIRMED,
        source=TemplateSource.TEACHER_AUTHORED,
        name=f"{title} 报告模板",
        instructions="四节全部必填；表格节可直接粘贴读数。",
        confirmed_by=owner.id,
        confirmed_at=utc_now() - timedelta(days=14),
    )
    db.add(template)
    db.flush()
    for order, (key, label, answer_type, required) in enumerate(SECTIONS):
        db.add(
            ReportTemplateSection(
                template_id=template.id,
                key=key,
                title=label,
                answer_type=answer_type,
                required=required,
                sort_order=order,
            )
        )

    rubric = Rubric(
        name=rubric_name,
        description="数据 / 分析 / 搭建三段式评分，维度满分即权重占比。",
        experiment_id=experiment.id,
        owner_id=owner.id,
        status=RubricStatus.ACTIVE,
    )
    db.add(rubric)
    db.flush()
    version = RubricVersion(
        rubric_id=rubric.id,
        version=1,
        status=RubricVersionStatus.ACTIVE,
        total_score=Decimal("100.00"),
        confirmed_by=owner.id,
        confirmed_at=utc_now() - timedelta(days=14),
    )
    db.add(version)
    db.flush()
    dimensions: dict[str, RubricDimension] = {}
    for order, (key, label, weight, section_key, _mean) in enumerate(DIMENSIONS):
        dimension = RubricDimension(
            rubric_version_id=version.id,
            key=key,
            name=label,
            description=f"看{label}，证据锚点章节 {section_key}。",
            weight_percent=weight,
            max_score=weight,
            sort_order=order,
            enabled=True,
        )
        db.add(dimension)
        db.flush()
        dimensions[key] = dimension
    db.flush()
    return experiment, template, version, dimensions


def add_task_draft_demo(db: Session, *, course: Course, owner: User) -> Experiment:
    """#26 的演示场景：一个 DRAFT 实验带任务理解草案（前端 MSW 场景 9 的同构数据）。

    六字段按 AI 交付的真实分布铺：四份 PRESENT 带证据、一份 UNCERTAIN（两处扫频范围冲突）、
    一份 MISSING——教师端确认闸门因此拦截，演示"修订后再确认 / 显式允许未决"两条路径。
    材料行不带 file_id：文件本体属 #8 的对象存储演示，草案链只消费元数据引用。
    """
    experiment = Experiment(
        course_id=course.id,
        title="RC 低通滤波器频率响应",
        summary="测绘幅频特性曲线，读取截止频率并与理论值比对。",
        description="待教师确认任务理解草案后下发；本行由演示种子创建，用于 #26 审核动线。",
        status=ExperimentStatus.DRAFT,
        max_score=Decimal("100.00"),
        due_at=utc_now() + timedelta(days=21),
        created_by=owner.id,
    )
    db.add(experiment)
    db.flush()

    guide = ExperimentMaterial(
        experiment_id=experiment.id,
        kind=MaterialKind.GUIDE,
        title="RC 滤波器实验指导书.pdf",
        sort_order=0,
    )
    refs = ExperimentMaterial(
        experiment_id=experiment.id,
        kind=MaterialKind.REFERENCE,
        title="元件清单与注意事项.pdf",
        sort_order=1,
    )
    db.add_all([guide, refs])
    db.flush()

    template = ReportTemplate(
        experiment_id=experiment.id,
        version=1,
        status=TemplateStatus.DRAFT,
        source=TemplateSource.AI_DRAFT,
        name="RC 低通滤波器 报告模板（AI 草案）",
        instructions="由任务理解草案生成，教师确认前不对学生生效。",
    )
    db.add(template)
    db.flush()
    for order, (key, label, answer_type, required) in enumerate(SECTIONS):
        db.add(
            ReportTemplateSection(
                template_id=template.id,
                key=key,
                title=label,
                answer_type=answer_type,
                required=required,
                sort_order=order,
            )
        )

    job = TaskUnderstandingJob(
        experiment_id=experiment.id,
        requested_by=owner.id,
        status=UnderstandingJobStatus.COMPLETED,
        stage=UnderstandingJobStage.COMPLETED,
        progress=100,
        material_fingerprint=hashlib.sha256(
            f"seed:{experiment.id}:{guide.id}:{refs.id}".encode()
        ).hexdigest(),
        idempotency_key=f"seed-task-draft-{experiment.id}",
    )
    db.add(job)
    db.flush()

    draft = ExperimentTaskDraft(
        experiment_id=experiment.id,
        job_id=job.id,
        template_id=template.id,
        version=1,
        status=TaskDraftStatus.DRAFT,
        title=experiment.title,
        summary=experiment.summary,
        overall_confidence=Decimal("0.8150"),
    )
    db.add(draft)
    db.flush()
    job.draft_id = draft.id
    job.template_id = template.id

    fields = (
        (
            TaskFieldKind.PURPOSE,
            TaskFieldStatus.PRESENT,
            Decimal("0.9300"),
            "观测 RC 低通网络的幅频特性，验证截止频率 f₀=1/(2πRC)。",
            None,
            (guide, 2, "实验目的位于第 2 节开头。", Decimal("0.9500")),
        ),
        (
            TaskFieldKind.PRINCIPLE,
            TaskFieldStatus.PRESENT,
            Decimal("0.9100"),
            "一阶 RC 低通：|H(jω)|=1/√(1+(ωRC)²)，截止处幅值衰减 3 dB。",
            None,
            (guide, 2, "传递函数推导见第 2 节原理部分。", Decimal("0.9200")),
        ),
        (
            TaskFieldKind.OPERATION_REQUIREMENTS,
            TaskFieldStatus.UNCERTAIN,
            Decimal("0.4500"),
            "信号发生器 CH1 输入 5 Vpp，示波器双通道同步观测输出；需逐点扫频并等步距取值。",
            "扫频范围在材料中出现 100Hz-10kHz 与 200Hz-20kHz 两处不一致，无法确定以哪份为准。",
            (guide, 3, "扫频范围：100Hz-10kHz，对数间隔。", Decimal("0.6000")),
            (refs, 5, "扫频范围建议 200Hz-20kHz，覆盖两倍 f₀。", Decimal("0.5200")),
        ),
        (
            TaskFieldKind.KEY_PARAMETERS,
            TaskFieldStatus.MISSING,
            None,
            None,
            "材料未给出 R、C 的标称值与容差，需教师补充后学生才能选件。",
        ),
        (
            TaskFieldKind.DATA_RECORDING,
            TaskFieldStatus.PRESENT,
            Decimal("0.8800"),
            "每个频点记录输入/输出幅值与相位差，截止频率附近加密取点；表格提交。",
            None,
            (guide, 4, "数据记录表：频率、Vin、Vout、相位差。", Decimal("0.9000")),
        ),
        (
            TaskFieldKind.REPORT_REQUIREMENTS,
            TaskFieldStatus.PRESENT,
            Decimal("0.9000"),
            "报告含幅频/相频曲线、实测 f₀ 与理论值偏差分析、误差来源讨论。",
            None,
            (guide, 6, "报告要求：曲线、偏差、误差分析三部分。", Decimal("0.9100")),
            (refs, 5, "误差讨论须覆盖仪器带宽与元件容差。", Decimal("0.8400")),
        ),
    )
    for order, entry in enumerate(fields):
        kind, status, confidence, content, reason, *evidences = entry
        field = ExperimentTaskDraftField(
            draft_id=draft.id,
            field_kind=kind,
            status=status,
            content=content,
            confidence=confidence,
            uncertainty_reason=reason,
            sort_order=order + 1,
        )
        db.add(field)
        db.flush()
        for material, page, excerpt, evidence_confidence in evidences:
            db.add(
                ExperimentTaskFieldEvidence(
                    field_id=field.id,
                    material_id=material.id,
                    block_id=f"seed-{kind.value.lower()}-{page}",
                    page=page,
                    section_path=f"第 {page} 页",
                    start_offset=0,
                    end_offset=len(excerpt),
                    excerpt=excerpt,
                    confidence=evidence_confidence,
                )
            )
    db.flush()
    return experiment


def review_chain(
    db: Session,
    *,
    job: AiReviewJob,
    teacher: User,
    report: Report,
    template: ReportTemplate,
    version: RubricVersion,
    dimensions: dict[str, RubricDimension],
    total: Decimal,
    rng: random.Random,
    awaiting: bool,
) -> TeacherReview:
    """一份报告的完整链路：AI 结果 → 逐维度分数与证据 → 教师确认分 → 批语与改分流水。

    ``awaiting=True`` 时教师还没确认：保留 ``HIGH`` 未决疑点，复核队列与 FOCUS 过滤才有活可干。
    """
    content = draft_content(rng)
    report.status = ReportStatus.SUBMITTED
    report.latest_version = 1
    report.submitted_version = 1
    report.submitted_at = utc_now() - timedelta(days=9)
    db.add(report)
    db.flush()
    db.add(
        ReportVersion(
            report_id=report.id,
            version=1,
            kind=VersionKind.SUBMISSION,
            content=content,
            content_hash=content_hash(content),
            created_by=report.student_id,
        )
    )
    db.add(
        AiReviewJobItem(
            job_id=job.id,
            report_id=report.id,
            report_version=1,
            status=JobItemStatus.SUCCEEDED,
            attempts=1,
        )
    )

    result = AiReviewResult(
        job_id=job.id,
        report_id=report.id,
        rubric_version_id=version.id,
        status=ResultStatus.PENDING_REVIEW,
        overall_confidence=money(rng.uniform(0.72, 0.97)),
        summary="数据记录完整，波形读数与理论值基本吻合；结果分析一节以描述为主，推导偏少。",
    )
    db.add(result)
    db.flush()

    # 维度分：先按满分占比抽样，再整体缩放到目标总分。量规把维度满分设成权重占比，所以三份
    # 维度分之和就是总分——不这么做，教师端的分维度明细与 #17 的统计会对不上快照总分。
    weights = {key: dim.max_score or dim.weight_percent for key, dim in dimensions.items()}
    ratios = {
        key: Decimal(str(min(1.0, max(0.25, rng.gauss(DIMENSION_MEANS.get(key, 0.78), 0.11)))))
        for key in dimensions
    }
    weighted = {key: ratios[key] * weights[key] for key in dimensions}
    subtotal = sum(weighted.values(), Decimal("0"))
    scale = total / subtotal if subtotal else Decimal("1")
    ai_scores = {
        key: (weighted[key] * scale).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        for key in dimensions
    }
    drift = total - sum(ai_scores.values(), Decimal("0"))
    if drift:
        ai_scores[next(iter(ai_scores))] += drift

    pending_key: str | None = None
    if awaiting and rng.random() < 0.35:
        # 有一处模型判"需要人工"：该维度不出分，整份建议总分按硬约束留空。
        pending_key = rng.choice(list(ai_scores))

    section_of = {key: section for key, _, _, section, _mean in DIMENSIONS}
    for key, dimension in dimensions.items():
        if key == pending_key:
            db.add(
                AiResultScore(
                    result_id=result.id,
                    dimension_id=dimension.id,
                    score=None,
                    confidence=None,
                    verdict=ScoreVerdict.NEEDS_HUMAN_REVIEW,
                    rationale="该维度证据不足：正文未见与波形对应的判读依据，需教师人工给分。",
                )
            )
            db.add(
                AiUncertainty(
                    result_id=result.id,
                    dimension_id=dimension.id,
                    code="EVIDENCE_MISSING",
                    reason="找不到可支撑该维度判断的报告原文片段。",
                    severity=UncertaintySeverity.HIGH,
                    status=UncertaintyStatus.UNRESOLVED,
                )
            )
            continue
        db.add(
            AiResultScore(
                result_id=result.id,
                dimension_id=dimension.id,
                score=ai_scores[key],
                confidence=money(rng.uniform(0.7, 0.96)),
                verdict=ScoreVerdict.SUGGEST,
                rationale=f"{dimension.name}：与模板「{section_of[key]}」一节的记录一致。",
            )
        )
        db.add(
            AiEvidence(
                result_id=result.id,
                dimension_id=dimension.id,
                source=EvidenceSource.REPORT,
                kind=EvidenceKind.TEXT if section_of[key] != "waveform" else EvidenceKind.TABLE,
                report_version=1,
                section_key=section_of[key],
                start_offset=0,
                end_offset=120,
                excerpt="实测 τ 平均 0.481 ms，与理论 0.470 ms 偏差 2.3%，在仪器误差范围内。",
                confidence=money(rng.uniform(0.74, 0.97)),
            )
        )

    suggested = None if pending_key else sum(ai_scores.values(), Decimal("0"))
    result.suggested_total_score = suggested

    # 教师侧：待复核只填第一维（工作台要看得出"改到一半"），已确认补齐全部维度，其中
    # "需要人工"那一维由教师给分；已确认的总分取维度分之和，与发布快照同源。
    keys = list(dimensions)
    editable = keys[:1] if awaiting else keys
    finals: dict[str, Decimal] = {}
    overridden_keys: set[str] = set()
    for key in editable:
        ceiling = dimensions[key].max_score or Decimal("100.00")
        if key == pending_key:
            finals[key] = money(rng.uniform(0.55, 0.85) * float(ceiling))
            continue
        score = min(ai_scores[key], ceiling)
        if not awaiting and rng.random() < 0.15:
            moved = money(float(score) + rng.choice([-3.0, -2.0, 2.0]))
            score = money(max(0.0, min(float(ceiling), float(moved))))
            overridden_keys.add(key)
        finals[key] = score
    if not awaiting:
        # 补分与取整都可能让 Σ维度 ≠ 目标总分，最后校准到最后一维，别让明细和总和对不上。
        gap = total - sum(finals.values(), Decimal("0"))
        if gap:
            tail = keys[-1]
            ceiling = dimensions[tail].max_score or Decimal("100.00")
            finals[tail] = money(max(0.0, min(float(ceiling), float(finals[tail] + gap))))

    review = TeacherReview(
        report_id=report.id,
        experiment_id=report.experiment_id,
        reviewer_id=teacher.id,
        ai_result_id=result.id,
        mode=ReviewMode.FULL,
        status=TeacherReviewStatus.IN_PROGRESS if awaiting else TeacherReviewStatus.CONFIRMED,
        total_score=None if awaiting else sum(finals.values(), Decimal("0")),
        started_at=utc_now() - timedelta(days=6),
        confirmed_at=None if awaiting else utc_now() - timedelta(days=5),
    )
    db.add(review)
    db.flush()

    for key in editable:
        dimension = dimensions[key]
        db.add(
            TeacherDimensionScore(
                review_id=review.id,
                dimension_id=dimension.id,
                ai_score=None if key == pending_key else ai_scores[key],
                score=finals[key],
                is_overridden=key in overridden_keys,
            )
        )
        if key in overridden_keys:
            db.add(
                ScoreChange(
                    review_id=review.id,
                    dimension_id=dimension.id,
                    before_score=ai_scores[key],
                    after_score=finals[key],
                    reason="表格两列读数互相矛盾，按复算值调整。",
                    actor_id=teacher.id,
                )
            )

    db.add(
        TeacherReviewComment(
            review_id=review.id,
            section_key="result",
            content="分析节写清了偏差来源，下次补一段误差传递推导就完整了。",
            visibility=CommentVisibility.STUDENT,
            author_id=teacher.id,
        )
    )
    if awaiting:
        code, severity, reason = OPEN_CODES[rng.randrange(len(OPEN_CODES))]
        db.add(
            AiUncertainty(
                result_id=result.id,
                dimension_id=dimensions["data"].id,
                code=code,
                reason=reason,
                severity=severity,
                status=UncertaintyStatus.UNRESOLVED,
            )
        )
    elif rng.random() < 0.4:
        # 已确认的报告：HIGH 疑点必须已裁决，否则闸门形同虚设。
        db.add(
            AiUncertainty(
                result_id=result.id,
                dimension_id=dimensions["analysis"].id,
                code="VALUE_MISMATCH",
                reason="一处表格读数与正文结论不一致，已按正文为准。",
                severity=UncertaintySeverity.HIGH,
                status=UncertaintyStatus.OVERRIDDEN,
                resolved_by=teacher.id,
                resolved_at=utc_now() - timedelta(days=5),
            )
        )
    if not awaiting and rng.random() < 0.3:
        db.add(
            TeacherReviewComment(
                review_id=review.id,
                dimension_id=dimensions["data"].id,
                content="内部备注：数据与邻座高度雷同，留意是否需要面谈。",
                visibility=CommentVisibility.TEACHER_ONLY,
                author_id=teacher.id,
            )
        )
    report.status = ReportStatus.AWAITING_REVIEW if awaiting else ReportStatus.CONFIRMED
    db.flush()
    return review


def publish_batch(
    db: Session,
    *,
    experiment: Experiment,
    teaching_class: TeachingClass,
    publisher: User,
    rubric_version: RubricVersion,
    pairs: list[tuple[Report, TeacherReview]],
    status: PublicationStatus,
    days_ago: float,
    note: str,
    key: str,
) -> GradePublication:
    """发布批次：与 ``create_draft`` + ``publish`` 同形状的行，含 ``review_id`` 钉引用。

    一个批次只装同一个实验任务的报告（#16 的边界），所以量规版本整体传进来。
    """
    published_at = (
        None if status is PublicationStatus.DRAFT else utc_now() - timedelta(days=days_ago)
    )
    publication = GradePublication(
        experiment_id=experiment.id,
        class_id=teaching_class.id,
        publisher_id=publisher.id,
        status=status,
        total_count=len(pairs),
        note=note,
        idempotency_key=key,
        published_at=published_at,
        revoked_at=utc_now() - timedelta(days=days_ago - 1)
        if status is PublicationStatus.REVOKED
        else None,
    )
    db.add(publication)
    db.flush()
    for report, review in pairs:
        db.add(
            GradePublicationItem(
                publication_id=publication.id,
                report_id=report.id,
                student_id=report.student_id,
                rubric_version_id=rubric_version.id,
                total_score=review.total_score or Decimal("0.00"),
                review_id=review.id,
            )
        )
        if status is PublicationStatus.PUBLISHED:
            report.status = ReportStatus.PUBLISHED
    db.flush()
    return publication


def self_check(
    db: Session,
    *,
    admin: CurrentUser,
    experiment_id: int,
    class_id: int,
    teacher: CurrentUser,
    student_id: int,
) -> None:
    """用真实读取服务复核数据可见——灌进去的数据必须能被接口读出来，否则演示现场是假的。

    教师 actor 要带可见范围：角色能看哪些班是每次请求现算的（#6），空 ``class_ids`` 的教师
    读到空队列是正确行为，不是队列坏了——第一次自检就是被这一点骗过的。
    """
    summary = GradeService(db).summary(
        actor=admin, experiment_id=experiment_id, class_id=class_id, pass_ratio=Decimal("0.6")
    )
    if summary.totals.count == 0:
        raise SystemExit("自检失败：/grades/summary 读到 0 条生效成绩")
    issues = GradeService(db).common_issues(
        actor=admin, experiment_id=experiment_id, class_id=class_id, pass_ratio=Decimal("0.6")
    )
    if not issues.low_dimensions:
        raise SystemExit("自检失败：弱项维度为空，共性问题视图没有内容可讲")
    queue, queue_total = ReviewService(db).list_queue(
        actor=teacher,
        experiment_id=experiment_id,
        mode=ReviewMode.FULL,
        page=PageParams(page=1, page_size=5),
    )
    if queue_total == 0:
        raise SystemExit("自检失败：/reviews/queue 读到 0 条待复核，教师端打开是空的")
    focus_total = ReviewService(db).list_queue(
        actor=teacher,
        experiment_id=experiment_id,
        mode=ReviewMode.FOCUS,
        page=PageParams(page=1, page_size=5),
    )[1]
    mine, mine_total = GradeService(db).student_grades(
        student=CurrentUser(user_id=student_id, name="学生", role=ROLE_STUDENT),
        page=PageParams(page=1, page_size=10),
    )
    if mine_total == 0:
        raise SystemExit("自检失败：演示学生读不到自己的已发布成绩")
    print(
        f"自检：生效成绩 {summary.totals.count} 条（均值 {summary.totals.mean}，及格率 "
        f"{summary.totals.pass_rate}），维度 {len(summary.dimensions)} 项，弱项 "
        f"{len(issues.low_dimensions)} 项，疑点热度 {len(issues.frequent_uncertainties)} 类，"
        f"最近批语 {len(issues.recent_comments)} 条，"
        f"复核队列 {queue_total} 条（FOCUS {focus_total}，首页 {len(queue)}），"
        f"演示学生可见成绩 {mine_total} 条（{[row.report_title for row in mine][:2]}）"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="灌演示数据")
    parser.add_argument(
        "--class-size", type=int, default=24, help="电子1班学生数（全部有报告现场）"
    )
    parser.add_argument(
        "--extra-students", type=int, default=0, help="额外只建账号的学生数（名单规模演示）"
    )
    parser.add_argument(
        "--password", default="Demo-2026!", help="所有演示账号共用口令（至少 8 位）"
    )
    parser.add_argument("--seed", type=int, default=20260401, help="随机种子，决定分数分布可复现")
    args = parser.parse_args()

    if len(args.password) < 8:
        raise SystemExit("--password 至少 8 位（#6 的口令策略）")
    rng = random.Random(args.seed)

    with session_scope() as db:
        if db.scalar(select(Course).where(Course.code == MARKER_COURSE)) is not None:
            print(
                f"已灌过（课程 {MARKER_COURSE} 存在），跳过。"
                "要重灌：docker compose down -v 起干净栈后再跑。"
            )
            return 0

        digest = hash_password(
            args.password
        )  # 只算一次：PBKDF2 每次几十万次迭代，2000 个账号会跑很久
        admin = add_user(
            db,
            role="ADMIN",
            name="演示管理员",
            password_hash=digest,
            student_no=None,
            email="demo-admin@eelab.test",
        )
        teacher1 = add_user(
            db,
            role=ROLE_TEACHER,
            name="陈老师",
            password_hash=digest,
            student_no=None,
            email="demo-teacher1@eelab.test",
        )
        teacher2 = add_user(
            db,
            role=ROLE_TEACHER,
            name="顾老师",
            password_hash=digest,
            student_no=None,
            email="demo-teacher2@eelab.test",
        )

        course1 = Course(
            code=MARKER_COURSE,
            name="电子电路实验",
            description="RLC 电路时域与频域特性测量。",
            department="电子信息学院",
            academic_year="2026-2027",
            semester=1,
            status=TeachingStatus.ACTIVE,
        )
        course2 = Course(
            code="DEMO-EE201",
            name="数字逻辑实验",
            department="电子信息学院",
            academic_year="2026-2027",
            semester=1,
            status=TeachingStatus.ACTIVE,
        )
        db.add_all([course1, course2])
        db.flush()

        class1 = TeachingClass(course_id=course1.id, name="电子2401班")
        class2 = TeachingClass(course_id=course1.id, name="电子2402班")
        class3 = TeachingClass(course_id=course2.id, name="数逻2401班")
        db.add_all([class1, class2, class3])
        db.flush()
        db.add_all(
            [
                ClassTeacher(
                    class_id=class1.id, teacher_id=teacher1.id, role=ClassTeacherRole.LEAD
                ),
                ClassTeacher(
                    class_id=class2.id, teacher_id=teacher1.id, role=ClassTeacherRole.LEAD
                ),
                ClassTeacher(
                    class_id=class1.id, teacher_id=teacher2.id, role=ClassTeacherRole.CO_TEACHER
                ),
                ClassTeacher(
                    class_id=class3.id, teacher_id=teacher2.id, role=ClassTeacherRole.LEAD
                ),
            ]
        )

        students: list[User] = []
        for index in range(args.class_size + args.extra_students):
            student = add_user(
                db,
                role=ROLE_STUDENT,
                name=name_of(rng, index),
                password_hash=digest,
                student_no=f"2026{index + 1:04d}",
                email=f"demo-student{index + 1}@eelab.test",
            )
            students.append(student)
            db.add(
                ClassStudent(
                    class_id=class1.id,
                    student_id=student.id,
                    status=EnrollmentStatus.ACTIVE,
                    enrolled_at=utc_now() - timedelta(days=30),
                )
            )
        others = []
        for index in range(12):
            student = add_user(
                db,
                role=ROLE_STUDENT,
                name=name_of(rng, 100 + index),
                password_hash=digest,
                student_no=f"2026{500 + index:04d}",
                email=f"demo-student-b{index + 1}@eelab.test",
            )
            others.append(student)
            db.add(
                ClassStudent(
                    class_id=class2.id, student_id=student.id, status=EnrollmentStatus.ACTIVE
                )
            )
        digital = []
        for index in range(12):
            student = add_user(
                db,
                role=ROLE_STUDENT,
                name=name_of(rng, 200 + index),
                password_hash=digest,
                student_no=f"2026{700 + index:04d}",
                email=f"demo-student-c{index + 1}@eelab.test",
            )
            digital.append(student)
            db.add(
                ClassStudent(
                    class_id=class3.id, student_id=student.id, status=EnrollmentStatus.ACTIVE
                )
            )
        db.flush()

        e1, t1, v1, d1 = add_experiment(
            db,
            course=course1,
            owner=teacher1,
            title="RC 电路的时域响应",
            summary="观测方波激励下的充放电曲线，测定时间常数。",
            class_ids=[class1.id, class2.id],
            rubric_name="RC 电路报告量规",
        )
        e2, t2, v2, d2 = add_experiment(
            db,
            course=course1,
            owner=teacher1,
            title="RLC 串联谐振特性",
            summary="测绘谐振曲线，读取品质因数。",
            class_ids=[class1.id],
            rubric_name="RLC 谐振量规",
        )
        e3, t3, v3, d3 = add_experiment(
            db,
            course=course2,
            owner=teacher2,
            title="组合逻辑设计与仿真",
            summary="用中规模集成件实现表决器并验证真值表。",
            class_ids=[class3.id],
            rubric_name="组合逻辑量规",
        )
        for dimensions in (d1, d2, d3):
            for dimension_key, label, severity, code in CHECK_ITEMS:
                db.add(
                    RubricCheckItem(
                        dimension_id=dimensions[dimension_key].id,
                        name=label,
                        description=f"判据：{label}（未过则产生 {code} 疑点）。",
                        severity=severity,
                        required=severity is CheckItemSeverity.BLOCKING,
                        sort_order=0,
                    )
                )
        db.flush()
        # #26 审核动线的活样本：DRAFT 实验 + 未确认任务理解草案，随课程标记一起清理重建。
        add_task_draft_demo(db, course=course1, owner=teacher1)

        def new_job(
            experiment: Experiment, version: RubricVersion, owner: User, total: int
        ) -> AiReviewJob:
            job = AiReviewJob(
                experiment_id=experiment.id,
                rubric_version_id=version.id,
                requested_by=owner.id,
                status=JobStatus.COMPLETED,
                stage=JobStage.COMPLETED,
                progress=100,
                total=total,
                succeeded=total,
                failed=0,
                started_at=utc_now() - timedelta(days=8),
                finished_at=utc_now() - timedelta(days=8, minutes=-12),
            )
            db.add(job)
            db.flush()
            return job

        # E1 / 电子1班：60% 走完发布，20% 已确认未发布，其余停在待复核或草稿。
        graded = students[: args.class_size]
        published_slice = graded[: max(1, int(args.class_size * 0.6))]
        confirmed_slice = graded[
            len(published_slice) : max(len(published_slice) + 1, int(args.class_size * 0.8))
        ]
        awaiting_slice = graded[len(published_slice) + len(confirmed_slice) : len(graded) - 2]
        draft_slice = graded[len(graded) - 2 :]

        job1 = new_job(e1, v1, teacher1, args.class_size)
        pairs: list[tuple[Report, TeacherReview]] = []
        first_student: int | None = None
        for member in graded:
            total = money(max(38.0, min(99.0, rng.gauss(78.0, 11.0))))
            report = Report(
                experiment_id=e1.id,
                student_id=member.id,
                template_id=t1.id,
                title=f"{e1.title} · {member.name}",
                status=ReportStatus.DRAFT,
                source=ReportSource.ONLINE,
                latest_version=0,
            )
            if member in draft_slice:
                db.add(report)
                db.flush()
                content = draft_content(rng)
                db.add(
                    ReportVersion(
                        report_id=report.id,
                        version=1,
                        kind=VersionKind.DRAFT,
                        content=content,
                        content_hash=content_hash(content),
                        created_by=member.id,
                    )
                )
                report.latest_version = 1
                db.flush()
                continue
            awaiting = member in awaiting_slice
            review = review_chain(
                db,
                job=job1,
                teacher=teacher1,
                report=report,
                template=t1,
                version=v1,
                dimensions=d1,
                total=total,
                rng=rng,
                awaiting=awaiting,
            )
            # 只有 published_slice 进批次；confirmed_slice 停在"已确认未发布"，
            # 覆盖率与"谁还没发"这件事才看得见（教学分析的 roster 差值不是凭空冒出来的）。
            if not awaiting and member in published_slice:
                pairs.append((report, review))
                if first_student is None:
                    first_student = member.id

        older = [(report, review) for report, review in pairs[: max(1, len(pairs) // 3)]]
        publish_batch(
            db,
            experiment=e1,
            teaching_class=class1,
            publisher=teacher1,
            rubric_version=v1,
            pairs=older,
            status=PublicationStatus.REVOKED,
            days_ago=10,
            note="初版发布后发现有维度算错，撤回重发。",
            key="seed-e1-revoked",
        )
        publish_batch(
            db,
            experiment=e1,
            teaching_class=class1,
            publisher=teacher1,
            rubric_version=v1,
            pairs=pairs,
            status=PublicationStatus.PUBLISHED,
            days_ago=2,
            note="第 3 周成绩发布（含修正后的分析维度）。",
            key="seed-e1-published",
        )

        # E1 / 电子2班：全停在待复核，教师队列有量。
        for member in others:
            total = money(max(40.0, min(97.0, rng.gauss(74.0, 12.0))))
            report = Report(
                experiment_id=e1.id,
                student_id=member.id,
                template_id=t1.id,
                title=f"{e1.title} · {member.name}",
                status=ReportStatus.DRAFT,
                source=ReportSource.ONLINE,
                latest_version=0,
            )
            review_chain(
                db,
                job=job1,
                teacher=teacher1,
                report=report,
                template=t1,
                version=v1,
                dimensions=d1,
                total=total,
                rng=rng,
                awaiting=True,
            )

        # E2：一半待复核，一半已确认，覆盖率不满是刻意的（教学分析要看"谁还没发"）。
        job2 = new_job(e2, v2, teacher1, 12)
        for index, member in enumerate(graded[: min(12, len(graded))]):
            total = money(max(42.0, min(96.0, rng.gauss(76.0, 10.0))))
            report = Report(
                experiment_id=e2.id,
                student_id=member.id,
                template_id=t2.id,
                title=f"{e2.title} · {member.name}",
                status=ReportStatus.DRAFT,
                source=ReportSource.ONLINE,
                latest_version=0,
            )
            review_chain(
                db,
                job=job2,
                teacher=teacher1,
                report=report,
                template=t2,
                version=v2,
                dimensions=d2,
                total=total,
                rng=rng,
                awaiting=index % 2 == 0,
            )

        # E3：数逻课也走一遍发布，另一门课的成绩视图不空。
        job3 = new_job(e3, v3, teacher2, len(digital))
        e3_pairs: list[tuple[Report, TeacherReview]] = []
        for index, member in enumerate(digital):
            total = money(max(45.0, min(98.0, rng.gauss(80.0, 9.0))))
            report = Report(
                experiment_id=e3.id,
                student_id=member.id,
                template_id=t3.id,
                title=f"{e3.title} · {member.name}",
                status=ReportStatus.DRAFT,
                source=ReportSource.ONLINE,
                latest_version=0,
            )
            review = review_chain(
                db,
                job=job3,
                teacher=teacher2,
                report=report,
                template=t3,
                version=v3,
                dimensions=d3,
                total=total,
                rng=rng,
                awaiting=index >= len(digital) // 2,
            )
            if index < len(digital) // 2:
                e3_pairs.append((report, review))
        publish_batch(
            db,
            experiment=e3,
            teaching_class=class3,
            publisher=teacher2,
            rubric_version=v3,
            pairs=e3_pairs,
            status=PublicationStatus.PUBLISHED,
            days_ago=4,
            note="第 3 周成绩发布。",
            key="seed-e3-published",
        )
        db.flush()

        self_check(
            db,
            admin=CurrentUser(user_id=admin.id, name=admin.name, role="ADMIN"),
            experiment_id=e1.id,
            class_id=class1.id,
            teacher=CurrentUser(
                user_id=teacher1.id,
                name=teacher1.name,
                role=ROLE_TEACHER,
                class_ids=(class1.id, class2.id),
                course_ids=(course1.id,),
            ),
            student_id=first_student or graded[0].id,
        )

        published_student = next((row for row in published_slice), students[0])
        awaiting_student = next(iter(awaiting_slice), published_student)
        print(
            f"\n演示账号（口令统一 {args.password}）：\n"
            + "\n".join(
                [
                    f"  管理员  {admin.email}",
                    f"  教师    {teacher1.email}（电子2401/2402 任课）",
                    f"  教师    {teacher2.email}（电子2401 协同、数逻2401 任课）",
                    f"  学生    {published_student.email}（学号 {published_student.student_no}，"
                    "已发布成绩 → 学生端反馈页）",
                    f"  学生    {awaiting_student.email}（学号 {awaiting_student.student_no}，"
                    "停在待复核 → 教师队列 FOCUS 过滤）",
                ]
            )
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
