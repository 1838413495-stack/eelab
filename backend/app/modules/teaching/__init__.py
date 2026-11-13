"""教学组织模块。业务端点由 #7、#31 实现并通过 MODULE 挂载。"""

from __future__ import annotations

from app.modules.registry import ModuleSpec
from app.modules.teaching.router import router

MODULE = ModuleSpec(
    name="teaching",
    prefix="/teaching",
    router=router,
    description="课程与教学班管理（#7、#31）",
)
