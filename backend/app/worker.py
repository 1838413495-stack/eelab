"""Celery 应用最小引导。

启动命令：``celery -A app.worker:celery_app worker``。
队列划分、任务路由、重试与并发限流由 #10 定稿；本文件只保证 Worker 能加载应用包并
发现各模块的 ``tasks.py``。
"""

from __future__ import annotations

from celery import Celery

from app.core.config import get_settings
from app.modules import MODULES

settings = get_settings()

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
)
celery_app.autodiscover_tasks(
    [f"app.modules.{spec.name}" for spec in MODULES],
    related_name="tasks",
)
