"""v1 路由聚合：把注册表里的模块挂到统一前缀下。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.meta import router as meta_router
from app.modules import MODULES


def build_api_router() -> APIRouter:
    router = APIRouter()
    router.include_router(meta_router)
    for spec in MODULES:
        router.include_router(
            spec.router,
            prefix=spec.prefix,
            tags=[spec.name],
            dependencies=list(spec.dependencies),
        )
    return router
