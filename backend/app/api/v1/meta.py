"""应用元信息接口。

用于验证应用装配与模块注册结果，也是部署与前端联调时的版本核对入口。
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.core.response import ApiResponse, ok
from app.modules import MODULES

router = APIRouter(tags=["meta"])


class ModuleInfo(BaseModel):
    name: str
    prefix: str
    description: str


class MetaInfo(BaseModel):
    app: str
    env: str
    version: str
    commit: str
    api_prefix: str
    modules: list[ModuleInfo]


def _module_infos() -> list[ModuleInfo]:
    return [
        ModuleInfo(name=spec.name, prefix=spec.prefix, description=spec.description)
        for spec in MODULES
    ]


@router.get("/meta", response_model=ApiResponse[MetaInfo])
def read_meta(request: Request) -> ApiResponse[MetaInfo]:
    settings = request.app.state.settings
    return ok(
        MetaInfo(
            app=settings.app_name,
            env=settings.app_env,
            version=settings.app_version,
            commit=settings.git_sha,
            api_prefix=settings.api_v1_prefix,
            modules=_module_infos(),
        )
    )
