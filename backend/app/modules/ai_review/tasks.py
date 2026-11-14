"""ai_review 的 Celery 任务（issue #10）。

只有两个任务，职责刻意分开：

``ai_review.run_job``
    编排任务。把作业里"还没做完且还有重试预算"的行展开成行级任务，并把自己的任务 ID 记进
    ``celery_task_id``（排障时想知道"这批是谁投的"，吊销时也用它）。它不碰业务数据本身。
``ai_review.review_item``
    行级任务。领取一行 → 按 ``steps.PIPELINE`` 跑阶段 → 写行终局状态 → 回聚合作业进度。
    重试、限流、恢复的语义全在这一层。

**一次状态推进一个短事务**：阶段实现要跑多久我们说了不算，把行状态攒在它的事务里，
Worker 被杀就等于什么都没发生；分开写之后重启后能从库里读到"这行在跑、那次失败过"。

``self.retry`` 之前一定先把行退回 ``QUEUED``。顺序反了的话，重试投递落在别台 Worker 上时
那行还是 ``RUNNING``，领取条件把它挡在外面，这一份报告就永远算不完。
"""

from __future__ import annotations

import logging

from celery import Task

from app.core.ai_gateway import ModelGateway
from app.core.config import get_settings
from app.db.session import session_scope
from app.modules.ai_review import steps
from app.modules.ai_review.errors import FailureReason
from app.modules.ai_review.evidence_schemas import AnalyzeReportEvidenceRequest
from app.modules.ai_review.evidence_service import EvidenceAnalysisService
from app.modules.ai_review.models import JobItemStatus, JobStage
from app.modules.ai_review.service import (
    TASK_REVIEW_ITEM,
    TASK_RUN_JOB,
    AiReviewService,
    ClaimedItem,
    failure_reason,
)
from app.modules.ai_review.task_schemas import ParsedMaterialDocument
from app.modules.ai_review.task_service import TaskUnderstandingService
from app.worker import celery_app

logger = logging.getLogger("eelab.tasks.ai_review")

settings = get_settings()


def _backoff_s(attempts: int) -> int:
    """指数退避：第 1 次失败等 ``backoff``，之后每次翻倍，封顶 ``max_backoff``。

    用行上的 ``attempts`` 而不是 ``request.retries`` 算，因为重启动之后前者还在库里。
    """
    raw = settings.celery_retry_backoff_s * (2 ** max(attempts - 1, 0))
    return min(raw, settings.celery_retry_max_backoff_s)


@celery_app.task(name=TASK_RUN_JOB, bind=True)
def run_job(self: Task, job_id: int) -> dict[str, int]:
    """编排入口：登记自己在跑，并把待办行投递出去。"""
    with session_scope() as db:
        service = AiReviewService(db)
        service.mark_running(job_id=job_id, celery_task_id=self.request.id)
        pending = service.pending_items(job_id=job_id, max_attempts=settings.celery_max_retries)
    for item_id in pending:
        review_item.apply_async(args=[job_id, item_id])
    logger.info("评阅作业已展开", extra={"job_id": job_id, "dispatched": len(pending)})
    return {"dispatched": len(pending)}


@celery_app.task(
    name=TASK_REVIEW_ITEM,
    bind=True,
    rate_limit=settings.celery_review_rate_limit,
)
def review_item(self: Task, job_id: int, item_id: int) -> None:
    """跑完一份报告的评阅流水线，并把结果写回行与作业。"""
    claimed = _claim(job_id=job_id, item_id=item_id)
    if claimed is None:
        logger.info("行已做过、正被占用或预算用尽", extra={"item_id": item_id})
        return
    max_attempts = settings.celery_max_retries
    try:
        _run_pipeline(claimed)
    except steps.StepTransientError as exc:
        if claimed.attempts >= max_attempts:
            _finish(claimed, JobItemStatus.FAILED, FailureReason.RETRY_EXHAUSTED.value)
            logger.warning("重试预算用尽", extra={"item_id": item_id, "attempts": claimed.attempts})
            return
        _defer(claimed, failure_reason(exc, default=FailureReason.STEP_FAILED.value))
        raise self.retry(exc=exc, countdown=_backoff_s(claimed.attempts)) from exc
    except steps.StepPermanentError as exc:
        reason = failure_reason(exc, default=FailureReason.STEP_FAILED.value)
        _finish(claimed, JobItemStatus.FAILED, reason)
        logger.warning("评阅行永久失败", extra={"item_id": item_id, "reason": reason})
        return
    except Exception:
        # 未知异常先落终局、再原样上抛：堆栈要留在 Worker 日志里。上抛让消息重新投递，
        # 领取条件里的 ``attempts`` 已经加过，所以最多补跑到预算上限就会自然停。
        _finish(claimed, JobItemStatus.FAILED, FailureReason.STEP_FAILED.value)
        logger.exception("评阅行遇到未预期异常", extra={"item_id": item_id})
        raise
    _finish(claimed, JobItemStatus.SUCCEEDED, None)


