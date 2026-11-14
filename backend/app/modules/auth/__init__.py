"""认证与会话模块（issue #6）。

``public=True``：本模块自己决定哪些端点免鉴权（只有 ``POST /auth/login``），
其余端点在路由上声明 ``CurrentUserDep``，因此不参与全局鉴权依赖的批量挂载。
"""

from __future__ import annotations

from app.modules.auth.router import router
from app.modules.registry import ModuleSpec

MODULE = ModuleSpec(
    name="auth",
    prefix="/auth",
    router=router,
    description="登录会话、当前身份与可见范围（#6）",
    public=True,
)
