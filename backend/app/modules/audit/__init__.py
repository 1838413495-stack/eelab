"""审计模块。跨模块操作记录的只读查询（#31），写入仍由各业务模块经 ``app.db.audit`` 完成。"""

from __future__ import annotations

from app.modules.audit.router import router
from app.modules.registry import ModuleSpec

MODULE = ModuleSpec(
    name="audit",
    prefix="/operation-logs",
    router=router,
    description="跨模块操作记录只读查询（#31）",
)
