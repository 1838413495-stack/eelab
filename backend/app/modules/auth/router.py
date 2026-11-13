"""auth 模块路由表（issue #6）。

路由与模块级鉴权依赖在此定义；只允许引用本模块 service 与 app.core/app.db 公共设施。

本模块在注册表里标记 ``public=True``：``POST /auth/login`` 必须能在没有会话时被调用，
因此它不套全局鉴权，改由 ``logout`` / ``me`` 各自声明 ``CurrentUserDep``。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, status

from app.api.deps import CurrentUserDep
from app.core.response import ApiResponse, ok
from app.core.security import parse_bearer_token
from app.modules.auth.deps import get_auth_service
from app.modules.auth.schemas import Identity, LoginData, LoginRequest
from app.modules.auth.service import AuthService

router = APIRouter()

AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


@router.post("/login", response_model=ApiResponse[LoginData])
def login(payload: LoginRequest, service: AuthServiceDep) -> ApiResponse[LoginData]:
    issued = service.login(payload.login, payload.password)
    return ok(
        LoginData(
            token=issued.token,
            expires_at=issued.expires_at,
            user=Identity.of(issued.user),
        ),
        message="登录成功",
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    service: AuthServiceDep,
    actor: CurrentUserDep,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """吊销当前会话；``actor`` 只用于保证这是一个已认证的请求。"""
    service.logout(parse_bearer_token(authorization))


@router.get("/me", response_model=ApiResponse[Identity])
def read_me(actor: CurrentUserDep) -> ApiResponse[Identity]:
    return ok(Identity.of(actor))
