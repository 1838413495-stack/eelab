"""experiments 模块依赖装配点。

路由通过 ``get_experiment_service`` 注入 service；跨模块调用只走对方 service 公共接口。
"""

from __future__ import annotations

from app.api.deps import AiGateway, DbSession
from app.modules.ai_review.task_service import TaskUnderstandingService
from app.modules.experiments.service import ExperimentService


def get_experiment_service(db: DbSession) -> ExperimentService:
    return ExperimentService(db)


def get_task_understanding_service(db: DbSession, gateway: AiGateway) -> TaskUnderstandingService:
    return TaskUnderstandingService(db, gateway=gateway)
