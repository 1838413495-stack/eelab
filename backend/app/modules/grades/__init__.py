"""成绩模块。汇总、导出与教学分析端点（#17）由本模块 router 挂载。"""

from __future__ import annotations

from app.modules.grades.router import router
from app.modules.registry import ModuleSpec

MODULE = ModuleSpec(
    name="grades",
    prefix="/grades",
    router=router,
    description="成绩读取、发布快照分析与导出（#17）",
)
