"""experiments 模块业务入口。

事务提交与回滚在本层控制，路由层不直接操作会话。

#9 写报告时需要知道"这个任务现在能不能交、按哪份模板交、面向哪些班"，而这些列都在本模块的表里。
跨模块只走 service 公共接口（docs/backend-architecture.md §5），所以这里对外给的是**扁平快照**
而不是 ORM 行：reports 拿到的是字符串状态与 ID 元组，不会把本模块的表结构变成别人的依赖。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.experiments.models import (
    Experiment,
    ExperimentClassTarget,
    ExperimentMaterial,
    ReportTemplate,
    ReportTemplateSection,
    TemplateStatus,
)


@dataclass(frozen=True, slots=True)
class SubmissionContext:
    """一次提交判定所需的最小事实。

    ``template_id`` 只认 ``CONFIRMED`` 的那一行：模板草案（``DRAFT``）结构随时会改，
    按它校验出来的报告结构解释不了自己；同一实验至多一行生效模板由 #7 的确认动作保证，
    这里按 ``version`` 最大的生效行取，容住确认动作尚未收敛的中间态。
    """

    experiment_id: int
    course_id: int
    title: str
    status: str
    due_at: datetime | None
    template_id: int | None
    class_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class SectionSpec:
    """模板章节定义，供报告结构校验（#9 内置校验器与 #11 的解析器共用同一份事实）。"""

    key: str
    title: str
    answer_type: str
    required: bool


@dataclass(frozen=True, slots=True)
class MaterialSpec:
    """实验材料只读快照，供 #11 ``MATERIAL_PARSE`` 阶段消费。"""

    material_id: int
    kind: str
    title: str
    file_id: int | None
    sort_order: int


class ExperimentService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def submission_context(self, experiment_id: int) -> SubmissionContext | None:
        """任务是否可提交、生效模板与下发范围；实验不存在返回 ``None``，由调用方定错误口径。"""
        experiment = self.db.get(Experiment, experiment_id)
        if experiment is None:
            return None
        template_id = self.db.scalar(
            select(ReportTemplate.id)
            .where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.CONFIRMED,
            )
            .order_by(ReportTemplate.version.desc())
            .limit(1)
        )
        class_ids = tuple(
            self.db.scalars(
                select(ExperimentClassTarget.class_id)
                .where(ExperimentClassTarget.experiment_id == experiment_id)
                .order_by(ExperimentClassTarget.class_id)
            )
        )
        return SubmissionContext(
            experiment_id=experiment.id,
            course_id=experiment.course_id,
            title=experiment.title,
            status=experiment.status.value,
            due_at=experiment.due_at,
            template_id=template_id,
            class_ids=class_ids,
        )

    def template_sections(self, template_id: int) -> tuple[SectionSpec, ...]:
        """生效模板的章节清单，按 ``sort_order`` 排好，校验与渲染都以此为准。"""
        rows = self.db.execute(
            select(ReportTemplateSection).where(ReportTemplateSection.template_id == template_id)
        ).scalars()
        ordered = sorted(rows.all(), key=lambda row: (row.sort_order, row.id))
        return tuple(
            SectionSpec(
                key=section.key,
                title=section.title,
                answer_type=section.answer_type.value,
                required=section.required,
            )
            for section in ordered
        )

    def materials_for_experiment(self, experiment_id: int) -> tuple[MaterialSpec, ...]:
        """实验挂接的课件与指导材料列表，供 AI 评阅前置解析消费。"""
        rows = self.db.execute(
            select(ExperimentMaterial).where(ExperimentMaterial.experiment_id == experiment_id)
        ).scalars()
        ordered = sorted(rows.all(), key=lambda row: (row.sort_order, row.id))
        return tuple(
            MaterialSpec(
                material_id=row.id,
                kind=row.kind.value,
                title=row.title,
                file_id=row.file_id,
                sort_order=row.sort_order,
            )
            for row in ordered
        )
