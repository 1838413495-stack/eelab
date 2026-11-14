"""存活与就绪探针。

基础设施接口，按接口规范约定不使用统一响应信封。
检查项由应用工厂登记（当前为数据库与队列 broker），任一项失败即整体 503。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("eelab.health")

router = APIRouter(tags=["health"])


@router.get("/healthz")
def liveness(request: Request) -> dict[str, str]:
    settings = request.app.state.settings
    return {"status": "ok", "version": settings.app_version}


@router.get("/readyz")
def readiness(request: Request) -> JSONResponse:
    checks: dict[str, Callable[[], None]] = request.app.state.readiness_checks
    results: dict[str, str] = {}
    healthy = True
    for name, check in checks.items():
        try:
            check()
            results[name] = "ok"
        except Exception:
            healthy = False
            results[name] = "failed"
            logger.warning("就绪检查失败", extra={"check": name}, exc_info=True)

    content: dict[str, Any] = {"status": "ok" if healthy else "degraded", "checks": results}
    return JSONResponse(status_code=200 if healthy else 503, content=content)
