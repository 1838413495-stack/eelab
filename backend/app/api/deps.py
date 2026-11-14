"""跨模块通用依赖。

这一层是"业务模块可以依赖、但又不属于 core"的装配点：模块的路由从这里取会话与角色守卫，
因此鉴权矩阵的入口只有一处。``core.security`` 只负责判定，不碰数据库（分层规则禁止 core 引用
modules），真正的"令牌 → 身份"查询委派给 ``modules/auth`` 的 service。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.ai_gateway import ModelGateway
from app.core.security import CurrentUser, ensure_role, parse_bearer_token
from app.db.session import get_db

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> CurrentUser:
    """把 ``Authorization: Bearer`` 换成当次请求的可信身份。

    角色与可见范围每次都重新读库，所以改角色、停账号在下一个请求即刻生效。
    """
    # 延迟导入：``app.modules`` 的注册表会连带导入各模块路由，而路由又从这里取依赖，
    # 写在模块顶部会形成循环。
    from app.modules.auth.service import AuthService

    return AuthService(db).resolve(parse_bearer_token(authorization))


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


def require_roles(*roles: str) -> Callable[[CurrentUser], CurrentUser]:
    """路由级角色守卫：``dependencies=[Depends(require_roles(ROLE_ADMIN))]``。

    不在矩阵里一律 403 ``AUTH_FORBIDDEN``；判定本体在 ``core.security.ensure_role``，
    这样 service 层需要复检时用的是同一份逻辑。
    """

    def guard(user: CurrentUserDep) -> CurrentUser:
        return ensure_role(user, roles)

    return guard


def get_ai_gateway(request: Request, db: DbSession) -> ModelGateway:
    return ModelGateway(request.app.state.settings, audit_session=db)


AiGateway = Annotated[ModelGateway, Depends(get_ai_gateway)]
