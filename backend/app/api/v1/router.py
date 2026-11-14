"""v1 路由聚合：把注册表里的模块挂到统一前缀下。

这里是全局鉴权的唯一入口（#6）：除注册表显式标记 ``public`` 的模块外，每个模块的
``dependencies`` 前面都会追加 ``get_current_user``。因此业务模块新增路由时不需要
再记"要加鉴权"，忘了加也不会漏——只有 #6 的登录接口需要免会话访问。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.api.v1.meta import router as meta_router
from app.modules import MODULES


def build_api_router() -> APIRouter:
    router = APIRouter()
    router.include_router(meta_router)
    for spec in MODULES:
        dependencies = list(spec.dependencies)
        if not spec.public:
            dependencies.insert(0, Depends(get_current_user))
        router.include_router(
            spec.router,
            prefix=spec.prefix,
            tags=[spec.name],
            dependencies=dependencies,
        )
    return router
