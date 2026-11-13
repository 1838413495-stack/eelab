"""成绩管理模块。业务端点由 #17 实现并通过 MODULE 挂载。"""

from __future__ import annotations

from app.modules.grades.router import router
from app.modules.registry import ModuleSpec

MODULE = ModuleSpec(
    name="grades",
    prefix="/grades",
    router=router,
    description="成绩汇总、导出与教学分析（#17）",
)
