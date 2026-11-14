"""成绩发布批次（issue #16）。

事务提交与回滚在本层控制。发布是**两步走**：``create_draft`` 逐份校验最新复核已确认并
当场冻结分数快照；``publish`` 只是把这批快照公示并推进报告状态——"未经教师确认不发布
成绩"的验收要点由建批次那一刻的校验成立，而不是指望调用方自觉。

三个值得先知道的决定：

- **快照在建批次时冻结**：草稿停留期间即使有人重开评阅，批次里的分数仍是建单时点教师
  确认过的那一份；发布前如需更新分数，删掉草稿重开一个（幂等键换新）。
- **撤回只动批次**（grades 基线注释的口径）：报告停在 ``PUBLISHED`` 终态，学生可见性
  由"是否存在生效批次"决定，#17 读的就是这个——不给状态机开逆向边。
- **状态推进全部条件更新**：``DRAFT→PUBLISHED``、``PUBLISHED→REVOKED`` 各一行带条件的
  ``UPDATE``，并发双击只有一个赢，输家拿 409 而不是把发布时间刷成第二次。
- **``review`` 的 ORM 只在方法内取**：``review.router`` 顶层引 ``grades.deps``（发布批次借道
  grades 的 service），本模块顶层再引 ``review.*`` 就是包级环——包的 ``__init__`` 会在
  ``grades.service`` 只跑到一半时把它读进去，从 ``app.main`` 或 ``app.worker`` 任一侧启动都
  报 ImportError。类型注解留给 ``TYPE_CHECKING``，运行期按方法就地导入。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.response import PageParams
from app.core.security import CurrentUser, forbidden
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.ai_review.models import (
    AiReviewResult,
    AiUncertainty,
    RubricDimension,
    RubricVersion,
)
from app.modules.experiments.models import Experiment, ExperimentClassTarget
from app.modules.files.models import FileCategory
from app.modules.files.service import FileService
from app.modules.grades.errors import ExportErrorCode, PublicationErrorCode, publication_error
from app.modules.grades.exporters import (
    CSV_CONTENT_TYPE,
    XLSX_CONTENT_TYPE,
    ExportDataset,
    render_csv,
    render_xlsx,
)
from app.modules.grades.models import (
    ExportFormat,
    ExportStatus,
    GradeExport,
    GradePublication,
    GradePublicationItem,
    PublicationStatus,
)
from app.modules.grades.schemas import (
    CommentExcerptRead,
    CommonIssuesRead,
    CoverageRead,
    CreateExportRequest,
    CreatePublicationRequest,
    DimensionStatRead,
    DistributionBinRead,
    ExportRead,
    GradeDistributionRead,
    GradeSummaryRead,
    PublicationItemRead,
    ScoreStatsRead,
    StudentCommentRead,
    StudentGradeDimensionRead,
    StudentGradeRead,
    UncertaintyHeatRead,
)
from app.modules.grades.stats import (
    DEFINITIONS,
    DimensionSample,
    ScoreSample,
    ScoreStats,
    dimension_stats,
    score_distribution,
    score_stats,
)
from app.modules.reports.models import Report, ReportStatus
from app.modules.reports.service import ReportService
from app.modules.teaching.service import TeachingService
from app.modules.users.service import UserService

if TYPE_CHECKING:
    from app.modules.review.models import TeacherReview

_HUNDRED = Decimal("100")

#: 单次导出的行数上限。两千用户规模下一次实验导出约几百行，两万是十倍余量——
#: 超上限说明范围选错了，让人去修请求，而不是把 API 进程压进一次巨型渲染。
MAX_EXPORT_ROWS = 20_000

#: 投递给 Worker 的导出任务名，与 ``app.worker.TASK_QUEUES`` 的路由键逐字一致（#10 口径）。
TASK_EXPORT = "grades.export_grades"


class GradeService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------ 草稿批次

    def create_draft(
        self,
        *,
        actor: CurrentUser,
        payload: CreatePublicationRequest,
        idempotency_key: str | None,
    ) -> GradePublication:
        replay = self._replay_if_exists(idempotency_key, actor=actor)
        if replay is not None:
            return replay

        report_ids = list(dict.fromkeys(payload.report_ids))
        reports = {
            row.id: row
            for row in self.db.scalars(select(Report).where(Report.id.in_(report_ids))).all()
        }
        missing = sorted(set(report_ids) - set(reports))
        if missing:
            # 复用复核侧 404：对调用方来说"要发布的东西不存在"和"要复核的东西不存在"
            # 是同一个分支，不另立码（error-codes.md 的"一义一码"）。
            from app.modules.review.errors import ReviewErrorCode, review_error

            raise review_error(
                ReviewErrorCode.NOT_FOUND,
                "部分报告不存在",
                {"report_ids": missing},
            )
        wrong_experiment = sorted(
            rid for rid, row in reports.items() if row.experiment_id != payload.experiment_id
        )
        if wrong_experiment:
            raise publication_error(
                PublicationErrorCode.NOT_READY,
                "一个发布批次只能包含同一个实验任务的报告",
                {"report_ids": wrong_experiment, "expected_experiment_id": payload.experiment_id},
            )
        experiment = self.db.get(Experiment, payload.experiment_id)
        if experiment is None:
            raise AppError(
                ErrorCode.NOT_FOUND,
                "实验任务不存在",
                status_code=404,
                details={"experiment_id": payload.experiment_id},
            )
        self._assert_experiment_access(actor, experiment, class_id=payload.class_id)

        if payload.class_id is not None:
            # 范围闸放在复核闸之前：先答"这些报告归不归这个班管"，再答"它们确认了没有"。
            members = set(TeachingService(self.db).active_student_ids([payload.class_id]))
            off_roster = sorted(
                rid for rid, row in reports.items() if row.student_id not in members
            )
            if off_roster:
                raise publication_error(
                    PublicationErrorCode.NOT_READY,
                    "部分报告不属于该教学班的在册学生",
                    {"report_ids": off_roster, "class_id": payload.class_id},
                )

        reviews = self._latest_confirmed_reviews(report_ids)
        blockers: dict[str, list[int]] = {"state": [], "review": []}
        snapshots: list[tuple[Report, TeacherReview, AiReviewResult | None]] = []
        for rid in report_ids:
            report = reports[rid]
            if report.status not in {ReportStatus.CONFIRMED, ReportStatus.PUBLISHED}:
                blockers["state"].append(rid)
                continue
            review = reviews.get(rid)
            if review is None or review.total_score is None:
                blockers["review"].append(rid)
                continue
            result = (
                self.db.get(AiReviewResult, review.ai_result_id)
                if review.ai_result_id is not None
                else None
            )
            snapshots.append((report, review, result))
        if blockers["state"]:
            raise publication_error(
                PublicationErrorCode.NOT_READY,
                "部分报告尚未完成教师确认",
                {"report_ids": blockers["state"]},
            )
        if blockers["review"]:
            raise publication_error(
                PublicationErrorCode.REVIEW_NOT_CONFIRMED,
                "部分报告没有已确认的复核记录",
                {"report_ids": blockers["review"]},
            )
        no_rubric = [report.id for report, _, result in snapshots if result is None]
        if no_rubric:
            raise publication_error(
                PublicationErrorCode.REVIEW_NOT_CONFIRMED,
                "部分确认复核缺少量规版本引用",
                {"report_ids": no_rubric},
            )

        publication = GradePublication(
            experiment_id=payload.experiment_id,
            class_id=payload.class_id,
            publisher_id=actor.user_id,
            status=PublicationStatus.DRAFT,
            total_count=len(snapshots),
            note=payload.note,
            idempotency_key=idempotency_key,
            published_at=None,
        )
        self.db.add(publication)
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            if idempotency_key is None:
                raise
            existing = self._by_idempotency_key(idempotency_key)
            if existing is None:
                raise
            if existing.publisher_id != actor.user_id:
                raise publication_error(
                    PublicationErrorCode.IDEMPOTENCY_CONFLICT,
                    "该幂等键已用于另一个批次",
                    {"idempotency_key": idempotency_key},
                ) from None
            return existing
        for report, review, result in snapshots:
            assert result is not None  # no_rubric 闸已在上面挡掉
            assert review.total_score is not None  # _latest_confirmed_reviews 已过滤
            self.db.add(
                GradePublicationItem(
                    publication_id=publication.id,
                    report_id=report.id,
                    student_id=report.student_id,
                    rubric_version_id=result.rubric_version_id,
                    total_score=review.total_score,
                    review_id=review.id,  # #17：快照钉住产生它的确认会话
                )
            )
        record_operation(
            self.db,
            action="grade.publication_draft",
            target_type="grade_publication",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=publication.id,
            detail={
                "experiment_id": payload.experiment_id,
                "class_id": payload.class_id,
                "total": publication.total_count,
                "idempotency_key": idempotency_key,
            },
        )
        self.db.commit()
        self.db.refresh(publication)
        return publication

    # ------------------------------------------------------------------ 发布 / 撤回

    def publish(self, *, actor: CurrentUser, publication_id: int) -> GradePublication:
        publication = self.get_visible(actor=actor, publication_id=publication_id)
        if publication.status is PublicationStatus.REVOKED:
            raise publication_error(
                PublicationErrorCode.REVOKED,
                "批次已撤回，请新建草稿后重新发布",
                {"publication_id": publication_id},
            )
        # #17 起"每份报告至多一个生效批次"是统计不重复计数的边界，在发布点上钉死：
        # 草稿可以并存，生效的只能有一份；教师要先撤回旧批次再发新的。
        batch_report_ids = list(
            self.db.scalars(
                select(GradePublicationItem.report_id).where(
                    GradePublicationItem.publication_id == publication_id
                )
            ).all()
        )
        overlapping: list[int] = []
        if batch_report_ids:
            overlapping = sorted(
                self.db.scalars(
                    select(GradePublicationItem.report_id)
                    .join(
                        GradePublication,
                        GradePublication.id == GradePublicationItem.publication_id,
                    )
                    .where(
                        GradePublicationItem.publication_id != publication_id,
                        GradePublication.status == PublicationStatus.PUBLISHED,
                        GradePublicationItem.report_id.in_(batch_report_ids),
                    )
                ).all()
            )
        if overlapping:
            raise publication_error(
                PublicationErrorCode.REPORT_CONFLICT,
                "部分报告已在其他生效批次中，请先撤回再发",
                {"publication_id": publication_id, "report_ids": overlapping},
            )
        # Core 批量更新绕开 ORM 的 onupdate，updated_at 必须显式带上（db/base.py 的口径）。
        rowcount = _rowcount(
            self.db.execute(
                update(GradePublication)
                .where(
                    GradePublication.id == publication_id,
                    GradePublication.status == PublicationStatus.DRAFT,
                )
                .values(
                    status=PublicationStatus.PUBLISHED,
                    published_at=utc_now(),
                    updated_at=utc_now(),
                )
                .execution_options(synchronize_session=False)
            )
        )
        if not rowcount:
            raise publication_error(
                PublicationErrorCode.ALREADY_PUBLISHED,
                "批次已发布（并发或重复提交）",
                {"publication_id": publication_id},
            )
        report_ids = list(
            self.db.scalars(
                select(GradePublicationItem.report_id).where(
                    GradePublicationItem.publication_id == publication_id
                )
            ).all()
        )
        changed = ReportService(self.db).mark_published(actor=actor, report_ids=report_ids)
        record_operation(
            self.db,
            action="grade.publication_publish",
            target_type="grade_publication",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=publication_id,
            detail={"reports_total": len(report_ids), "reports_advanced": changed},
        )
        self.db.commit()
        self.db.refresh(publication)
        return publication

    def revoke(
        self, *, actor: CurrentUser, publication_id: int, note: str | None
    ) -> GradePublication:
        """撤回只动批次状态；报告停在 ``PUBLISHED``，学生可见性由生效批次决定。"""
        publication = self.get_visible(actor=actor, publication_id=publication_id)
        if publication.status is PublicationStatus.DRAFT:
            raise publication_error(
                PublicationErrorCode.NOT_READY,
                "草稿批次尚未发布，无需撤回",
                {"publication_id": publication_id},
            )
        rowcount = _rowcount(
            self.db.execute(
                update(GradePublication)
                .where(
                    GradePublication.id == publication_id,
                    GradePublication.status == PublicationStatus.PUBLISHED,
                )
                .values(
                    status=PublicationStatus.REVOKED,
                    revoked_at=utc_now(),
                    updated_at=utc_now(),
                )
                .execution_options(synchronize_session=False)
            )
        )
        if not rowcount:
            raise publication_error(
                PublicationErrorCode.NOT_READY,
                "批次状态已变化，请刷新后重试",
                {"publication_id": publication_id},
            )
        record_operation(
            self.db,
            action="grade.publication_revoke",
            target_type="grade_publication",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=publication_id,
            detail={"note": note},
        )
        self.db.commit()
        self.db.refresh(publication)
        return publication

    # ------------------------------------------------------------------ 读

    def get_visible(self, *, actor: CurrentUser, publication_id: int) -> GradePublication:
        publication = self.db.get(GradePublication, publication_id)
        if publication is None:
            raise publication_error(
                PublicationErrorCode.NOT_FOUND,
                "发布批次不存在",
                {"publication_id": publication_id},
            )
        experiment = self.db.get(Experiment, publication.experiment_id)
        if experiment is None:
            raise publication_error(PublicationErrorCode.NOT_FOUND, "批次所属实验任务不存在", None)
        self._assert_experiment_access(actor, experiment, class_id=publication.class_id)
        return publication

    def items_of(self, publication_id: int) -> list[PublicationItemRead]:
        return [
            PublicationItemRead(
                report_id=row.report_id,
                student_id=row.student_id,
                rubric_version_id=row.rubric_version_id,
                total_score=row.total_score,
            )
            for row in self.db.scalars(
                select(GradePublicationItem)
                .where(GradePublicationItem.publication_id == publication_id)
                .order_by(GradePublicationItem.id)
            ).all()
        ]

    # ------------------------------------------------------------------ #17 统计与读取

    def student_grades(
        self, *, student: CurrentUser, page: PageParams
    ) -> tuple[list[StudentGradeRead], int]:
        """学生本人成绩：只出现在生效发布批次里的快照，含确认维度分与 ``STUDENT`` 批语。"""
        rows = self._effective_rows(student_id=student.user_id)
        items = [self._student_grade_read(row) for row in rows]
        return items[page.offset : page.offset + page.limit], len(items)

    def summary(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        class_id: int | None,
        pass_ratio: Decimal,
    ) -> GradeSummaryRead:
        experiment = self._require_experiment(experiment_id)
        self._assert_experiment_access(actor, experiment, class_id=class_id)
        rows = self._effective_rows(experiment_id=experiment_id, class_id=class_id)
        versions = self._rubric_versions([row.rubric_version_id for row in rows])
        samples = [
            ScoreSample(
                report_id=row.report_id,
                student_id=row.student_id,
                score=row.total_score,
                total_possible=versions[row.rubric_version_id].total_score,
            )
            for row in rows
        ]
        return GradeSummaryRead(
            experiment_id=experiment_id,
            class_id=class_id,
            pass_ratio=pass_ratio,
            definitions=DEFINITIONS,
            coverage=self._coverage(experiment, class_id, rows),
            totals=_stats_read(score_stats(samples, pass_ratio=pass_ratio)),
            dimensions=self._dimension_stats(rows, versions, low_ratio=pass_ratio),
        )

    def distribution(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        class_id: int | None,
        pass_ratio: Decimal,
    ) -> GradeDistributionRead:
        experiment = self._require_experiment(experiment_id)
        self._assert_experiment_access(actor, experiment, class_id=class_id)
        rows = self._effective_rows(experiment_id=experiment_id, class_id=class_id)
        versions = self._rubric_versions([row.rubric_version_id for row in rows])
        samples = [
            ScoreSample(
                report_id=row.report_id,
                student_id=row.student_id,
                score=row.total_score,
                total_possible=versions[row.rubric_version_id].total_score,
            )
            for row in rows
        ]
        return GradeDistributionRead(
            experiment_id=experiment_id,
            class_id=class_id,
            bins=[
                DistributionBinRead(
                    lower_percent=b.lower_percent,
                    upper_percent=b.upper_percent,
                    count=b.count,
                )
                for b in score_distribution(samples)
            ],
            totals=_stats_read(score_stats(samples, pass_ratio=pass_ratio)),
        )

    def common_issues(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        class_id: int | None,
        pass_ratio: Decimal,
    ) -> CommonIssuesRead:
        """共性问题的确定性归纳：弱项维度、AI 疑点热度、最近批语。

        只统计口径内（生效发布）的数据；数字全部可由 summary 同口径复核，模型不参与归纳——
        验收要点"统计口径明确可复核"排除了让 LLM 现场编结论这条路径。
        """
        experiment = self._require_experiment(experiment_id)
        self._assert_experiment_access(actor, experiment, class_id=class_id)
        rows = self._effective_rows(experiment_id=experiment_id, class_id=class_id)
        versions = self._rubric_versions([row.rubric_version_id for row in rows])
        dims = self._dimension_stats(rows, versions, low_ratio=pass_ratio)
        low_dimensions = sorted(
            (d for d in dims if d.mean_ratio is not None and d.mean_ratio < float(pass_ratio)),
            key=lambda d: d.mean_ratio or 0.0,
        )[:5]
        return CommonIssuesRead(
            experiment_id=experiment_id,
            class_id=class_id,
            pass_ratio=pass_ratio,
            low_dimensions=low_dimensions,
            frequent_uncertainties=self._uncertainty_heat(rows),
            recent_comments=self._recent_comments(rows),
        )

    # ------------------------------------------------------------------ #17 导出

    def create_export(
        self,
        *,
        actor: CurrentUser,
        payload: CreateExportRequest,
        idempotency_key: str | None,
    ) -> GradeExport:
        """受理导出：建 QUEUED 行 + 投递任务。幂等口径与发布批次同款（键代表这次动作）。"""
        if idempotency_key:
            existing = self._export_by_key(idempotency_key)
            if existing is not None:
                if existing.requested_by != actor.user_id:
                    raise publication_error(
                        ExportErrorCode.EXPORT_IDEMPOTENCY_CONFLICT,
                        "该幂等键已用于另一个导出任务",
                        {"idempotency_key": idempotency_key},
                    )
                return existing

        experiment = self._require_experiment(payload.experiment_id)
        self._assert_experiment_access(actor, experiment, class_id=payload.class_id)
        rows = self._effective_rows(experiment_id=payload.experiment_id, class_id=payload.class_id)
        if not rows:
            raise publication_error(
                ExportErrorCode.NOT_PUBLISHED,
                "该范围内没有生效发布的成绩可导出",
                {"experiment_id": payload.experiment_id, "class_id": payload.class_id},
            )
        if len(rows) > MAX_EXPORT_ROWS:
            raise publication_error(
                ExportErrorCode.EXPORT_LIMIT_EXCEEDED,
                f"单次导出不得超过 {MAX_EXPORT_ROWS} 行，请分班导出",
                {"rows": len(rows), "limit": MAX_EXPORT_ROWS},
            )

        export = GradeExport(
            experiment_id=payload.experiment_id,
            class_id=payload.class_id,
            requested_by=actor.user_id,
            publication_id=None,
            format=payload.format,
            status=ExportStatus.QUEUED,
            include_comments=payload.include_comments,
            attempts=0,
            idempotency_key=idempotency_key,
        )
        self.db.add(export)
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            if idempotency_key is None:
                raise
            existing = self._export_by_key(idempotency_key)
            if existing is None:
                raise
            if existing.requested_by != actor.user_id:
                raise publication_error(
                    ExportErrorCode.EXPORT_IDEMPOTENCY_CONFLICT,
                    "该幂等键已用于另一个导出任务",
                    {"idempotency_key": idempotency_key},
                ) from None
            return existing
        record_operation(
            self.db,
            action="grade.export_create",
            target_type="grade_export",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=export.id,
            detail={
                "experiment_id": payload.experiment_id,
                "class_id": payload.class_id,
                "format": payload.format.value,
                "include_comments": payload.include_comments,
                "rows": len(rows),
            },
        )
        self.db.commit()
        # 投递在 commit 之后：Worker 不能领到一行提交前根本不存在的任务。
        self._send(TASK_EXPORT, export.id)
        return export

    def get_export_state(self, *, actor: CurrentUser, export_id: int) -> ExportRead:
        export = self.db.get(GradeExport, export_id)
        if export is None:
            raise publication_error(
                ExportErrorCode.EXPORT_NOT_FOUND, "导出任务不存在", {"export_id": export_id}
            )
        if not actor.is_admin and export.requested_by != actor.user_id:
            raise forbidden({"export_id": export_id})
        download_url: str | None = None
        expires_at: datetime | None = None
        if export.status is ExportStatus.SUCCEEDED and export.file_id is not None:
            link = self._file_service().signed_link(
                actor=actor, file_id=export.file_id, purpose="DOWNLOAD"
            )
            download_url, expires_at = link.url, link.expires_at
        return ExportRead(
            id=export.id,
            experiment_id=export.experiment_id,
            class_id=export.class_id,
            format=export.format.value,
            status=export.status.value,
            include_comments=export.include_comments,
            error_code=export.error_code,
            file_id=export.file_id,
            download_url=download_url,
            expires_at=expires_at,
            started_at=export.started_at,
            finished_at=export.finished_at,
            created_at=export.created_at,
        )

    def run_export(
        self, *, export_id: int, max_attempts: int, stale_after_s: int
    ) -> dict[str, str]:
        """Worker 入口。领取是条件更新：重复投递领不到第二份，产物只会被渲染一次。

        v1 的失败一律落终态 ``FAILED`` + 错误码：导出不是评阅流水线，重试的动作交回给
        教师（换个幂等键再发一次），不在 Worker 里养第二个恢复机制。
        """
        cutoff = utc_now() - timedelta(seconds=stale_after_s)
        rowcount = _rowcount(
            self.db.execute(
                update(GradeExport)
                .where(
                    GradeExport.id == export_id,
                    GradeExport.attempts < max_attempts,
                    (
                        (GradeExport.status == ExportStatus.QUEUED)
                        | (
                            (GradeExport.status == ExportStatus.RUNNING)
                            & (GradeExport.started_at.is_(None) | (GradeExport.started_at < cutoff))
                        )
                    ),
                )
                .values(
                    status=ExportStatus.RUNNING,
                    attempts=GradeExport.attempts + 1,
                    started_at=utc_now(),
                    error_code=None,
                    updated_at=utc_now(),
                )
                .execution_options(synchronize_session=False)
            )
        )
        self.db.commit()
        if not rowcount:
            current = self.db.get(GradeExport, export_id)
            return {"status": current.status.value if current is not None else "MISSING"}

        export = self.db.get(GradeExport, export_id)
        if export is None:  # 受理后被删——没有可写回的终态行，静默结束。
            return {"status": "MISSING"}
        try:
            dataset, name, content_type = self._build_export_dataset(export)
            body = (
                render_xlsx(dataset) if export.format is ExportFormat.XLSX else render_csv(dataset)
            )
            file_row = self._file_service().store_generated(
                actor=self._system_actor(export.requested_by),
                name=name,
                content_type=content_type,
                body=body,
                category=FileCategory.EXPORT,
            )
            export.status = ExportStatus.SUCCEEDED
            export.file_id = file_row.id
            export.error_code = None
            export.finished_at = utc_now()
            self.db.commit()
            return {"status": export.status.value, "file_id": str(file_row.id)}
        except AppError as exc:
            self._fail_export(export_id, exc.code[:64])
            return {"status": ExportStatus.FAILED.value, "error_code": exc.code}
        except Exception:
            self._fail_export(export_id, ExportErrorCode.EXPORT_FAILED.value)
            return {"status": ExportStatus.FAILED.value, "error_code": "GRADE_EXPORT_FAILED"}

    def _fail_export(self, export_id: int, error_code: str) -> None:
        """失败落终态。前面渲染/存储的异常可能把会话弄脏：先回滚再按主键写状态。"""
        self.db.rollback()
        export = self.db.get(GradeExport, export_id)
        if export is None:
            return
        export.status = ExportStatus.FAILED
        export.error_code = error_code
        export.finished_at = utc_now()
        self.db.commit()

    def _build_export_dataset(self, export: GradeExport) -> tuple[ExportDataset, str, str]:
        from app.modules.review.models import (
            CommentVisibility,
            TeacherDimensionScore,
            TeacherReviewComment,
        )

        rows = self._effective_rows(experiment_id=export.experiment_id, class_id=export.class_id)
        experiment = self._require_experiment(export.experiment_id or 0)
        principals = UserService(self.db).principals([row.student_id for row in rows])
        review_ids = [row.review_id for row in rows if row.review_id is not None]
        scores_by_review: dict[int, dict[int, Decimal]] = {}
        if review_ids:
            for score_row in self.db.scalars(
                select(TeacherDimensionScore).where(TeacherDimensionScore.review_id.in_(review_ids))
            ).all():
                scores_by_review.setdefault(score_row.review_id, {})[score_row.dimension_id] = (
                    score_row.score
                )
        dims_by_version: dict[int, list[RubricDimension]] = {}
        for version_id in {row.rubric_version_id for row in rows}:
            dims_by_version[version_id] = list(
                self.db.scalars(
                    select(RubricDimension)
                    .where(
                        RubricDimension.rubric_version_id == version_id,
                        RubricDimension.enabled.is_(True),
                    )
                    .order_by(RubricDimension.sort_order, RubricDimension.id)
                ).all()
            )
        comments_by_review: dict[int, list[str]] = {}
        if review_ids and export.include_comments:
            for comment in self.db.scalars(
                select(TeacherReviewComment)
                .where(
                    TeacherReviewComment.review_id.in_(review_ids),
                    TeacherReviewComment.visibility == CommentVisibility.STUDENT,
                )
                .order_by(TeacherReviewComment.id.asc())
            ).all():
                comments_by_review.setdefault(comment.review_id, []).append(comment.content)

        # 维度列取各版本维度的有序并集（按 key）；同一报告只填自己版本有的列。
        column_dims: dict[str, RubricDimension] = {}
        for dims in dims_by_version.values():
            for dim in dims:
                column_dims.setdefault(dim.key, dim)
        headers = ["学号", "姓名", "报告", "总分", "满分", "得分率", "发布批次", "发布时间"]
        headers += [f"{dim.name}（{dim.key}）" for dim in column_dims.values()]
        if export.include_comments:
            headers.append("评语")

        body_rows: list[list[Any]] = []
        for row in rows:
            principal = principals.get(row.student_id)
            version_total = self._version_total(row.rubric_version_id)
            ratio = (
                _f4(row.total_score / version_total)
                if version_total and version_total > 0
                else None
            )
            line: list[Any] = [
                principal.student_no if principal else "",
                principal.name if principal else "",
                row.report_title,
                float(row.total_score),
                float(version_total) if version_total is not None else None,
                ratio,
                row.publication_id,
                row.published_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            ]
            dim_scores = scores_by_review.get(row.review_id or -1, {})
            own_dims = {d.key: d.id for d in dims_by_version.get(row.rubric_version_id, [])}
            for key in column_dims:
                dimension_id = own_dims.get(key)
                score = dim_scores.get(dimension_id) if dimension_id is not None else None
                line.append(float(score) if score is not None else None)
            if export.include_comments:
                line.append(" | ".join(comments_by_review.get(row.review_id or -1, [])))
            body_rows.append(line)

        meta = [
            ("实验任务", f"{experiment.id} {experiment.title}"),
            ("班级范围", str(export.class_id) if export.class_id else "全部下发班级"),
            ("导出内容", "总分+维度分" + ("+学生可见评语" if export.include_comments else "")),
            ("行数", str(len(body_rows))),
            ("导出任务", str(export.id)),
            ("生成时间", utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")),
        ]
        meta += sorted(DEFINITIONS.items())
        base = f"{experiment.title}-成绩"
        stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
        if export.format is ExportFormat.XLSX:
            return (
                ExportDataset(sheet_name="成绩", headers=headers, rows=body_rows, meta=meta),
                f"{base}-{stamp}.xlsx",
                XLSX_CONTENT_TYPE,
            )
        return (
            ExportDataset(sheet_name="成绩", headers=headers, rows=body_rows, meta=meta),
            f"{base}-{stamp}.csv",
            CSV_CONTENT_TYPE,
        )

    def _version_total(self, rubric_version_id: int) -> Decimal | None:
        version = self.db.get(RubricVersion, rubric_version_id)
        return Decimal(version.total_score) if version is not None else None

    def _system_actor(self, user_id: int) -> CurrentUser:
        """导出文件的归属人：以申请人身份写文件行，下载权限因此天然只属于 ta 与管理端。"""
        principal = UserService(self.db).principals([user_id]).get(user_id)
        return CurrentUser(
            user_id=user_id,
            name=principal.name if principal else "",
            role=principal.role if principal else "TEACHER",
        )

    def _file_service(self) -> FileService:
        # 延迟导入见 files.service 顶注：存储客户端在建连，Settings 缺失时错误信息在入口最响亮。
        from app.core.storage import S3Storage

        return FileService(self.db, S3Storage.from_settings(get_settings()))

    def _export_by_key(self, key: str) -> GradeExport | None:
        return self.db.scalar(select(GradeExport).where(GradeExport.idempotency_key == key))

    def _send(self, task_name: str, *args: Any) -> None:
        """投递任务。延迟导入：``app.worker`` 会加载模块注册表，顶部导入会形成循环。"""
        from app.worker import celery_app

        celery_app.send_task(task_name, args=list(args))

    # ------------------------------------------------------------------ #17 内部

    def _effective_rows(
        self,
        *,
        experiment_id: int | None = None,
        class_id: int | None = None,
        student_id: int | None = None,
    ) -> list[_CohortRow]:
        """口径唯一入口：PUBLISHED 批次快照，同一报告只留最新发布的那一条。

        ``publication_id`` 降序兜底同一时刻并列发布的情况；统计与导出共用本函数，
        两边看到的"生效成绩"必然一致。
        """
        stmt = (
            select(GradePublicationItem, GradePublication, Report)
            .join(GradePublication, GradePublication.id == GradePublicationItem.publication_id)
            .join(Report, Report.id == GradePublicationItem.report_id)
            .where(GradePublication.status == PublicationStatus.PUBLISHED)
            .order_by(GradePublication.published_at.desc(), GradePublication.id.desc())
        )
        if experiment_id is not None:
            stmt = stmt.where(GradePublication.experiment_id == experiment_id)
        if student_id is not None:
            stmt = stmt.where(GradePublicationItem.student_id == student_id)
        roster: set[int] | None = None
        if class_id is not None:
            roster = set(TeachingService(self.db).active_student_ids([class_id]))
        seen: set[int] = set()
        rows: list[_CohortRow] = []
        for item, publication, report in self.db.execute(stmt).all():
            if item.report_id in seen:
                continue
            if roster is not None and item.student_id not in roster:
                continue
            if publication.published_at is None:
                continue  # PUBLISHED 行没有发布时间是数据事故，宁可缺席也不给统计编一个时间
            seen.add(item.report_id)
            rows.append(
                _CohortRow(
                    publication_id=publication.id,
                    published_at=publication.published_at,
                    experiment_id=publication.experiment_id,
                    report_id=item.report_id,
                    student_id=item.student_id,
                    rubric_version_id=item.rubric_version_id,
                    total_score=item.total_score,
                    review_id=item.review_id,
                    report_title=report.title,
                )
            )
        return rows

    def _require_experiment(self, experiment_id: int) -> Experiment:
        experiment = self.db.get(Experiment, experiment_id)
        if experiment is None:
            raise AppError(
                ErrorCode.NOT_FOUND,
                "实验任务不存在",
                status_code=404,
                details={"experiment_id": experiment_id},
            )
        return experiment

    def _rubric_versions(self, version_ids: Sequence[int]) -> dict[int, RubricVersion]:
        unique_ids = list(dict.fromkeys(version_ids))
        if not unique_ids:
            return {}
        return {
            row.id: row
            for row in self.db.scalars(
                select(RubricVersion).where(RubricVersion.id.in_(unique_ids))
            ).all()
        }

    def _coverage(
        self,
        experiment: Experiment,
        class_id: int | None,
        rows: Sequence[_CohortRow],
    ) -> CoverageRead:
        teaching = TeachingService(self.db)
        if class_id is not None:
            roster_ids: set[int] = set(teaching.active_student_ids([class_id]))
        else:
            target_class_ids = list(
                self.db.scalars(
                    select(ExperimentClassTarget.class_id).where(
                        ExperimentClassTarget.experiment_id == experiment.id
                    )
                ).all()
            )
            roster_ids = set(teaching.active_student_ids(target_class_ids))
        reports = list(
            self.db.scalars(
                select(Report).where(
                    Report.experiment_id == experiment.id,
                    Report.student_id.in_(roster_ids or {-1}),
                )
            ).all()
        )
        submitted = sum(1 for row in reports if row.submitted_version is not None)
        confirmed = sum(
            1 for row in reports if row.status in {ReportStatus.CONFIRMED, ReportStatus.PUBLISHED}
        )
        return CoverageRead(
            roster_count=len(roster_ids),
            submitted_count=submitted,
            confirmed_count=confirmed,
            published_count=len({row.report_id for row in rows}),
        )

    def _dimension_stats(
        self,
        rows: Sequence[_CohortRow],
        versions: dict[int, RubricVersion],
        *,
        low_ratio: Decimal,
    ) -> list[DimensionStatRead]:
        """维度表现：按（量规版本, 维度）分组；缺 review_id 的历史快照不参与。"""
        from app.modules.review.models import TeacherDimensionScore

        review_ids = [row.review_id for row in rows if row.review_id is not None]
        if not review_ids:
            return []
        score_rows = self.db.scalars(
            select(TeacherDimensionScore).where(TeacherDimensionScore.review_id.in_(review_ids))
        ).all()
        dimension_ids = list(dict.fromkeys(s.dimension_id for s in score_rows))
        dimensions = {
            row.id: row
            for row in self.db.scalars(
                select(RubricDimension).where(RubricDimension.id.in_(dimension_ids or [-1]))
            ).all()
        }
        groups: dict[tuple[int, int], list[DimensionSample]] = {}
        review_to_row = {row.review_id: row for row in rows if row.review_id is not None}
        for score_row in score_rows:
            item = review_to_row.get(score_row.review_id)
            if item is None:
                continue
            dim = dimensions.get(score_row.dimension_id)
            version = versions.get(item.rubric_version_id)
            if dim is None:
                continue
            if version is None:
                version = self.db.get(RubricVersion, item.rubric_version_id)
            if version is None:
                continue
            groups.setdefault((item.rubric_version_id, dim.id), []).append(
                DimensionSample(
                    report_id=item.report_id,
                    score=score_row.score,
                    max_score=dim.max_score
                    or (version.total_score * dim.weight_percent / _HUNDRED),
                    is_overridden=score_row.is_overridden,
                )
            )
        grouped_input: list[tuple[tuple[int, int, str, str, Decimal], list[DimensionSample]]] = []
        for (version_id, dimension_id), samples in groups.items():
            dim = dimensions[dimension_id]
            grouped_input.append(
                (
                    (version_id, dimension_id, dim.key, dim.name, dim.weight_percent),
                    samples,
                )
            )
        stats_rows = dimension_stats(grouped_input, low_ratio=low_ratio)
        version_numbers = {vid: versions[vid].version for vid in versions}
        return [
            DimensionStatRead(
                rubric_version_id=s.rubric_version_id,
                rubric_version_number=version_numbers.get(s.rubric_version_id, 0),
                dimension_id=s.dimension_id,
                dimension_key=s.dimension_key,
                dimension_name=s.dimension_name,
                weight_percent=s.weight_percent,
                count=s.count,
                mean_ratio=s.mean_ratio,
                low_share=s.low_share,
                override_share=s.override_share,
            )
            for s in sorted(
                stats_rows,
                key=lambda s: (s.rubric_version_id, -s.weight_percent, s.dimension_id),
            )
        ]

    def _uncertainty_heat(self, rows: Sequence[_CohortRow]) -> list[UncertaintyHeatRead]:
        """AI 疑点热度：口径内报告的（去重报告数, code），并留一条可读的示例理由。"""
        from app.modules.review.models import TeacherReview

        review_ids = [row.review_id for row in rows if row.review_id is not None]
        if not review_ids:
            return []
        result_to_report: dict[int, int] = {}
        for review in self.db.scalars(
            select(TeacherReview).where(TeacherReview.id.in_(review_ids))
        ).all():
            if review.ai_result_id is not None:
                result_to_report[review.ai_result_id] = review.report_id
        if not result_to_report:
            return []
        code_reports: dict[str, set[int]] = {}
        sample_reasons: dict[str, str] = {}
        for uncertainty in self.db.scalars(
            select(AiUncertainty).where(AiUncertainty.result_id.in_(list(result_to_report)))
        ).all():
            report_id = result_to_report.get(uncertainty.result_id)
            if report_id is None:
                continue
            code_reports.setdefault(uncertainty.code, set()).add(report_id)
            sample_reasons.setdefault(uncertainty.code, uncertainty.reason[:200])
        cohort_size = len({row.report_id for row in rows})
        heat = [(code, len(report_ids)) for code, report_ids in code_reports.items()]
        heat.sort(key=lambda pair: (-pair[1], pair[0]))
        return [
            UncertaintyHeatRead(
                code=code,
                count=count,
                share=_f4(Decimal(count) / Decimal(cohort_size)) if cohort_size else None,
                sample_reason=sample_reasons.get(code),
            )
            for code, count in heat[:9]  # 封闭集合就 9 个 code，全量截到这里等于不截，留个显式上限
        ]

    def _recent_comments(self, rows: Sequence[_CohortRow]) -> list[CommentExcerptRead]:
        from app.modules.review.models import (
            CommentVisibility,
            TeacherReview,
            TeacherReviewComment,
        )

        review_ids = [row.review_id for row in rows if row.review_id is not None]
        if not review_ids:
            return []
        reviews = {
            row.id: row
            for row in self.db.scalars(
                select(TeacherReview).where(TeacherReview.id.in_(review_ids))
            ).all()
        }
        comments = list(
            self.db.scalars(
                select(TeacherReviewComment)
                .where(
                    TeacherReviewComment.review_id.in_(review_ids),
                    TeacherReviewComment.visibility == CommentVisibility.STUDENT,
                )
                .order_by(TeacherReviewComment.id.desc())
                .limit(20)
            ).all()
        )
        if not comments:
            return []
        report_ids = list(
            {reviews[c.review_id].report_id for c in comments if c.review_id in reviews}
        )
        student_of_report = {
            r.id: r.student_id
            for r in self.db.scalars(select(Report).where(Report.id.in_(report_ids or [-1]))).all()
        }
        principals = UserService(self.db).principals(list(set(student_of_report.values())))
        dimension_ids = {c.dimension_id for c in comments if c.dimension_id is not None}
        keys: dict[int, str] = {}
        if dimension_ids:
            keys = {
                d.id: d.key
                for d in self.db.scalars(
                    select(RubricDimension).where(RubricDimension.id.in_(list(dimension_ids)))
                ).all()
            }
        out: list[CommentExcerptRead] = []
        for comment in comments:
            review = reviews.get(comment.review_id)
            if review is None:
                continue
            student_id = student_of_report.get(review.report_id)
            principal = principals.get(student_id) if student_id is not None else None
            out.append(
                CommentExcerptRead(
                    student_name=principal.name if principal else "",
                    dimension_key=keys.get(comment.dimension_id)
                    if comment.dimension_id is not None
                    else None,
                    section_key=comment.section_key,
                    content=comment.content[:300],
                    created_at=comment.created_at,
                )
            )
        return out

    def _student_grade_read(self, row: _CohortRow) -> StudentGradeRead:
        from app.modules.review.models import (
            CommentVisibility,
            TeacherDimensionScore,
            TeacherReviewComment,
        )

        experiment = self.db.get(Experiment, row.experiment_id)
        version = self.db.get(RubricVersion, row.rubric_version_id)
        dimensions: list[StudentGradeDimensionRead] = []
        comments: list[StudentCommentRead] = []
        if row.review_id is not None:
            dims = {
                d.id: d
                for d in self.db.scalars(
                    select(RubricDimension)
                    .where(
                        RubricDimension.rubric_version_id == row.rubric_version_id,
                        RubricDimension.enabled.is_(True),
                    )
                    .order_by(RubricDimension.sort_order, RubricDimension.id)
                ).all()
            }
            scores = {
                s.dimension_id: s
                for s in self.db.scalars(
                    select(TeacherDimensionScore).where(
                        TeacherDimensionScore.review_id == row.review_id
                    )
                ).all()
            }
            for dimension_id, dim in dims.items():
                score_row = scores.get(dimension_id)
                if score_row is None:
                    continue  # 快照早于该维度的确认（历史缺账），不编分
                max_score = dim.max_score
                if max_score is None and version is not None:
                    max_score = version.total_score * dim.weight_percent / _HUNDRED
                dimensions.append(
                    StudentGradeDimensionRead(
                        key=dim.key,
                        name=dim.name,
                        score=score_row.score,
                        max_score=max_score,
                        weight_percent=dim.weight_percent,
                    )
                )
            comments = [
                StudentCommentRead(section_key=comment.section_key, content=comment.content)
                for comment in self.db.scalars(
                    select(TeacherReviewComment)
                    .where(
                        TeacherReviewComment.review_id == row.review_id,
                        TeacherReviewComment.visibility == CommentVisibility.STUDENT,
                    )
                    .order_by(TeacherReviewComment.id.asc())
                ).all()
            ]
        return StudentGradeRead(
            publication_id=row.publication_id,
            experiment_id=row.experiment_id,
            experiment_title=experiment.title if experiment else "",
            course_id=experiment.course_id if experiment else 0,
            report_id=row.report_id,
            report_title=row.report_title,
            total_score=row.total_score,
            rubric_total_score=version.total_score if version else Decimal("100.00"),
            published_at=row.published_at,
            dimensions=dimensions,
            comments=comments,
        )

    def _latest_confirmed_reviews(self, report_ids: Sequence[int]) -> dict[int, TeacherReview]:
        from app.modules.review.models import TeacherReview, TeacherReviewStatus

        rows = self.db.scalars(
            select(TeacherReview)
            .where(
                TeacherReview.report_id.in_(list(report_ids)),
                TeacherReview.status == TeacherReviewStatus.CONFIRMED,
            )
            .order_by(TeacherReview.id.asc())
        ).all()
        latest: dict[int, TeacherReview] = {}
        for row in rows:  # id 升序覆盖：留下每份报告最后一次确认
            latest[row.report_id] = row
        return latest

    def _assert_experiment_access(
        self, actor: CurrentUser, experiment: Experiment, *, class_id: int | None
    ) -> None:
        if actor.is_admin:
            return
        if class_id is not None and actor.can_see_class(class_id):
            return
        if experiment.course_id in actor.course_ids:
            return
        raise forbidden({"experiment_id": experiment.id, "course_id": experiment.course_id})

    def _replay_if_exists(
        self, idempotency_key: str | None, *, actor: CurrentUser
    ) -> GradePublication | None:
        if not idempotency_key:
            return None
        existing = self._by_idempotency_key(idempotency_key)
        if existing is None:
            return None
        if existing.publisher_id != actor.user_id:
            raise publication_error(
                PublicationErrorCode.IDEMPOTENCY_CONFLICT,
                "该幂等键已用于另一个批次",
                {"idempotency_key": idempotency_key},
            )
        return existing

    def _by_idempotency_key(self, key: str) -> GradePublication | None:
        return self.db.scalar(
            select(GradePublication).where(GradePublication.idempotency_key == key)
        )


@dataclass(frozen=True, slots=True)
class _CohortRow:
    """口径内一份报告的一行生效成绩。统计、学生视图与导出共用，三处必然同数。"""

    publication_id: int
    published_at: datetime
    experiment_id: int
    report_id: int
    student_id: int
    rubric_version_id: int
    total_score: Decimal
    review_id: int | None
    report_title: str


def _stats_read(stats: ScoreStats) -> ScoreStatsRead:
    return ScoreStatsRead(
        count=stats.count,
        mean=stats.mean,
        median=stats.median,
        std_dev=stats.std_dev,
        min_score=stats.min_score,
        max_score=stats.max_score,
        q1=stats.q1,
        q3=stats.q3,
        pass_count=stats.pass_count,
        pass_rate=stats.pass_rate,
    )


def _f4(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def _rowcount(result: Any) -> int:
    return int(cast("CursorResult[Any]", result).rowcount or 0)
