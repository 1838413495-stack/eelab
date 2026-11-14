"""reports 的 Celery 任务（issue #9 的解析入口）。

只有一个任务：

``reports.process_submission``
    解析一次提交。领取（``SUBMITTED → PARSING``）→ 跑登记的解析器 → 落终局或退回待解析。
    任务参数只有 ``report_id``：要解析哪一版写在行上的 ``submitted_version`` 里，
    把版本号塞进消息等于造出第二个真相，队列积压时它会先过期。

**一次状态推进一个短事务**，与 #10 同理：解析器跑多久我们说了不算，把状态攒在它的事务里，
Worker 被杀就等于什么都没发生；分开写之后重启后能读到"这份在解析、上次为什么没成"。

三类结果分别走三条路，判据全在 service 的状态推进里，本模块只负责投递与退避：

- 暂时失败且预算未用完 → 行退回 ``SUBMITTED``，然后 ``self.retry``。顺序不能反：先重投再改状态，
  重投落在别的 Worker 上时那行还是 ``PARSING``，领取条件把它挡在外面，这份报告就永远解析不完。
- 永久失败（含 #11 未接入时的"没有解析器"）→ 停在 ``AWAITING_REVIEW`` 并带一条 OPEN 异常。
  未预期异常也归到这里，堆栈用 ``logger.exception`` 留在 Worker 日志里，不再重投：重投只会
  撞在领取条件上空转，而异常队列让这份报告看得见，教师按"重新解析"就能重跑。
- 解析期间被教师退回 → 结果作废（``skipped``），报告停在退回态，不覆盖人工判断。
"""

from __future__ import annotations

import logging

from celery import Task

from app.core.config import get_settings
from app.db.session import session_scope
from app.modules.reports import parsing
from app.modules.reports.errors import ParseFailure
from app.modules.reports.parsing import ParseContext, ParseOutcome
from app.modules.reports.service import TASK_PROCESS_SUBMISSION, ParseClaim, ReportService
from app.worker import celery_app

logger = logging.getLogger("eelab.tasks.reports")

settings = get_settings()


def _backoff_s(attempts: int) -> int:
    """指数退避：第 1 次失败等 ``backoff``，之后每次翻倍，封顶 ``max_backoff``。

    用行上的 ``parse_attempts`` 而不是 ``request.retries`` 算，因为重启动之后前者还在库里。
    """
    raw = settings.celery_retry_backoff_s * (2 ** max(attempts - 1, 0))
    return min(raw, settings.celery_retry_max_backoff_s)


@celery_app.task(name=TASK_PROCESS_SUBMISSION, bind=True)
def process_submission(self: Task, report_id: int) -> str:
    """解析一份新提交，返回处理类别给 Worker 日志与 ``celery bash`` 排障用。"""
    max_attempts = settings.celery_max_retries
    claim = _claim(report_id, max_attempts)
    if claim is None:
        logger.info("无需解析、正被占用或预算用尽", extra={"report_id": report_id})
        return "skipped"

    try:
        outcome = _parse(claim)
    except Exception as exc:
        logger.exception("解析器抛出未预期异常", extra={"report_id": report_id})
        outcome = ParseOutcome.failed(ParseFailure.STEP_FAILED, f"解析器未预期异常：{exc}")

    result = _complete(claim, outcome, max_attempts)
    logger.info(
        "提交解析结束",
        extra={
            "report_id": report_id,
            "version": claim.version,
            "outcome": result,
            "failure": outcome.failure,
        },
    )
    if result == "deferred":
        raise self.retry(countdown=_backoff_s(claim.attempts))
    return result


def _claim(report_id: int, max_attempts: int) -> ParseClaim | None:
    with session_scope() as db:
        return ReportService(db).claim_parse(report_id=report_id, max_attempts=max_attempts)


def _parse(claim: ParseClaim) -> ParseOutcome:
    """章节定义在自己的会话里读，解析器在会话之外跑。

    #11 的文件解析要访问对象存储，耗时以秒计：把这段留在事务里，连接池会在高峰期被 Worker 占满。
    """
    with session_scope() as db:
        sections = ReportService(db).sections_of(claim.template_id)
    ctx = ParseContext(
        report_id=claim.report_id,
        version=claim.version,
        source=claim.source,
        content=claim.content,
        file_id=claim.file_id,
        sections=sections,
    )
    return parsing.parse(ctx)


def _complete(claim: ParseClaim, outcome: ParseOutcome, max_attempts: int) -> str:
    with session_scope() as db:
        return ReportService(db).complete_parse(
            claim=claim, outcome=outcome, max_attempts=max_attempts
        )