def _claim(*, job_id: int, item_id: int) -> ClaimedItem | None:
    with session_scope() as db:
        return AiReviewService(db).claim_item(
            job_id=job_id, item_id=item_id, max_attempts=settings.celery_max_retries
        )


def _run_pipeline(claimed: ClaimedItem) -> None:
    """阶段实现在自己的会话里取数，因此上下文只带 ID。"""
    ctx = steps.StepContext(
        job_id=claimed.job_id,
        item_id=claimed.item_id,
        report_id=claimed.report_id,
        report_version=claimed.report_version,
        experiment_id=claimed.experiment_id,
        attempts=claimed.attempts,
    )
    steps.run_pipeline(ctx, _stage_sink(claimed.job_id))


def _stage_sink(job_id: int) -> steps.StageSink:
    def on_stage(stage: JobStage) -> None:
        with session_scope() as db:
            AiReviewService(db).set_stage(job_id=job_id, stage=stage)

    return on_stage


def _finish(claimed: ClaimedItem, status: JobItemStatus, error_code: str | None) -> None:
    with session_scope() as db:
        AiReviewService(db).finish_item(
            item_id=claimed.item_id, status=status, error_code=error_code
        )


def _defer(claimed: ClaimedItem, error_code: str) -> None:
    with session_scope() as db:
        AiReviewService(db).defer_item(item_id=claimed.item_id, error_code=error_code)


def execute_task_understanding_job(
    job_id: int,
    materials_payload: list[dict[str, object]],
    *,
    model: str | None = None,
    actor_user_id: int | None = None,
    gateway_factory: object | None = None,
) -> dict[str, object]:
    materials = [ParsedMaterialDocument.model_validate(item) for item in materials_payload]
    with session_scope() as session:
        if callable(gateway_factory):
            gateway = gateway_factory(session)
        else:
            gateway = ModelGateway(get_settings(), audit_session=session)
        service = TaskUnderstandingService(session, gateway=gateway)
        job = service.run_job(
            job_id,
            materials,
            model=model,
            actor_user_id=actor_user_id,
        )
        return job.model_dump(mode="json")


@celery_app.task(name="ai_review.run_task_understanding")
def run_task_understanding_task(
    job_id: int,
    materials_payload: list[dict[str, object]],
    model: str | None = None,
    actor_user_id: int | None = None,
) -> dict[str, object]:
    return execute_task_understanding_job(
        job_id,
        materials_payload,
        model=model,
        actor_user_id=actor_user_id,
    )


def execute_evidence_analysis_job(
    job_id: int,
    report_id: int,
    request_payload: dict[str, object],
    *,
    actor_user_id: int | None = None,
    gateway_factory: object | None = None,
) -> dict[str, object]:
    request = AnalyzeReportEvidenceRequest.model_validate(request_payload)
    with session_scope() as session:
        if callable(gateway_factory):
            gateway = gateway_factory(session)
        else:
            gateway = ModelGateway(get_settings(), audit_session=session)
        service = EvidenceAnalysisService(session, gateway=gateway)
        result = service.run_job(
            job_id,
            report_id,
            request,
            actor_user_id=actor_user_id,
        )
        return result.model_dump(mode="json")


@celery_app.task(name="ai_review.run_evidence_analysis")
def run_evidence_analysis_task(
    job_id: int,
    report_id: int,
    request_payload: dict[str, object],
    actor_user_id: int | None = None,
) -> dict[str, object]:
    return execute_evidence_analysis_job(
        job_id,
        report_id,
        request_payload,
        actor_user_id=actor_user_id,
    )
