"""Celery 应用与队列拓扑（issue #10）。

启动命令：``celery -A app.worker:celery_app worker -Q default,review -O fair``，生产编排里由
compose 的 ``worker`` 服务承担。队列名同时写死在这张表和 compose 里——"投进了没人消费的队列"
是静默卡死，新增队列必须两处一起改。

两个队列按"卡在哪种资源上"划分，不按业务模块划分：

``default``
    编排与收尾：把一个批次展开成行级任务、汇总计数。它按批执行、不碰模型，所以允许几个批次
    同时开跑。
``review``
    单份报告的评阅流水线——瓶颈是模型供应商配额，也是一个批次里最贵的东西。
    ``CELERY_REVIEW_RATE_LIMIT`` 只在这条队列上生效，且必须配 ``-O fair`` 调度器，否则
    Celery 会静默忽略每任务限速。

``acks_late`` + ``prefetch_multiplier=1`` 是"批量任务中断后可恢复"的前提：任务只在真正做完
之后才确认，worker 被杀时它手里只有那一个在跑的任务，重投的就是中断的那一份。代价是同一份
报告可能被执行两次，所以行级状态推进全部走 ``ai_review_job_items`` 的条件更新，重复投递撞不上
``SUCCEEDED`` 的行。

进度不依赖 result backend：``ai_review_jobs`` 的行是唯一真相，backend 不可用只影响
``AsyncResult`` 查询，不影响进度与恢复。
"""

from __future__ import annotations

from celery import Celery

from app.core.config import get_settings
from app.modules import MODULES
from app.modules.ai_review.service import TASK_REVIEW_ITEM, TASK_RUN_JOB
from app.modules.grades.service import TASK_EXPORT
from app.modules.reports.service import TASK_PROCESS_SUBMISSION

settings = get_settings()

QUEUE_DEFAULT = "default"
QUEUE_REVIEW = "review"

#: 任务名 → 队列。键直接用 service 里的常量，路由表才不会随文件移动而静默失效。
TASK_QUEUES: dict[str, str] = {
    TASK_RUN_JOB: QUEUE_DEFAULT,
    TASK_REVIEW_ITEM: QUEUE_REVIEW,
    # #9 自带的解析只做正文结构校验，毫秒级，不值得为它单开队列。#11 把文件版面还原接进来之后
    # 若变成秒级到分钟级，就在这里换新队列，并同步改 compose 的 ``-Q`` 与 ``CONSUMED_QUEUES``。
    TASK_PROCESS_SUBMISSION: QUEUE_DEFAULT,
    # #17 成绩导出：瓶颈是把行渲染成文件并写一次桶，CPU/IO 而非模型配额，搭 default 队列，
    # 不开新队列也就不用动 compose 的 -Q（路由改动只在这张表和 compose 两处同步）。
    TASK_EXPORT: QUEUE_DEFAULT,
}

#: compose / 命令行 ``-Q`` 应当消费的队列，与 ``TASK_QUEUES`` 的取值同源。
CONSUMED_QUEUES: tuple[str, ...] = (QUEUE_DEFAULT, QUEUE_REVIEW)

celery_app = Celery(
    "eelab",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["application/json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_default_queue=QUEUE_DEFAULT,
    task_routes=TASK_QUEUES,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # 结果只留给排障（``celery bash`` / AsyncResult），一小时后过期；进度不查它。
    result_expires=3600,
)
celery_app.autodiscover_tasks(
    [f"app.modules.{spec.name}" for spec in MODULES],
    related_name="tasks",
)
