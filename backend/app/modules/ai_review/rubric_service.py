"""动态量规 CRUD 与版本管理（issue #15）。

版本模型与报告模板同构（``rubric_versions`` 一版本一行，维度挂在版本上）：评分结果引用
``rubric_dimensions.id``，因此**已确认版本永不原地修改**——教师改量规只会生成新版本，
历史评阅看到的永远是当时生效的那一版定义（验收要点"量规变更不影响历史评价"）。

归属校验（实验或课程二选一）与首版落库在 ``create_rubric`` 一次事务里完成：
没有生效版本指向一个不存在的实验/课程的量规，#27 的设计器才能放心拿列表直接渲染。

默认五维权重来自 docs/project-spec.md 建设目标 5；教师可整版替换，但"启用维度权重和=100"
由契约层（``RubricVersionInput``）与服务层双重把关——权重进了聚合公式，脏一次就错一片分数。
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.response import PageParams
from app.core.security import CurrentUser, forbidden
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.ai_review.errors import AiRubricErrorCode, rubric_error
from app.modules.ai_review.models import (
    Rubric,
    RubricCheckItem,
    RubricDimension,
    RubricStatus,
    RubricVersion,
    RubricVersionStatus,
)
from app.modules.ai_review.rubric_schemas import (
    CreateRubricRequest,
    RubricCheckItemInput,
    RubricCheckItemRead,
    RubricDimensionInput,
    RubricDimensionRead,
    RubricVersionDetailRead,
    RubricVersionInput,
    UpdateRubricRequest,
)
from app.modules.experiments.models import Experiment
from app.modules.teaching.models import Course

#: 建设目标 5 的默认五维（key 进契约与提示词，创建后不得改名复用）。
DEFAULT_RUBRIC_DIMENSIONS: tuple[RubricDimensionInput, ...] = (
    RubricDimensionInput(
        key="principle_design",
        name="原理掌握与方案设计",
        description="是否正确理解实验原理，方案与电路设计是否合理。",
        weight_percent=Decimal("25.00"),
    ),
    RubricDimensionInput(
        key="implementation_data",
        name="实验实施与数据完整性",
        description="操作步骤是否规范，测量记录与数据是否完整、真实。",
        weight_percent=Decimal("25.00"),
    ),
    RubricDimensionInput(
        key="analysis_problem_solving",
        name="结果分析与问题解决",
        description="结果处理、误差分析与异常问题的定位解释是否到位。",
        weight_percent=Decimal("20.00"),
    ),
    RubricDimensionInput(
        key="engineering_practice",
        name="综合应用与工程实践",
        description="元件选用、仪器使用与工程规范等综合实践表现。",
        weight_percent=Decimal("15.00"),
    ),
    RubricDimensionInput(
        key="report_presentation",
        name="报告规范与科学表达",
        description="报告结构、图表单位与科学表达是否规范。",
        weight_percent=Decimal("15.00"),
    ),
)

_TWO_PLACES = Decimal("0.01")
_HUNDRED = Decimal("100")


class RubricService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------ 量规主体

    def create_rubric(self, *, actor: CurrentUser, payload: CreateRubricRequest) -> Rubric:
        self._assert_target_access(
            actor, experiment_id=payload.experiment_id, course_id=payload.course_id
        )
        rubric = Rubric(
            name=payload.name,
            description=payload.description,
            experiment_id=payload.experiment_id,
            course_id=payload.course_id,
            owner_id=actor.user_id,
            status=RubricStatus.ACTIVE,
        )
        self.db.add(rubric)
        self.db.flush()
        version = self._insert_version(
            rubric_id=rubric.id,
            version=1,
            payload=payload.first_version,
            status=RubricVersionStatus.DRAFT,
        )
        record_operation(
            self.db,
            action="ai_review.rubric_create",
            target_type="rubric",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=rubric.id,
            detail={
                "name": rubric.name,
                "experiment_id": rubric.experiment_id,
                "course_id": rubric.course_id,
                "first_version_id": version.id,
            },
        )
        self.db.commit()
        self.db.refresh(rubric)
        return rubric

    def list_rubrics(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int | None = None,
        course_id: int | None = None,
        status: RubricStatus | None = None,
        page: PageParams,
    ) -> tuple[list[Rubric], int]:
        stmt = select(Rubric)
        if experiment_id is not None:
            stmt = stmt.where(Rubric.experiment_id == experiment_id)
        if course_id is not None:
            stmt = stmt.where(Rubric.course_id == course_id)
        if status is not None:
            stmt = stmt.where(Rubric.status == status)
        if not actor.is_admin:
            visible_experiment = select(Experiment.id).where(
                Experiment.course_id.in_(list(actor.course_ids))
            )
            stmt = stmt.where(
                (Rubric.owner_id == actor.user_id)
                | (
                    (Rubric.course_id.is_not(None) & Rubric.course_id.in_(list(actor.course_ids)))
                    | (
                        Rubric.experiment_id.is_not(None)
                        & Rubric.experiment_id.in_(visible_experiment)
                    )
                )
            )
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            self.db.scalars(
                stmt.order_by(Rubric.id.desc()).offset(page.offset).limit(page.limit)
            ).all()
        )
        return rows, total

    def get_visible(self, *, actor: CurrentUser, rubric_id: int) -> Rubric:
        rubric = self.db.get(Rubric, rubric_id)
        if rubric is None:
            raise rubric_error(AiRubricErrorCode.NOT_FOUND, "量规不存在", {"rubric_id": rubric_id})
        self._assert_rubric_access(actor, rubric)
        return rubric

    def update_rubric(
        self, *, actor: CurrentUser, rubric_id: int, payload: UpdateRubricRequest
    ) -> Rubric:
        rubric = self.get_visible(actor=actor, rubric_id=rubric_id)
        rubric.name = payload.name
        rubric.description = payload.description
        rubric.status = payload.status
        record_operation(
            self.db,
            action="ai_review.rubric_update",
            target_type="rubric",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=rubric.id,
            detail={"name": rubric.name, "status": rubric.status.value},
        )
        self.db.commit()
        self.db.refresh(rubric)
        return rubric

    def archive_rubric(self, *, actor: CurrentUser, rubric_id: int) -> None:
        """归档而非物理删除：评分结果外键指向维度行，历史可追溯性优先于列表整洁。"""
        rubric = self.get_visible(actor=actor, rubric_id=rubric_id)
        if rubric.status is RubricStatus.ARCHIVED:
            return
        rubric.status = RubricStatus.ARCHIVED
        record_operation(
            self.db,
            action="ai_review.rubric_archive",
            target_type="rubric",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=rubric.id,
            detail={"name": rubric.name},
        )
        self.db.commit()

    # ------------------------------------------------------------------ 版本管理

    def list_versions(self, *, actor: CurrentUser, rubric_id: int) -> list[RubricVersion]:
        self.get_visible(actor=actor, rubric_id=rubric_id)
        return list(
            self.db.scalars(
                select(RubricVersion)
                .where(RubricVersion.rubric_id == rubric_id)
                .order_by(RubricVersion.version.desc())
            ).all()
        )

    def get_version(self, *, actor: CurrentUser, rubric_id: int, version: int) -> RubricVersion:
        self.get_visible(actor=actor, rubric_id=rubric_id)
        row = self.db.scalar(
            select(RubricVersion).where(
                RubricVersion.rubric_id == rubric_id, RubricVersion.version == version
            )
        )
        if row is None:
            raise rubric_error(
                AiRubricErrorCode.VERSION_NOT_FOUND,
                "量规版本不存在",
                {"rubric_id": rubric_id, "version": version},
            )
        return row

    def create_version(
        self, *, actor: CurrentUser, rubric_id: int, payload: RubricVersionInput
    ) -> RubricVersion:
        rubric = self.get_visible(actor=actor, rubric_id=rubric_id)
        latest = self.db.scalar(
            select(func.max(RubricVersion.version)).where(RubricVersion.rubric_id == rubric.id)
        )
        dimensions = payload.dimensions
        if dimensions is None:
            dimensions = self._copy_dimensions_from_latest(rubric.id) or list(
                DEFAULT_RUBRIC_DIMENSIONS
            )
        version = self._insert_version(
            rubric_id=rubric.id,
            version=int(latest or 0) + 1,
            payload=payload.model_copy(update={"dimensions": list(dimensions)}),
            status=RubricVersionStatus.DRAFT,
        )
        record_operation(
            self.db,
            action="ai_review.rubric_version_create",
            target_type="rubric_version",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=version.id,
            detail={"rubric_id": rubric.id, "version": version.version},
        )
        self.db.commit()
        self.db.refresh(version)
        return version

    def confirm_version(self, *, actor: CurrentUser, rubric_id: int, version: int) -> RubricVersion:
        row = self.get_version(actor=actor, rubric_id=rubric_id, version=version)
        if row.status is not RubricVersionStatus.DRAFT:
            raise rubric_error(
                AiRubricErrorCode.VERSION_IMMUTABLE,
                "只有草案版本可以被确认",
                {"rubric_id": rubric_id, "version": version, "status": row.status.value},
            )
        prior = self.db.scalars(
            select(RubricVersion).where(
                RubricVersion.rubric_id == rubric_id,
                RubricVersion.status == RubricVersionStatus.ACTIVE,
            )
        ).all()
        for old in prior:
            old.status = RubricVersionStatus.SUPERSEDED
        row.status = RubricVersionStatus.ACTIVE
        row.confirmed_by = actor.user_id
        row.confirmed_at = utc_now()
        record_operation(
            self.db,
            action="ai_review.rubric_version_confirm",
            target_type="rubric_version",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=row.id,
            detail={
                "rubric_id": rubric_id,
                "version": row.version,
                "superseded_version_ids": [old.id for old in prior],
            },
        )
        self.db.commit()
        self.db.refresh(row)
        return row

    # ---------------------------------------------------------------- 运行时读取（流水线用）

    def active_version_for_experiment(self, experiment_id: int) -> RubricVersion | None:
        """实验级量规优先于课程级；同级取版本号最大的生效版本。"""
        experiment = self.db.get(Experiment, experiment_id)
        if experiment is None:
            return None
        rows = self.db.scalars(
            select(RubricVersion)
            .join(Rubric, Rubric.id == RubricVersion.rubric_id)
            .where(
                Rubric.status == RubricStatus.ACTIVE,
                RubricVersion.status == RubricVersionStatus.ACTIVE,
                (Rubric.experiment_id == experiment_id)
                | (Rubric.course_id == experiment.course_id),
            )
        ).all()
        if not rows:
            return None
        experiment_scoped = [
            row for row in rows if self._rubric(row).experiment_id == experiment_id
        ]
        pool = experiment_scoped or rows
        return max(pool, key=lambda row: (row.version, row.id))

    def dimensions_of(self, version_id: int) -> list[RubricDimension]:
        return list(
            self.db.scalars(
                select(RubricDimension)
                .where(RubricDimension.rubric_version_id == version_id)
                .order_by(RubricDimension.sort_order, RubricDimension.id)
            ).all()
        )

    def version_detail(self, version: RubricVersion) -> RubricVersionDetailRead:
        """版本详情组装：维度行 + 检查项行（无 ORM relationship，读取口径集中在本服务）。"""
        dims = self.dimensions_of(version.id)
        items_map = self.check_items_map([dim.id for dim in dims])
        return RubricVersionDetailRead(
            id=version.id,
            rubric_id=version.rubric_id,
            version=version.version,
            status=version.status,
            total_score=version.total_score,
            confirmed_by=version.confirmed_by,
            confirmed_at=version.confirmed_at,
            dimensions=[
                RubricDimensionRead(
                    id=dim.id,
                    key=dim.key,
                    name=dim.name,
                    description=dim.description,
                    weight_percent=dim.weight_percent,
                    max_score=dim.max_score,
                    sort_order=dim.sort_order,
                    enabled=dim.enabled,
                    check_items=[
                        RubricCheckItemRead(
                            id=item.id,
                            name=item.name,
                            description=item.description,
                            severity=item.severity,
                            required=item.required,
                            sort_order=item.sort_order,
                        )
                        for item in items_map.get(dim.id, [])
                    ],
                )
                for dim in dims
            ],
        )

    def check_items_map(self, dimension_ids: Sequence[int]) -> dict[int, list[RubricCheckItem]]:
        if not dimension_ids:
            return {}
        rows = self.db.scalars(
            select(RubricCheckItem)
            .where(RubricCheckItem.dimension_id.in_(list(dimension_ids)))
            .order_by(RubricCheckItem.dimension_id, RubricCheckItem.sort_order, RubricCheckItem.id)
        ).all()
        grouped: dict[int, list[RubricCheckItem]] = {}
        for row in rows:
            grouped.setdefault(row.dimension_id, []).append(row)
        return grouped

    # ------------------------------------------------------------------ 内部

    def _insert_version(
        self,
        *,
        rubric_id: int,
        version: int,
        payload: RubricVersionInput,
        status: RubricVersionStatus,
    ) -> RubricVersion:
        dimensions = payload.dimensions or list(DEFAULT_RUBRIC_DIMENSIONS)
        self._validate_weights(dimensions)
        row = RubricVersion(
            rubric_id=rubric_id,
            version=version,
            status=status,
            total_score=payload.total_score.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP),
            config=payload.config,
        )
        self.db.add(row)
        self.db.flush()
        for order, dim in enumerate(dimensions):
            max_score = dim.max_score
            if max_score is None and dim.enabled:
                max_score = (row.total_score * dim.weight_percent / _HUNDRED).quantize(
                    _TWO_PLACES, rounding=ROUND_HALF_UP
                )
            dim_row = RubricDimension(
                rubric_version_id=row.id,
                key=dim.key,
                name=dim.name,
                description=dim.description,
                weight_percent=dim.weight_percent,
                max_score=max_score,
                sort_order=dim.sort_order if dim.sort_order else order,
                enabled=dim.enabled,
            )
            self.db.add(dim_row)
            self.db.flush()
            for item_order, item in enumerate(dim.check_items):
                self.db.add(
                    RubricCheckItem(
                        dimension_id=dim_row.id,
                        name=item.name,
                        description=item.description,
                        severity=item.severity,
                        required=item.required,
                        sort_order=item.sort_order if item.sort_order else item_order,
                    )
                )
        self.db.flush()
        return row

    def _validate_weights(self, dimensions: Sequence[RubricDimensionInput]) -> None:
        keys = [dim.key for dim in dimensions]
        if len(keys) != len(set(keys)):
            duplicate = sorted({key for key in keys if keys.count(key) > 1})
            raise rubric_error(
                AiRubricErrorCode.DIMENSION_DUPLICATE,
                "维度 key 在同一版本内必须唯一",
                {"duplicate_keys": duplicate},
            )
        enabled = [dim for dim in dimensions if dim.enabled]
        if not enabled:
            raise rubric_error(AiRubricErrorCode.WEIGHT_INVALID, "至少需要一个启用维度", None)
        total = sum((dim.weight_percent for dim in enabled), Decimal("0"))
        if total != _HUNDRED:
            raise rubric_error(
                AiRubricErrorCode.WEIGHT_INVALID,
                f"启用维度权重之和必须为 100，当前为 {total}",
                {"weight_sum": str(total)},
            )

    def _copy_dimensions_from_latest(self, rubric_id: int) -> list[RubricDimensionInput]:
        latest = self.db.scalar(
            select(func.max(RubricVersion.version)).where(RubricVersion.rubric_id == rubric_id)
        )
        if latest is None:
            return []
        version_row = self.db.scalar(
            select(RubricVersion).where(
                RubricVersion.rubric_id == rubric_id, RubricVersion.version == latest
            )
        )
        assert version_row is not None
        inputs: list[RubricDimensionInput] = []
        for dim in self.dimensions_of(version_row.id):
            items = self.check_items_map([dim.id]).get(dim.id, [])
            inputs.append(
                RubricDimensionInput(
                    key=dim.key,
                    name=dim.name,
                    description=dim.description,
                    weight_percent=dim.weight_percent,
                    max_score=dim.max_score,
                    sort_order=dim.sort_order,
                    enabled=dim.enabled,
                    check_items=[
                        RubricCheckItemInput(
                            name=item.name,
                            description=item.description,
                            severity=item.severity,
                            required=item.required,
                            sort_order=item.sort_order,
                        )
                        for item in items
                    ],
                )
            )
        return inputs

    def _assert_target_access(
        self,
        actor: CurrentUser,
        *,
        experiment_id: int | None,
        course_id: int | None,
    ) -> None:
        if experiment_id is not None:
            experiment = self.db.get(Experiment, experiment_id)
            if experiment is None:
                raise rubric_error(
                    AiRubricErrorCode.TARGET_NOT_FOUND,
                    "实验任务不存在",
                    {"experiment_id": experiment_id},
                )
            if not actor.is_admin and experiment.course_id not in actor.course_ids:
                raise forbidden({"experiment_id": experiment_id})
            return
        assert course_id is not None
        if self.db.get(Course, course_id) is None:
            raise rubric_error(
                AiRubricErrorCode.TARGET_NOT_FOUND, "课程不存在", {"course_id": course_id}
            )
        if not actor.is_admin and course_id not in actor.course_ids:
            raise forbidden({"course_id": course_id})

    def _assert_rubric_access(self, actor: CurrentUser, rubric: Rubric) -> None:
        if actor.is_admin or rubric.owner_id == actor.user_id:
            return
        if rubric.course_id is not None and rubric.course_id in actor.course_ids:
            return
        if rubric.experiment_id is not None:
            experiment = self.db.get(Experiment, rubric.experiment_id)
            if experiment is not None and experiment.course_id in actor.course_ids:
                return
        raise forbidden({"rubric_id": rubric.id})

    def _rubric(self, version: RubricVersion) -> Rubric:
        rubric = self.db.get(Rubric, version.rubric_id)
        assert rubric is not None
        return rubric
