"""ai_review 模块业务入口：任务受理、进度汇总与失败恢复（issue #10）。

事务提交与回滚在本层控制，路由层不直接操作会话；队列侧的每次状态推进都是**独立短事务**，
因为阶段实现（#11–#13）要跑多久我们无法预期，把状态写回攒在它的事务里等于一次崩溃全丢。

四个决定值得先知道：

- **行状态是唯一真相**。``ai_review_job_items.status`` 决定一份报告算没算过；
  ``ai_review_jobs`` 的计数与百分比全部由行状态聚合而来，任何进程重启后都能从库里重算，
  不依赖内存状态，也不依赖 broker。
- **领取是条件更新，不是读改写**。``claim_item`` 用一条带状态与次数条件的 ``UPDATE`` 表达
  "只有还没做完的行才归我"，``acks_late`` 造成的重复投递撞不上 ``SUCCEEDED`` 的行。
- **进度不写 broker**。Redis 只当队列用，进度查的是 MySQL；result backend 不可用不影响
  受理、进度与恢复。
- **Core 批量更新要显式带 ``updated_at``**（``app/db/base.py`` 已注明 ORM onupdate 只管
  单元工作），否则 SSE 的变更检测会看到一双不动的时间戳。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult, Result
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import VALIDATION_STATUS, AppError, ErrorCode
from app.core.security import CurrentUser, forbidden
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.ai_review.errors import (
    idempotency_conflict,
    job_not_found,
    not_resumable,
    reports_not_found,
)
from app.modules.ai_review.models import (
    AiReviewJob,
    AiReviewJobItem,
    JobItemStatus,
    JobStage,
    JobStatus,
    RubricVersion,
)
from app.modules.ai_review.schemas import ReviewJobOut
from app.modules.reports.service import ReportService
from app.modules.teaching.service import TeachingService

#: 投递给 Worker 的任务名，与 ``app.worker.TASK_QUEUES`` 的路由键必须逐字一致。
TASK_RUN_JOB = "ai_review.run_job"
TASK_REVIEW_ITEM = "ai_review.review_item"

#: 可以领取的行状态。``FAILED`` 在重试预算内可再领；``RUNNING`` 要等恢复入口判定陈旧。
_CLAIMABLE = (JobItemStatus.QUEUED, JobItemStatus.FAILED)

#: 还没做完的行状态，用于判断任务是否仍在推进。
_PENDING = (JobItemStatus.QUEUED, JobItemStatus.RUNNING)


def _rowcount(result: Result[Any]) -> int:
    """Core 批量更新的影响行数。

    ``Session.execute`` 的返回类型是 ``Result``，只有 DML 才真的是带 ``rowcount`` 的
    ``CursorResult``；类型收窄在这里做一次，三个领取入口不必各写一个 cast。
    """
    return int(cast("CursorResult[Any]", result).rowcount or 0)


@dataclass(frozen=True, slots=True)
class ClaimedItem:
    """领取成功时交给阶段实现的最小上下文。"""

    job_id: int
    item_id: int
    report_id: int
    report_version: int
    experiment_id: int
    attempts: int


@dataclass(frozen=True, slots=True)
class ResumeOutcome:
    """恢复入口的判断结果：重放了哪些行、其余为什么不动。"""

    job_id: int
    replayed: tuple[int, ...]
    skipped_succeeded: int
    skipped_in_flight: int
    skipped_exhausted: int
    status: str


class AiReviewService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------ 受理

    def submit(
        self,
        *,
        actor: CurrentUser,
        report_ids: Sequence[int],
        rubric_version_id: int | None = None,
        idempotency_key: str | None = None,
    ) -> AiReviewJob:
        """受理一批报告的评阅，返回已排队的任务行。

        整体接受或整体拒绝：只要有一份报告不存在或越出可见范围就不建任务，否则调用方拿到
        一个"部分成功"的作业，进度条会显示一个谁也解释不了的总数。
        """
        wanted = list(dict.fromkeys(report_ids))
        reports = ReportService(self.db).reviewable(wanted)
        found = {row.report_id for row in reports}
        missing = [report_id for report_id in wanted if report_id not in found]
        if missing:
            raise reports_not_found(missing)

        self._assert_scope(actor, reports)
        experiments = {row.experiment_id for row in reports}
        if len(experiments) > 1:
            raise AppError(
                ErrorCode.VALIDATION_ERROR.value,
                "一次批量评阅只能针对同一个实验任务",
                status_code=VALIDATION_STATUS,
                details={"experiment_ids": sorted(experiments)},
            )
        if rubric_version_id is not None and self.db.get(RubricVersion, rubric_version_id) is None:
            raise AppError(
                ErrorCode.NOT_FOUND.value,
                "量规版本不存在",
                status_code=404,
                details={"id": rubric_version_id},
            )

        replay = self._replay_if_exists(idempotency_key, actor=actor)
        if replay is not None:
            return replay

        job = self._insert_job(
            actor=actor,
            experiment_id=experiments.pop(),
            rubric_version_id=rubric_version_id,
            idempotency_key=idempotency_key,
            reports=reports,
        )
        self._send(TASK_RUN_JOB, job.id)
        return job

    def _assert_scope(self, actor: CurrentUser, reports: Sequence[Any]) -> None:
        if actor.is_admin:
            return
        visible = set(TeachingService(self.db).member_ids_in_classes(actor.class_ids))
        hidden = sorted(row.report_id for row in reports if row.student_id not in visible)
        if hidden:
            raise forbidden({"report_ids": hidden})

    def _replay_if_exists(
        self, idempotency_key: str | None, *, actor: CurrentUser
    ) -> AiReviewJob | None:
        """同一个人用同一个键重复提交，拿回原来那个任务，不再排第二遍队。"""
        if not idempotency_key:
            return None
        existing = self._by_idempotency_key(idempotency_key)
        if existing is None:
            return None
        if existing.requested_by != actor.user_id:
            raise idempotency_conflict(idempotency_key)
        return existing

    def _by_idempotency_key(self, key: str) -> AiReviewJob | None:
        return self.db.scalar(select(AiReviewJob).where(AiReviewJob.idempotency_key == key))

    def _insert_job(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        rubric_version_id: int | None,
        idempotency_key: str | None,
        reports: Sequence[Any],
    ) -> AiReviewJob:
        job = AiReviewJob(
            experiment_id=experiment_id,
            rubric_version_id=rubric_version_id,
            requested_by=actor.user_id,
            status=JobStatus.QUEUED,
            stage=JobStage.QUEUED,
            progress=0,
            total=len(reports),
            idempotency_key=idempotency_key,
        )
        self.db.add(job)
        try:
            self.db.flush()
        except IntegrityError:
            # 并发提交同一个幂等键：唯一索引挡住后到的那一个，先到者就是正确结果。
            self.db.rollback()
            if idempotency_key is None:
                raise
            existing = self._by_idempotency_key(idempotency_key)
            if existing is None:
                raise
            return existing
        for row in reports:
            self.db.add(
                AiReviewJobItem(
                    job_id=job.id,
                    report_id=row.report_id,
                    report_version=row.version,
                    status=JobItemStatus.QUEUED,
                )
            )
        record_operation(
            self.db,
            action="ai_review.job_submit",
            target_type="ai_review_job",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=job.id,
            detail={
                "experiment_id": experiment_id,
                "total": job.total,
                "rubric_version_id": rubric_version_id,
                "idempotency_key": idempotency_key,
            },
        )
        self.db.commit()
        return job

    # ------------------------------------------------------------------ 查询

    def get_visible(self, *, actor: CurrentUser, job_id: int) -> AiReviewJob:
        """任务可见性：管理员或发起人。

        刻意不下到课程/班级维度——一个批量任务里可能混着几个班的学生，按课程放开等于让同课
        教师互相看得到对方的评阅口径。真需要协作时应该加"共享给教研组"的显式动作。
        """
        job = self.db.get(AiReviewJob, job_id)
        if job is None:
            raise job_not_found(job_id)
        if not actor.is_admin and job.requested_by != actor.user_id:
            raise forbidden({"job_id": job_id})
        return job

    # ------------------------------------------------------------------ 队列侧

    def mark_running(self, *, job_id: int, celery_task_id: str | None) -> None:
        """编排任务开跑时盖一次时间戳，并把任务 ID 记下来供排障与吊销。"""
        values: dict[str, Any] = {
            "status": JobStatus.RUNNING,
            "stage": JobStage.MATERIAL_PARSE,
            "started_at": utc_now(),
            "updated_at": utc_now(),
        }
        if celery_task_id:
            values["celery_task_id"] = celery_task_id
        self.db.execute(
            update(AiReviewJob)
            .where(AiReviewJob.id == job_id, AiReviewJob.status == JobStatus.QUEUED)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        self.db.commit()

    def claim_item(self, *, job_id: int, item_id: int, max_attempts: int) -> ClaimedItem | None:
        """原子领取一行；领不到说明它已完成、正被别人占着，或重试预算用尽。"""
        rowcount = _rowcount(
            self.db.execute(
                update(AiReviewJobItem)
                .where(
                    AiReviewJobItem.id == item_id,
                    AiReviewJobItem.job_id == job_id,
                    AiReviewJobItem.status.in_(_CLAIMABLE),
                    AiReviewJobItem.attempts < max_attempts,
                )
                .values(
                    status=JobItemStatus.RUNNING,
                    attempts=AiReviewJobItem.attempts + 1,
                    started_at=utc_now(),
                    error_code=None,
                )
                .execution_options(synchronize_session=False)
            )
        )
        self.db.commit()
        if not rowcount:
            return None
        row = self.db.execute(
            select(
                AiReviewJobItem.id,
                AiReviewJobItem.report_id,
                AiReviewJobItem.report_version,
                AiReviewJobItem.attempts,
                AiReviewJob.experiment_id,
            )
            .join(AiReviewJob, AiReviewJob.id == AiReviewJobItem.job_id)
            .where(AiReviewJobItem.id == item_id)
        ).first()
        if row is None:
            return None
        return ClaimedItem(
            job_id=job_id,
            item_id=row.id,
            report_id=row.report_id,
            report_version=row.report_version,
            experiment_id=row.experiment_id,
            attempts=row.attempts,
        )

    def set_stage(self, *, job_id: int, stage: JobStage) -> None:
        """只在阶段真的变化时写一次，免得几百行并发把同一行钉在锁上排队。"""
        self.db.execute(
            update(AiReviewJob)
            .where(AiReviewJob.id == job_id, AiReviewJob.stage != stage)
            .values(stage=stage, updated_at=utc_now())
            .execution_options(synchronize_session=False)
        )
        self.db.commit()

    def pending_items(self, *, job_id: int, max_attempts: int) -> list[int]:
        """编排任务用：还没做完、且还有重试预算的行。"""
        return list(
            self.db.scalars(
                select(AiReviewJobItem.id)
                .where(
                    AiReviewJobItem.job_id == job_id,
                    AiReviewJobItem.status.in_(_CLAIMABLE),
                    AiReviewJobItem.attempts < max_attempts,
                )
                .order_by(AiReviewJobItem.id)
            ).all()
        )

    def finish_item(
        self,
        *,
        item_id: int,
        status: JobItemStatus,
        error_code: str | None = None,
        result_id: int | None = None,
    ) -> int | None:
        """落行终局状态并回聚合，返回所属任务 ID；行已被删除时返回 ``None``。"""
        values: dict[str, Any] = {
            "status": status,
            "error_code": error_code,
            "finished_at": utc_now(),
        }
        if result_id is not None:
            values["result_id"] = result_id
        row = _rowcount(
            self.db.execute(
                update(AiReviewJobItem)
                .where(AiReviewJobItem.id == item_id)
                .values(**values)
                .execution_options(synchronize_session=False)
            )
        )
        job_id = self.db.scalar(select(AiReviewJobItem.job_id).where(AiReviewJobItem.id == item_id))
        self.db.commit()
        if not row or job_id is None:
            return None
        self.refresh_job(job_id=job_id)
        return job_id

    def defer_item(self, *, item_id: int, error_code: str) -> int | None:
        """本轮失败但还有重试预算：退回 ``QUEUED``，``attempts`` 已在领取时加过。"""
        row = _rowcount(
            self.db.execute(
                update(AiReviewJobItem)
                .where(AiReviewJobItem.id == item_id)
                .values(status=JobItemStatus.QUEUED, error_code=error_code, started_at=None)
                .execution_options(synchronize_session=False)
            )
        )
        job_id = self.db.scalar(select(AiReviewJobItem.job_id).where(AiReviewJobItem.id == item_id))
        self.db.commit()
        if not row or job_id is None:
            return None
        self.refresh_job(job_id=job_id)
        return job_id

    def attach_result(self, *, item_id: int, result_id: int) -> None:
        """把这一行算出来的结果行钉在 ``result_id`` 上。

        单独一个入口是因为阶段实现只拿到 ID：#13 写完 ``ai_results`` 之后用自己的会话调它，
        不必把 ORM 对象穿越事务边界传给队列。
        """
        self.db.execute(
            update(AiReviewJobItem)
            .where(AiReviewJobItem.id == item_id)
            .values(result_id=result_id)
            .execution_options(synchronize_session=False)
        )
        self.db.commit()

    def refresh_job(self, *, job_id: int) -> AiReviewJob | None:
        """由行状态重算计数、百分比与状态；可重复调用，结果只取决于行状态。

        并发完成时以最后提交者为准，所以百分比可能短暂回跳一格——下一次行完成就重新算对了，
        而终局状态只在"没有待办行"时才写，不会出现两个 Worker 各写一个终局。
        """
        counts = dict(
            self.db.execute(
                select(AiReviewJobItem.status, func.count())
                .where(AiReviewJobItem.job_id == job_id)
                .group_by(AiReviewJobItem.status)
            ).all()
        )
        succeeded = counts.get(JobItemStatus.SUCCEEDED, 0)
        failed = counts.get(JobItemStatus.FAILED, 0)
        skipped = counts.get(JobItemStatus.SKIPPED, 0)
        pending = sum(counts.get(state, 0) for state in _PENDING)
        total = sum(counts.values())
        done = succeeded + failed + skipped

        job = self.db.get(AiReviewJob, job_id)
        if job is None:
            return None
        job.total = total
        job.succeeded = succeeded
        job.failed = failed
        # 整数百分比向下取整：进度条宁可少报，也不要在还没算完时先报 100。
        job.progress = 100 if total == done else (0 if total == 0 else done * 100 // total)
        if pending:
            if job.status == JobStatus.QUEUED:
                job.status = JobStatus.RUNNING
        else:
            self._finalize(job, succeeded=succeeded, failed=failed, skipped=skipped)
        self.db.commit()
        return job

    def _finalize(self, job: AiReviewJob, *, succeeded: int, failed: int, skipped: int) -> None:
        if failed == 0:
            job.status = JobStatus.COMPLETED
            job.stage = JobStage.COMPLETED
            job.error_code = None
        else:
            job.error_code = self._first_failure_reason(job.id)
            if succeeded + skipped == 0:
                job.status = JobStatus.FAILED
                job.stage = JobStage.FAILED
            else:
                # 部分失败算"流水线走完了"：阶段停在 COMPLETED，失败明细看行状态。
                job.status = JobStatus.PARTIAL_FAILED
                job.stage = JobStage.COMPLETED
        job.finished_at = utc_now()

    def _first_failure_reason(self, job_id: int) -> str | None:
        return self.db.scalar(
            select(AiReviewJobItem.error_code)
            .where(
                AiReviewJobItem.job_id == job_id,
                AiReviewJobItem.status == JobItemStatus.FAILED,
                AiReviewJobItem.error_code.is_not(None),
            )
            .order_by(AiReviewJobItem.id)
            .limit(1)
        )

    # ------------------------------------------------------------------ 恢复

    def resume(
        self,
        *,
        actor: CurrentUser,
        job_id: int,
        max_attempts: int,
        stale_after_s: int,
    ) -> ResumeOutcome:
        """把中断的作业重新推起来，只重放确实没人管了的行。

        ``RUNNING`` 且 ``started_at`` 还在窗口内的行**不动**：恢复入口没法区分它是真在跑还是
        刚被杀，宁可让调用方过一会儿再点一次，也不把正在算的行重排一遍——那会让同一份报告被
        评阅两次，成本翻倍且两份结果互相覆盖。
        """
        job = self.get_visible(actor=actor, job_id=job_id)
        if job.status == JobStatus.CANCELLED:
            raise not_resumable(job_id, str(job.status))

        cutoff = utc_now() - timedelta(seconds=stale_after_s)
        stale = self._reset_stale_rows(job_id=job.id, cutoff=cutoff)
        self.db.commit()

        replayed = self.pending_items(job_id=job.id, max_attempts=max_attempts)
        skipped_in_flight = self._count(JobItemStatus.RUNNING, job.id)
        skipped_succeeded = self._count(JobItemStatus.SUCCEEDED, job.id) + self._count(
            JobItemStatus.SKIPPED, job.id
        )
        skipped_exhausted = self.db.scalar(
            select(func.count())
            .select_from(AiReviewJobItem)
            .where(
                AiReviewJobItem.job_id == job.id,
                AiReviewJobItem.status == JobItemStatus.FAILED,
                AiReviewJobItem.attempts >= max_attempts,
            )
        )
        if not replayed:
            raise not_resumable(job_id, str(job.status))

        for item_id in replayed:
            self._send(TASK_REVIEW_ITEM, job.id, item_id)
        self.refresh_job(job_id=job.id)
        refreshed = self.db.get(AiReviewJob, job.id)
        if refreshed is None:
            raise job_not_found(job_id)
        record_operation(
            self.db,
            action="ai_review.job_resume",
            target_type="ai_review_job",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=job.id,
            detail={
                "replayed": len(replayed),
                "stale_rows": len(stale),
                "stale_after_s": stale_after_s,
                "previous_status": job.status.value,
            },
        )
        self.db.commit()
        return ResumeOutcome(
            job_id=job.id,
            replayed=tuple(replayed),
            skipped_succeeded=skipped_succeeded,
            skipped_in_flight=skipped_in_flight,
            skipped_exhausted=int(skipped_exhausted or 0),
            status=refreshed.status.value,
        )

    def _reset_stale_rows(self, *, job_id: int, cutoff: datetime) -> list[int]:
        """陈旧 ``RUNNING`` → ``QUEUED``，交给下一轮领取。"""
        stale = list(
            self.db.scalars(
                select(AiReviewJobItem.id)
                .where(
                    AiReviewJobItem.job_id == job_id,
                    AiReviewJobItem.status == JobItemStatus.RUNNING,
                    AiReviewJobItem.started_at.is_not(None),
                    AiReviewJobItem.started_at < cutoff,
                )
                .order_by(AiReviewJobItem.id)
            ).all()
        )
        if stale:
            self.db.execute(
                update(AiReviewJobItem)
                .where(AiReviewJobItem.id.in_(stale))
                .values(status=JobItemStatus.QUEUED, started_at=None, error_code=None)
                .execution_options(synchronize_session=False)
            )
        return stale

    def _count(self, status: JobItemStatus, job_id: int) -> int:
        return int(
            self.db.scalar(
                select(func.count())
                .select_from(AiReviewJobItem)
                .where(AiReviewJobItem.job_id == job_id, AiReviewJobItem.status == status)
            )
            or 0
        )

    # ------------------------------------------------------------------ 投递与快照

    def _send(self, task_name: str, *args: Any) -> None:
        """投递任务。

        延迟导入：``app.worker`` 会加载模块注册表，写在文件顶部会与本模块形成循环导入。
        """
        from app.worker import celery_app

        celery_app.send_task(task_name, args=list(args))

    def snapshot(self, *, job_id: int) -> ReviewJobOut | None:
        """状态查询与 SSE 共用的快照；行不存在返回 ``None``，由流自己收尾。

        返回契约模型而不是裸字典，是为了让"REST 里的任务状态"与"SSE 每帧的 data"永远同源：
        加字段只会有一次改动点，前端两处看到的形状一致。
        """
        row = self.db.get(AiReviewJob, job_id)
        return None if row is None else ReviewJobOut.model_validate(row)


def failure_reason(exc: BaseException, *, default: str) -> str:
    """把阶段实现的异常收敛成一个入库码，未知异常不许带原文进库。

    ``error_code`` 列只有 64 字符，而供应商的报错动辄上千字：留码、丢文，文案在日志里查。
    """
    reason = getattr(exc, "reason", None)
    if isinstance(reason, str) and reason:
        return reason[:64]
    return default
