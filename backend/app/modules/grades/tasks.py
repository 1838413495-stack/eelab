"""grades 的 Celery 任务（issue #17）。

``grades.export_grades``
    成绩导出的行级任务。领取、渲染、落对象存储、状态回写全在
    ``GradeService.run_export`` 里——这里只做 Worker 侧的会话与配置装配，
    和 #10 的 ``review_item`` 保持同一种薄度：任务体可以反复投，状态推进靠条件更新兜底。
"""

from __future__ import annotations

import logging

from app.core.config import get_settings
from app.db.session import session_scope
from app.modules.grades.service import TASK_EXPORT, GradeService
from app.worker import celery_app

logger = logging.getLogger("eelab.tasks.grades")

settings = get_settings()


@celery_app.task(name=TASK_EXPORT)
def run_grade_export(export_id: int) -> dict[str, str]:
    with session_scope() as db:
        result = GradeService(db).run_export(
            export_id=export_id,
            max_attempts=settings.celery_max_retries + 1,
            stale_after_s=settings.celery_item_stale_after_s,
        )
    logger.info("成绩导出任务结束", extra={"export_id": export_id, "status": result["status"]})
    return result
