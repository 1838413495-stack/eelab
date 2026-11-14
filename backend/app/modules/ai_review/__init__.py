"""AI 评阅模块。业务端点由 #11–#15 实现并通过 MODULE 挂载。"""

from __future__ import annotations

from app.modules.ai_review import parsing_steps as _parsing_steps  # noqa: F401
from app.modules.ai_review import scoring_steps as _scoring_steps  # noqa: F401
from app.modules.ai_review.router import router
from app.modules.registry import ModuleSpec

MODULE = ModuleSpec(
    name="ai_review",
    prefix="/ai-reviews",
    router=router,
    description="多模态证据提取与量规辅助评阅任务（#11–#15）",
)
