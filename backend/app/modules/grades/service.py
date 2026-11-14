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
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.core.security import CurrentUser, forbidden
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.ai_review.models import AiReviewResult
from app.modules.experiments.models import Experiment
from app.modules.grades.errors import PublicationErrorCode, publication_error
from app.modules.grades.models import (
    GradePublication,
    GradePublicationItem,
    PublicationStatus,
)
from app.modules.grades.schemas import CreatePublicationRequest, PublicationItemRead
from app.modules.reports.models import Report, ReportStatus
from app.modules.reports.service import ReportService
from app.modules.review.errors import ReviewErrorCode, review_error
from app.modules.review.models import TeacherReview, TeacherReviewStatus
from app.modules.teaching.service import TeachingService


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

    # ------------------------------------------------------------------ 内部

    def _latest_confirmed_reviews(self, report_ids: Sequence[int]) -> dict[int, TeacherReview]:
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


def _rowcount(result: Any) -> int:
    return int(cast("CursorResult[Any]", result).rowcount or 0)
