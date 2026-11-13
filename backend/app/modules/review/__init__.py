"""教师复核模块。业务端点由 #16 实现并通过 MODULE 挂载。"""

from __future__ import annotations

from app.modules.registry import ModuleSpec
from app.modules.review.router import router

MODULE = ModuleSpec(
    name="review",
    prefix="/reviews",
    router=router,
    description="教师复核、修改与确认（#16）",
)
