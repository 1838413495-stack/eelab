"""users 模块路由表（issue #6 的账号管理与角色变更）。

路由与模块级鉴权依赖在此定义；只允许引用本模块 service 与 app.core/app.db 公共设施。

角色矩阵写在路由的 ``dependencies`` 上，让"谁能调这个接口"直接进 OpenAPI；
数据范围（能看哪些班、哪些人）由 service 判定。两者共同构成 #20 路由守卫与按钮级控制的依据。
批量导入 ``POST /users/import`` 归 #31。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUserDep, require_roles
from app.core.response import ApiResponse, PageData, PageParams, get_page_params, ok, page_of
from app.core.security import ROLE_ADMIN, CurrentUser
from app.modules.users.deps import get_user_service
from app.modules.users.schemas import (
    ChangeRoleRequest,
    CreateUserRequest,
    RoleChangeOut,
    UpdateUserRequest,
    UserOut,
)
from app.modules.users.service import UserService

router = APIRouter()

UserServiceDep = Annotated[UserService, Depends(get_user_service)]
AdminDep = Annotated[CurrentUser, Depends(require_roles(ROLE_ADMIN))]


@router.get("", response_model=ApiResponse[PageData[UserOut]])
def list_users(
    service: UserServiceDep,
    actor: CurrentUserDep,
    role: Annotated[str | None, Query(description="STUDENT / TEACHER / ADMIN")] = None,
    class_id: Annotated[int | None, Query(description="限定教学班，越出可见范围返回 403")] = None,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[UserOut]]:
    """管理员看全部，教师看自己班级成员，学生调用直接 403（学生用 ``GET /auth/me``）。"""
    rows, total = service.list_page(actor=actor, role=role, class_id=class_id, page=page)
    return page_of([UserOut.model_validate(row) for row in rows], total, page)


@router.post("", response_model=ApiResponse[UserOut], status_code=201)
def create_user(
    payload: CreateUserRequest,
    service: UserServiceDep,
    admin: AdminDep,
) -> ApiResponse[UserOut]:
    row = service.create(
        actor=admin,
        name=payload.name,
        role=payload.role,
        password=payload.password,
        student_no=payload.student_no,
        email=payload.email,
        phone=payload.phone,
    )
    return ok(UserOut.model_validate(row))


@router.get("/{user_id}", response_model=ApiResponse[UserOut])
def read_user(
    user_id: int,
    service: UserServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[UserOut]:
    return ok(UserOut.model_validate(service.get_visible(actor=actor, user_id=user_id)))


@router.patch("/{user_id}", response_model=ApiResponse[UserOut])
def update_user(
    user_id: int,
    payload: UpdateUserRequest,
    service: UserServiceDep,
    admin: AdminDep,
) -> ApiResponse[UserOut]:
    row = service.update_profile(
        actor=admin,
        user_id=user_id,
        values=payload.model_dump(exclude_unset=True),
    )
    return ok(UserOut.model_validate(row))


@router.patch("/{user_id}/role", response_model=ApiResponse[RoleChangeOut])
def change_user_role(
    user_id: int,
    payload: ChangeRoleRequest,
    service: UserServiceDep,
    admin: AdminDep,
) -> ApiResponse[RoleChangeOut]:
    """角色变更即刻对所有存量会话生效：权限每次请求重新解析，不需要"刷新令牌"。"""
    change = service.change_role(
        actor=admin,
        user_id=user_id,
        to_role=payload.role,
        reason=payload.reason,
    )
    return ok(
        RoleChangeOut(
            id=change.id,
            user_id=change.user_id,
            from_role=change.from_role.value if change.from_role else None,
            to_role=change.to_role.value,
            operator_id=change.operator_id,
            reason=change.reason,
            created_at=change.created_at,
        )
    )
