"""应用工厂：装配配置、中间件、异常处理、探针与业务模块。

业务模块通过 ``app.modules.MODULES`` 注册表挂载，新增模块不需要修改本文件。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.v1.router import build_api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.core.queue import check_broker
from app.db.session import check_database, dispose_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()
    configure_logging(resolved)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        dispose_engine()

    app = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        lifespan=lifespan,
        docs_url="/docs" if resolved.docs_enabled else None,
        redoc_url="/redoc" if resolved.docs_enabled else None,
        openapi_url=f"{resolved.api_v1_prefix}/openapi.json",
    )

    readiness_checks: dict[str, Callable[[], None]] = {"db": check_database, "queue": check_broker}
    app.state.settings = resolved
    app.state.readiness_checks = readiness_checks

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(build_api_router(), prefix=resolved.api_v1_prefix)
    return app


app = create_app()
