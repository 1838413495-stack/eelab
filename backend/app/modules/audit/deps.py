"""审计模块依赖装配点。"""

from __future__ import annotations

from app.api.deps import DbSession
from app.modules.audit.service import OperationLogService


def get_audit_service(db: DbSession) -> OperationLogService:
    return OperationLogService(db)
