"""报告管理模块。业务端点由 #9 实现并通过 MODULE 挂载。"""

from __future__ import annotations

from app.modules.registry import ModuleSpec
from app.modules.reports import imported_parser as _imported_parser  # noqa: F401
from app.modules.reports.router import router

MODULE = ModuleSpec(
    name="reports",
    prefix="/reports",
    router=router,
    description="报告编写、提交、版本与导入（#9）",
)
