"""experiments 模块业务入口（issue #7 + #9 接缝）。

事务提交与回滚在本层控制，路由层不直接操作会话。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.response import PageParams
from app.core.security import ROLE_STUDENT, ROLE_TEACHER, CurrentUser, forbidden
from app.core.storage import S3Storage
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.experiments.errors import (
    experiment_not_found,
    material_file_invalid,
    material_not_found,
    publish_classes_invalid,
    state_invalid,
    template_not_found,
    template_unconfirmed,
    title_taken,
)
from app.modules.experiments.models import (
    Experiment,
    ExperimentClassTarget,
    ExperimentMaterial,
    ExperimentStatus,
    ExperimentTaskDraft,
    MaterialKind,
    ReportTemplate,
    ReportTemplateSection,
    TaskDraftStatus,
    TemplateSource,
    TemplateStatus,
)
from app.modules.experiments.schemas import TemplateSectionInput
from app.modules.files.models import FileCategory
from app.modules.files.service import FileService
from app.modules.teaching.service import TeachingService


@dataclass(frozen=True, slots=True)
class SubmissionContext:
    """一次提交判定所需的最小事实。"""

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
class ExperimentDetail:
    experiment: Experiment
    class_ids: list[int]
    active_template_id: int | None
    active_template_version: int | None


@dataclass(frozen=True, slots=True)
class MaterialDetail:
    material: ExperimentMaterial
    file_name: str | None
    size_bytes: int | None
    content_type: str | None


@dataclass(frozen=True, slots=True)
class TemplateDetail:
    template: ReportTemplate
    sections: list[ReportTemplateSection]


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
        self.settings: Settings = get_settings()

    # ------------------------------------------------------------------ 跨模块只读接口（#7/#9）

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

    def course_has_experiments(self, course_id: int) -> bool:
        count = self.db.scalar(
            select(func.count(Experiment.id)).where(Experiment.course_id == course_id)
        )
        return bool(count and count > 0)

    def class_has_targets(self, class_id: int) -> bool:
        count = self.db.scalar(
            select(func.count(ExperimentClassTarget.id)).where(
                ExperimentClassTarget.class_id == class_id
            )
        )
        return bool(count and count > 0)

    # ------------------------------------------------------------------ 实验任务 CRUD

    def list_experiments(
        self,
        *,
        actor: CurrentUser,
        course_id: int | None = None,
        status: ExperimentStatus | None = None,
        page: PageParams,
    ) -> tuple[list[ExperimentDetail], int]:
        if course_id is not None and not actor.is_admin and course_id not in actor.course_ids:
            raise forbidden({"course_id": course_id})

        stmt = select(Experiment)
        if actor.role == ROLE_STUDENT:
            if not actor.class_ids:
                return [], 0
            targeted_ids = select(ExperimentClassTarget.experiment_id).where(
                ExperimentClassTarget.class_id.in_(actor.class_ids)
            )
            stmt = stmt.where(
                Experiment.status.in_([ExperimentStatus.PUBLISHED, ExperimentStatus.CLOSED]),
                Experiment.id.in_(targeted_ids),
            )
        elif actor.role == ROLE_TEACHER:
            if not actor.course_ids:
                return [], 0
            stmt = stmt.where(Experiment.course_id.in_(actor.course_ids))

        if course_id is not None:
            stmt = stmt.where(Experiment.course_id == course_id)
        if status is not None:
            stmt = stmt.where(Experiment.status == status)

        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            self.db.scalars(
                stmt.order_by(Experiment.id.desc()).offset(page.offset).limit(page.limit)
            )
        )
        return self._details_for(rows), total

    def create_experiment(
        self,
        *,
        actor: CurrentUser,
        course_id: int,
        title: str,
        summary: str | None,
        description: str | None,
        max_score: Decimal,
        due_at: datetime | None,
    ) -> ExperimentDetail:
        TeachingService(self.db).get_course(actor=actor, course_id=course_id)
        dup = self.db.scalar(
            select(Experiment.id).where(
                Experiment.course_id == course_id, Experiment.title == title
            )
        )
        if dup is not None:
            raise title_taken(course_id, title)

        experiment = Experiment(
            course_id=course_id,
            title=title,
            summary=summary,
            description=description,
            status=ExperimentStatus.DRAFT,
            max_score=max_score,
            due_at=due_at,
            created_by=actor.user_id,
        )
        self.db.add(experiment)
        try:
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise title_taken(course_id, title) from exc

        record_operation(
            self.db,
            action="experiment.create",
            target_type="experiment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=experiment.id,
            detail={"course_id": course_id, "title": title},
        )
        self.db.commit()
        self.db.refresh(experiment)
        return self._details_for([experiment])[0]

    def get_experiment(self, *, actor: CurrentUser, experiment_id: int) -> ExperimentDetail:
        experiment = self._load_readable(actor=actor, experiment_id=experiment_id)
        return self._details_for([experiment])[0]

    def update_experiment(
        self, *, actor: CurrentUser, experiment_id: int, fields: dict[str, Any]
    ) -> ExperimentDetail:
        experiment = self._load_writable(actor=actor, experiment_id=experiment_id)

        new_title = fields.get("title")
        if new_title is not None and new_title != experiment.title:
            dup = self.db.scalar(
                select(Experiment.id).where(
                    Experiment.course_id == experiment.course_id,
                    Experiment.title == new_title,
                    Experiment.id != experiment_id,
                )
            )
            if dup is not None:
                raise title_taken(experiment.course_id, new_title)

        new_status = fields.pop("status", None)
        if new_status is not None and new_status is not experiment.status:
            self._apply_status_transition(experiment, new_status)

        for key, value in fields.items():
            setattr(experiment, key, value)

        audit_fields = sorted(fields) + (["status"] if new_status is not None else [])
        record_operation(
            self.db,
            action="experiment.update",
            target_type="experiment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=experiment.id,
            detail={"updated_fields": audit_fields},
        )
        self.db.commit()
        self.db.refresh(experiment)
        return self._details_for([experiment])[0]

    def delete_experiment(self, *, actor: CurrentUser, experiment_id: int) -> None:
        experiment = self._load_writable(actor=actor, experiment_id=experiment_id)
        if experiment.status is not ExperimentStatus.DRAFT:
            raise state_invalid(experiment_id, experiment.status.value, "delete")

        from app.modules.reports.service import ReportService

        if ReportService(self.db).experiment_has_reports(experiment_id):
            raise state_invalid(experiment_id, experiment.status.value, "delete_has_reports")

        record_operation(
            self.db,
            action="experiment.delete",
            target_type="experiment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=experiment.id,
            detail={"course_id": experiment.course_id, "title": experiment.title},
        )
        self.db.delete(experiment)
        self.db.commit()

    # ------------------------------------------------------------------ 课件与指导材料

    def add_material(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        kind: MaterialKind,
        title: str,
        file_id: int | None,
        sort_order: int,
    ) -> MaterialDetail:
        self._load_writable(actor=actor, experiment_id=experiment_id)
        file_row = None
        if file_id is not None:
            file_service = self._file_service()
            file_row = file_service.readable(actor, file_id)
            if file_row.category is not FileCategory.MATERIAL:
                raise material_file_invalid(file_id, "实验材料只能关联 MATERIAL 类别的文件")

        material = ExperimentMaterial(
            experiment_id=experiment_id,
            kind=kind,
            title=title,
            file_id=file_id,
            sort_order=sort_order,
        )
        self.db.add(material)
        self.db.flush()
        record_operation(
            self.db,
            action="experiment.add_material",
            target_type="experiment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=experiment_id,
            detail={"material_id": material.id, "kind": kind.value, "file_id": file_id},
        )
        self.db.commit()
        self.db.refresh(material)
        return MaterialDetail(
            material=material,
            file_name=file_row.name if file_row else None,
            size_bytes=file_row.size_bytes if file_row else None,
            content_type=file_row.content_type if file_row else None,
        )

    def list_materials(
        self, *, actor: CurrentUser, experiment_id: int, page: PageParams
    ) -> tuple[list[MaterialDetail], int]:
        self._load_readable(actor=actor, experiment_id=experiment_id)
        stmt = select(ExperimentMaterial).where(ExperimentMaterial.experiment_id == experiment_id)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            self.db.scalars(
                stmt.order_by(ExperimentMaterial.sort_order, ExperimentMaterial.id)
                .offset(page.offset)
                .limit(page.limit)
            )
        )
        file_ids = [row.file_id for row in rows if row.file_id is not None]
        files_map = self._file_service().metadata_map(file_ids)
        items: list[MaterialDetail] = []
        for row in rows:
            file_row = files_map.get(row.file_id) if row.file_id is not None else None
            items.append(
                MaterialDetail(
                    material=row,
                    file_name=file_row.name if file_row else None,
                    size_bytes=file_row.size_bytes if file_row else None,
                    content_type=file_row.content_type if file_row else None,
                )
            )
        return items, total

    def delete_material(self, *, actor: CurrentUser, experiment_id: int, material_id: int) -> None:
        self._load_writable(actor=actor, experiment_id=experiment_id)
        material = self.db.get(ExperimentMaterial, material_id)
        if material is None or material.experiment_id != experiment_id:
            raise material_not_found(experiment_id, material_id)
        record_operation(
            self.db,
            action="experiment.delete_material",
            target_type="experiment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=experiment_id,
            detail={"material_id": material_id},
        )
        self.db.delete(material)
        self.db.commit()

    # ------------------------------------------------------------------ 模板维护与确认

    def get_template(self, *, actor: CurrentUser, experiment_id: int) -> TemplateDetail:
        self._load_readable(actor=actor, experiment_id=experiment_id)
        template = self.db.scalar(
            select(ReportTemplate)
            .where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.CONFIRMED,
            )
            .order_by(ReportTemplate.version.desc())
            .limit(1)
        )
        if template is None:
            template = self.db.scalar(
                select(ReportTemplate)
                .where(ReportTemplate.experiment_id == experiment_id)
                .order_by(ReportTemplate.version.desc())
                .limit(1)
            )
        if template is None:
            raise template_not_found(experiment_id)
        sections = self._load_sections(template.id)
        return TemplateDetail(template=template, sections=sections)

    def put_template(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        name: str,
        instructions: str | None,
        sections: Sequence[TemplateSectionInput],
    ) -> TemplateDetail:
        self._load_writable(actor=actor, experiment_id=experiment_id)
        draft = self.db.scalar(
            select(ReportTemplate)
            .where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.DRAFT,
            )
            .order_by(ReportTemplate.version.desc())
            .limit(1)
        )
        if draft is None:
            max_version = (
                self.db.scalar(
                    select(func.max(ReportTemplate.version)).where(
                        ReportTemplate.experiment_id == experiment_id
                    )
                )
                or 0
            )
            draft = ReportTemplate(
                experiment_id=experiment_id,
                version=int(max_version) + 1,
                status=TemplateStatus.DRAFT,
                source=TemplateSource.TEACHER_AUTHORED,
                name=name,
                instructions=instructions,
            )
            self.db.add(draft)
            self.db.flush()
        else:
            draft.name = name
            draft.instructions = instructions
            self.db.execute(
                delete(ReportTemplateSection).where(ReportTemplateSection.template_id == draft.id)
            )

        for idx, item in enumerate(sections):
            self.db.add(
                ReportTemplateSection(
                    template_id=draft.id,
                    key=item.key,
                    title=item.title,
                    guidance=item.guidance,
                    answer_type=item.answer_type,
                    required=item.required,
                    sort_order=item.sort_order if item.sort_order else idx,
                )
            )
        record_operation(
            self.db,
            action="experiment.put_template",
            target_type="experiment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=experiment_id,
            detail={"template_id": draft.id, "version": draft.version, "sections": len(sections)},
        )
        self.db.commit()
        self.db.refresh(draft)
        return TemplateDetail(template=draft, sections=self._load_sections(draft.id))

    def confirm_template(self, *, actor: CurrentUser, experiment_id: int) -> TemplateDetail:
        self._load_writable(actor=actor, experiment_id=experiment_id)
        draft = self.db.scalar(
            select(ReportTemplate)
            .where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.DRAFT,
            )
            .order_by(ReportTemplate.version.desc())
            .limit(1)
        )
        if draft is None:
            raise template_unconfirmed(experiment_id, "当前没有待确认的模板草案")

        self.db.execute(
            update(ReportTemplate)
            .where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.CONFIRMED,
            )
            .values(status=TemplateStatus.SUPERSEDED, updated_at=utc_now())
            .execution_options(synchronize_session=False)
        )
        draft.status = TemplateStatus.CONFIRMED
        draft.confirmed_by = actor.user_id
        draft.confirmed_at = utc_now()
        record_operation(
            self.db,
            action="experiment.confirm_template",
            target_type="experiment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=experiment_id,
            detail={"template_id": draft.id, "version": draft.version},
        )
        self.db.commit()
        self.db.refresh(draft)
        return TemplateDetail(template=draft, sections=self._load_sections(draft.id))

    # ------------------------------------------------------------------ 下发与可见范围

    def publish_experiment(
        self, *, actor: CurrentUser, experiment_id: int, class_ids: Sequence[int]
    ) -> ExperimentDetail:
        experiment = self._load_writable(actor=actor, experiment_id=experiment_id)
        if experiment.status is ExperimentStatus.ARCHIVED:
            raise state_invalid(experiment_id, experiment.status.value, "publish")

        unique_classes = list(dict.fromkeys(class_ids))
        if not unique_classes:
            raise publish_classes_invalid([], "下发班级列表不能为空")
        if not TeachingService(self.db).classes_belong_to_course(
            unique_classes, experiment.course_id
        ):
            raise publish_classes_invalid(unique_classes, "部分教学班不存在或不属于该实验所属课程")
        if not actor.is_admin:
            out_of_scope = [cid for cid in unique_classes if not actor.can_see_class(cid)]
            if out_of_scope:
                raise forbidden({"experiment_id": experiment_id, "class_ids": out_of_scope})

        confirmed_id = self.db.scalar(
            select(ReportTemplate.id).where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.CONFIRMED,
            )
        )
        if confirmed_id is None:
            raise template_unconfirmed(experiment_id, "请先确认报告模板后再下发实验任务")

        any_draft = self.db.scalar(
            select(func.count(ExperimentTaskDraft.id)).where(
                ExperimentTaskDraft.experiment_id == experiment_id
            )
        )
        if any_draft:
            confirmed_draft = self.db.scalar(
                select(ExperimentTaskDraft.id).where(
                    ExperimentTaskDraft.experiment_id == experiment_id,
                    ExperimentTaskDraft.status == TaskDraftStatus.CONFIRMED,
                )
            )
            if confirmed_draft is None:
                raise template_unconfirmed(experiment_id, "任务理解草案尚未确认，禁止下发实验任务")

        existing_targets = {
            row.class_id: row
            for row in self.db.scalars(
                select(ExperimentClassTarget).where(
                    ExperimentClassTarget.experiment_id == experiment_id
                )
            ).all()
        }
        wanted = set(unique_classes)
        now = utc_now()
        for cid, row in existing_targets.items():
            if cid not in wanted:
                self.db.delete(row)
        for cid in unique_classes:
            if cid not in existing_targets:
                self.db.add(
                    ExperimentClassTarget(
                        experiment_id=experiment_id,
                        class_id=cid,
                        published_at=now,
                        published_by=actor.user_id,
                    )
                )

        experiment.status = ExperimentStatus.PUBLISHED
        if experiment.published_at is None:
            experiment.published_at = now
        experiment.closed_at = None
        record_operation(
            self.db,
            action="experiment.publish",
            target_type="experiment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=experiment_id,
            detail={"class_ids": unique_classes},
        )
        self.db.commit()
        self.db.refresh(experiment)
        return self._details_for([experiment])[0]

    # ------------------------------------------------------------------ 内部权限与加载

    def _file_service(self) -> FileService:
        return FileService(self.db, S3Storage.from_settings(self.settings))

    def _load_readable(self, *, actor: CurrentUser, experiment_id: int) -> Experiment:
        experiment = self.db.get(Experiment, experiment_id)
        if experiment is None:
            raise experiment_not_found(experiment_id)
        if actor.is_admin:
            return experiment
        if actor.role == ROLE_TEACHER:
            if experiment.course_id in actor.course_ids:
                return experiment
            raise forbidden({"experiment_id": experiment_id})
        if actor.role == ROLE_STUDENT:
            if experiment.status not in (ExperimentStatus.PUBLISHED, ExperimentStatus.CLOSED):
                raise forbidden({"experiment_id": experiment_id})
            if not actor.class_ids:
                raise forbidden({"experiment_id": experiment_id})
            targeted = self.db.scalar(
                select(ExperimentClassTarget.id).where(
                    ExperimentClassTarget.experiment_id == experiment_id,
                    ExperimentClassTarget.class_id.in_(actor.class_ids),
                )
            )
            if targeted is not None:
                return experiment
            raise forbidden({"experiment_id": experiment_id})
        raise forbidden({"experiment_id": experiment_id})

    def _load_writable(self, *, actor: CurrentUser, experiment_id: int) -> Experiment:
        experiment = self.db.get(Experiment, experiment_id)
        if experiment is None:
            raise experiment_not_found(experiment_id)
        if actor.is_admin:
            return experiment
        if actor.role == ROLE_TEACHER and experiment.course_id in actor.course_ids:
            return experiment
        raise forbidden({"experiment_id": experiment_id})

    def _apply_status_transition(self, experiment: Experiment, target: ExperimentStatus) -> None:
        current = experiment.status
        allowed = {
            ExperimentStatus.DRAFT: {ExperimentStatus.ARCHIVED},
            ExperimentStatus.PUBLISHED: {ExperimentStatus.CLOSED, ExperimentStatus.ARCHIVED},
            ExperimentStatus.CLOSED: {ExperimentStatus.PUBLISHED, ExperimentStatus.ARCHIVED},
            ExperimentStatus.ARCHIVED: set(),
        }
        if target not in allowed[current]:
            raise state_invalid(experiment.id, current.value, f"status_to_{target.value}")
        experiment.status = target
        if target is ExperimentStatus.CLOSED:
            experiment.closed_at = utc_now()
        elif target is ExperimentStatus.PUBLISHED:
            experiment.closed_at = None

    def _load_sections(self, template_id: int) -> list[ReportTemplateSection]:
        return list(
            self.db.scalars(
                select(ReportTemplateSection)
                .where(ReportTemplateSection.template_id == template_id)
                .order_by(ReportTemplateSection.sort_order, ReportTemplateSection.id)
            ).all()
        )

    def _details_for(self, experiments: Sequence[Experiment]) -> list[ExperimentDetail]:
        if not experiments:
            return []
        ids = [exp.id for exp in experiments]
        target_rows = self.db.execute(
            select(ExperimentClassTarget.experiment_id, ExperimentClassTarget.class_id)
            .where(ExperimentClassTarget.experiment_id.in_(ids))
            .order_by(ExperimentClassTarget.experiment_id, ExperimentClassTarget.class_id)
        ).all()
        class_map: dict[int, list[int]] = {}
        for exp_id, cid in target_rows:
            class_map.setdefault(exp_id, []).append(cid)

        tpl_rows = self.db.execute(
            select(ReportTemplate.experiment_id, ReportTemplate.id, ReportTemplate.version)
            .where(
                ReportTemplate.experiment_id.in_(ids),
                ReportTemplate.status == TemplateStatus.CONFIRMED,
            )
            .order_by(ReportTemplate.experiment_id, ReportTemplate.version.desc())
        ).all()
        tpl_map: dict[int, tuple[int, int]] = {}
        for exp_id, tpl_id, ver in tpl_rows:
            tpl_map.setdefault(exp_id, (tpl_id, ver))

        result: list[ExperimentDetail] = []
        for exp in experiments:
            tpl = tpl_map.get(exp.id)
            result.append(
                ExperimentDetail(
                    experiment=exp,
                    class_ids=class_map.get(exp.id, []),
                    active_template_id=tpl[0] if tpl else None,
                    active_template_version=tpl[1] if tpl else None,
                )
            )
        return result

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
