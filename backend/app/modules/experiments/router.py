"""experiments 模块路由表。

路由与模块级鉴权依赖在此定义；只允许引用本模块 service 与 app.core/app.db 公共设施。
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()
