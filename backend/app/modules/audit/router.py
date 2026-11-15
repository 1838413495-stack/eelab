"""审计模块路由表（issue #31）。

只读、仅管理员：操作记录是跨账号的审计视图，教师与学生的可见范围没有意义。
筛选条件落到 SQL，``total`` 与分页结果使用同一组 WHERE。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import require_roles
from app.core.response import ApiResponse, PageData, PageParams, get_page_params, page_of
from app.core.security import ROLE_ADMIN, CurrentUser
from app.modules.audit.deps import get_audit_service
from app.modules.audit.schemas import OperationLogOut
from app.modules.audit.service import OperationLogService

router = APIRouter()

AuditServiceDep = Annotated[OperationLogService, Depends(get_audit_service)]
AdminDep = Annotated[CurrentUser, Depends(require_roles(ROLE_ADMIN))]


@router.get("", response_model=ApiResponse[PageData[OperationLogOut]])
def list_operation_logs(
    service: AuditServiceDep,
    admin: AdminDep,
    actor_user_id: Annotated[int | None, Query(gt=0, description="按操作人筛选")] = None,
    action: Annotated[str | None, Query(max_length=64, description="如 user.role_change")] = None,
    target_type: Annotated[str | None, Query(max_length=32, description="如 user / class")] = None,
    target_id: Annotated[int | None, Query(gt=0, description="按对象 ID 筛选")] = None,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[OperationLogOut]]:
    items, total = service.list_page(
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        page=page,
    )
    return page_of(
        [
            OperationLogOut(
                id=item.row.id,
                actor_user_id=item.row.actor_user_id,
                actor_name=item.actor_name,
                actor_role=item.row.actor_role,
                action=item.row.action,
                target_type=item.row.target_type,
                target_id=item.row.target_id,
                request_id=item.row.request_id,
                detail=item.row.detail,
                created_at=item.row.created_at,
            )
            for item in items
        ],
        total,
        page,
    )
