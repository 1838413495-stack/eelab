"""教师复核与确认（issue #16）。

事务提交与回滚在本层控制，路由层不直接操作会话；报告状态的推进一律借
``ReportService`` 的公共方法——状态机是 #9 的地盘，复核不许旁路改 ``reports.status``。

四个决定值得先知道：

- **会话按教师维度幂等**：同一教师重复"开始复核"拿回自己那条 ``IN_PROGRESS``；不同教师
  各开各的会话，先确认者赢（条件更新），后确认者拿 409 而不是覆盖别人的定论。
- **AI 建议分与教师分分家存**（``ai_result_scores`` vs ``teacher_dimension_scores``），
  每次真实改动落一行 ``score_changes``：验收"修改全程可追溯"由这三张表共同成立。
- **确认闸门与详情共用同一个评估函数**：前端在点确认之前就能拿到"还差什么"，
  服务端确认时再跑一遍——两处答案永远一致，409 不再是惊喜。
- **不确定项状态是教师专属动作**（evidence-schema 3.2），越权走 ``AUTH_FORBIDDEN``；
  ``HIGH + UNRESOLVED`` 不清零，确认接口拒绝。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.core.errors import VALIDATION_STATUS, AppError, ErrorCode
from app.core.response import PageParams
from app.core.security import ROLE_STUDENT, CurrentUser, forbidden
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.ai_review.evidence_schemas import EvidenceAnalysisResultRead
from app.modules.ai_review.evidence_service import EvidenceAnalysisService
from app.modules.ai_review.models import (
    AiResultScore,
    AiReviewJobItem,
    AiReviewResult,
    AiUncertainty,
    ResultStatus,
    RubricDimension,
    RubricVersion,
    RubricVersionStatus,
    ScoreVerdict,
    UncertaintySeverity,
    UncertaintyStatus,
)
from app.modules.reports.models import Report, ReportStatus
from app.modules.reports.service import ReportService
from app.modules.review.errors import ReviewErrorCode, review_error
from app.modules.review.models import (
    ReviewMode,
    ScoreChange,
    TeacherDimensionScore,
    TeacherReview,
    TeacherReviewComment,
    TeacherReviewStatus,
)
from app.modules.review.schemas import (
    CommentCreateRequest,
    CommentRead,
    DimensionScoreUpdate,
    QueueItemRead,
    ReportReviewSnapshotRead,
    ReviewDetailRead,
    ReviewGateRead,
    ReviewSessionRead,
    TeacherDimensionScoreRead,
)
from app.modules.teaching.service import TeachingService
from app.modules.users.service import UserService

_TWO_PLACES = Decimal("0.01")
_HUNDRED = Decimal("100")


class ReviewService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------ 会话

    def start_review(
        self, *, actor: CurrentUser, report_id: int, mode: ReviewMode
    ) -> TeacherReview:
        """开始（或恢复）本人对这份报告的复核会话；须有 AI 结果。

        待复核可直接开始；已确认/已发布允许重开（rebind），重置回待复核再绑最新结果。
        """
        report = self._visible_report(actor, report_id)
        if report.status not in (
            ReportStatus.AWAITING_REVIEW,
            ReportStatus.CONFIRMED,
            ReportStatus.PUBLISHED,
        ):
            raise review_error(
                ReviewErrorCode.REPORT_NOT_REVIEWABLE,
                "报告不在待复核状态",
                {"report_id": report.id, "status": report.status.value},
            )
        if report.status in (ReportStatus.CONFIRMED, ReportStatus.PUBLISHED):
            report.status = ReportStatus.AWAITING_REVIEW
            report.updated_by = actor.user_id
            report.updated_at = utc_now()
        existing = self.db.scalar(
            select(TeacherReview)
            .where(
                TeacherReview.report_id == report.id,
                TeacherReview.reviewer_id == actor.user_id,
                TeacherReview.status == TeacherReviewStatus.IN_PROGRESS,
            )
            .order_by(TeacherReview.id.desc())
        )
        if existing is not None:
            return existing

        result = self._latest_result(report.id)
        if result is None:
            raise review_error(
                ReviewErrorCode.AI_RESULT_NOT_FOUND,
                "该报告还没有可用的 AI 评阅结果",
                {"report_id": report.id},
            )
        review = TeacherReview(
            report_id=report.id,
            experiment_id=report.experiment_id,
            reviewer_id=actor.user_id,
            ai_result_id=result.id,
            mode=mode,
            status=TeacherReviewStatus.IN_PROGRESS,
        )
        self.db.add(review)
        self.db.flush()
        record_operation(
            self.db,
            action="review.start",
            target_type="teacher_review",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=review.id,
            detail={"report_id": report.id, "mode": mode.value, "ai_result_id": result.id},
        )
        self.db.commit()
        self.db.refresh(review)
        return review

    # ------------------------------------------------------------------ 队列与详情

    def list_queue(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        mode: ReviewMode,
        page: PageParams,
    ) -> tuple[list[QueueItemRead], int]:
        """待复核队列：有生效 AI 结果、还没被确认的报告；``FOCUS`` 只留疑点件。"""
        stmt = select(Report).where(
            Report.experiment_id == experiment_id,
            Report.status == ReportStatus.AWAITING_REVIEW,
        )
        if not actor.is_admin:
            members = set(TeachingService(self.db).member_ids_in_classes(actor.class_ids))
            stmt = stmt.where(Report.student_id.in_(members or {-1}))
        reports = list(self.db.scalars(stmt.order_by(Report.id)).all())
        if not reports:
            return [], 0

        report_ids = [row.id for row in reports]
        # id 升序逐条覆盖：留下的就是每份报告最新一条非 supersede 结果。
        per_report: dict[int, AiReviewResult] = {}
        for result_row in self.db.scalars(
            select(AiReviewResult)
            .where(
                AiReviewResult.report_id.in_(report_ids),
                AiReviewResult.status != ResultStatus.SUPERSEDED,
            )
            .order_by(AiReviewResult.id.asc())
        ).all():
            per_report[result_row.report_id] = result_row

        result_ids = [row.id for row in per_report.values()] or [-1]
        nehr = self._grouped_count(
            select(AiResultScore.result_id, func.count())
            .where(
                AiResultScore.result_id.in_(result_ids),
                AiResultScore.verdict == ScoreVerdict.NEEDS_HUMAN_REVIEW,
            )
            .group_by(AiResultScore.result_id)
        )
        high = self._grouped_count(
            select(AiUncertainty.result_id, func.count())
            .where(
                AiUncertainty.result_id.in_(result_ids),
                AiUncertainty.status == UncertaintyStatus.UNRESOLVED,
                AiUncertainty.severity == UncertaintySeverity.HIGH,
            )
            .group_by(AiUncertainty.result_id)
        )
        medium = self._grouped_count(
            select(AiUncertainty.result_id, func.count())
            .where(
                AiUncertainty.result_id.in_(result_ids),
                AiUncertainty.status == UncertaintyStatus.UNRESOLVED,
                AiUncertainty.severity == UncertaintySeverity.MEDIUM,
            )
            .group_by(AiUncertainty.result_id)
        )
        my_reviews: dict[int, TeacherReview] = {}
        for session_row in self.db.scalars(
            select(TeacherReview)
            .where(
                TeacherReview.report_id.in_(report_ids),
                TeacherReview.reviewer_id == actor.user_id,
            )
            .order_by(TeacherReview.id.asc())
        ).all():
            my_reviews[session_row.report_id] = session_row
        names = UserService(self.db).principals([row.student_id for row in reports])

        items: list[QueueItemRead] = []
        for report_row in reports:
            result = per_report.get(report_row.id)
            if result is None:
                continue  # 没有 AI 结果的报告留在 #28 提交管理台，不进复核队列
            high_count = high.get(result.id, 0)
            medium_count = medium.get(result.id, 0)
            needs_count = nehr.get(result.id, 0)
            if mode is ReviewMode.FOCUS and high_count + medium_count + needs_count == 0:
                continue
            review = my_reviews.get(report_row.id)
            principal = names.get(report_row.student_id)
            items.append(
                QueueItemRead(
                    report_id=report_row.id,
                    experiment_id=report_row.experiment_id,
                    student_id=report_row.student_id,
                    student_name=principal.name if principal else "",
                    submitted_version=report_row.submitted_version or report_row.latest_version,
                    report_status=report_row.status.value,
                    review_id=review.id if review else None,
                    review_status=review.status.value if review else None,
                    ai_result_id=result.id,
                    suggested_total_score=result.suggested_total_score,
                    needs_human_review_count=needs_count,
                    unresolved_high_count=high_count,
                    unresolved_medium_count=medium_count,
                )
            )
        total = len(items)
        return items[page.offset : page.offset + page.limit], total

    def get_detail(self, *, actor: CurrentUser, report_id: int) -> ReviewDetailRead:
        """聚合视图（#29 一次拉满）：报告头、我的会话、AI 结果、教师分、批语、闸门。"""
        report = self._visible_report(actor, report_id)
        result = self._latest_result(report.id)
        if result is None:
            raise review_error(
                ReviewErrorCode.AI_RESULT_NOT_FOUND,
                "该报告还没有可用的 AI 评阅结果",
                {"report_id": report.id},
            )
        review = self.db.scalar(
            select(TeacherReview)
            .where(
                TeacherReview.report_id == report.id,
                TeacherReview.reviewer_id == actor.user_id,
            )
            .order_by(TeacherReview.id.desc())
        )
        ai_read: EvidenceAnalysisResultRead = EvidenceAnalysisService(
            self.db
        ).get_latest_report_result(report.id)
        version = self.db.get(RubricVersion, result.rubric_version_id)
        dims = self._enabled_dimensions(result.rubric_version_id)
        ai_scores = {
            row.dimension_id: row
            for row in self.db.scalars(
                select(AiResultScore).where(AiResultScore.result_id == result.id)
            ).all()
        }
        teacher_rows = (
            {
                row.dimension_id: row
                for row in self.db.scalars(
                    select(TeacherDimensionScore).where(
                        TeacherDimensionScore.review_id == review.id
                    )
                ).all()
            }
            if review is not None
            else {}
        )
        teacher_scores = [
            TeacherDimensionScoreRead(
                dimension_id=dim.id,
                key=dim.key,
                name=dim.name,
                max_score=dim.max_score,
                ai_score=ai_scores[dim.id].score if dim.id in ai_scores else None,
                score=teacher_rows[dim.id].score if dim.id in teacher_rows else None,
                is_overridden=teacher_rows[dim.id].is_overridden
                if dim.id in teacher_rows
                else False,
                verdict=ai_scores[dim.id].verdict.value if dim.id in ai_scores else None,
            )
            for dim in dims
        ]
        comments = (
            list(
                self.db.scalars(
                    select(TeacherReviewComment)
                    .where(TeacherReviewComment.review_id == review.id)
                    .order_by(TeacherReviewComment.id.asc())
                ).all()
            )
            if review is not None
            else []
        )
        gate = self._evaluate_gate(
            report=report, result=result, version=version, dims=dims, teacher_rows=teacher_rows
        )
        return ReviewDetailRead(
            report=ReportReviewSnapshotRead(
                report_id=report.id,
                experiment_id=report.experiment_id,
                student_id=report.student_id,
                title=report.title,
                status=report.status.value,
                submitted_version=report.submitted_version or report.latest_version,
                submitted_at=report.submitted_at,
            ),
            review=ReviewSessionRead.model_validate(review) if review is not None else None,
            ai_result=ai_read,
            teacher_scores=teacher_scores,
            comments=[CommentRead.model_validate(row) for row in comments],
            gate=gate,
        )

    # ------------------------------------------------------------------ 教师分与批语

    def update_dimension_scores(
        self, *, actor: CurrentUser, report_id: int, updates: list[DimensionScoreUpdate]
    ) -> TeacherReview:
        review, result = self._require_editable(actor, report_id)
        version = self.db.get(RubricVersion, result.rubric_version_id)
        if version is None:
            raise review_error(
                ReviewErrorCode.RUBRIC_VERSION_STALE, "评阅所用量规版本已不存在", None
            )
        dims = {dim.id: dim for dim in self._enabled_dimensions(result.rubric_version_id)}
        ai_scores = {
            row.dimension_id: row
            for row in self.db.scalars(
                select(AiResultScore).where(AiResultScore.result_id == result.id)
            ).all()
        }
        given = {item.dimension_id for item in updates}
        unknown = sorted(given - set(dims))
        if unknown:
            raise review_error(
                ReviewErrorCode.DIMENSION_SCORE_INVALID,
                "提交了不属于本次评阅量规版本的维度",
                {"unknown_dimension_ids": unknown},
            )
        missing = sorted(set(dims) - given)
        if missing:
            raise review_error(
                ReviewErrorCode.DIMENSION_SCORE_INVALID,
                "必须提交全部启用维度的分数（PUT 全量语义）",
                {"missing_dimension_ids": missing},
            )

        existing = {
            row.dimension_id: row
            for row in self.db.scalars(
                select(TeacherDimensionScore).where(TeacherDimensionScore.review_id == review.id)
            ).all()
        }
        # 两阶段：先把全部校验跑完攒成计划，再统一落笔。边验边写会让一次失败的请求
        # 把半截改动留在会话里——校验拒绝必须一个字节都不落。
        plan: list[dict[str, Any]] = []
        for item in updates:
            dim = dims[item.dimension_id]
            dim_max = dim.max_score or _derive_max_score(dim, version.total_score)
            score = item.score.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
            if score > dim_max:
                raise review_error(
                    ReviewErrorCode.DIMENSION_SCORE_INVALID,
                    f"维度 {dim.key} 的分数超出满分 {dim_max}",
                    {"dimension_id": dim.id, "max_score": str(dim_max)},
                )
            ai_row = ai_scores.get(dim.id)
            ai_score = ai_row.score if ai_row is not None else None
            row = existing.get(dim.id)
            if row is not None and row.score == score:
                continue  # 没动过的维度不制造留痕噪声
            overridden = ai_score is None or score != ai_score
            if overridden and not item.reason:
                raise review_error(
                    ReviewErrorCode.SCORE_REASON_REQUIRED,
                    "修改或替代 AI 建议分必须写明理由",
                    {"dimension_id": dim.id},
                )
            plan.append(
                {
                    "dim": dim,
                    "row": row,
                    "score": score,
                    "ai_score": ai_score,
                    "overridden": overridden,
                    "before": row.score if row is not None else ai_score,
                    "reason": item.reason,
                }
            )

        changed: list[dict[str, Any]] = []
        for entry in plan:
            dim = entry["dim"]
            row = entry["row"]
            if row is None:
                row = TeacherDimensionScore(
                    review_id=review.id,
                    dimension_id=dim.id,
                    ai_score=entry["ai_score"],
                    score=entry["score"],
                    is_overridden=entry["overridden"],
                )
                self.db.add(row)
                existing[dim.id] = row
            else:
                row.score = entry["score"]
                row.ai_score = entry["ai_score"] if row.ai_score is None else row.ai_score
                row.is_overridden = entry["overridden"]
            self.db.flush()
            if entry["before"] != entry["score"]:
                # 留痕记的是"与上一份账的差异"（ScoreChange 模型注释）：首次给分若与
                # AI 建议分相同，教师只是采纳，没有差异可记。
                self.db.add(
                    ScoreChange(
                        review_id=review.id,
                        dimension_id=dim.id,
                        before_score=entry["before"],
                        after_score=entry["score"],
                        reason=entry["reason"],
                        actor_id=actor.user_id,
                    )
                )
            changed.append(
                {
                    "dimension_id": dim.id,
                    "before": str(entry["before"]),
                    "after": str(entry["score"]),
                }
            )
        record_operation(
            self.db,
            action="review.scores_update",
            target_type="teacher_review",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=review.id,
            detail={"report_id": report_id, "changed": changed},
        )
        self.db.commit()
        self.db.refresh(review)
        return review

    def add_comment(
        self, *, actor: CurrentUser, report_id: int, payload: CommentCreateRequest
    ) -> TeacherReviewComment:
        review, result = self._require_editable(actor, report_id)
        if payload.dimension_id is not None:
            known = {dim.id for dim in self._enabled_dimensions(result.rubric_version_id)}
            if payload.dimension_id not in known:
                raise AppError(
                    ErrorCode.VALIDATION_ERROR.value,
                    "批语引用的维度不属于本次评阅的量规版本",
                    status_code=VALIDATION_STATUS,
                    details={"dimension_id": payload.dimension_id},
                )
        row = TeacherReviewComment(
            review_id=review.id,
            dimension_id=payload.dimension_id,
            section_key=payload.section_key,
            content=payload.content,
            visibility=payload.visibility,
            author_id=actor.user_id,
        )
        self.db.add(row)
        self.db.flush()
        record_operation(
            self.db,
            action="review.comment_add",
            target_type="teacher_review_comment",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=row.id,
            detail={"review_id": review.id, "visibility": payload.visibility.value},
        )
        self.db.commit()
        self.db.refresh(row)
        return row

    # ------------------------------------------------------------------ 不确定项裁决

    def resolve_uncertainty(
        self,
        *,
        actor: CurrentUser,
        report_id: int,
        uncertainty_id: int,
        status: str,
        note: str | None,
    ) -> AiUncertainty:
        """``ai_uncertainties.status`` 的教师专属流转（evidence-schema 3.2）。

        写的是 ai_review 的表，但语义属于复核工作流：入口只有教师，且必须经报告可见性
        与"未解决"两道闸；模块边界靠这两道闸而不是表的所有权来守。
        """
        self._visible_report(actor, report_id)
        row = self.db.get(AiUncertainty, uncertainty_id)
        result = self.db.get(AiReviewResult, row.result_id) if row is not None else None
        if row is None or result is None or result.report_id != report_id:
            raise review_error(
                ReviewErrorCode.UNCERTAINTY_NOT_FOUND,
                "不确定项不存在或不属于该报告",
                {"uncertainty_id": uncertainty_id, "report_id": report_id},
            )
        if row.status is not UncertaintyStatus.UNRESOLVED:
            raise review_error(
                ReviewErrorCode.UNCERTAINTY_ALREADY_RESOLVED,
                "该不确定项已被处理",
                {"uncertainty_id": row.id, "status": row.status.value},
            )
        row.status = UncertaintyStatus(status)
        row.resolved_by = actor.user_id
        row.resolved_at = utc_now()
        resolution = row.status.value
        record_operation(
            self.db,
            action="review.uncertainty_resolve",
            target_type="ai_uncertainty",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=row.id,
            detail={
                "report_id": report_id,
                "code": row.code,
                "resolution": resolution,
                "note": note,
            },
        )
        self.db.commit()
        self.db.refresh(row)
        return row

    # ------------------------------------------------------------------ 确认

    def confirm_review(
        self, *, actor: CurrentUser, report_id: int, note: str | None
    ) -> TeacherReview:
        """闸门全绿才谈确认：服务端重算总分、条件更新防并发，最后让 #9 的状态机落章。"""
        review, result = self._require_editable(actor, report_id)
        version = self.db.get(RubricVersion, result.rubric_version_id)
        if version is None:
            raise review_error(ReviewErrorCode.RUBRIC_VERSION_STALE, "量规版本已不存在", None)
        dims = self._enabled_dimensions(result.rubric_version_id)
        teacher_rows = {
            row.dimension_id: row
            for row in self.db.scalars(
                select(TeacherDimensionScore).where(TeacherDimensionScore.review_id == review.id)
            ).all()
        }
        report = self._visible_report(actor, report_id)
        gate = self._evaluate_gate(
            report=report, result=result, version=version, dims=dims, teacher_rows=teacher_rows
        )
        if gate.ai_result_stale:
            raise review_error(
                ReviewErrorCode.AI_RESULT_STALE,
                "AI 结果已对不上当前提交版本，请重新发起评阅",
                {"report_id": report_id},
            )
        if gate.rubric_version_stale:
            raise review_error(
                ReviewErrorCode.RUBRIC_VERSION_STALE,
                "量规已换生效版本，本会话的评分口径过期，请重新评阅",
                {"report_id": report_id, "rubric_version_id": result.rubric_version_id},
            )
        if not gate.can_confirm:
            raise review_error(
                ReviewErrorCode.NOT_CONFIRMABLE,
                "复核尚未满足确认条件",
                {
                    "reasons": gate.reasons,
                    "missing_dimension_ids": gate.missing_dimension_ids,
                    "unresolved_high_count": gate.unresolved_high_count,
                },
            )

        total = _teacher_total(
            dims=dims,
            teacher_rows=[teacher_rows[dim.id] for dim in dims],
            total_score=version.total_score,
        )
        rowcount = _rowcount(
            self.db.execute(
                update(TeacherReview)
                .where(
                    TeacherReview.id == review.id,
                    TeacherReview.status == TeacherReviewStatus.IN_PROGRESS,
                )
                .values(
                    status=TeacherReviewStatus.CONFIRMED,
                    total_score=total,
                    confirmed_at=utc_now(),
                    note=note,
                )
                .execution_options(synchronize_session=False)
            )
        )
        if not rowcount:
            raise review_error(
                ReviewErrorCode.ALREADY_CONFIRMED,
                "该复核会话已被确认（并发或重复提交）",
                {"review_id": review.id},
            )
        record_operation(
            self.db,
            action="review.confirm",
            target_type="teacher_review",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=review.id,
            detail={"report_id": report_id, "total_score": str(total), "note": note},
        )
        # 报告状态交给 #9 的状态机推进（AWAITING_REVIEW → CONFIRMED），同一次 commit 原子生效。
        ReportService(self.db).confirm(actor=actor, report_id=report_id)
        self.db.refresh(review)
        return review

    # ------------------------------------------------------------------ 内部

    def _visible_report(self, actor: CurrentUser, report_id: int) -> Report:
        if actor.role == ROLE_STUDENT:
            raise forbidden({"report_id": report_id, "required": ["TEACHER", "ADMIN"]})
        return ReportService(self.db).get_visible(actor=actor, report_id=report_id)

    def _require_editable(
        self, actor: CurrentUser, report_id: int
    ) -> tuple[TeacherReview, AiReviewResult]:
        report = self._visible_report(actor, report_id)
        review = self.db.scalar(
            select(TeacherReview)
            .where(
                TeacherReview.report_id == report.id,
                TeacherReview.reviewer_id == actor.user_id,
                TeacherReview.status == TeacherReviewStatus.IN_PROGRESS,
            )
            .order_by(TeacherReview.id.desc())
        )
        if review is None:
            confirmed = self.db.scalar(
                select(TeacherReview)
                .where(
                    TeacherReview.report_id == report.id,
                    TeacherReview.reviewer_id == actor.user_id,
                    TeacherReview.status == TeacherReviewStatus.CONFIRMED,
                )
                .order_by(TeacherReview.id.desc())
            )
            if confirmed is not None:
                raise review_error(
                    ReviewErrorCode.ALREADY_CONFIRMED,
                    "复核已确认，如需修改请重新发起评阅并新建会话",
                    {"review_id": confirmed.id},
                )
            raise review_error(
                ReviewErrorCode.NOT_FOUND, "尚未开始复核会话", {"report_id": report_id}
            )
        result = self.db.get(AiReviewResult, review.ai_result_id) if review.ai_result_id else None
        if result is None or result.status == ResultStatus.SUPERSEDED:
            raise review_error(
                ReviewErrorCode.AI_RESULT_STALE,
                "会话绑定的 AI 结果已被更新的评阅取代",
                {"review_id": review.id},
            )
        return review, result

    def _latest_result(self, report_id: int) -> AiReviewResult | None:
        return self.db.scalar(
            select(AiReviewResult)
            .where(
                AiReviewResult.report_id == report_id,
                AiReviewResult.status != ResultStatus.SUPERSEDED,
            )
            .order_by(AiReviewResult.id.desc())
        )

    def _result_report_version(self, result: AiReviewResult) -> int | None:
        item = self.db.scalar(
            select(AiReviewJobItem)
            .where(AiReviewJobItem.result_id == result.id)
            .order_by(AiReviewJobItem.id.desc())
        )
        return item.report_version if item is not None else None

    def _enabled_dimensions(self, rubric_version_id: int) -> list[RubricDimension]:
        return list(
            self.db.scalars(
                select(RubricDimension)
                .where(
                    RubricDimension.rubric_version_id == rubric_version_id,
                    RubricDimension.enabled.is_(True),
                )
                .order_by(RubricDimension.sort_order, RubricDimension.id)
            ).all()
        )

    def _grouped_count(self, stmt: Any) -> dict[int, int]:
        return {int(rid): int(count) for rid, count in self.db.execute(stmt).all()}

    def _evaluate_gate(
        self,
        *,
        report: Report,
        result: AiReviewResult,
        version: RubricVersion | None,
        dims: list[RubricDimension],
        teacher_rows: dict[int, TeacherDimensionScore],
    ) -> ReviewGateRead:
        reasons: list[str] = []
        pinned = self._result_report_version(result)
        stale = pinned is not None and pinned != (report.submitted_version or 0)
        rubric_stale = version is None or version.status is not RubricVersionStatus.ACTIVE
        missing = [dim.id for dim in dims if dim.id not in teacher_rows]
        out_of_range: list[int] = []
        for dim in dims:
            row = teacher_rows.get(dim.id)
            dim_max = dim.max_score or _derive_max_score(
                dim, version.total_score if version is not None else Decimal("100.00")
            )
            if row is not None and row.score is not None and row.score > dim_max:
                out_of_range.append(dim.id)
        unresolved = int(
            self.db.scalar(
                select(func.count())
                .select_from(AiUncertainty)
                .where(
                    AiUncertainty.result_id == result.id,
                    AiUncertainty.status == UncertaintyStatus.UNRESOLVED,
                    AiUncertainty.severity == UncertaintySeverity.HIGH,
                )
            )
            or 0
        )
        if stale:
            reasons.append("ai_result_stale")
        if rubric_stale:
            reasons.append("rubric_version_stale")
        if missing:
            reasons.append("missing_dimension_scores")
        if out_of_range:
            reasons.append("dimension_scores_out_of_range")
        if unresolved:
            reasons.append("unresolved_high_uncertainties")
        return ReviewGateRead(
            can_confirm=not reasons,
            reasons=reasons,
            missing_dimension_ids=missing,
            unresolved_high_count=unresolved,
            ai_result_stale=stale,
            rubric_version_stale=rubric_stale,
        )


def _derive_max_score(dim: RubricDimension, total_score: Decimal) -> Decimal:
    return (total_score * dim.weight_percent / _HUNDRED).quantize(
        _TWO_PLACES, rounding=ROUND_HALF_UP
    )


def _teacher_total(
    *,
    dims: list[RubricDimension],
    teacher_rows: list[TeacherDimensionScore],
    total_score: Decimal,
) -> Decimal:
    """与 #15 同一公式的教师侧重算：闸门保证每个维度都有分，这里只加权和缩放。"""
    weighted = Decimal("0")
    rows = {row.dimension_id: row for row in teacher_rows}
    for dim in dims:
        row = rows[dim.id]
        if row.score is None:
            raise review_error(
                ReviewErrorCode.NOT_CONFIRMABLE,
                "存在没有教师分的维度",
                {"dimension_id": dim.id},
            )
        dim_max = dim.max_score or _derive_max_score(dim, total_score)
        if dim_max > 0:
            weighted += row.score / dim_max * dim.weight_percent
    return (weighted * total_score / _HUNDRED).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _rowcount(result: Any) -> int:
    return int(cast("CursorResult[Any]", result).rowcount or 0)
