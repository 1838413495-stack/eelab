"""实验任务模块。业务端点由 #7、#13 实现并通过 MODULE 挂载。"""

from __future__ import annotations

from app.modules.experiments.router import router
from app.modules.registry import ModuleSpec

MODULE = ModuleSpec(
    name="experiments",
    prefix="/experiments",
    router=router,
    description="实验任务、材料与报告模板（#7、#13）",
)
